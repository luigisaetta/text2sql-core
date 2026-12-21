"""
Author: L. Saetta
Date last modified: 2026-12-20
License: MIT
Description: Tests of the SQL agent in agent/ with a model double, a fake Text2SQL and a fake DB.
"""

from __future__ import annotations

import datetime as dt
import json
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from locus.testing import FunctionModel, text, tool_call
from text2sql_agent import charts, server, tools
from text2sql_agent.model import agent_model_name, build_model
from text2sql_agent.results import (
    QueryCache,
    QueryRows,
    StoredQuery,
    run_read_only,
    to_json_value,
)
from text2sql_agent.server import API_KEY_VARIABLE, create_app
from text2sql_agent.usage import USAGE_EVENT, usage_fields

from text2sql_core.config import (
    AgentConfig,
    ProviderSettings,
    RetrievalConfig,
    check_known_keys,
)
from text2sql_core.models import GenerationResult, IndexedTable, TableContext, TokenUsage
from text2sql_core.sql_guard import UnsafeSQLError

SQL = "SELECT country, SUM(amount) FROM sh.sales GROUP BY country"


class FakeCursor:
    """Cursor returning fixed rows."""

    def __init__(self, rows):
        """Keep the rows."""
        self.rows = rows
        self.description = [("COUNTRY",), ("AMOUNT",)]
        self.executed = None

    def execute(self, sql):
        """Record the SQL."""
        self.executed = sql

    def fetchmany(self, n):
        """Return the first n rows."""
        return self.rows[:n]

    def __enter__(self):
        """Enter the block."""
        return self

    def __exit__(self, *args):
        """Leave the block."""


class FakeConnection:
    """Connection with one cursor."""

    def __init__(self, cursor):
        """Keep the cursor."""
        self._cursor = cursor
        self.call_timeout = None
        self.rolled_back = False

    def cursor(self):
        """Return the cursor."""
        return self._cursor

    def rollback(self):
        """Record the rollback."""
        self.rolled_back = True

    def __enter__(self):
        """Enter the block."""
        return self

    def __exit__(self, *args):
        """Leave the block."""


class FakePool:
    """Pool handing out one connection."""

    def __init__(self, rows):
        """Create the connection."""
        self.connection = FakeConnection(FakeCursor(rows))
        self.acquired = 0

    def acquire(self):
        """Return the connection."""
        self.acquired += 1
        return self.connection


INDEX = {
    "SALES": IndexedTable("SALES", "CREATE TABLE SALES (AMOUNT NUMBER)", "Sales facts."),
    "CUSTOMERS": IndexedTable("CUSTOMERS", "CREATE TABLE CUSTOMERS (ID NUMBER)", "Customers."),
    "TIMES": IndexedTable("TIMES", "CREATE TABLE TIMES (DAY DATE)", "Calendar."),
}


class FakeIndex:
    """Schema index of three tables."""

    def get_fingerprints(self, owner):
        """Return the indexed names."""
        return {name: "fp" for name in INDEX}

    def get_tables(self, owner, names):
        """Return the indexed tables with the given names."""
        return {name: INDEX[name] for name in names if name in INDEX}


class FakeText2SQL:
    """Text2SQL that always generates the same query."""

    def __init__(self, rows, valid=True, agent=None):
        """Set the rows of the fake DB, the schema index and the settings."""
        self.data_pool = FakePool(rows)
        self.store = FakeIndex()
        self.valid = valid
        self.settings = SimpleNamespace(
            agent=agent or AgentConfig(model_chars=30),  # two rows of ROWS
            llm=SimpleNamespace(model="openai.sql-model", max_output_tokens=100),
            retrieval=RetrievalConfig(),
            schema_owner="SH",
        )

    def retrieve(self, question):
        """Return the SALES table for any question."""
        table = INDEX["SALES"]
        return [TableContext(table.name, table.ddl, table.summary)]

    def generate(self, question):
        """Return a fixed generation result."""
        return GenerationResult(
            question,
            SQL if self.valid else None,
            self.valid,
            1 if self.valid else 3,
            ["SALES"],
            error=None if self.valid else "ORA-00904: invalid identifier",
            elapsed_s=1.234,
            usage=TokenUsage(2, 1000, 200, 50),
            scores={"SALES": 0.61},
        )


