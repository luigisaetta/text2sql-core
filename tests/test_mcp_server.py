"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Tests of the MCP server with an MCP client in memory and a fake Text2SQL.

Skipped without the uv group mcp (fastmcp): uv run --group mcp pytest tests/test_mcp_server.py
"""

from __future__ import annotations

import asyncio
import json

import pytest

fastmcp = pytest.importorskip("fastmcp")

from text2sql_mcp.server import MCP_TOOLS, build_server  # noqa: E402

from text2sql_core.prompts import MCP_INSTRUCTIONS  # noqa: E402

from .test_agent import ROWS, SQL, FakeText2SQL  # noqa: E402


def call(server, *calls):
    """Open an MCP session on the server and run the calls in order.

    Args:
        server: The FastMCP server.
        *calls: Functions of the client that return a coroutine.

    Returns:
        The result of each call.
    """

    async def session():
        """Run the calls in one client session."""
        async with fastmcp.Client(server) as client:
            return [await one(client) for one in calls]

    return asyncio.run(session())


def payload(result) -> dict:
    """Return the JSON object of a tool result.

    Args:
        result: The result of client.call_tool.

    Returns:
        The decoded text of the result.
    """
    return json.loads(result.content[0].text)


def test_the_server_publishes_the_three_tools_and_the_instructions():
    """No make_chart: the chart is drawn by the agent UI only."""
    server = build_server(FakeText2SQL(ROWS))
    (tools,) = call(server, lambda client: client.list_tools())
    assert sorted(tool.name for tool in tools) == sorted(MCP_TOOLS)
    assert server.instructions == MCP_INSTRUCTIONS
    generate = next(tool for tool in tools if tool.name == "generate_sql")
    assert generate.input_schema["required"] == ["question"]


def test_generate_then_execute_by_query_id():
    """The client gets the SQL and a query_id, then the rows of that query only."""
    t2sql = FakeText2SQL(ROWS)
    server = build_server(t2sql)
    generated, described = call(
        server,
        lambda client: client.call_tool("generate_sql", {"question": "Sales by country"}),
        lambda client: client.call_tool("describe_tables", {"tables": "sales, nothing"}),
    )
    generation = payload(generated)
    assert generation["sql"] == SQL
    assert generation["valid"]
    assert payload(described)["missing"] == ["NOTHING"]
    (executed,) = call(
        server,
        lambda client: client.call_tool("execute_sql", {"query_id": generation["query_id"]}),
    )
    rows = payload(executed)
    assert rows["row_count"] == 3
    assert rows["rows_shown"] == 2
    assert t2sql.data_pool.connection.rolled_back


def test_execute_sql_refuses_an_unknown_query_id():
    """Without generate_sql no query is executed."""
    t2sql = FakeText2SQL(ROWS)
    server = build_server(t2sql)
    with pytest.raises(fastmcp.exceptions.ToolError, match="call generate_sql first"):
        call(server, lambda client: client.call_tool("execute_sql", {"query_id": "made-up"}))
    assert t2sql.data_pool.acquired == 0
