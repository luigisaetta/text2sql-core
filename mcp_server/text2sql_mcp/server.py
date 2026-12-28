"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: The MCP server: describe_tables, generate_sql and execute_sql as MCP tools.

The tools are those of the SQL agent (text2sql_agent.tools.build_tools), published as they
are with the Locus create_tool_server: same code, same checks, same results. There is no
agent LLM here: the MCP client brings its own. make_chart is left out, because the chart
is drawn by the agent UI.

execute_sql runs only the queries that generate_sql generated and validated in this
process, by query_id, as the read-only data DB user, after check_read_only, with the row
limit and the timeout of [agent]: the client never sends SQL to execute.

Transport: stdio only. The MCP client starts this process: no port is opened. stdout
carries the MCP protocol, so the logs and the errors go to stderr.
"""

from __future__ import annotations

import logging
import sys

from fastmcp import FastMCP
from locus.integrations.fastmcp import create_tool_server
from text2sql_agent.results import QueryCache
from text2sql_agent.tools import build_tools

import text2sql_core
from text2sql_core import Text2SQL
from text2sql_core.errors import explain_error
from text2sql_core.prompts import MCP_INSTRUCTIONS

SERVER_NAME = "text2sql-core"
MCP_TOOLS = ("describe_tables", "generate_sql", "execute_sql")


def mcp_tools(t2sql: Text2SQL, cache: QueryCache) -> list:
    """Select the agent tools published by the MCP server.

    Args:
        t2sql: The ready Text2SQL (index, models, data DB pool).
        cache: The queries validated by generate_sql, for execute_sql.

    Returns:
        describe_tables, generate_sql and execute_sql as Locus tools.
    """
    tools = build_tools(t2sql, cache, t2sql.settings.agent)
    return [item for item in tools if item.name in MCP_TOOLS]


def build_server(t2sql: Text2SQL) -> FastMCP:
    """Build the MCP server on a ready Text2SQL.

    Args:
        t2sql: The ready Text2SQL.

    Returns:
        The FastMCP server, with its tools and the instructions for the client.
    """
    server = create_tool_server(
        mcp_tools(t2sql, QueryCache()), name=SERVER_NAME, version=text2sql_core.__version__
    )
    server.instructions = MCP_INSTRUCTIONS
    return server


def main() -> int:
    """Load config.toml and .env of the current directory, then serve over stdio.

    Returns:
        The exit code: 0 at the end of the session, 1 if the setup failed.
    """
    logging.basicConfig(
        stream=sys.stderr, level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s"
    )
    try:
        t2sql = Text2SQL.from_config()
    except Exception as error:  # noqa: BLE001 - one line and a hint, as the CLI does
        print(explain_error(error), file=sys.stderr)
        return 1
    try:
        build_server(t2sql).run(transport="stdio", show_banner=False)
    finally:
        t2sql.close()
    return 0
