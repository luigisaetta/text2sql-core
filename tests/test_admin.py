"""
Author: L. Saetta
Date last modified: 2026-12-26
License: MIT
Description: Tests of the admin pages of the agent: signals, figures, feedback and saved requests.
"""

from __future__ import annotations

import datetime as dt
import json

import pytest
from fastapi.testclient import TestClient
from locus.testing import FunctionModel
from text2sql_agent import admin
from text2sql_agent.activity import REQUEST_EVENT
from text2sql_agent.history import OracleHistory, history_table_name, parse_time, read_detail
from text2sql_agent.server import API_KEY_VARIABLE, create_app
from text2sql_agent.signals import (
    PROBLEM_SCORE,
    problem_score,
    request_signals,
    tables_in_sql,
)

from text2sql_core.config import AdminConfig, AgentConfig, agent_config

from .test_agent import ROWS, FakeText2SQL, scripted_agent, stream_events

SALES_SQL = "SELECT c.country, SUM(s.amount) FROM sh.sales s JOIN sh.customers c ON 1 = 1"


def query(**fields):
    """Return a query of a request, valid and executed unless the fields say otherwise."""
    data = {
        "question": "q",
        "valid": True,
        "sql": SALES_SQL,
        "tables": ["SALES", "CUSTOMERS"],
        "attempts": 1,
        "executed": True,
        "row_count": 3,
        "execute_error": None,
        "search_score": 0.6,
    }
    data.update(fields)
    return data


def request(queries=None, **fields):
    """Return a finished request with one good query unless told otherwise."""
    data = {
        "id": "r1",
        "question": "Sales by country?",
        "started_at": "2026-12-20T10:00:00+00:00",
        "status": "done",
        "elapsed_s": 4.0,
        "queries": [query()] if queries is None else queries,
        "tool_errors": [],
        "feedback": None,
        "agent_tokens": {"input_tokens": 100, "output_tokens": 10},
        "sql_tokens": {"input_tokens": 1000, "output_tokens": 50},
    }
    data.update(fields)
    return data


def codes(data, low_similarity=0.3):
    """Return the codes of the signals of a request."""
    return [signal.code for signal in request_signals(data, low_similarity)]


class FakeHistory:
    """History in memory, with the interface of OracleHistory."""

    def __init__(self, saved=None):
        """Start with some saved requests."""
        self.saved = list(saved or [])
        self.feedback = []
        self.loaded_days = None

    def save(self, data):
        """Keep a finished request."""
        self.saved.append(data)

    def set_feedback(self, request_id, rating, note):
        """Record a feedback."""
        self.feedback.append((request_id, rating, note))

    def load(self, days):
        """Return copies of the saved requests, the newest first."""
        self.loaded_days = days
        return [json.loads(json.dumps(data)) for data in reversed(self.saved)]


