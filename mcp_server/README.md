# MCP server

An **MCP server** (Model Context Protocol) that lets any MCP client use text2sql-core:
Claude Desktop, Claude Code, Cursor, another agent (e.g. a Locus agent with its
`MCPClient`). The client brings its own LLM: this server only gives it the tools.

| Tool | What it does |
|---|---|
| `describe_tables` | Describes the indexed tables: all of them, those of a topic, or named ones. Reads the schema index only, never the data |
| `generate_sql` | Generates and validates (read-only check, `EXPLAIN PLAN`, retries) the Oracle SQL of a question; returns the SQL and a `query_id` |
| `execute_sql` | Executes the query of a `query_id` and returns the columns and the first rows |

The tools are **the same code as the SQL agent** (`build_tools` in
[agent/text2sql_agent/tools.py](../agent/text2sql_agent/tools.py)), published as they are with
`create_tool_server` of the Locus SDK: same checks, same results, nothing duplicated.
`make_chart` is left out, because the chart is drawn by the agent UI. The server also sends
short instructions for the client LLM (`MCP_INSTRUCTIONS` in `src/text2sql_core/prompts.py`).

## Security

- **The client never sends SQL to execute.** `execute_sql` takes only the `query_id` of a
  query that `generate_sql` generated and validated in the same server process.
- The queries run as the **read-only data DB user** of `.env`, after `check_read_only`,
  with the row limit and the timeout of `[agent]` (`max_rows`, `timeout_s`); the client
  LLM reads at most `model_chars` characters of rows per query.
- **stdio only**: the client starts the server as a local process and talks to it over
  stdin and stdout. No port is opened, so there is no authentication to manage. The server
  has the access of the `.env` it reads: give it only to clients you trust with that data.
- The questions, the summaries, the DDL and the rows returned go to the LLM of the client:
  check that this matches your data policies.

## Setup

1. Phase 1 done: the schema is indexed (`t2sql index`), as for the agent.
2. Install the uv group `mcp` once (fastmcp and the MCP SDK, through the `mcp` extra of
   `locus-sdk`); with voice questions too: `uv sync --group voice --group mcp`.

   ```bash
   uv sync --group mcp
   ```

   A later `uv sync` without `--group mcp` uninstalls it again.
3. Register the server in the client, with the absolute path of
   [scripts/t2sql_mcp.sh](../scripts/t2sql_mcp.sh). The script works from any directory:
   it reads `config.toml` and `.env` of the repository root.

Claude Code:

```bash
claude mcp add text2sql-core -- /path/to/text2sql-core/scripts/t2sql_mcp.sh
```

Claude Desktop (`claude_desktop_config.json`), Cursor (`.cursor/mcp.json`) and most other
clients:

```json
{
  "mcpServers": {
    "text2sql-core": {
      "command": "/path/to/text2sql-core/scripts/t2sql_mcp.sh"
    }
  }
}
```

The client starts the server when it needs it and stops it at the end of the session.
The `query_id`s live in the memory of that process: the last 200 queries are kept.

## Settings

No new setting: the server uses the `config.toml` of the library and the `[agent]` limits
(`max_rows`, `model_chars`, `timeout_s`). The `[agent]` model, the console, the voice
questions and the telemetry belong to the agent server and are not used here.
A setup error (configuration, database, models) is written to stderr in one line with a
hint, as by `t2sql`, and the server exits; the client shows it in its MCP logs.

## Files

| File | Role |
|---|---|
| `text2sql_mcp/server.py` | Selects the agent tools and builds the server (`build_server`), serves over stdio (`main`) |
| `text2sql_mcp/__main__.py` | `python -m text2sql_mcp` |
| `../scripts/t2sql_mcp.sh` | The command for the MCP clients |

Tests (no DB, no LLM: a fake Text2SQL and an MCP client in memory):
`uv run --group mcp pytest tests/test_mcp_server.py`.
