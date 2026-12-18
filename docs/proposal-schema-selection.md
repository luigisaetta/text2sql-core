# Proposal (future work): choose the schema at runtime in the agent UI

**Status: proposal, not planned.** Nothing here is implemented. It records a design discussed
on 2026-12-18, to pick up later.

## Goal

`config.toml` lists the schemas the agent can work on (for example SH and TPC-DS). The user
picks one in the web UI, and the agent answers on that schema.

Today the agent works on one schema only: the one in `[index] schema_owner`.

## What already supports it

- **The index is keyed by schema.** `T2S_SCHEMA_INDEX` and `T2S_EXAMPLES` have `schema_owner`
  in their key, and every query on them filters by owner. Several schemas can share one
  index table, or use separate tables with different prefixes (as today: `T2S_` for SH,
  `T2S_TPCDS_` for TPC-DS).
- **The generated SQL qualifies every table with its owner** (`FROM OWNER.TABLE`), so one
  read-only data user with grants on every listed schema is enough.
- **Hints and logical relations are used only when indexing**, so nothing changes for them
  at runtime.

What is missing is in the objects: a `Text2SQL` is bound to one schema (the retriever gets
the owner when it is built), and the agent builds its tools on that single object.

## Design

### 1. Configuration

An optional list in the `[agent]` section of `config.toml`:

```toml
[[agent.schemas]]
label = "SH (Sales History)"
owner = "SH"
table_prefix = "T2S_"

[[agent.schemas]]
label = "TPC-DS"
owner = "TPCDS"
table_prefix = "T2S_TPCDS_"
```

- If the list is empty, the agent uses `[index]` as today.
- The CLI (`index`, `eval`, ...) keeps using `[index]` only.
- `owner` and `table_prefix` go through `config.safe_identifier`.
- In the committed `config.toml` the list stays commented out.

### 2. Library

A small method, for example `t2sql.for_schema(owner, table_prefix)`. It returns a `Text2SQL`
for another schema that **shares the connection pools and the model clients**, so the agent
does not open one pool per schema.

### 3. Agent: one agent per schema, routed by FastAPI

- **One Locus `Agent` per schema**, each with its tools bound to its own `Text2SQL`. It is
  the same agent as today, built N times.
- **One `AgentServer` per agent**: a Locus `AgentServer` wraps a single `Agent`. The servers
  are objects in the same process, not separate servers.
- **The main FastAPI application does the routing.** It mounts the application of each
  `AgentServer` under its own path, with the standard Starlette mounts:

  ```python
  app.mount("/schemas/SH", agent_server_sh.app)
  app.mount("/schemas/TPCDS", agent_server_tpcds.app)
  ```

  A schema that is not in the list has no mount, so FastAPI answers 404 by itself.
- `/info`, `/activity`, `/queries/{id}` and `/transcribe` stay routes of the main
  application, outside the mounts. `/info` also returns the list of schemas.
- **One process, one port**, started with uvicorn as today: `scripts/start_agent_ui.sh` does
  not change.
- **Shared:** connection pools, model clients, the Activity log (each record gets the schema)
  and the voice model, loaded once.
- **Separate:** the conversations, since each `AgentServer` keeps those of its own agent.

There is **no router agent**: no LLM chooses the schema. The user chooses it, and the
request goes to the path of that schema.

**Why not one agent for all schemas:** the schema would have to travel with each message,
and the tools would have to read it from the request context. Locus does not pass that
context to the tools in a simple way, and a mistake there would run a query on the wrong
schema. With one agent per schema that cannot happen.

### 4. UI

- A dropdown at the top of the sidebar, shown only when there is more than one schema.
- **Changing the schema starts a new conversation.** Follow-up questions refer to the tables
  of the previous schema, so mixing them would give wrong answers.
- The choice is saved in the browser, like the dark mode.
- The Next.js route `api/stream` forwards the request to `/schemas/<owner>/...` instead of
  the single path of today.

### 5. Preflight, tests and docs

- `t2sql preflight` checks, for every listed schema, that the index exists and that the data
  user sees the tables.
- Unit tests: configuration of the list, `for_schema`, routing per schema (404 for an
  unknown one), the schema in the Activity records.
- Update `agent/README.md`, `README.md` and `CHANGELOG.md`.

## Security

- No change to the rules: the agent still executes only the queries text2sql-core generated
  and validated, by id, with the read-only data user, a row limit and a timeout.
- The read-only data user needs `SELECT` on every listed schema, and only on those.
- The bearer key must protect the mounted applications too.

## Open points to check first

- **Does a Locus `AgentServer` work when mounted under a prefix?** Its `app` is a FastAPI
  application, so it should. Check also how it applies the bearer key once mounted. This is
  the first step, before writing the rest.
- **Fallback if it does not:** one process per schema on different ports, with a small proxy
  in the Next.js route. Less elegant, but still without a router agent.

## Effort

Medium. The library and the configuration are a few lines. Most of the work is the routing
in the agent and the UI. It does not change the index schema or the security rules.