ROWS = [("Italy", 10), ("France", 20), ("Spain", 30)]


def test_json_values():
    """Oracle values become JSON values."""
    assert to_json_value(Decimal("3")) == 3
    assert to_json_value(Decimal("2.5")) == 2.5
    assert to_json_value(dt.date(2001, 1, 2)) == "2001-01-02"
    assert to_json_value(dt.datetime(2001, 1, 2, 3, 4)) == "2001-01-02T03:04:00"
    assert to_json_value(None) is None
    assert to_json_value(b"x") == "b'x'"


def test_cache_drops_the_oldest():
    """The cache keeps at most max_entries queries."""
    cache = QueryCache(max_entries=2)
    first = cache.put(StoredQuery("q1", "SELECT 1 FROM dual"))
    second = cache.put(StoredQuery("q2", "SELECT 2 FROM dual"))
    third = cache.put(StoredQuery("q3", "SELECT 3 FROM dual"))
    assert cache.get(first) is None
    assert cache.get(second).question == "q2"
    assert cache.get(third).question == "q3"


def test_run_read_only_cuts_at_the_limit():
    """Rows beyond max_rows are not returned and the result says it."""
    pool = FakePool(ROWS)
    result = run_read_only(pool, SQL, max_rows=2, timeout_s=5)
    assert result.columns == ["COUNTRY", "AMOUNT"]
    assert result.rows == [["Italy", 10], ["France", 20]]
    assert result.truncated
    assert pool.connection.call_timeout == 5000
    assert pool.connection.rolled_back


def test_run_read_only_rejects_dml_before_the_db():
    """A statement that is not a read-only query never reaches the DB."""
    pool = FakePool(ROWS)
    with pytest.raises(UnsafeSQLError):
        run_read_only(pool, "DELETE FROM sh.sales", max_rows=2, timeout_s=5)
    assert pool.acquired == 0


def test_generation_payload_stores_only_valid_sql():
    """A valid query gets an id; an invalid one does not."""
    cache = QueryCache()
    valid = tools.generation_payload(FakeText2SQL(ROWS).generate("q"), cache)
    assert cache.get(valid["query_id"]).sql == SQL
    assert valid["usage"] == {
        "calls": 2,
        "input_tokens": 1000,
        "output_tokens": 200,
        "reasoning_tokens": 50,
    }
    invalid = tools.generation_payload(FakeText2SQL(ROWS, valid=False).generate("q"), cache)
    assert invalid["query_id"] is None
    assert invalid["error"].startswith("ORA-00904")


def test_execute_payload_sends_only_the_rows_that_fit_to_the_model():
    """The LLM reads the rows within model_chars; the cache keeps all of them for the UI."""
    t2sql = FakeText2SQL(ROWS)
    cache = QueryCache()
    query_id = cache.put(StoredQuery("q", SQL))
    payload = tools.execute_payload(query_id, t2sql, cache, AgentConfig(model_chars=20))
    assert payload["row_count"] == 3
    assert payload["rows"] == '["Italy", 10]'
    assert payload["rows_shown"] == 1
    assert len(cache.get(query_id).result.rows) == 3


def test_rows_as_text_writes_one_compact_row_per_line():
    """Each row is one JSON array on its own line, up to the budget."""
    rows = [["Città", 1.5, None], ["B", 2, "x"]]
    text, count = tools.rows_as_text(rows, 1000)
    assert text == '["Città", 1.5, null]\n["B", 2, "x"]'
    assert count == 2
    assert tools.rows_as_text(rows, 21) == ('["Città", 1.5, null]', 1)
    assert tools.rows_as_text(rows, 5) == ("", 0)


def test_execute_payload_needs_a_generated_query():
    """The LLM cannot execute a query that generate_sql did not store."""
    with pytest.raises(ValueError, match="unknown query_id"):
        tools.execute_payload("made-up", FakeText2SQL(ROWS), QueryCache(), AgentConfig())