def admin_app(monkeypatch, history, admin_config=None):
    """Build the agent app with the admin pages on."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    config = AgentConfig(model_chars=30, admin=admin_config or AdminConfig(enabled=True))
    return create_app(
        FakeText2SQL(ROWS, agent=config), FunctionModel(scripted_agent), None, history
    )


def test_a_good_request_has_no_signal():
    """A valid query that ran, returned rows and used all its tables has no signal."""
    assert codes(request()) == []
    assert problem_score([]) == 0


def test_signals_of_the_feedback_and_the_errors_heaviest_first():
    """Thumbs down, run error, invalid SQL and execution error are found, heaviest first."""
    data = request(
        [query(valid=False, sql=None, executed=False), query(execute_error="ORA-01013")],
        feedback=-1,
        status="error",
    )
    found = request_signals(data, 0.3)
    assert [signal.code for signal in found] == [
        "thumbs_down",
        "run_error",
        "invalid_sql",
        "execute_error",
        "requeried",
    ]
    assert problem_score(found) == 5 + 5 + 4 + 4 + 2


def test_signals_of_the_generation_and_the_search():
    """No rows, a corrected SQL, a weak search and unused tables are found."""
    data = request([query(row_count=0, attempts=2, search_score=0.2, sql="SELECT 1 FROM sh.sales")])
    assert codes(data) == ["no_rows", "low_similarity", "corrected", "unused_tables"]
    assert "low_similarity" not in codes(data, low_similarity=None)  # e.g. text_search


def test_tool_errors_already_signalled_are_not_counted_twice():
    """An error of execute_sql has its own signal; an error of another tool is a tool_error."""
    assert codes(request(tool_errors=["execute_sql: timeout"])) == []
    assert codes(request(tool_errors=["make_chart: no such column"])) == ["tool_error"]


def test_tables_in_sql_match_whole_names():
    """A table is used only if its name appears as a whole word."""
    sql = "SELECT * FROM sh.sales_history JOIN sh.CUSTOMERS c ON 1 = 1"
    assert tables_in_sql(sql, ["SALES", "CUSTOMERS"]) == ["CUSTOMERS"]
    assert tables_in_sql(None, ["SALES"]) == []


def test_overview_sums_up_by_day_and_signal():
    """The overview counts the problems, the feedback and the signals, by day."""
    requests = [
        request(id="a", started_at="2026-12-19T09:00:00+00:00", feedback=1),
        request(id="b", feedback=-1),
        request([query(row_count=0)], id="c"),
    ]
    admin.annotate(requests, 0.3)
    body = admin.overview(requests)
    assert body["totals"]["requests"] == 3
    assert body["totals"]["problems"] == 2  # thumbs down, no rows
    assert body["totals"]["problem_pct"] == 66.7
    assert body["totals"]["thumbs_up"] == 1
    assert body["totals"]["thumbs_down"] == 1
    assert body["totals"]["avg_tokens"] == 1160
    assert body["by_day"] == [
        {"day": "2026-12-19", "requests": 1, "problems": 0, "thumbs_down": 0},
        {"day": "2026-12-20", "requests": 2, "problems": 2, "thumbs_down": 1},
    ]
    counts = {signal["code"]: signal["count"] for signal in body["signals"]}
    assert counts["no_rows"] == 1
    assert counts["invalid_sql"] == 0


def test_requests_are_filtered_and_sorted():
    """All the requests newest first, or the problems worst first, with the filters."""
    requests = [
        request(id="good", started_at="2026-12-20T12:00:00+00:00"),
        request([query(row_count=0, question="empty sales")], id="empty"),
        request(id="bad", feedback=-1, started_at="2026-12-20T09:00:00+00:00"),
    ]
    admin.annotate(requests, 0.3)
    assert [r["id"] for r in admin.select_requests(requests)] == ["good", "empty", "bad"]
    problems = admin.select_requests(requests, min_score=PROBLEM_SCORE, worst_first=True)
    assert [r["id"] for r in problems] == ["bad", "empty"]
    assert [r["id"] for r in admin.select_requests(requests, signal="no_rows")] == ["empty"]
    # the text is looked for in the questions of the queries too
    assert [r["id"] for r in admin.select_requests(requests, text="EMPTY")] == ["empty"]
    assert PROBLEM_SCORE == 2


def test_recent_requests_not_saved_yet_come_first():
    """A running request, only in memory, is put before the saved ones, once."""
    saved = [request(id="b"), request(id="a")]
    recent = [request(id="c", status="running"), request(id="b")]
    assert [r["id"] for r in admin.add_recent(saved, recent)] == ["c", "b", "a"]


def test_requests_started_in_the_last_days():
    """Only the requests started after now minus the days are kept."""
    now = dt.datetime(2026, 12, 26, 12, 0, tzinfo=dt.UTC)
    requests = [
        request(id="new", started_at="2026-12-26T08:00:00+00:00"),
        request(id="old", started_at="2026-12-20T08:00:00+00:00"),
    ]
    assert [r["id"] for r in admin.started_since(requests, 1, now)] == ["new"]
    assert len(admin.started_since(requests, 7, now)) == 2


def test_table_stats_count_prompt_use_and_problems():
    """Each table counts the queries that had it in the prompt or used it, and the problems."""
    requests = [
        request(id="a"),
        request([query(sql="SELECT 1 FROM sh.sales")], id="b", feedback=-1),
    ]
    admin.annotate(requests, 0.3)
    rows = {row["name"]: row for row in admin.table_stats(requests)}
    assert rows["CUSTOMERS"]["in_prompt"] == 2
    assert rows["CUSTOMERS"]["used"] == 1
    assert rows["CUSTOMERS"]["used_pct"] == 50.0
    assert rows["CUSTOMERS"]["in_problems"] == 1
    assert rows["CUSTOMERS"]["thumbs_down"] == 1
    assert rows["SALES"]["problem_pct"] == 50.0


def test_a_finished_request_is_saved_and_gets_a_feedback(monkeypatch):
    """The stream sends the request id; the request is saved; the feedback reaches both logs."""
    history = FakeHistory()
    with TestClient(admin_app(monkeypatch, history)) as client:
        events = stream_events(client, "Sales by country?")
        ids = {
            e["data"]["id"] for e in events if e["type"] == "custom" and e["name"] == REQUEST_EVENT
        }
        [request_id] = ids
        [saved] = history.saved
        assert saved["id"] == request_id
        assert saved["queries"][0]["search_score"] == 0.61
        assert client.get("/info").json()["admin"] is True

        answer = client.post(
            "/feedback", json={"request_id": request_id, "rating": -1, "note": " wrong "}
        )
        assert answer.json() == {"saved": True}
        assert history.feedback == [(request_id, -1, "wrong")]
        [logged] = client.get("/activity").json()["requests"]
        assert logged["feedback"] == -1
        assert logged["feedback_note"] == "wrong"

        bad = {"request_id": request_id, "rating": 0}
        assert client.post("/feedback", json=bad).status_code == 400
        unknown = {"request_id": "nope", "rating": 1}
        assert client.post("/feedback", json=unknown).status_code == 404


def test_console_routes_read_the_saved_requests(monkeypatch):
    """With [agent.admin] on, the routes read the store DB; days are cut at the retention."""
    history = FakeHistory([request(id="good"), request(id="bad", feedback=-1)])
    config = AdminConfig(enabled=True, retention_days=10)
    with TestClient(admin_app(monkeypatch, history, config)) as client:
        overview = client.get("/admin/overview", params={"days": 30}).json()
        assert overview["totals"]["problems"] == 1
        assert overview["source"] == {"kind": "db", "days": 10, "since": None, "limit": None}
        assert history.loaded_days == 10
        listed = client.get("/admin/requests").json()["requests"]
        assert [r["id"] for r in listed] == ["bad", "good"]
        problems = client.get("/admin/requests", params={"min_score": 2, "order": "score"})
        [bad] = problems.json()["requests"]
        assert bad["signals"][0]["code"] == "thumbs_down"
        tables = client.get("/admin/tables").json()["tables"]
        assert tables[0]["name"] in {"SALES", "CUSTOMERS"}
        assert client.get("/admin/overview", params={"days": 0}).status_code == 422
        assert client.get("/admin/requests", params={"order": "x"}).status_code == 422


def test_console_routes_read_the_memory_without_the_db(monkeypatch):
    """With [agent.admin] off nothing is saved, and the routes read the requests in memory."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    app = create_app(FakeText2SQL(ROWS), FunctionModel(scripted_agent))
    with TestClient(app) as client:
        assert client.get("/info").json()["admin"] is False
        assert client.get("/admin/overview").json()["totals"]["requests"] == 0
        stream_events(client, "Sales by country?")
        overview = client.get("/admin/overview").json()
        assert overview["totals"]["requests"] == 1
        assert overview["source"]["kind"] == "memory"
        assert overview["source"]["since"] is not None
        [listed] = client.get("/admin/requests").json()["requests"]
        assert listed["question"] == "Sales by country?"
        assert "score" in listed


