"""
Author: L. Saetta
Date last modified: 2026-12-20
License: MIT
Description: The tools of the agent: describe_tables, generate_sql, execute_sql, make_chart.

The results are what the agent LLM reads and what the UI receives in the tool_complete
events: execute_sql sends only the first rows to the LLM; the UI reads all of them
from GET /queries/{query_id}. describe_tables reads only the schema index: no data.
make_chart only checks a chart of an executed query: the UI draws it from all the rows.
"""

from __future__ import annotations

import json
import time
from typing import Any

from locus.tools import tool

from text2sql_core import Text2SQL
from text2sql_core.config import AgentConfig
from text2sql_core.llm import track_usage
from text2sql_core.models import GenerationResult, TokenUsage

from .charts import chart_payload
from .results import QueryCache, StoredQuery, run_read_only

# Above this number, the list of all the tables has the names only (no summaries),
# so that a large schema does not fill the context of the agent LLM.
MAX_SUMMARIES = 100


def usage_as_dict(usage: TokenUsage) -> dict[str, int]:
    """Return the token usage as a JSON object.

    Args:
        usage: The tokens of one request.

    Returns:
        calls, input, output and reasoning tokens.
    """
    return {
        "calls": usage.calls,
        "input_tokens": usage.input_tokens,
        "output_tokens": usage.output_tokens,
        "reasoning_tokens": usage.reasoning_tokens,
    }


def generation_payload(result: GenerationResult, cache: QueryCache) -> dict[str, Any]:
    """Store a valid query in the cache and describe the generation.

    Args:
        result: The output of Text2SQL.generate.
        cache: Where the valid query is stored for execute_sql.

    Returns:
        The tool result: query_id (valid SQL only), SQL, tables, attempts, error,
        time, the tokens used by text2sql-core and the best search score of the tables
        (for the admin pages; one number, so it costs the agent LLM only a few tokens).
    """
    query_id = None
    if result.valid and result.sql:
        query_id = cache.put(StoredQuery(result.question, result.sql, list(result.tables)))
    return {
        "query_id": query_id,
        "valid": result.valid,
        "sql": result.sql,
        "tables": list(result.tables),
        "attempts": result.attempts,
        "error": result.error,
        "elapsed_s": round(result.elapsed_s, 2),
        "usage": usage_as_dict(result.usage),
        "search_score": max(result.scores.values(), default=None),
    }


def rows_as_text(rows: list[list], budget: int) -> tuple[str, int]:
    """Write the first rows that fit in a budget, one compact JSON array per line.

    The rows go to the LLM as text, not as a JSON list: Locus formats a tool result with
    indent=2, which puts every value on its own line and costs about three times the
    tokens.

    Args:
        rows: The rows of the result (values already JSON-safe).
        budget: Maximum number of characters.

    Returns:
        The text and the number of rows in it.
    """
    lines = []
    used = 0
    for row in rows:
        line = json.dumps(row, ensure_ascii=False, default=str)
        if used + len(line) + 1 > budget:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines), len(lines)


def execute_payload(
    query_id: str, t2sql: Text2SQL, cache: QueryCache, config: AgentConfig
) -> dict[str, Any]:
    """Run the query stored under an id and describe its rows.

    Args:
        query_id: The id returned by generate_sql.
        t2sql: Gives the pool of the read-only data DB user.
        cache: The stored queries; the rows are kept there for the UI.
        config: Row limits and timeout.

    Returns:
        The tool result: columns, number of rows, the rows that fit in model_chars
        characters (as text, one row per line), how many they are and whether the
        rows were cut at max_rows.

    Raises:
        ValueError: If the id is unknown (the LLM must call generate_sql first).
    """
    stored = cache.get(query_id)
    if stored is None:
        raise ValueError(f"unknown query_id {query_id!r}: call generate_sql first")
    start = time.monotonic()
    result = run_read_only(t2sql.data_pool, stored.sql, config.max_rows, config.timeout_s)
    result.elapsed_s = round(time.monotonic() - start, 2)
    stored.result = result
    text, shown = rows_as_text(result.rows, config.model_chars)
    return {
        "query_id": query_id,
        "columns": result.columns,
        "row_count": len(result.rows),
        "truncated": result.truncated,
        "rows": text,
        "rows_shown": shown,
        "elapsed_s": result.elapsed_s,
    }


def table_name(name: str) -> str:
    """Normalize a table name given by the LLM: no schema prefix, upper case.

    Args:
        name: A name such as "sales", "SH.SALES" or "Sales ".

    Returns:
        The name as stored in the index, e.g. "SALES".
    """
    return name.strip().split(".")[-1].upper()