def test_agent_model_name_defaults_to_the_llm():
    """An empty [agent] model means the [llm] model."""
    settings = SimpleNamespace(agent=AgentConfig(), llm=SimpleNamespace(model="openai.a"))
    assert agent_model_name(settings) == "openai.a"
    settings = SimpleNamespace(agent=AgentConfig(model="openai.b"), llm=settings.llm)
    assert agent_model_name(settings) == "openai.b"


@pytest.mark.parametrize(
    "provider",
    [
        ProviderSettings(name="openai", auth="api_key"),
        ProviderSettings(name="oci", auth="api_key", region="eu-frankfurt-1"),
    ],
)
def test_build_model_rejects_unsupported_providers(provider):
    """Only OCI with a profile or a principal is supported."""
    settings = SimpleNamespace(
        provider=provider,
        agent=AgentConfig(),
        llm=SimpleNamespace(model="openai.a", max_output_tokens=100),
    )
    with pytest.raises(ValueError, match="the agent"):
        build_model(settings)


def scripted_agent(messages, tools_offered):
    """Call generate_sql, then execute_sql with the id it returned, then answer."""
    tool_messages = [m for m in messages if m.role == "tool"]
    if not tool_messages:
        return tool_call("generate_sql", question="Sales by country")
    if len(tool_messages) == 1:
        query_id = json.loads(tool_messages[0].content)["query_id"]
        return tool_call("execute_sql", query_id=query_id)
    return text("Spain sold the most.")


def stream_events(client, prompt):
    """Return the JSON events of one /stream turn."""
    body = client.post("/stream", json={"prompt": prompt, "thread_id": "t1"}).text
    frames = [line[6:] for line in body.splitlines() if line.startswith("data: ")]
    assert frames[-1] == "[DONE]"
    return [json.loads(frame) for frame in frames[:-1]]


def test_stream_reports_the_two_steps(monkeypatch):
    """The stream shows generate_sql, then execute_sql, then the answer."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    app = create_app(FakeText2SQL(ROWS), FunctionModel(scripted_agent))
    with TestClient(app) as client:
        events = stream_events(client, "Sales by country?")
        tool_events = [(e["type"], e["tool"]) for e in events if e["type"].startswith("tool_")]
        assert tool_events == [
            ("tool_start", "generate_sql"),
            ("tool_complete", "generate_sql"),
            ("tool_start", "execute_sql"),
            ("tool_complete", "execute_sql"),
        ]
        assert events[-1] == {
            "type": "done",
            "message": "Spain sold the most.",
            "reason": "complete",
        }
        usage = [e for e in events if e["type"] == "custom" and e["name"] == USAGE_EVENT]
        assert len(usage) == 3  # one per model call: generate, execute, answer
        assert not any(e["type"] == "model_chunk" for e in events)  # no token streaming
        executed = json.loads(
            next(
                e for e in events if e.get("tool") == "execute_sql" and e["type"] == "tool_complete"
            )["result"]
        )
        assert executed["rows_shown"] == 2

        rows = client.get(f"/queries/{executed['query_id']}").json()
        assert rows["sql"] == SQL
        assert rows["rows"] == [["Italy", 10], ["France", 20], ["Spain", 30]]
        assert client.get("/queries/unknown").status_code == 404
        assert client.get("/info").json()["schema_owner"] == "SH"


def test_added_routes_need_the_key(monkeypatch):
    """With LOCUS_SERVER_API_KEY set, /info and /queries need the bearer key."""
    monkeypatch.setenv(API_KEY_VARIABLE, "secret-for-tests")
    app = create_app(FakeText2SQL(ROWS), FunctionModel(scripted_agent))
    with TestClient(app) as client:
        assert client.get("/info").status_code == 401
        assert client.get("/info", headers={"Authorization": "Bearer wrong"}).status_code == 401
        ok = client.get("/info", headers={"Authorization": "Bearer secret-for-tests"})
        assert ok.status_code == 200
        assert client.get("/health").status_code == 200


def test_agent_section_is_accepted():
    """config.toml may have an [agent] section with the AgentConfig keys."""
    check_known_keys({"agent": {"model": "", "max_rows": 10}})
    with pytest.raises(ValueError, match="Unknown keys"):
        check_known_keys({"agent": {"rows": 10}})


def test_usage_fields_reads_both_naming_styles():
    """Chat Completions and Responses names give the same fields."""
    assert usage_fields({"prompt_tokens": 5, "completion_tokens": 7}) == {
        "input_tokens": 5,
        "output_tokens": 7,
        "reasoning_tokens": 0,
    }
    responses = {
        "input_tokens": 1,
        "output_tokens": 2,
        "output_tokens_details": {"reasoning_tokens": 1},
    }
    assert usage_fields(responses)["reasoning_tokens"] == 1
    assert usage_fields(None) == {"input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}


def rewriting_agent(messages, tools_offered):
    """Generate and execute twice (the agent rewrites the query), then answer."""
    tool_messages = [m for m in messages if m.role == "tool"]
    if len(tool_messages) in (0, 2):
        return tool_call("generate_sql", question=f"Sales by country, take {len(tool_messages)}")
    if len(tool_messages) in (1, 3):
        query_id = json.loads(tool_messages[-1].content)["query_id"]
        return tool_call("execute_sql", query_id=query_id)
    return text("Done.")


def test_a_rewritten_query_keeps_both_results(monkeypatch):
    """When the agent writes a second query, the rows of both stay readable."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    app = create_app(FakeText2SQL(ROWS), FunctionModel(rewriting_agent))
    with TestClient(app) as client:
        events = stream_events(client, "Sales by country?")
        executed = [
            json.loads(e["result"])["query_id"]
            for e in events
            if e["type"] == "tool_complete" and e["tool"] == "execute_sql"
        ]
        assert len(executed) == 2
        assert executed[0] != executed[1]
        for query_id in executed:
            assert client.get(f"/queries/{query_id}").json()["rows"]
        assert events[-1]["message"] == "Done."