def test_console_routes_without_any_record(monkeypatch):
    """With activity_size = 0 and no DB there is nothing to show: 503 with the reason."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    app = create_app(
        FakeText2SQL(ROWS, agent=AgentConfig(activity_size=0)), FunctionModel(scripted_agent)
    )
    with TestClient(app) as client:
        answer = client.get("/admin/tables")
        assert answer.status_code == 503
        assert "activity_size" in answer.json()["detail"]


def test_admin_routes_need_the_key(monkeypatch):
    """With LOCUS_SERVER_API_KEY set, the admin and feedback routes need the bearer key."""
    monkeypatch.setenv(API_KEY_VARIABLE, "secret-for-tests")
    app = create_app(
        FakeText2SQL(ROWS, agent=AgentConfig(admin=AdminConfig(enabled=True))),
        FunctionModel(scripted_agent),
        None,
        FakeHistory(),
    )
    with TestClient(app) as client:
        assert client.get("/admin/requests").status_code == 401
        assert client.post("/feedback", json={"request_id": "r", "rating": 1}).status_code == 401


def test_admin_config_is_validated():
    """The [agent.admin] values are checked, and the admin pages need the activity."""
    assert agent_config({"admin": {"enabled": True}}).admin.enabled is True
    with pytest.raises(ValueError, match="retention_days"):
        agent_config({"admin": {"retention_days": 0}})
    with pytest.raises(ValueError, match="low_similarity"):
        agent_config({"admin": {"low_similarity": 1.5}})
    with pytest.raises(ValueError, match="activity_size"):
        agent_config({"activity_size": 0, "admin": {"enabled": True}})


def test_history_table_and_times():
    """The table name comes from the safe prefix; times are stored as naive UTC."""
    assert history_table_name("t2s_tpcds_") == "T2S_TPCDS_ACTIVITY"
    with pytest.raises(ValueError):
        history_table_name("bad prefix")
    assert parse_time("2026-12-20T11:00:00+01:00") == dt.datetime(2026, 12, 20, 10, 0)


class RecordingCursor:
    """Cursor that records the statements and returns fixed rows."""

    def __init__(self, rows):
        """Keep the rows to return."""
        self.rows = rows
        self.statements = []

    def setinputsizes(self, **sizes):
        """Accept the input sizes."""

    def execute(self, sql, **binds):
        """Record the statement and its binds."""
        self.statements.append((" ".join(sql.split()), binds))

    def __iter__(self):
        """Return the rows."""
        return iter(self.rows)

    def __enter__(self):
        """Enter the block."""
        return self

    def __exit__(self, *args):
        """Leave the block."""


class RecordingPool:
    """Pool with one connection and one recording cursor."""

    def __init__(self, rows=()):
        """Create the cursor."""
        self.cursor_ = RecordingCursor(list(rows))
        self.commits = 0

    def acquire(self):
        """Return the connection (the pool itself)."""
        return self

    def cursor(self):
        """Return the cursor."""
        return self.cursor_

    def commit(self):
        """Count the commits."""
        self.commits += 1

    def __enter__(self):
        """Enter the block."""
        return self

    def __exit__(self, *args):
        """Leave the block."""


def test_history_writes_in_order_with_bound_values():
    """Saves clean up once a day, then insert; the feedback updates; all values are bound."""
    pool = RecordingPool()
    history = OracleHistory(pool, "T2S_", "SH", retention_days=30)
    history.save(request(id="a"))
    history.save(request(id="b"))
    history.set_feedback("a", -1, "wrong")
    history.close()
    statements = [sql.split()[0] for sql, _ in pool.cursor_.statements]
    assert statements == ["DELETE", "INSERT", "INSERT", "UPDATE"]
    _, insert = pool.cursor_.statements[1]
    assert insert["id"] == "a"
    assert insert["o"] == "SH"
    assert json.loads(insert["d"])["question"] == "Sales by country?"
    _, update = pool.cursor_.statements[3]
    assert update == {"f": -1, "n": "wrong", "id": "a"}
    assert pool.commits == 4


def test_history_load_adds_the_feedback():
    """Loaded requests carry the feedback columns."""
    rows = [(json.dumps(request(id="a")), -1, "wrong"), (json.dumps(request(id="b")), None, None)]
    history = OracleHistory(RecordingPool(rows), "T2S_", "SH", retention_days=30)
    loaded = history.load(7)
    assert [(r["id"], r["feedback"], r["feedback_note"]) for r in loaded] == [
        ("a", -1, "wrong"),
        ("b", None, ""),
    ]
    sql, binds = history.pool.cursor_.statements[0]
    assert "FROM T2S_ACTIVITY" in sql
    assert binds == {"o": "SH", "d": 7}
    history.close()


def test_history_load_reads_the_json_as_fetched():
    """On 23ai the IS JSON column comes back as a dict; a LOB or a string also works."""

    class Lob:
        """A CLOB as fetched without the JSON conversion."""

        def read(self):
            """Return the text of the LOB."""
            return json.dumps(request(id="c"))

    rows = [
        (request(id="a"), None, None),
        (Lob(), 1, None),
        (json.dumps(request(id="d")), None, None),
    ]
    history = OracleHistory(RecordingPool(rows), "T2S_", "SH", retention_days=30)
    assert [r["id"] for r in history.load(7)] == ["a", "c", "d"]
    assert read_detail(b'{"id": "e"}') == {"id": "e"}
    history.close()


def test_a_failed_write_does_not_stop_the_agent(caplog):
    """A write error is logged, and the next writes still run."""
    pool = RecordingPool()
    history = OracleHistory(pool, "T2S_", "SH", retention_days=30)
    history.save({"id": "x"})  # no started_at: the insert fails
    history.set_feedback("x", 1, "")
    history.close()
    assert "Could not save the activity" in caplog.text
    assert [sql.split()[0] for sql, _ in pool.cursor_.statements] == ["DELETE", "UPDATE"]
