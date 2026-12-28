# text2sql-core

![text2sql-core: index the schema, generate validated SQL, measure the accuracy](images/text2sql-core-overview.svg)

Building blocks for a custom **Text-to-SQL** solution on **Oracle Database**: given a
question in natural language, find the part of the schema needed to answer it and generate
validated Oracle SQL.

It needs **Oracle Database 23ai or later** for the index (the `VECTOR` data type and AI
Vector Search); it is tested on Autonomous Database 26ai.

## What is in this repository

**1. The `text2sql-core` library: the main part.** It is a Python package
(`src/text2sql_core`) to use in your own applications. It comes with the `t2sql` command
line, which has everything needed to set it up:

- check the configuration, the databases and the models (`t2sql preflight`);
- build the **vectorized schema**: a description of every table, stored with its embedding
  in the database (`t2sql init-store`, `t2sql index`, `t2sql load-examples`);
- try the retrieval and the SQL generation on a question (`t2sql schema`, `t2sql sql`);
- measure the accuracy with a test battery (`t2sql eval`).

In an application you call it with a few lines of Python (see [Use as a library](#use-as-a-library)).

**2. A SQL agent with a web UI: a complete application built on the library.** The agent,
in [`agent/`](agent/README.md), is made with the **[OCI Locus SDK](https://locusagents.ai)**, and has a Next.js web UI
in `ui/`. You talk to it about the data: it describes the tables, writes and runs the
queries, answers from the results and draws charts of them. It is ready to explore the
Oracle **SH** sample schema, and works on any schema indexed by the library.

**3. An MCP server: the tools of the agent for any MCP client.** The server, in
[`mcp_server/`](mcp_server/README.md), gives Claude Desktop, Claude Code, Cursor or another
agent the tools to describe the tables, generate the SQL and execute it, with the same code
and the same checks as the agent.

The library **never executes the generated SQL**: executing it, and enforcing security, is
the job of the application that uses it (see [Security](#security)). The only exceptions
are the test battery (also with Select AI, for the comparison), the agent and the MCP server
that publishes its tools, all with a read-only user.

## Two separate phases

The work is split in two phases that run at different times, with different commands and
different uses of the models.

| | **Phase 1: indexing** (setup, offline) | **Phase 2: online** (per question) |
|---|---|---|
| What it does | describes every table of the target schema and stores the descriptions as vectors in the database | finds the relevant tables for a question and generates the SQL |
| When it runs | the first time, and **every time the target schema changes** | at every question |
| Commands | `t2sql init-store`, `t2sql index`, `t2sql load-examples` | `t2sql schema`, `t2sql sql` (or the library API) |
| LLM used for | one **summary per table** (only new or changed tables) | **rerank** of the candidate tables, **SQL generation** (and its retries) |
| Embeddings used for | table summaries, few-shot examples | the question |
| Data schema (read-only user) | reads the data dictionary (and sample rows with `--samples`, the values of the code columns with `[index] column_values`) | only `EXPLAIN PLAN` to validate the SQL |
| Index store | written | only read |

**Phase 1** builds the vectorized schema: for each table a compact DDL, an LLM summary and
its embedding, stored in `T2S_SCHEMA_INDEX`, plus the optional few-shot examples in
`T2S_EXAMPLES`. Re-runs are incremental: only new or changed tables call the LLM, and dropped
tables are removed, so it can be scheduled (e.g. nightly).

**Phase 2** only reads the index. If the target schema changed and phase 1 was not run
again, it works on an old picture of the schema (the `EXPLAIN PLAN` validation then reports
the missing or changed objects).

## Why partial schema retrieval

Real schemas have hundreds or thousands of tables: they don't fit in a prompt, and when they
do, accuracy drops. The approach (inspired by
[Pinterest's Text-to-SQL](https://medium.com/pinterest-engineering/how-we-built-text-to-sql-at-pinterest-30bad30dabff))
is to describe each table once, in phase 1, and at question time (phase 2) retrieve only the
relevant ones.

## How it works

```
            PHASE 1: INDEXING (t2sql index)                         PHASE 2: ONLINE (per question)
 data dictionary ──► compact DDL + comments + PK/FK          question ──► embedding
 hints.json ───────► (+ business hints, logical relations)               │
 (opt.) code values ─► (+ STATUS: 'Approved', 'Rejected' ...)            │
 (opt.) sample rows ─► LLM summary ──► embedding                         ▼
                              │                               ┌── vector search (summaries)
                              ▼                               ├── (optional, off) keyword search (Oracle Text)
                    T2S_SCHEMA_INDEX (VECTOR) ◄───────────────┤   RRF fusion ─► candidates
                    T2S_EXAMPLES (few-shot)                   ├── + tables referenced by the candidates (FK)
                                                              ├── LLM rerank (JSON, validated)
                                                              └── join-path completion via FK graph
                                                                          │
                                                                          ▼
                                       prompt (schema + similar examples) ─► LLM ─► SQL
                                                                          │
                                         read-only check + EXPLAIN PLAN ◄─┘  (retry with the error)
```

1. **Vector search** on the table summaries finds the candidate tables ("revenue" ≈ `AMOUNT`).
2. The tables **referenced** by the candidates' foreign keys are added, for questions that
   name a lookup table only through a value ("customers living in Italy").
3. The LLM **reranks** the candidates: it picks the minimal set of tables that answers the
   question.
4. **Join-path completion** adds the bridge tables the search missed, using the FK graph.
5. The LLM writes the SQL from a prompt with only the selected tables (their DDL, the hints
   as notes and, with `[index] column_values`, the values of their code columns) and the
   most similar few-shot examples.
6. The SQL must pass a **read-only check** and an **`EXPLAIN PLAN`** (names, types and
   privileges checked without running it). On failure the error goes back to the model, up
   to 3 times ([details](docs/errors-and-retries.md)).

### Values of the code columns

A query can be valid and still wrong: `STATUS = 'APPROVED'` runs, but the data says
`'Approved'`, and the answer is zero rows with no error. The DDL does not say how values
are written, so the model guesses. With **`[index] column_values = true`** (off by
default), `t2sql index` reads the distinct values of the low-cardinality text columns
(codes, statuses, flags: at most 20 values, short, repeated, never key columns) and stores
them under the DDL, where the SQL generation reads them:

```text
CREATE TABLE ABSENCES ( ... );
-- Values:
--   STATUS: 'Approved', 'Cancelled', 'Rejected'
```

It works on any schema with no hand-written hints. On the HR battery it took the accuracy
from 26/30 to **30/30**, fixing every case that failed on a value, for about 140 input
tokens more per question ([step 3](docs/eval-tpcds-hr.md#step-3-values-of-the-code-columns)).
The values are data of the database sent to the LLM: exclude the sensitive columns with
`values_exclude`. Details:
[values of the code columns](docs/advanced-configuration.md#values-of-the-code-columns).

## Models

Two models, both used through an API on the same provider: **OCI Generative AI** (default,
Frankfurt) or **OpenAI**. One SDK client, with one authentication, serves both.

| Model (`config.toml`) | API | Phase 1: indexing | Phase 2: online |
|---|---|---|---|
| `[llm] model` | Responses API | table summaries | rerank, SQL generation |
| `[embeddings] model` | Embeddings API (`openai.*`); OCI SDK `embed_text` (`cohere.*`) | table summaries, few-shot examples | the question |

On OCI the embedding model can be an OpenAI one (`openai.text-embedding-3-large`, the
default) or a Cohere one (e.g. `cohere.embed-v4.0`): the first part of the name picks the
API. The Cohere models are called with the OCI Python SDK, with the same OCI
authentication (not with `api_key`).

The same LLM does all the text tasks: there is no separate reranking model. Every command
reports the LLM tokens it used. If you change the embedding model later, the index must be
rebuilt ([how](docs/advanced-configuration.md#changing-the-embedding-model)).

## Quick start

**The full step-by-step setup is in [`docs/setup.md`](docs/setup.md)**: prerequisites, database users
and wallet, configuration, first run, troubleshooting. To add the library to your own
application instead, see [`docs/install.md`](docs/install.md). In short:

1. Install [uv](https://docs.astral.sh/uv/) and run `uv sync`.
2. Create the DB users ([`sql/setup_users.sql`](sql/setup_users.sql)): **a read-only user for
   the data schema** and a separate user for the index.
3. Configure:

   | File | Committed | Content |
   |---|---|---|
   | [`config.toml`](config.toml) | yes | provider, models and parameters, with ready defaults |
   | `.env` (from [`.env.example`](.env.example)) | **never** | DB connections, OCI compartment, secrets (passwords, API key) |

   Choose the provider and the authentication in `config.toml`:

   | `[provider] name` | `[provider] auth` | Needs |
   |---|---|---|
   | `oci` (default) | `user_principal` (default) | the local OCI key (`~/.oci/config`), `T2S_OCI_COMPARTMENT_ID` |
   | `oci` | `resource_principal`, `instance_principal` | OCI policies that allow it, `T2S_OCI_COMPARTMENT_ID` |
   | `oci` | `api_key` | an OCI Generative AI API key in `T2S_API_KEY` |
   | `openai` | `api_key` | an OpenAI API key in `T2S_API_KEY`; optional `[provider] base_url` for an OpenAI-compatible endpoint |

4. Build the vectorized schema (phase 1), the first time and after every change of the
   target schema:

   ```bash
   uv run t2sql preflight      # check config, databases and models: one ✔ or ✘ per line
   uv run t2sql init-store     # create the index tables (idempotent)
   uv run t2sql index          # first run: every table; later runs: only the changed ones
   ```

5. Ask a question (phase 2):

   ```bash
   uv run t2sql schema "total amount sold by country in 2001"  # which tables, and why
   uv run t2sql sql    "total amount sold by country in 2001"  # validated SQL, not executed
   ```

   (The questions are for the Oracle SH sample schema, which has sales from 1998 to 2001.)

The defaults are fine for a first setup. Hints, logical relations, few-shot examples and the
tuning of the retrieval are in
[docs/advanced-configuration.md](docs/advanced-configuration.md).

## Use as a library

The entry point is `Text2SQL`. In an application only phase 2 runs; phase 1 stays a
separate job (the CLI, or `t2sql.index()`). A complete example is
[`examples/use_as_library.py`](examples/use_as_library.py):

```python
from text2sql_core import Text2SQL

with Text2SQL.from_config() as t2sql:  # .env + config.toml: pools and model clients
    tables = t2sql.retrieve(question)  # just the relevant schema
    result = t2sql.generate(question)  # validated SQL, never executed
```

`result` is a `GenerationResult`: `sql`, `valid`, `attempts`, `tables` (the tables given to
the LLM), `error` (the last validation error, if not valid), `elapsed_s` and `usage` (the
LLM tokens). Create the object once and share it: it is meant to live as long as the
application. The pools are closed at the end of the `with` block (or call `t2sql.close()`).

## SQL agent and web UI

A conversational agent built with the **[OCI Locus SDK](https://locusagents.ai)** and served over HTTP by its
`AgentServer`, with a Next.js web UI. Ask it about the data in plain language:

- it describes the available tables;
- for a question on the data it generates the SQL with text2sql-core, executes it with the
  read-only user and answers from the rows;
- it draws charts of the results (lines, bars, stacked bars, areas, scatter, donut);
- follow-up questions keep the context, and it answers from the rows it already has when
  they are enough;
- the user can give a thumbs up or down on each answer;
- a **console** lists the requests with their queries, tokens and times, ranks the problem
  ones by their signals (errors, corrections, empty results, weak search, thumbs down),
  shows the tables most often involved and the configuration in use; the requests are
  kept in memory, or saved in the store DB with `[agent.admin] enabled`;
- questions can also be asked by voice, transcribed on the Mac by a local model
  (**experimental, macOS on Apple Silicon only**, off by default).

The UI shows the conversation, the data and the charts in the centre, and the progress and
the generated SQL in a panel on the left. After phase 1 (the index must exist), start both
with:

```bash
scripts/start_agent_ui.sh
```

Details (architecture, charts, voice questions, settings, security): [agent/README.md](agent/README.md). A
test conversation with charts on SH: [docs/agent-chart-test-sh.md](docs/agent-chart-test-sh.md),
and one on TPC-DS: [docs/agent-chart-test-tpcds.md](docs/agent-chart-test-tpcds.md).

## MCP server

The tools of the agent, `describe_tables`, `generate_sql` and `execute_sql`, are also
available to any MCP client (Claude Desktop, Claude Code, Cursor, another agent) through an
**MCP server** over stdio. The client brings its own LLM; `execute_sql` runs only the
queries that `generate_sql` validated, by id. Setup (`uv sync --group mcp`) and client
configuration: [mcp_server/README.md](mcp_server/README.md).

```bash
claude mcp add text2sql-core -- /path/to/text2sql-core/scripts/t2sql_mcp.sh
```

## Measuring the accuracy

`t2sql eval` runs phase 2 on a set of questions with a known correct query, executes both
queries and compares their results. [`examples/sql_cases_sh.json`](examples/sql_cases_sh.json)
has 30 cases for the SH schema (the same in Italian in
[`sql_cases_sh_ita.json`](examples/sql_cases_sh_ita.json)).

```bash
uv run t2sql eval
```

For a larger schema there are batteries on **TPC-DS** with business names (100 cases), and
on TPC-DS with **14 synthetic HR tables** added (30 cases), to mix two domains as real
schemas do: [benchmarks/tpcds_hr](benchmarks/tpcds_hr/README.md). The HR battery went
from 21/30 to **30/30** in three measured steps, the last one with the
[values of the code columns](#values-of-the-code-columns):
[docs/eval-tpcds-hr.md](docs/eval-tpcds-hr.md).

File format, comparison rules, reports and retrieval metrics:
[docs/sql-test-battery.md](docs/sql-test-battery.md).

The **eval advisor**, a second Locus agent, reads the reports of the runs and suggests the
actions to improve them, in order of priority (case wording, hints, settings), with a
summary on screen and a detailed Markdown report:

```bash
scripts/eval_advisor.sh eval-reports --last 2 --lang it --hints examples/hints_tpcds_biz.json
```

Details: [docs/eval-advisor.md](docs/eval-advisor.md).

To compare with **Oracle Select AI** on the same batteries (same cases, comparison and
report format, Select AI in place of the text2sql-core generator), see
[benchmarks/select_ai_bench/README.md](benchmarks/select_ai_bench/README.md):

```bash
scripts/select_ai_eval.sh eval examples/sql_cases_tpcds_biz.json --report
```

## Security

The generated SQL comes from an LLM and must be treated as untrusted input.

- The application that executes it must connect with a **read-only user** that can see only the allowed objects.
- **Row/column-level security belongs in the database** (VPD / Real Application Security, views, grants). Instructions in the prompt are not a security control.
- `check_read_only` and `EXPLAIN PLAN` are a safety net (single `SELECT`/`WITH`, no DML/DDL/PL/SQL, no `FOR UPDATE`), not a security boundary.
- A `SELECT` can still call PL/SQL functions, including packages with side effects (e.g. `UTL_HTTP`, `UTL_TCP`, `DBMS_PIPE`): the guard does not block function calls. Do not grant `EXECUTE` on such packages to the user that executes the SQL, and check what `PUBLIC` can execute.
- Add timeouts and row limits when executing (`call_timeout`, `FETCH FIRST`, Resource Manager).
- `t2sql eval` executes queries: run it only with the read-only data DB user, on a test copy of the data if possible.
- The Select AI comparison in `benchmarks/` executes the SQL written by Select AI, with the same checks as `t2sql eval`.
- The SQL agent in `agent/` executes the queries it generates (only those, by id): same read-only user, row limit and timeout. Its server listens on 127.0.0.1 only, behind a bearer key.
- The MCP server in `mcp_server/` publishes the same tools: `execute_sql` runs only the queries validated by `generate_sql`, by id, never SQL sent by the client. It speaks stdio only (no port).
- Summaries and DDL are sent to the configured LLM; sample rows only with `--samples`. With `[index] column_values` (off by default) the distinct values of the low-cardinality text columns are stored in the index and sent to the LLM with the DDL: exclude the sensitive columns with `values_exclude`. Check that this matches your data policies.

## Documentation

| Document | Content |
|---|---|
| [docs/text2sql-explained.md](docs/text2sql-explained.md) | text-to-SQL explained: the challenges, the approach, what changed since the first version and why |
| [docs/setup.md](docs/setup.md) | step-by-step setup, troubleshooting |
| [docs/install.md](docs/install.md) | add the library to your own application |
| [docs/stable-api.md](docs/stable-api.md) | what an application can rely on between releases |
| [CHANGELOG.md](CHANGELOG.md) | the changes of each release |
| [docs/advanced-configuration.md](docs/advanced-configuration.md) | hints, values of the code columns, relations, few-shot examples, retrieval tuning, models, library advanced use |
| [docs/testing.md](docs/testing.md) | unit tests, integration tests, the SQL test battery and the UI checks |
| [docs/sql-test-battery.md](docs/sql-test-battery.md) | the SQL test battery in detail |
| [docs/errors-and-retries.md](docs/errors-and-retries.md) | the correction loop and the error messages |
| [docs/hints-sh.md](docs/hints-sh.md) | the hints file for the SH schema |
| [docs/eval-tpcds-hr.md](docs/eval-tpcds-hr.md) | the HR battery step by step: from 21/30 to 30/30 |
| [agent/README.md](agent/README.md) | the SQL agent and its web UI |
| [mcp_server/README.md](mcp_server/README.md) | the MCP server: the agent tools for any MCP client |
| [docs/eval-advisor.md](docs/eval-advisor.md) | the agent that analyses the eval reports and suggests improvements |
| [docs/voice-cohere-transcribe.md](docs/voice-cohere-transcribe.md) | voice questions of the agent (experimental, macOS only): versions, models, languages |
| [docs/possible-improvements.md](docs/possible-improvements.md) | ideas to evaluate, not yet planned |
| [docs/project-layout.md](docs/project-layout.md) | the project layout |

## Status

**1.0.0**, the first stable release: complete and tested on the Oracle SH and TPC-DS schemas.
What an application can rely on between releases is in [docs/stable-api.md](docs/stable-api.md);
the changes are in the [CHANGELOG](CHANGELOG.md).

| | |
|---|---|
| **Tested end to end** | Autonomous Database 26ai, the Oracle SH sample schema (9 tables) and TPC-DS (24 tables, also with business names), OCI Generative AI (Frankfurt) with `user_principal` authentication and `openai.text-embedding-3-large`: indexing, retrieval, generation, SQL test battery, SQL agent and web UI |
| **Accuracy measured** | SH: 30 cases (20 base, 10 hard), four LLMs, without hints: from 25.5 to 27.5 correct out of 30 on average ([results](docs/eval-summary-2026-12-12.md)). TPC-DS with business names: 100 cases from easy to expert, `openai.gpt-6.2-sol` with `k_search = 8` and `candidates = 8`: 98 correct out of 100 in English, 97 in Italian ([the batteries](docs/sql-test-battery.md#the-tpc-ds-cases)) |
| **Unit tests** | 509 tests, no database or LLM needed: configuration, preflight, indexing, column values, retrieval, guardrails, generation loop, result comparison, tokens, error messages, agent tools, eval advisor, console, telemetry, MCP server, Select AI comparison, TPC-DS business names, synthetic HR tables |
| **Experimental** (implemented and unit tested, not yet tested on a real system) | the `openai` provider and its `base_url`; the OCI `api_key`, `resource_principal` and `instance_principal` authentication; the Oracle Text keyword search |
| **Not yet measured** | a large schema (hundreds of tables), where the table search matters most |

The release test of 1.0 was the TPC-DS battery with business names: the tables and the
columns are renamed (e.g. `STORE_SALES` becomes `SHOP_RECEIPT_LINES`), so that the model
cannot answer from what it remembers of the public TPC-DS benchmark. On its 100 cases,
from easy to expert, `openai.gpt-6.2-sol` gave 98 correct answers. A schema with hundreds
of tables and the experimental settings come after 1.0.

## Contributing

Rules for contributors (and coding agents) are in [`AGENTS.md`](AGENTS.md).

## License

MIT
