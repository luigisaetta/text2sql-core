# Changelog

All notable changes to text2sql-core are listed here. The project follows
[Semantic Versioning](https://semver.org/); what counts as the public API is in
[docs/stable-api.md](docs/stable-api.md).

## [Unreleased]

### Library

- **Values of the code columns** (`[index] column_values`, off by default, or
  `t2sql index --values`): the distinct values of the low-cardinality text columns (at most
  `max_values`, default 20, repeated at least twice on average; never key columns, never
  those matching `values_exclude`) are
  read at indexing time, given to the summary and stored under the DDL, so the SQL is
  written with the values as stored. `Column.num_distinct`, `TableInfo.values`,
  `SchemaReader.read_column_values`.
- The report of `t2sql eval --report` saves the `[index]` settings too (`views`,
  `column_values`, `max_values`, `values_exclude`); the eval advisor shows `column_values`
  for each run and among the settings that change between the runs.
- `OracleSchemaStore.index_status(owner)`: the tables and few-shot examples in the store for
  a schema, and when the index was last updated.

### Agent and UI

- The `agent` group needs `locus-sdk` 6.13.1, with the `telemetry` extra (OpenTelemetry API,
  SDK and OTLP exporter), ready for traces to OCI APM.
- **Telemetry to OCI APM** (`[agent.telemetry]`, off by default): each request is an
  OpenTelemetry trace with a span per model call and per tool call, with times, tokens and
  error types. The questions, the SQL, the rows, the answers and the error messages are
  never sent: a filter drops them from every span before the export. Only the traces are
  exported (OCI APM answers 404 to the OTLP metrics path). The APM endpoint and
  private data key go in `.env` (`OCI_APM_DATA_UPLOAD_ENDPOINT`,
  `OCI_APM_PRIVATE_DATA_KEY`); the Settings page shows whether the telemetry is running.
- The **eval advisor** skill knows two more causes of failure (an empty expected answer, a
  table pushed out of the search by a larger schema), the token cost of the column values,
  and that runs changing both the schema and the index cannot be compared.
- `GET /admin/settings` and a read-only **Settings** page in the UI: the configuration in
  use, the state of the index and what a change of each setting needs. Always on; never
  shows the DB connections or the secrets.
- One **console** for the monitoring and the configuration, with a side menu: Monitoring
  (Overview, Requests, Tables), then Configuration (Settings). The side panel of the
  conversation has a single Console link.
- The **Requests** page replaces the Activity and the Problem requests pages: all the
  requests, the newest first, or only the problems, the worst first, with the signals,
  tokens and times of each. `/activity` now redirects there.
- The console always works and says where its requests come from: the store DB with
  `[agent.admin] enabled` (plus the requests still running), otherwise the memory of the
  agent server, with a notice that they are lost at a restart. `GET /admin/overview`,
  `/admin/requests` and `/admin/tables` return the `source`; `/admin/requests` lists all
  the requests by default (`min_score=0`, `order=time`).

### MCP server

- **MCP server** in `mcp_server/` (uv group `mcp`, not installed by default): the agent
  tools `describe_tables`, `generate_sql` and `execute_sql` for any MCP client (Claude
  Desktop, Claude Code, Cursor, another agent), published with `create_tool_server` of the
  Locus SDK from the same `build_tools` of the agent. stdio only; `execute_sql` runs only
  the queries validated by `generate_sql`, by id. Start: `scripts/t2sql_mcp.sh`.
- `MCP_INSTRUCTIONS` in `prompts.py`: the instructions sent to the client LLM.

### Benchmarks

- `benchmarks/tpcds_hr`: 14 synthetic HR tables added to the TPC-DS schema with business
  names (org units, roles, staff, assignments, salaries, payroll, absences, reviews,
  training, positions, applications; 1998-2002, about 197,000 rows), generated with a fixed
  seed by a month by month simulation and linked to the shops, depots, contact centers and
  calendar of TPC-DS. `load_hr.py` creates, loads and validates them, or drops them.
- `sql_cases_tpcds_hr.json` and `sql_cases_tpcds_hr_ita.json`: 30 cases on the HR tables
  (easy, medium, hard and expert, some across HR and sales); `hints_tpcds_biz.json` has the
  hints of four HR tables.

- `benchmarks/tpcds_business_names`: the scripts that rename the TPC-DS tables and columns
  to business names (and back), the mapping in use (24 tables, 425 columns) and the script
  that writes the `*_tpcds_biz*` batteries and hints. Until now they were kept only locally.

### Fixed

- The admin pages failed with an internal error on Oracle 23ai: python-oracledb returns
  the `IS JSON` column of the saved requests already parsed, and the history now reads it
  as a dict as well as a string or a LOB.

## [1.0.0] - 2026-12-22

First stable release: from now on the [stable API](docs/stable-api.md) changes only with a
new major version. The release test is the TPC-DS battery with business names: 98 of 100
cases with `openai.gpt-6.2-sol`.

**Upgrading from 0.9.0:** run `t2sql index --force` to write the table summaries again
(they now end with a line of business terms), and add the `embed_query` method to a custom
`Embedder` if you have one.

### Library

- Business terms in the table summaries: each summary now ends with a line of the terms
  users may use for the table, in English and Italian (e.g. "store purchases" for
  `SHOP_RECEIPT_LINES`), written once at indexing time, so a question costs no extra call.
  The rerank shows each summary on one line. Run `t2sql index --force` to write them.
- FK expansion: the referenced tables are now ranked first by how many candidates reference
  them (e.g. the calendar shared by the fact tables, for a question that names only a year),
  then by similarity to the question, computed by the store; before, they were taken in
  alphabetical order. Tables not in the index are skipped. For this the `SchemaStore`
  Protocol has a new method, `similarities(owner, embedding, names)`: a custom store must
  add it.
- `[retrieval] max_expanded`: the default goes from 4 to 6. On the Italian TPC-DS
  business battery the calendar was missing in 25 of the 74 questions that need it with 4,
  and in 6 with 6, for about 13% more input tokens in the rerank.
- `GenerationResult.scores`: the search score of each table of the prompt (the cosine
  similarity to the question, the Reciprocal Rank Fusion score with `text_search`; 0 for
  expanded and bridge tables).
- Synonyms to tables and views of other schemas are indexed under the synonym name, with
  the columns, comments and keys of their target; FKs between targets become relations
  between the synonyms. Synonyms to the owner's own objects, and second synonyms to the
  same target, are skipped. A facade schema of synonyms and views gives one schema over
  several.
- `[index] views` (default `false`): index the views of `schema_owner` too, before
  possible only with `t2sql index --views`.
- `[llm] timeout_s` (default 120 s), sent with each Responses request. Before, the client
  default of 600 s with two SDK retries could block an eval run for about 30 minutes on a
  single stalled answer.
- `[provider] base_url`: with `name = "openai"`, points the shared SDK client (Responses and
  Embeddings API) to an OpenAI-compatible endpoint; empty means api.openai.com. Rejected
  with the `oci` provider; it must be an http(s) URL.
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

- `t2sql eval` counts the cases passed without a needed table: a case can pass with a
  shortcut that holds only for the test data (e.g. a year computed from the Julian date
  keys of TPC-DS when the calendar is not in the prompt). The progress line says "passed
  without X", the summary counts these cases and the report lists their ids.
- `DUAL` is no longer counted as a needed table in the retrieval check.
- `examples/sql_cases_tpcds.json`: 20 cases for the TPC-DS schema, 10 easy and 10 hard
  (`hard_*`), a first step beyond SH.
- `examples/sql_cases_tpcds_ita.json`: the same 20 TPC-DS cases with the questions in Italian.
- `examples/hints_tpcds.json`: hints for the TPC-DS tables DATE_DIM, TIME_DIM and STORE.
  Report: `docs/eval-tpcds-hints-2026-12-15.md`.
- `examples/sql_cases_tpcds_biz.json` and `examples/sql_cases_tpcds_biz_ita.json`: 100
  TPC-DS cases each, in English and in Italian (same ids and SQL), with the tables and the
  columns renamed to business names: easy, medium, hard and expert cases (business
  concepts defined in the question, comparisons between periods, shares, cohorts, running
  totals, sales net of returns). `examples/hints_tpcds_biz.json` has the hints, with the
  time periods named in the CALENDAR hint.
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
- Admin pages (`/admin`): the totals, the requests by day and the signals; the problem
  requests with their detail (`/admin/requests`); how each table is used (`/admin/tables`).
  With `[agent.admin] enabled = true` the agent saves every request in the store DB (table
  `<table_prefix>ACTIVITY`, created at the first start, kept `retention_days`) and computes
  signals and a problem score for each one; never the rows of the results. Off by
  default; the pages have no login, so protect them in the deployment before enabling
  them on a shared server. Endpoints: `GET /admin/overview|requests|tables`.
- Feedback: thumbs up or down on every answer, with an optional note on thumbs down
  (`POST /feedback`), saved with the request.

### Eval advisor (not part of the library)

- `scripts/eval_advisor.sh`: a Locus agent (`agent/eval_advisor/`) that reads the JSON
  reports of `t2sql eval`, sums them up without an LLM (runs, setting differences, problem
  cases by kind, missing tables), then looks deeper with read-only tools on the reports,
  the schema index and the hints file. It writes a Markdown report with the actions in
  order of priority, each with evidence, cause, a proposal and the command to check it,
  in English or Italian (`--lang`). It executes no SQL and reads no data. See
  `docs/eval-advisor.md`.

### Select AI comparison (not part of the library)

- `benchmarks/select_ai_bench/` (`scripts/select_ai_eval.sh`): runs the cases of
  `t2sql eval` with Oracle Select AI (`DBMS_CLOUD_AI.GENERATE`, `showsql`) in place of the
  text2sql-core generator, with the same comparison and report format; `t2sql eval` and
  the library are unchanged. It includes the ADMIN setup, the profile settings
  (`select_ai.toml`) and the scripts that add and remove the date comments of TPCDS used
  for the comparison. AGENTS.md lists it as the third exception to the rule on executing
  generated SQL.

### Configuration

- New subsection `[agent.voice]` in `config.toml`: `enabled`, `model`, `language`,
  `max_seconds`.
- New subsection `[agent.admin]`: `enabled` (`false`), `retention_days` (30),
  `low_similarity` (0.3).
- New keys: `[index] views`, `[llm] timeout_s`, `[provider] base_url`; new default of
  `[retrieval] max_expanded` (6).

### Documentation

- `docs/stable-api.md`: the Protocols `LLMClient` and `Embedder` are part of the stable API
  (a new method only with a new major version); `SchemaStore` stays internal, with the
  other building blocks.
- `docs/setup.md` and `docs/install.md` (moved from the root), `docs/testing.md` (unit and
  integration tests, SQL battery, UI checks), `docs/proposal-schema-selection.md`.
- The docs say Oracle Database, with 23ai or later as the minimum release; tested on
  Autonomous Database 26ai.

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

[Unreleased]: https://github.com/luigisaetta/text2sql-core/compare/v1.0.0...HEAD
[1.0.0]: https://github.com/luigisaetta/text2sql-core/releases/tag/v1.0.0
[0.9.0]: https://github.com/luigisaetta/text2sql-core/releases/tag/v0.9.0
