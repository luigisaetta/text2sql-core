# Project layout

```
src/text2sql_core/   the library
  introspection.py  data dictionary -> TableInfo (compact DDL, PK/FK, comments)
  indexer.py        incremental indexing: summaries + embeddings
  store.py          23ai index: VECTOR search, optional Oracle Text, few-shot examples
  retriever.py      vector (+ optional keyword) search, referenced tables, rerank, join paths
  generator.py      prompt, self-correction loop
  sql_guard.py      read-only check, EXPLAIN PLAN validation
  llm.py            LLM (Responses API) and embedding clients (Embeddings API; OCI SDK for Cohere)
  prompts.py        all prompts
  preflight.py      checks configuration, databases and models, one line each
  evaluation.py     SQL test battery: executes expected and generated SQL, compares results
  console.py        boxes, bar and colors of the console output
  errors.py         database, model and OCI errors -> one message with a hint
  factory.py        Text2SQL, the entry point: from_config, retrieve, generate, index
  cli.py, config.py, db.py
tests/              unit tests with in-memory fakes (no DB needed)
tests/integration/  the SQL test battery as pytest tests (DB and models needed)
examples/           SH test battery (English, Italian), file formats, library example
docs/               in-depth notes (configuration, test battery, errors and retries, hints)
agent/              SQL agent: Locus Agent + AgentServer (describe, generate, execute, chart,
                    voice transcription)
ui/                 Next.js web UI of the agent
scripts/            start_agent_ui.sh: starts the agent server and the UI
sql/                example setup of the DB users
```

Checks to run before every commit (see [`AGENTS.md`](../AGENTS.md)):

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check .
```
