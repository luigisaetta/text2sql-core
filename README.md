# text2sql-core

![text2sql-core: index the schema, generate validated SQL, measure the accuracy](images/text2sql-core-overview.svg)

Core building blocks for a custom **Text-to-SQL** solution on **Oracle Database 23ai**:
given a question in natural language, find the part of the schema needed to answer it and
generate validated Oracle SQL.

The library **never executes the generated SQL**. Executing it, and enforcing security, is the job of the application that uses it (see [Security](#security)). The only exception is the test battery (`t2sql eval`), which executes the queries to measure accuracy.

## Two separate phases

The work is split in two phases that run at different times, with different commands and
different uses of the models. Keep them apart when you plan, run and size the solution.

| | **Phase 1: indexing** (setup, offline) | **Phase 2: online** (per question) |
|---|---|---|
| What it does | describes every table of the target schema and stores the descriptions as vectors in 23ai | finds the relevant tables for a question and generates the SQL |
| When it runs | the first time, and **every time the target schema changes** | at every question |
| Commands | `t2sql init-store`, `t2sql index`, `t2sql load-examples` | `t2sql schema`, `t2sql sql` (or the library API) |
| LLM used for | one **summary per table** (only new or changed tables) | **rerank** of the candidate tables, **SQL generation** (and its retries) |
| Embeddings used for | table summaries, few-shot examples | the question |
| Data schema (read-only user) | reads the data dictionary (and sample rows with `--samples`) | only `EXPLAIN PLAN` to validate the SQL |
| Index store | written | only read |

A third, optional activity is **measuring the accuracy** with the SQL test battery
(`t2sql eval`, see [SQL test battery](#sql-test-battery)): it runs phase 2 on a set of
questions with known answers and, unlike phase 2, executes the queries to compare results.

**Phase 1: indexing.** It builds the *vectorized schema*: for each table a compact DDL, an
LLM summary and its embedding, stored in `T2S_SCHEMA_INDEX`, plus the few-shot examples in
`T2S_EXAMPLES`. Run it again when:
- tables or views are added, changed or dropped in the target schema;
- table or column comments change;
- `hints.json` or `relations.json` change;
- the embedding model changes (see [Models](#models): this needs `--force` and reloading
  the examples).

Re-runs are incremental: each table has a fingerprint (DDL + hints), so only new or
changed tables call the LLM, and dropped tables are removed. When nothing changed, a run
reads the dictionary and makes no LLM call, so it can be scheduled (e.g. nightly).

**Phase 2: online.** It only reads the index built in phase 1: it never reads the data
dictionary and never writes to the store. If the target schema changed and phase 1 was not
run again, the online phase works on an old picture of the schema (the `EXPLAIN PLAN`
validation then reports the missing or changed objects).

## Why partial schema retrieval

Real schemas have hundreds or thousands of tables: they don't fit in a prompt, and when they do, accuracy drops. The approach (inspired by [Pinterest's Text-to-SQL](https://medium.com/pinterest-engineering/how-we-built-text-to-sql-at-pinterest-30bad30dabff)) is to describe each table once, in phase 1, and at question time (phase 2) retrieve only the relevant ones.

## How it works

```
            PHASE 1: INDEXING (t2sql index)                         PHASE 2: ONLINE (per question)
 data dictionary ──► compact DDL + comments + PK/FK          question ──► embedding
 hints.json ───────► (+ business hints, logical relations)               │
 (opt.) sample rows ─► LLM summary ──► embedding                         ▼
                              │                               ┌── vector search (summaries)
                              ▼                               ├── (optional, off) keyword search (Oracle Text)
                    T2S_SCHEMA_INDEX (23ai)  ◄────────────────┤   RRF fusion ─► candidates
                    T2S_EXAMPLES (few-shot)                   ├── + tables referenced by the candidates (FK)
                                                              ├── LLM rerank (JSON, validated)
                                                              └── join-path completion via FK graph
                                                                          │
                                                                          ▼
                                       prompt (schema + similar examples) ─► LLM ─► SQL
                                                                          │
                                         read-only check + EXPLAIN PLAN ◄─┘  (retry with the error)
```

**Phase 1: indexing**
- DDL is rebuilt from the data dictionary (`ALL_TAB_COLUMNS`, comments, constraints) in a compact form, with column comments inline. It is not parsed out of `DBMS_METADATA` text.
- Each table's *fingerprint* (DDL + hints) is stored, so re-runs only re-summarize what changed and remove dropped tables.
  A run with `--include` / `--exclude` (or without `--views`) updates only the tables it reads: the others stay in the index.
- **Hints** (`--hints`) add business knowledge the dictionary lacks: code meanings, value conventions, sample questions. They are used twice: in the summary (so the search and the rerank find the table) and, as notes under the DDL, in the prompt of the SQL generation (so the model writing the query follows them). See [Hints](#hints).
- **Logical relations** (`--relations`) declare joins that are not FK constraints. This is typical of data warehouses and essential for join-path completion.
- **Sample rows** are off by default. With `--samples` a few truncated rows go to the LLM to improve summaries. They are never stored in the index and never put in SQL prompts.

**Phase 2: retrieval**
- *Vector search* on the table summaries catches the semantics ("revenue" ≈ `AMOUNT`). This is the default and the only search used unless keyword search is enabled.
- *Keyword search* (optional, **disabled by default**, `[retrieval] text_search = true` to enable): Oracle Text on table/column names, comments and summaries, to catch exact names and codes. Its results are merged with the vector ones using Reciprocal Rank Fusion.
- *Referenced tables* (`[retrieval] expand_references`, **enabled by default**): the tables referenced by the foreign keys of the candidates are added to the candidates, up to `max_expanded` (default 4). A question often names a lookup or dimension table only through a value ("customers living in Italy", "cancelled orders"): its words match the fact tables, and the table with the countries or the statuses ranks too low to be a candidate. Only the referenced tables (the "parents") are added, never the tables that reference a candidate, which can be many; the best ranked candidates are expanded first. The rerank then keeps them only if the question needs them, so the prompt of the generation does not grow. See [Referenced tables](#referenced-tables) below.
- *Rerank*: the LLM picks the minimal set of tables and answers in JSON. Names are checked against the candidates. If the answer is unusable, the search ranking is used. See [Models](#models) for how it works.
- *Join-path completion*: if the selected tables are connected only through a table the search missed (e.g. `CUSTOMERS` … `ORDER_ITEMS` need `ORDERS`), the bridge tables are added using the FK graph.

**Phase 2: generation**
- The prompt contains only the selected tables (their DDL with the column comments and the hint notes) plus the most similar few-shot examples (question → SQL) from `T2S_EXAMPLES`.
- The SQL must pass a static read-only check and an `EXPLAIN PLAN` (names, types and privileges checked without running the query). On failure the error goes back to the model, up to `max_attempts` times. Details: [docs/errors-and-retries.md](docs/errors-and-retries.md).

## Models

Two models are configured, both used through an API, on the same **provider**
(`[provider]` in `config.toml`): **OCI Generative AI** (default, Frankfurt) or **OpenAI**.
One SDK client, with one authentication, serves both models.

| Model (`config.toml`) | API | Phase 1: indexing | Phase 2: online |
|---|---|---|---|
| `[llm] model` | Responses API | table summaries | **rerank**, SQL generation |
| `[embeddings] model` | Embeddings API | table summaries, few-shot examples | the question |

The LLM cost of phase 1 grows with the number of tables (one call per new or changed
table); the cost of phase 2 grows with the number of questions (one rerank call plus one
generation call per attempt). Every command reports the LLM tokens it used (see
[Tokens](#tokens)).

The **same LLM** does the three text tasks: there is no separate reranking model.

**How the rerank works.** It is not a classic reranker (e.g. a cross-encoder that scores
each document): it is a prompt to the LLM.
1. The search returns up to `k_search` tables (15 by default); the first `candidates`
   (12 by default) go to the rerank.
2. The LLM receives the question and, for each candidate, its summary and the tables it
   references.
3. It answers with JSON, `{"tables": [...]}`: the **minimum set** of tables needed to
   answer, including those needed for the joins, at most `max_tables`.
4. Names not among the candidates and duplicates are discarded. If the call fails or the
   answer is unusable, the first `max_tables` tables of the search ranking are used.

Choosing a set of tables that work together, rather than sorting them by relevance, is
why an LLM is used here. The prompt is `RERANK_SYSTEM` / `RERANK_USER` in
[`prompts.py`](src/text2sql_core/prompts.py). Set `[retrieval] rerank = false` to skip it
and use the search ranking directly.

**Embeddings must stay consistent**: the index, the questions and the few-shot examples
must use the same embedding model (vectors of different models are not comparable, and
may even have a different size). After changing `[embeddings] model`:
1. `t2sql index --force` to re-embed every table;
2. delete the old examples (`DELETE FROM T2S_EXAMPLES`, as the store user), because
   `t2sql load-examples` adds rows and does not replace them;
3. `t2sql load-examples ...` again.

## Install

Everything is managed with [uv](https://docs.astral.sh/uv/) (Python version, virtual
environment, locked dependencies):

```bash
uv sync
uv run pytest
```

**The full step-by-step setup is in [`SETUP.md`](SETUP.md)**: prerequisites, database
users and wallet, configuration, first run, working on the code, troubleshooting.

## Configure

Configuration is split in two files:

| File | Committed | Content |
|---|---|---|
| [`config.toml`](config.toml) | yes | provider and authentication mode, models, index, retrieval and generation parameters, with ready defaults |
| `.env` (from [`.env.example`](.env.example)) | **never** | DB connections (user, DSN, wallet directory), OCI compartment and secrets (passwords, API key) |

Steps:

1. Create the DB users: see [`sql/setup_users.sql`](sql/setup_users.sql). Use **a read-only user for the data schema** and a separate user for the index.
2. `cp .env.example .env` and fill in the DB connections and passwords, plus `T2S_OCI_COMPARTMENT_ID` (OCI principals) or `T2S_API_KEY` (API key).
3. Choose the provider and the authentication in `config.toml`:

   | `[provider] name` | `[provider] auth` | Needs |
   |---|---|---|
   | `oci` (default) | `user_principal` (default) | the local OCI key (`~/.oci/config`, `profile`), `T2S_OCI_COMPARTMENT_ID` |
   | `oci` | `resource_principal`, `instance_principal` | OCI policies that allow it, `T2S_OCI_COMPARTMENT_ID` |
   | `oci` | `api_key` | an OCI Generative AI API key in `T2S_API_KEY` |
   | `openai` | `api_key` (the only mode) | an OpenAI API key in `T2S_API_KEY` |

   On OCI the endpoint is built from `[provider] region`. Unknown keys are rejected, so typos are reported.
4. Both models are called with the OpenAI Python SDK:
   - the LLM uses the **Responses API** (`client.responses.create`): the model must support it;
   - embeddings use the **Embeddings API** (`client.embeddings.create`), since the Responses API does not cover embeddings.

   For models that reject `temperature`, set `temperature = "none"`. Requests are sent with `store=false`.

5. Optional keyword search: leave `[retrieval] text_search = false` (default) for vector search only. To enable it, grant `CTXAPP` to the store user, set it to `true` and run `t2sql init-store` again to create the Oracle Text index.

Then run `uv run t2sql preflight`: it checks every requirement and prints a ✔ or a ✘ per
line (see [`SETUP.md`](SETUP.md#4-configure)).

`t2sql` reads `config.toml` and `.env` from the current directory. Another configuration file can be used with `t2sql --config path/to/file.toml ...` or `T2S_CONFIG`.

Only LLM and embedding models accessible via API are supported. Other API providers: implement the two small Protocols in `llm.py` (`LLMClient.complete`, `Embedder.embed`).

## Use

Phase 1, indexing: the first time and after every change of the target schema.

```bash
uv run t2sql preflight                                  # check config, databases and models
uv run t2sql init-store                                 # create index tables (idempotent)
uv run t2sql index                                      # first run: summarizes every table
uv run t2sql index                                      # later runs: only changed tables
uv run t2sql load-examples my_examples.json             # optional few-shot examples
```

Useful options of `t2sql index`: `--hints FILE`, `--relations FILE` (formats in
[`examples/hints.json`](examples/hints.json) and
[`examples/relations.json`](examples/relations.json), written for a fictitious sales
schema), `--include` / `--exclude REGEX`, `--views`, `--samples`, `--force`. The format of
the few-shot file is in [`examples/few_shot.json`](examples/few_shot.json).

### Hints

A hints file adds, for some tables, what the data dictionary does not say: the meaning of
codes and flags, the exact values of a column (case included), the conventions of the data.
These are the most common causes of a valid query with a wrong result: a filter on
`'direct'` when the value is `'Direct'`, `FLAG IS NOT NULL` when the flag is 0 or 1, a
missing value that is not NULL but a special row.

```json
{
  "ORDERS": {
    "description": "ORDER_STATUS: 'O' = open, 'S' = shipped, 'C' = cancelled. CHANNEL values: 'Web', 'Store' (case sensitive).",
    "sample_questions": ["How many orders were cancelled last month?"]
  },
  "CUSTOMERS": {
    "description": "IS_VIP is a flag: 1 = VIP customer, 0 = not VIP. COUNTRY_ID 0 means unknown country."
  }
}
```

```bash
uv run t2sql index --hints hints.json
```

- The hints go into the summary of the table (search and rerank) and, under its DDL as
  `-- Notes:` comments, into the prompt of the SQL generation:

  ```text
  CREATE TABLE ORDERS (
    ...
  );
  -- Notes:
  --   ORDER_STATUS: 'O' = open, 'S' = shipped, 'C' = cancelled. ...
  --   - How many orders were cancelled last month?
  ```

- Only the tables whose hints change are indexed again (the hints are part of the
  fingerprint): `--force` is not needed. Pass the same file at every `t2sql index`:
  without it the tables are indexed again without their hints.
- Keep them short and factual: they are added to the prompt each time the table is
  selected. Column comments in the database (`COMMENT ON COLUMN`) reach the prompt in the
  same way and need no file.
- `t2sql schema "question"` shows the DDL with the notes, as the model sees it.

`t2sql index` prints each step and, for the longest one (LLM summary and embedding of each
table), a line per table with an estimate of the time left:

```text
[1/4] Reading the data dictionary of SH ...
      9 tables, 137 columns, 10 foreign keys (0.5s)
[2/4] Comparing with the index ...
      9 to index, 0 unchanged, 0 to remove
[3/4] Summarizing (LLM) and embedding 9 tables; this is the longest step ...
      [1/9] CHANNELS                   ✔ (4.2s)  about 33s left
      ...
      [9/9] TIMES                      ✔ (4.2s)
      LLM: 9 LLM calls, 2,250 in + 1,900 out (900 reasoning) = 4,150 tokens
[4/4] Removing dropped tables ...
      none
Done in 36s: indexed=9 unchanged=0 deleted=0 failed=0
```

Phase 2, online: at every question.

```bash
uv run t2sql schema "total amount sold by country in 2001" # which tables, and why
uv run t2sql sql    "total amount sold by country in 2001" # validated SQL (printed, not executed)
uv run t2sql sql    "total amount sold by country in 2001" --json  # the full result
```

(The questions are for the Oracle SH sample schema, which has sales from 1998 to 2001.)

**As a library.** The entry point is `Text2SQL`. In an application only phase 2 runs;
phase 1 stays a separate job (the CLI, or `t2sql.index()`). A complete example is
[`examples/use_as_library.py`](examples/use_as_library.py):

```python
from text2sql_core import Text2SQL

with Text2SQL.from_config() as t2sql:  # .env + config.toml: pools and model clients
    tables = t2sql.retrieve(question)  # just the relevant schema
    result = t2sql.generate(question)  # validated SQL, never executed
```

The pools are closed at the end of the `with` block (or call `t2sql.close()`). Create the
object once and share it: it is meant to live as long as the application. To adjust the
settings in code, load them and pass them to `build`:

```python
settings = Settings.load()  # after load_dotenv()
settings = replace(settings, retrieval=replace(settings.retrieval, max_tables=5))
t2sql = build(settings)
```

The parts stay available for advanced uses: `t2sql.retriever`, `t2sql.generator`,
`t2sql.store`, `t2sql.llm`, `t2sql.embedder`, `t2sql.data_pool`, `t2sql.settings`.

`result` is a `GenerationResult`: `sql`, `valid`, `attempts`, `tables` (the tables given
to the LLM), `error` (the last validation error, if not valid), `elapsed_s` and `usage`.
The retriever can be used on its own, e.g. as a tool of an existing agent.

### Tokens

Every result carries the LLM tokens of its request (rerank and generation
attempts, from the Responses API `usage`; embeddings are not counted):

```python
result = t2sql.generate(question)
print(result.usage)  # 2 LLM calls, 3,120 in + 450 out (300 reasoning) = 3,570 tokens
```

`t2sql sql` prints the same line on stderr (and `usage` in `--json`), `t2sql index` after the
summaries, `t2sql eval` per case and in total. To count any other block of code:
`with track_usage() as usage: ...` (in `text2sql_core.llm`). The meter is per request, so
concurrent requests sharing the same `Text2SQL` are counted apart.

## SQL test battery

`t2sql eval` measures how many questions get a correct SQL. A cases file lists questions with
a query that answers them correctly:

```json
{
  "schema_owner": "SH",
  "cases": [
    {
      "id": "sales_by_year",
      "question": "What is the total amount sold in each calendar year? Order by year.",
      "sql": "SELECT t.calendar_year, SUM(s.amount_sold) FROM SH.SALES s JOIN SH.TIMES t ON t.time_id = s.time_id GROUP BY t.calendar_year ORDER BY t.calendar_year",
      "ordered": true
    }
  ]
}
```

The same question can be answered by different queries, so they are **not compared as
text**: both the expected and the generated query are executed and their **results** are
compared.

- Column names and column order do not matter, and the generated result may have **extra
  columns** (e.g. an id next to a name). Write expected queries with only the columns the
  question asks for.
- Each expected column must match a generated column with the same values, and the rows,
  reduced to those columns, must be the same.
- Row order matters only with `"ordered": true` (rankings, "order by ...").
- Numbers are compared after rounding (`decimals`), CHAR padding and midnight times are
  ignored.
- Write questions that have **one** right answer: say which columns, which year, how to
  treat NULLs.

```bash
uv run t2sql eval                                # cases file of [evaluation] cases_file
uv run t2sql eval my_cases.json --only 'sales'   # another file, only the ids matching a regex
uv run t2sql eval --report                       # also save the run as JSON in eval-reports/
uv run pytest -m integration                     # the same battery as pytest tests
```

**Reports.** `--report` saves the run as JSON, to compare runs (models, settings) later:
the settings that change the results (provider, models, `[retrieval]`, `[generation]`,
`[evaluation]`), the summary (accuracy, time, tokens, retrieval totals, failed ids) and
every case (question, outcome, reason, expected and generated SQL, attempts, tables in the
prompt, search ranks, tokens). Without a file name it is
`eval-reports/<time>-<model>-<cases file>.json`; `--report run.json` chooses the file.
No DB connection, compartment or secret is written. `eval-reports/` is in `.gitignore`:
the reports may contain the questions and the queries of a real schema, so commit
only the ones on public sample schemas, such as SH.

**Retrieval.** The battery also measures the retrieval, without changing the outcome of a
case. The tables of the expected SQL (found with sqlglot) are the *needed* ones. Each line
says where they are in the search hits, before the rerank (#1 = the most similar table),
and how many reached the prompt of the generation:

```text
✔ same result (4 rows) · search: SALES #1, TIMES #4 of 9 hits · prompt 1/2 (TIMES not needed by this answer)
```

"Needed" means used by the expected query: a different correct query may do without one
(here a date range on `SALES.TIME_ID` instead of a join with `TIMES`).

The summary says it in plain words. The reranker sees only the first `[retrieval]
candidates` hits, so a needed table after them can never be chosen:

```text
│  Prompt      43/45 needed tables reached the generation                │
│  Search      every needed table within the first 9 hits                │
│              the reranker sees the first 12: 3 of margin               │
```

When a needed table is after the candidates, or not in the `k_search` hits at all, the
summary says which setting to raise. On a small schema the search returns every table; on
a large one the margin is what tells whether `candidates` and `k_search` are enough. To
test the search alone, run with `rerank = false` and a small `candidates` (a separate
config file: `t2sql --config test.toml eval`).

`t2sql eval` prints a banner (cases, schema, models, retrieval settings, limits), one line per case, the details
of each failure (question, reason, expected and generated SQL) and a summary box with the
accuracy, the retrieval and the failed ids; the exit code is 0 only if every case passed, so it can run in
CI. Colors are used only on a terminal (set `NO_COLOR` to turn them off).
Each case line also shows its time and LLM tokens, and the summary the total tokens.
[`examples/sql_cases_sh.json`](examples/sql_cases_sh.json) has 30 cases for the Oracle **SH**
sample schema: 20 base cases and 10 hard ones (id `hard_*`: informal wording such as
"spend online" or "kind of product", joins of up to 6 tables, rankings per group, anti-joins).
Run only the hard ones with `--only hard_`.
[`examples/sql_cases_sh_ita.json`](examples/sql_cases_sh_ita.json) has the
same cases with the questions in Italian (same SQL), to measure questions in another
language. Do not load the same questions as few-shot examples, or the score is inflated.

The queries are executed with the read-only data DB user, after `check_read_only`, with
`max_rows` and `timeout_s` from `[evaluation]` in `config.toml`.

## Tuning

`[retrieval]` in `config.toml`:

| Parameter | Default | Meaning |
|---|---|---|
| `k_search` | 15 | hits read from each search |
| `text_search` | false | optional keyword search (Oracle Text) |
| `candidates` | 12 | tables shown to the reranker, from the search |
| `expand_references` | true | add the tables referenced by the candidates' foreign keys |
| `max_expanded` | 4 | at most this many tables added by `expand_references` |
| `max_tables` | 6 | tables selected |
| `rerank` | true | LLM rerank on/off |
| `join_paths`, `max_hops` | true, 2 | bridge-table completion |
| `max_total_tables` | 10 | hard cap including bridges |

### Referenced tables

The vector search compares the whole question with the summary of each table. When the
question names a table only through one of its values, the similarity is weak and the
table can fall out of the candidates: the generation then has the foreign key column
(e.g. `COUNTRY_ID`) but not the names, and the model either says it cannot filter or makes
up the filter (an id from memory, a list of names it guesses). The join-path completion
cannot help, because it adds only the bridge tables between two selected tables, and a
lookup table is a leaf of the FK graph.

`expand_references` adds these tables before the rerank. What it costs:

- **Rerank prompt:** one line per added table (its summary), about 100 to 150 tokens each,
  so at most `max_expanded` lines more. The other LLM calls do not change.
- **Generation prompt:** unchanged in size: the rerank still selects at most `max_tables`.
- **Growth is bounded:** only referenced tables are added (a lookup table rarely references
  others), starting from the best candidates, and never more than `max_expanded`.

Turn it off (`expand_references = false`) to measure the search alone. Without the rerank
(`rerank = false`) the added tables come after the search candidates, so they reach the
prompt only if there is room within `max_tables`. Logical relations (`--relations`) count
as foreign keys: declare them where the constraints are missing.

`[generation]`: `n_examples` (3) few-shot examples in the prompt, `max_attempts` (3) generation attempts.

`[llm]`: `model`, `temperature` (`"none"` = not sent), `max_output_tokens` (reasoning
included). `[embeddings]`: `model`, `batch_size`. `[index]`: `schema_owner` (default: the
data DB user), `table_prefix` of the index tables.

`[evaluation]` (`t2sql eval`):

| Parameter | Default | Meaning |
|---|---|---|
| `cases_file` | `examples/sql_cases_sh.json` | cases file used without an explicit file |
| `max_rows` | 1000 | a query returning more rows fails |
| `timeout_s` | 60 | maximum time of each query |
| `decimals` | 2 | numbers are compared after rounding |

To compare settings (e.g. another model, no rerank), keep a copy of `config.toml` and run
`t2sql --config other.toml eval`: the banner shows the settings of the run.

What improves accuracy most, roughly in order:
1. good **comments** on tables and columns in the database, or **hints** with the meaning of codes and the exact values;
2. **logical relations** where FK constraints are missing;
3. a few dozen **few-shot examples** covering typical questions;
4. an **evaluation set** (`t2sql eval`, see [SQL test battery](#sql-test-battery)) to measure changes.

## SQL agent and web UI

`agent/` is an agent built with the [Locus SDK](https://locusagents.ai/) and served over HTTP
by its `AgentServer`. It is conversational: it describes the available tables, and for a
question on the data it generates the SQL with text2sql-core, executes it with the read-only
user and answers from the rows, and draws charts of the results; when no data is needed it
answers directly. Every step is
streamed (server-sent events), the tokens of text2sql-core and of the agent are counted per
question, and follow-up questions keep the context. `ui/` is a Next.js web UI for it: the
conversation and the data in the centre, the progress and the SQL in a panel on the left.
Start both with:

```bash
scripts/start_agent_ui.sh
```

Details (architecture, events, settings, security): [agent/README.md](agent/README.md).

## Security

The generated SQL comes from an LLM and must be treated as untrusted input.

- The application that executes it must connect with a **read-only user** that can see only the allowed objects.
- **Row/column-level security belongs in the database** (VPD / Real Application Security, views, grants). Instructions in the prompt are not a security control.
- `check_read_only` and `EXPLAIN PLAN` are a safety net (single `SELECT`/`WITH`, no DML/DDL/PL/SQL, no `FOR UPDATE`), not a security boundary.
- A `SELECT` can still call PL/SQL functions, including packages with side effects (e.g. `UTL_HTTP`, `UTL_TCP`, `DBMS_PIPE`): the guard does not block function calls. Do not grant `EXECUTE` on such packages to the user that executes the SQL, and check what `PUBLIC` can execute.
- Add timeouts and row limits when executing (`call_timeout`, `FETCH FIRST`, Resource Manager).
- `t2sql eval` executes queries: run it only with the read-only data DB user, on a test copy of the data if possible.
- The SQL agent in `agent/` executes the queries it generates (only those, by id): same read-only user, row limit and timeout. Its server listens on 127.0.0.1 only, behind a bearer key.
- Summaries and DDL are sent to the configured LLM; sample rows only with `--samples`. Check that this matches your data policies.

## Project layout

```
src/text2sql_core/
  introspection.py  data dictionary -> TableInfo (compact DDL, PK/FK, comments)
  indexer.py        incremental indexing: summaries + embeddings
  store.py          23ai index: VECTOR search, optional Oracle Text, few-shot examples
  retriever.py      vector (+ optional keyword) search, referenced tables, rerank, join paths
  generator.py      prompt, self-correction loop
  sql_guard.py      read-only check, EXPLAIN PLAN validation
  llm.py            LLM (Responses API) and embedding (Embeddings API) clients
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
docs/               in-depth notes (errors and retries, eval results, hints)
agent/              SQL agent: Locus Agent + AgentServer (describe, generate, execute, chart)
ui/                 Next.js web UI of the agent
scripts/            start_agent_ui.sh: starts the agent server and the UI
sql/                example setup of the DB users
```

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check .
```

## Status

0.1.0, before the first stable release.

- **Tested end to end** on Autonomous Database 23ai with the Oracle SH sample schema, with
  OCI Generative AI (Frankfurt, `user_principal`): indexing, retrieval, generation and the
  SQL test battery (20/20 base cases; the 10 hard cases were added later).
- **Unit tests** (no DB, no LLM) cover configuration, preflight, indexing, retrieval,
  guardrails, the generation loop, the result comparison, token counting and the error
  messages.
- **Not tested yet** on a real system: the `openai` provider, the OCI `api_key`,
  `resource_principal` and `instance_principal` modes, the Oracle Text keyword search, and
  a large schema (hundreds of tables).

## Contributing

Rules for contributors (and coding agents) are in [`AGENTS.md`](AGENTS.md).

## License

MIT