def test_describe_lists_all_the_tables_without_ddl():
    """Without arguments, every indexed table is listed by name with its summary."""
    payload = tools.describe_payload(FakeText2SQL(ROWS))
    assert payload["scope"] == "all"
    assert payload["tables"] == [
        {"name": "CUSTOMERS", "summary": "Customers."},
        {"name": "SALES", "summary": "Sales facts."},
        {"name": "TIMES", "summary": "Calendar."},
    ]


def test_describe_a_large_schema_gives_names_only(monkeypatch):
    """Above MAX_SUMMARIES tables, the list has no summaries."""
    monkeypatch.setattr(tools, "MAX_SUMMARIES", 2)
    payload = tools.describe_payload(FakeText2SQL(ROWS))
    assert [t["summary"] for t in payload["tables"]] == ["", "", ""]


def test_describe_named_tables_normalizes_the_names():
    """Names may have the schema prefix or lower case; unknown ones are reported."""
    payload = tools.describe_payload(FakeText2SQL(ROWS), tables=["sh.sales", "Orders"])
    assert payload["scope"] == "names"
    assert [t["name"] for t in payload["tables"]] == ["SALES"]
    assert payload["tables"][0]["ddl"].startswith("CREATE TABLE SALES")
    assert payload["missing"] == ["ORDERS"]


def test_describe_a_topic_uses_the_schema_retrieval():
    """With a topic, the tables come from the retrieval, with their DDL."""
    payload = tools.describe_payload(FakeText2SQL(ROWS), topic="revenue")
    assert payload["scope"] == "topic"
    assert payload["tables"][0]["name"] == "SALES"
    assert "ddl" in payload["tables"][0]


def describing_agent(messages, tools_offered):
    """List the tables, describe two of them, then answer without any query."""
    tool_messages = [m for m in messages if m.role == "tool"]
    if not tool_messages:
        return tool_call("describe_tables")
    if len(tool_messages) == 1:
        return tool_call("describe_tables", tables="sales, times")
    return text("There are three tables.")


