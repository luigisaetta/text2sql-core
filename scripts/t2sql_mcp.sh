#!/usr/bin/env bash
# The MCP server of text2sql-core over stdio, for an MCP client (Claude Desktop, Claude
# Code, Cursor, a Locus agent, ...). Works from any directory: config.toml and .env are
# read from the repository root. Needs the uv group mcp (uv sync --group mcp).
set -euo pipefail
cd "$(dirname "$0")/.."
PYTHONPATH=agent:mcp_server exec uv run --quiet --group mcp python -m text2sql_mcp "$@"