def describe_payload(t2sql: Text2SQL, topic: str = "", tables: list[str] | None = None) -> dict:
    """Describe the indexed tables: all of them, those of a topic or those named.

    Args:
        t2sql: The ready Text2SQL (schema index and retriever).
        topic: What the user wants to know, e.g. "customers and their income"; the
            tables are found by the schema retrieval of text2sql-core.
        tables: Table names to describe; they win over topic.

    Returns:
        schema_owner, scope (all, topic or names), the tables (name and summary; the
        DDL too for a topic or names), the names not found and the tokens used.
    """
    owner = t2sql.settings.schema_owner
    with track_usage() as usage:
        if tables:
            scope = "names"
            names = [table_name(name) for name in tables]
            found = t2sql.store.get_tables(owner, names)
            described = [
                {"name": name, "summary": found[name].summary, "ddl": found[name].ddl}
                for name in names
                if name in found
            ]
            missing = [name for name in names if name not in found]
        elif topic.strip():
            scope = "topic"
            described = [
                {"name": table.name, "summary": table.summary, "ddl": table.ddl}
                for table in t2sql.retrieve(topic)
            ]
            missing = []
        else:
            scope = "all"
            described = all_tables(t2sql, owner)
            missing = []
    return {
        "schema_owner": owner,
        "scope": scope,
        "tables": described,
        "missing": missing,
        "usage": usage_as_dict(usage),
    }


def all_tables(t2sql: Text2SQL, owner: str) -> list[dict[str, str]]:
    """List every indexed table, with its summary unless the schema is large.

    Args:
        t2sql: The ready Text2SQL.
        owner: The schema owner.

    Returns:
        One {"name", "summary"} per table, sorted by name (summary empty above
        MAX_SUMMARIES tables).
    """
    names = sorted(t2sql.store.get_fingerprints(owner))
    if len(names) > MAX_SUMMARIES:
        return [{"name": name, "summary": ""} for name in names]
    found = t2sql.store.get_tables(owner, names)
    return [{"name": name, "summary": found[name].summary} for name in names if name in found]


def build_tools(t2sql: Text2SQL, cache: QueryCache, config: AgentConfig) -> list:
    """Create the tools of the agent, bound to the text2sql-core parts.

    Args:
        t2sql: The ready Text2SQL (index, models, data DB pool).
        cache: Shared by the two tools and by the /queries route.
        config: The [agent] settings.

    Returns:
        [describe_tables, generate_sql, execute_sql, make_chart] as Locus tools.
    """

    @tool(read_only=True)
    def describe_tables(topic: str = "", tables: str = "") -> dict:
        """Describe the tables of the database: all of them, those of a topic, or named ones.

        Use it to say what data is available or what a table contains. It reads the
        schema only, never the data. Without arguments it lists all the tables.

        Args:
            topic: What the user asks about, e.g. "promotions and their costs".
            tables: Comma-separated table names, e.g. "SALES, TIMES"; win over topic.

        Returns:
            The tables with their summary (and DDL for a topic or names), the names
            not found.
        """
        names = [name for name in tables.split(",") if name.strip()]
        return describe_payload(t2sql, topic, names)

    @tool(read_only=True)
    def generate_sql(question: str) -> dict:
        """Generate and validate the Oracle SQL query that answers a question on the data.

        Args:
            question: The complete question, in natural language.

        Returns:
            query_id (only if valid), valid, sql, tables, attempts, error.
        """
        return generation_payload(t2sql.generate(question), cache)

    @tool(read_only=True)
    def execute_sql(query_id: str) -> dict:
        """Execute the query generated by generate_sql and return its first rows.

        Args:
            query_id: The query_id returned by generate_sql.

        Returns:
            columns, row_count, truncated and the rows that fit (one per line), rows_shown.
        """
        return execute_payload(query_id, t2sql, cache, config)

    @tool(read_only=True)
    def make_chart(
        query_id: str, chart: str, x: str, y: str, series: str = "", title: str = ""
    ) -> dict:
        """Show the rows of an executed query as a chart in the application.

        The chart is drawn from all the rows of the query: do not pass any data.

        Args:
            query_id: The query_id of a query already run with execute_sql, in this turn or before.
            chart: One of bar, stacked_bar, line, area, scatter, donut.
            x: The column of the horizontal axis (scatter: a number; donut: the slice names).
            y: Comma-separated numeric columns to plot, all in the same unit, e.g. "REVENUE".
            series: Optional column whose values are the series, e.g. "CHANNEL"; then one y column.
            title: A short title, in the language of the user.

        Returns:
            The chart as checked, or an error that says what to change.
        """
        return chart_payload(cache, query_id, chart, x, y, series, title)

    return [describe_tables, generate_sql, execute_sql, make_chart]