def test_describe_tables_through_the_agent_runs_no_query(monkeypatch):
    """The agent lists all the tables (no arguments) or named ones; no SQL reaches the DB."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    t2sql = FakeText2SQL(ROWS)
    app = create_app(t2sql, FunctionModel(describing_agent))
    with TestClient(app) as client:
        events = stream_events(client, "What data do you have?")
        listed, named = [
            json.loads(e["result"])
            for e in events
            if e["type"] == "tool_complete" and e["tool"] == "describe_tables"
        ]
        assert len(listed["tables"]) == 3
        assert [t["name"] for t in named["tables"]] == ["SALES", "TIMES"]
        assert events[-1]["message"] == "There are three tables."
        assert t2sql.data_pool.acquired == 0


QUARTERS = QueryRows(
    ["CHANNEL", "QUARTER", "REVENUE", "UNITS"],
    [
        ["Internet", "2001-Q1", 10.5, 3],
        ["Internet", "2001-Q2", 12.0, 4],
        ["Partners", "2001-Q1", 20.0, 5],
        ["Partners", "2001-Q2", None, 6],
    ],
    truncated=False,
)


def executed(rows=QUARTERS):
    """Return a cache with one executed query, and its id."""
    cache = QueryCache()
    query_id = cache.put(StoredQuery("q", SQL, ["SALES"], result=rows))
    return cache, query_id


def test_chart_names_the_columns_as_in_the_result():
    """Column names are matched without case; y becomes a list."""
    cache, query_id = executed()
    payload = charts.chart_payload(
        cache, query_id, "Line", "quarter", "revenue", series="channel", title=" Revenue "
    )
    assert payload["chart"] == "line"
    assert (payload["x"], payload["y"], payload["series"]) == ("QUARTER", ["REVENUE"], "CHANNEL")
    assert payload["title"] == "Revenue"
    assert payload["points"] == 4


@pytest.mark.parametrize(
    ("args", "message"),
    [
        (("radar", "QUARTER", "REVENUE"), "chart must be one of"),
        (("bar", "MONTH", "REVENUE"), "no column 'MONTH'"),
        (("bar", "QUARTER", "CHANNEL"), "CHANNEL is not numeric"),
        (("bar", "QUARTER", "REVENUE"), "appears in more than one row"),
        (("scatter", "QUARTER", "REVENUE"), "numeric x column"),
    ],
)
def test_chart_rejects_what_does_not_fit_the_rows(args, message):
    """Wrong type, unknown or text columns and repeated points are errors for the LLM."""
    cache, query_id = executed()
    with pytest.raises(ValueError, match=message):
        charts.chart_payload(cache, query_id, *args)


def test_chart_with_a_series_takes_one_measure():
    """A series column and two y columns would mix the encodings."""
    cache, query_id = executed()
    with pytest.raises(ValueError, match="y takes one column"):
        charts.chart_payload(cache, query_id, "bar", "QUARTER", "REVENUE, UNITS", "CHANNEL")


def test_chart_limits_the_series_and_the_bars(monkeypatch):
    """Too many series or bars cannot be read: the LLM must filter or aggregate."""
    cache, query_id = executed()
    monkeypatch.setattr(charts, "MAX_SERIES", 1)
    with pytest.raises(ValueError, match="2 series"):
        charts.chart_payload(cache, query_id, "line", "QUARTER", "REVENUE", "CHANNEL")
    monkeypatch.setattr(charts, "MAX_SERIES", 8)
    monkeypatch.setattr(charts, "MAX_BARS", 1)
    with pytest.raises(ValueError, match="2 bars"):
        charts.chart_payload(cache, query_id, "bar", "QUARTER", "REVENUE", "CHANNEL")


def test_chart_needs_an_executed_query():
    """A generated but not executed query, or an unknown id, has no rows to draw."""
    cache = QueryCache()
    query_id = cache.put(StoredQuery("q", SQL))
    for unknown in (query_id, "made-up"):
        with pytest.raises(ValueError, match="call execute_sql first"):
            charts.chart_payload(cache, unknown, "bar", "X", "Y")


def charting_agent(messages, tools_offered):
    """Generate, execute, chart the rows, then answer."""
    tool_messages = [m for m in messages if m.role == "tool"]
    if not tool_messages:
        return tool_call("generate_sql", question="Sales by country")
    query_id = json.loads(tool_messages[0].content)["query_id"]
    if len(tool_messages) == 1:
        return tool_call("execute_sql", query_id=query_id)
    if len(tool_messages) == 2:
        return tool_call("make_chart", query_id=query_id, chart="bar", x="country", y="amount")
    return text("Spain leads.")


def test_stream_reports_the_chart(monkeypatch):
    """make_chart sends the checked chart to the UI; its rows come from /queries."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    app = create_app(FakeText2SQL(ROWS), FunctionModel(charting_agent))
    with TestClient(app) as client:
        events = stream_events(client, "Chart the sales by country")
        done = next(e for e in events if e["type"] == "tool_complete" and e["tool"] == "make_chart")
        assert not done["error"]
        chart = json.loads(done["result"])
        assert (chart["chart"], chart["x"], chart["y"]) == ("bar", "COUNTRY", ["AMOUNT"])
        assert client.get(f"/queries/{chart['query_id']}").json()["columns"] == [
            "COUNTRY",
            "AMOUNT",
        ]
        assert events[-1]["message"] == "Spain leads."


