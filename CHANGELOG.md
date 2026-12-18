# Changelog

All notable changes to text2sql-core are listed here. The project follows
[Semantic Versioning](https://semver.org/); what counts as the public API is in
[docs/stable-api.md](docs/stable-api.md).

## [Unreleased]

### Library

- `[pool]` section in `config.toml`: `min_size` (1) and `max_size` (4) of the DB
  connection pools, before fixed in the code. Invalid sizes are rejected when the
  configuration is loaded.
- Cohere embedding models of OCI Generative AI (e.g. `cohere.embed-v4.0`), next to the
  OpenAI ones. The first part of `[embeddings] model` picks the implementation
  (`factory.make_embedder`): `openai.` the Embeddings API as before, `cohere.` the OCI
  Python SDK (`embed_text`), with an OCI principal. Stored texts are embedded as
  `SEARCH_DOCUMENT`, questions as `SEARCH_QUERY`; at most 96 texts per request. Any other
  prefix on OCI is rejected when the configuration is loaded, with a hint. Changing the
  model requires re-indexing and reloading the few-shot examples.
- `oci` is now a declared dependency (it was already installed with `oci-genai-auth`).
- The `Embedder` Protocol has a second method, `embed_query(text)`, for the question; a
  custom embedder must add it (for most models: `return self.embed([text])[0]`).
- OCI SDK errors get the hint of their HTTP status (e.g. 404: model not found).

### SQL test battery

- `examples/sql_cases_tpcds.json`: 20 cases for the TPC-DS schema, 10 easy and 10 hard
  (`hard_*`), a first step beyond SH.
- `examples/sql_cases_tpcds_ita.json`: the same 20 TPC-DS cases with the questions in Italian.
- `examples/hints_tpcds.json`: hints for the TPC-DS tables DATE_DIM, TIME_DIM and STORE.
  Report: `docs/eval-tpcds-hints-2026-12-15.md`.
- `examples/*_tpcds_biz*.json`: the TPC-DS cases and hints with the tables and the columns
  renamed to business names.
- Fixed the expected SQL of the TPC-DS case `stores_by_state`: STORE has several versions
  of each store, so stores are counted with `COUNT(DISTINCT s_store_id)`.

### SQL agent and web UI

- Voice questions, **experimental and macOS only** (Apple Silicon): a microphone button in
  the UI records the question, the agent server transcribes it on the Mac with Cohere
  Transcribe 2.0 nano and mlx-audio (`POST /transcribe`), and the text goes into the
  question box to check before sending. Off by default: `[agent.voice] enabled`, and the uv
  group `voice` (`uv sync --group voice`).
- Drill-down from the charts: a click on a bar, a donut slice or a point of a line or area
  proposes a follow-up question on that value ("Drill down into CHANNEL_NAME = Shop …"),
  to send at once (**Ask**) or to edit in the question box first (**Edit**). The agent
  picks the dimension to split by. UI only: the question goes through the agent as any
  other. It is written in Italian or in English, after the language of the question of
  the turn, so that the answer does not switch language.
- Dark mode: a button at the top of the side panel and of the Activity page switches the
  UI; the choice is kept in the browser, the system mode is the default. The charts use
  the dark steps of their eight colors (checked on the dark background), and the PNG
  export follows the mode.
- Activity page (`/activity`, linked in the side panel): the last requests of the agent,
  with the queries, the tokens of the agent and of text2sql-core, the time and what
  happened (re-queried, SQL corrected, errors, charts), totals, filters and the answer.
  The agent server records them in memory with a Locus hook (`activity.py`) and serves
  them at `GET /activity`; they are lost when it stops, never hold the rows of the
  results, and `[agent] activity_size` (500; 0 = off) bounds them.

### Configuration

- New subsection `[agent.voice]` in `config.toml`: `enabled`, `model`, `language`,
  `max_seconds`.

## [0.9.0] - 2026-12-14

First release for use in other applications: a preview of 1.0. The library and the `t2sql`
command are complete and tested on the Oracle SH sample schema; the stable API may still
change before 1.0, and every change will be listed here.

### Library (`text2sql_core`)

- `Text2SQL`, the entry point: `from_config`, `retrieve`, `generate`, `index`, `close`, use in
  a `with` block.
- **Phase 1, indexing:** compact DDL from the data dictionary, one LLM summary and one
  embedding per table, stored in Oracle Database 23ai (`T2S_SCHEMA_INDEX`). Re-runs are
  incremental: only new or changed tables are summarized, dropped tables are removed, and
  a filtered run keeps the tables it does not read.
- Hints (business knowledge per table, also given to the SQL generation as notes under the
  DDL), logical relations (joins that are not FK constraints), optional sample rows
  (`--samples`, never stored, never in SQL prompts), few-shot examples (`T2S_EXAMPLES`).
- **Phase 2, retrieval:** vector search on the table summaries, optional keyword search
  (Oracle Text, off by default), tables referenced by the candidates' foreign keys, LLM
  rerank to the minimal set of tables, join-path completion over the FK graph.
- **Phase 2, generation:** prompt with only the selected tables and the most similar
  examples, read-only check and `EXPLAIN PLAN` validation, retries with the error. The
  generated SQL is never executed.
- Models through an API only: OCI Generative AI (default) or OpenAI, with the Responses API
  for the LLM and the Embeddings API for the embeddings. OCI authentication by user,
  resource or instance principal, or API key.
- LLM tokens counted per request (`GenerationResult.usage`, `track_usage`).
- Configuration split between `config.toml` (models and parameters, with defaults) and
  `.env` (DB connections and secrets); unknown keys are rejected.

### Command line (`t2sql`)

- `preflight`: checks configuration, databases and models, one line per requirement.
- `init-store`, `index`, `load-examples`: phase 1, with the progress of each table.
- `schema`, `sql`: phase 2, the selected tables and the validated SQL.
- `eval`: the SQL test battery. It executes the expected and the generated queries with the
  read-only user and compares their results; it measures the retrieval too, and
  `--report` saves the run as JSON.
- Errors printed as one line with a hint (the traceback with `-v`).

### Examples and tests

- 30 test cases on the Oracle SH sample schema (20 base, 10 hard), in English and Italian.
- A hints file for SH, file format examples, a library example.
- 272 unit tests that run without a database or an LLM.

### SQL agent and web UI (not part of the library)

- A conversational agent built with the OCI Locus SDK (`agent/`): it describes the tables,
  generates the SQL with text2sql-core, executes it with the read-only user and answers from
  the rows.
- Charts of the results (line, area, bar, stacked bar, scatter, donut), chosen by the agent
  and drawn by the web UI, with a table view and the export as a PNG image.
- A Next.js web UI (`ui/`) and a start script (`scripts/start_agent_ui.sh`).

[0.9.0]: https://github.com/luigisaetta/text2sql-core/releases/tag/v0.9.0