CHANNELS = QueryRows(
    ["CHANNEL", "REVENUE", "UNITS"],
    [["Direct Sales", 13.4, 1], ["Partners", 8.0, 2], ["Internet", 6.7, 3]],
    truncated=False,
)


def test_donut_takes_the_parts_of_one_whole():
    """A donut: one row per slice, one positive measure."""
    cache, query_id = executed(CHANNELS)
    payload = charts.chart_payload(cache, query_id, "donut", "channel", "revenue")
    assert (payload["chart"], payload["x"], payload["y"]) == ("donut", "CHANNEL", ["REVENUE"])


@pytest.mark.parametrize(
    ("rows", "y", "message"),
    [
        (CHANNELS, "REVENUE, UNITS", "one measure"),
        (
            QueryRows(["CHANNEL", "REVENUE"], [[f"c{i}", 1.0] for i in range(7)], False),
            "REVENUE",
            "7 slices",
        ),
        (
            QueryRows(["CHANNEL", "REVENUE"], [["a", 5.0], ["b", -1.0]], False),
            "REVENUE",
            "positive values",
        ),
        (
            QueryRows(["CHANNEL", "REVENUE"], [["a", 5.0], ["b", None]], False),
            "REVENUE",
            "positive values",
        ),
    ],
)
def test_donut_rejects_what_is_not_a_few_positive_parts(rows, y, message):
    """Two measures, more than 6 slices, negative or empty values: use bars."""
    cache, query_id = executed(rows)
    with pytest.raises(ValueError, match=message):
        charts.chart_payload(cache, query_id, "donut", "CHANNEL", y)


def test_donut_has_no_series():
    """A series column would make several wholes: not a donut."""
    cache, query_id = executed()
    with pytest.raises(ValueError, match="no series"):
        charts.chart_payload(cache, query_id, "donut", "QUARTER", "REVENUE", "CHANNEL")


def test_a_long_conversation_keeps_its_history_but_few_checkpoints(monkeypatch):
    """Five turns on one thread: the model still sees every turn; two checkpoints are kept."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    created = []

    class RecordingCheckpointer(server.MemoryCheckpointer):
        """MemoryCheckpointer that records its instances."""

        def __init__(self, *args, **kwargs):
            """Create the checkpointer and keep it for the test."""
            super().__init__(*args, **kwargs)
            created.append(self)

    monkeypatch.setattr(server, "MemoryCheckpointer", RecordingCheckpointer)
    seen = []

    def model(messages, tools_offered):
        """Answer at once and record the user messages of the context."""
        seen.append([m.content for m in messages if m.role == "user"])
        return text("ok")

    app = create_app(FakeText2SQL(ROWS), FunctionModel(model))
    with TestClient(app) as client:
        for turn in range(5):
            stream_events(client, f"question {turn}")
    assert seen[-1] == [f"question {turn}" for turn in range(5)]
    stored = [len(thread) for thread in created[0]._storage.values()]
    assert stored and max(stored) <= server.CHECKPOINTS_PER_THREAD
