# Setup

Step-by-step setup of text2sql-core, from a fresh machine to the first generated SQL.

The whole Python side is managed with **[uv](https://docs.astral.sh/uv/)**: Python
interpreter, virtual environment and dependencies. No conda, no manual `pip`, no
Oracle Instant Client (python-oracledb runs in thin mode).

| Step | What | Time |
|---|---|---|
| [1](#1-prerequisites) | Install uv | 2 min |
| [2](#2-create-the-environment) | Clone and `uv sync` | 2 min |
| [3](#3-prepare-the-database) | DB users (and wallet) | 10 min, with a DBA |
| [4](#4-configure) | `.env` and `config.toml` | 5 min |
| [5](#5-first-run) | Create the index, ask a question, run the test battery | depends on the schema size |

---

## 1. Prerequisites

- **uv**. Install it once per machine:

  ```bash
  curl -LsSf https://astral.sh/uv/install.sh | sh
  ```

  (or `brew install uv` on macOS; see the uv docs for Windows). Check with `uv --version`.

  You do **not** need to install Python: uv downloads the version pinned in
  `.python-version` (3.12) if it is not on the machine.

- **git**.
- An **Oracle Database**, release **23ai or later** (e.g. Autonomous Database 26ai), with the
  schema to query: the index uses the `VECTOR` data type.
- Access to the models on **OCI Generative AI** (default) or **OpenAI**:
  - an LLM that supports the **Responses API**;
  - an embedding model that supports the **Embeddings API** (`openai.*` on OCI), or a
    **Cohere** embedding model of OCI (`cohere.*`, e.g. `cohere.embed-v4.0`), called with
    the OCI Python SDK.

  With OCI and the default `user_principal` authentication: an OCI API signing key
  configured in `~/.oci/config` (the same used by the OCI CLI) and the OCID of a
  compartment where Generative AI can be used.

## 2. Create the environment

```bash
git clone git@github.com:luigisaetta/text2sql-core.git
cd text2sql-core
uv sync
```

`uv sync`:
1. uses (or downloads) Python 3.12, as pinned in `.python-version`;
2. creates the virtual environment in `.venv/`;
3. installs the exact versions in `uv.lock`: runtime dependencies plus the `dev` group
   (pytest, ruff);
4. installs text2sql-core itself in editable mode, with the `t2sql` command.

Check that everything works (no DB or LLM needed):

```bash
uv run t2sql --help
uv run pytest
```

Run every command through `uv run ...`: it always uses the project environment, with no
need to activate it. If you prefer an activated shell: `source .venv/bin/activate`, then
plain `t2sql`, `pytest`, `ruff`.

For a runtime-only environment (e.g. a server), skip the dev tools:

```bash
uv sync --no-dev
```

## 3. Prepare the database

Two users with different roles: see [`sql/setup_users.sql`](../sql/setup_users.sql), to be
adapted and run by a DBA (as ADMIN).

| User | Role | Privileges |
|---|---|---|
| reader (e.g. `T2S_READER`) | reads the dictionary of the data schema; validates SQL with `EXPLAIN PLAN` | `CREATE SESSION`, `READ` on the tables that may be queried |
| store (e.g. `T2S_STORE`) | owns the index tables (`T2S_SCHEMA_INDEX`, `T2S_EXAMPLES`) | `CREATE SESSION`, `CREATE TABLE`, `CREATE SEQUENCE`, quota; `CTXAPP` only for the optional keyword search |

A single user can play both roles for a quick test, but keep the reader **read-only**:
the application that executes the generated SQL must use a user like this one. Do not
grant it `EXECUTE` on packages with side effects (e.g. `UTL_HTTP`, `UTL_TCP`, `DBMS_PIPE`):
a `SELECT` can call PL/SQL functions (see Security in the README).

Notes for **Autonomous Database**:
- the passwords need at least 12 characters, with upper case, lower case and a digit;
- if a password contains `&`, run `SET DEFINE OFF` first in SQLcl, SQL Developer or
  Database Actions, or the `&` is taken as a substitution variable;
- the **SH** sample schema is shared and readable by every user: to try the project on it,
  set `[index] schema_owner = "SH"` (the test battery in `examples/` is written for SH).

**Connection.**
- *Autonomous Database with mTLS*: download the wallet from the OCI console and unzip it
  in a directory **outside the repository** (e.g. `~/wallets/mydb`). The DSN is one of
  the service names in its `tnsnames.ora` (e.g. `mydb_high`).
- *TLS (no wallet)*: use the full connect string as DSN and leave the wallet settings empty.

## 4. Configure

Configuration is split in two files, both read from the **current directory**:

| File | Committed | Content |
|---|---|---|
| `.env` | **never** (in `.gitignore`) | DB connections and secrets |
| `config.toml` | yes | provider, models, index, retrieval, generation and test battery parameters |

### `.env`

```bash
cp .env.example .env
```

Fill in:

| Variable | Required | Notes |
|---|---|---|
| `T2S_DATA_DB_USER`, `T2S_DATA_DB_PASSWORD`, `T2S_DATA_DB_DSN` | yes | the reader user |
| `T2S_DATA_DB_WALLET_DIR`, `T2S_DATA_DB_WALLET_PASSWORD` | with mTLS | wallet directory and password |
| `T2S_STORE_DB_*` | no | same variables for the store user; empty `T2S_STORE_DB_USER` = use the data DB connection |
| `T2S_OCI_COMPARTMENT_ID` | with the OCI principals | OCID of the compartment used for the calls |
| `T2S_API_KEY` | with `auth = "api_key"` | OCI Generative AI or OpenAI API key, one for both models |
| `OCI_APM_DATA_UPLOAD_ENDPOINT`, `OCI_APM_PRIVATE_DATA_KEY` | with `[agent.telemetry]` on | the APM domain of the agent traces: its data upload endpoint and a private data key |

### `config.toml`

The defaults are ready and use **OCI Generative AI in Frankfurt** (`eu-frankfurt-1`)
with the local OCI key:

```toml
[provider]
name = "oci"                 # "oci" or "openai"
auth = "user_principal"      # see the table below
region = "eu-frankfurt-1"    # oci only: the endpoint is built from it
profile = "DEFAULT"          # user_principal only: profile in ~/.oci/config

[llm]
model = "openai.gpt-6.1-sol"
temperature = "none"         # the model rejects temperature
max_output_tokens = 8192     # includes the reasoning tokens
timeout_s = 120              # maximum wait for one answer, then retried

[embeddings]
model = "openai.text-embedding-3-large"
```

Authentication modes (the same for the LLM and the embeddings):

| `name` | `auth` | What it uses |
|---|---|---|
| `oci` | `user_principal` | the OCI API key of `profile` in `~/.oci/config`; `T2S_OCI_COMPARTMENT_ID` in `.env` |
| `oci` | `resource_principal` | the identity of the OCI resource running the code (e.g. a function, a container instance); `T2S_OCI_COMPARTMENT_ID` |
| `oci` | `instance_principal` | the identity of the OCI compute instance; `T2S_OCI_COMPARTMENT_ID` |
| `oci` | `api_key` | an OCI Generative AI API key in `T2S_API_KEY` |
| `openai` | `api_key` | an OpenAI API key in `T2S_API_KEY` (the only mode for OpenAI) |

With `resource_principal` and `instance_principal` the **OCI policies** that allow the
resource or the instance to use Generative AI must be set up by the user on OCI: they are
not covered here.

On OCI the OpenAI models are named `openai.<model>`; with `name = "openai"` use the plain
OpenAI ids (e.g. `gpt-...`, `text-embedding-3-large`).

With `name = "openai"`, `[provider] base_url` points the client to an **OpenAI-compatible
endpoint** instead of api.openai.com, e.g. `base_url = "https://llm.example.com/v1"`. The
endpoint must serve both the **Responses API** and the **Embeddings API**, and the key goes
in `T2S_API_KEY` as for OpenAI. Empty (the default) means api.openai.com. `base_url` is
rejected with `name = "oci"`, whose endpoint comes from the region. Do not commit the URL
of a private host in `config.toml`.

On OCI `[embeddings] model` can also be a **Cohere** model, e.g. `cohere.embed-v4.0`
(1536 dimensions). The first part of the name picks the API: `openai.` the Embeddings API,
`cohere.` the OCI SDK (`embed_text`). Cohere needs an OCI principal (`user_principal`,
`resource_principal` or `instance_principal`, not `api_key`); any other prefix is
rejected. Which models are available depends on the region (e.g.
`cohere.embed-multilingual-v3.0` is not found in Frankfurt): check the OCI Generative AI
documentation. Changing the embedding model requires re-indexing
([how](advanced-configuration.md#changing-the-embedding-model)).

Optional: `[index] schema_owner` if the tables to index are not owned by the reader
user, and `[index] views = true` to index its views too (synonyms are always indexed: see
[views and synonyms](advanced-configuration.md#views-and-synonyms-one-schema-over-several));
`[index] column_values = true` to list the values of the code columns in the index (off by
default: see [values of the code columns](advanced-configuration.md#values-of-the-code-columns));
`[evaluation]` for the test battery (cases file, row limit, timeout, rounding);
`[pool]` for the size of the DB connection pools (default 1 to 4).
Unknown keys are rejected, so typos are reported. Every key is commented in the file, and
[docs/advanced-configuration.md](advanced-configuration.md) explains them.

Check everything with the **preflight**: one line per requirement, with a green ✔, a red
✘ (must be fixed) or a yellow ! (works, but check it):

```bash
uv run t2sql preflight --offline # only config.toml and .env
uv run t2sql preflight           # also databases and models
```

| Section | What is checked |
|---|---|
| Files | `.env` and `config.toml` exist, `config.toml` is valid TOML |
| config.toml | no unknown keys; `[provider]` name, auth, region and, for `user_principal`, the profile in `~/.oci/config`; `[llm] model`, `[embeddings] model`; valid `table_prefix` and `schema_owner` |
| .env | user, password and DSN of each DB user, wallet directory with `tnsnames.ora`, separate store user, `T2S_API_KEY` or `T2S_OCI_COMPARTMENT_ID` as the auth mode needs |
| Settings | the model settings alone (with the models endpoint), then all the settings as the other commands load them |
| Database | both connections; the data user sees the schema and is read-only (best effort: direct grants); the store DB is 23ai or later, the index tables exist (or can be created), the schema is indexed, few-shot examples; `CTXAPP` if `text_search = true` |
| Models | one short request to the LLM (Responses API) and one to the embedding model (Embeddings API, or OCI SDK `embed_text` for `cohere.*`); the embedding size matches the vectors already in the index |

The database and model checks are independent: the models are called as soon as
`[provider]`, `[llm]`, `[embeddings]` and their variable in `.env` are complete, even if
the database connections are not configured yet.

The exit code is 0 when nothing failed (warnings allowed), 1 otherwise. Secrets are never
printed. Without `--offline` the preflight makes one tiny LLM call and one embedding call.
On a new installation some warnings are expected until phase 1 is done ("run t2sql
init-store", "run t2sql index").

## 5. First run

Phase 1, indexing (see [Two separate phases](../README.md#two-separate-phases)): steps 1-3.
Repeat steps 2-3 every time the target schema changes.
Phase 2, online: steps 4-5.

```bash
# --- phase 1: indexing ---
# 0. check configuration, databases and models
uv run t2sql preflight

# 1. create the index tables in the store schema (idempotent)
uv run t2sql init-store

# 2. index the schema: one LLM summary + one embedding per table, with the progress
#    of each table. The first run processes every table; later runs only the changed ones.
uv run t2sql index
#    useful options: --include/--exclude REGEX, --views (or [index] views = true),
#    --values (or [index] column_values = true),
#    --hints examples/hints.json, --relations examples/relations.json

# 3. optional: few-shot examples (question -> correct SQL), format as in
#    examples/few_shot.json; do not reuse the questions of the test battery
uv run t2sql load-examples my_examples.json

# --- phase 2: online ---
# 4. which tables are selected for a question, and why
uv run t2sql schema "total amount sold by country in 2001"

# 5. generate and validate the SQL (printed, never executed); the LLM tokens on stderr
uv run t2sql sql "total amount sold by country in 2001"

# --- measure the accuracy ---
# 6. SQL test battery: executes the expected and the generated SQL, compares the results
uv run t2sql eval
```

The questions above are for the Oracle SH sample schema (sales from 1998 to 2001).

The battery reads `[evaluation] cases_file` (default `examples/sql_cases_sh.json`, written
for the Oracle SH sample schema: set `[index] schema_owner = "SH"`; the same cases in
Italian are in `examples/sql_cases_sh_ita.json`). For another schema, write a cases file
and pass it: `uv run t2sql eval my_cases.json`. Add `--report` to save the run as JSON in
`eval-reports/` (not committed). The file format, how results are compared and the report
are in [docs/sql-test-battery.md](sql-test-battery.md).

`examples/hints.json`, `relations.json` and `few_shot.json` show the file formats, on a
fictitious sales schema: write your own for the real schema (a complete example for the SH
sample schema is `examples/hints_sh.json`, see `docs/hints-sh.md`). Indexing calls the LLM once
per table, so on large schemas start with `--include` on a subset: a filtered run updates
only the tables it reads and leaves the others in the index.

---

## 6. Optional: the SQL agent and its web UI

Needs **Node.js 20 or later** (`node --version`) in addition to uv. The Python part (the
Locus SDK, uv group `agent`) is installed by `uv sync`. After the first run above (the index
must exist), from the repository root:

```bash
scripts/start_agent_ui.sh
```

It installs what is missing (`uv sync`, `npm ci` in `ui/`), starts the agent server on
`127.0.0.1:8000` and the UI on <http://127.0.0.1:3000>; Ctrl+C stops both.
`scripts/start_agent_ui.sh prod` serves a production build of the UI. Settings: section
`[agent]` of `config.toml`; details in [agent/README.md](../agent/README.md).

Voice questions in the UI are **experimental and macOS only** (Apple Silicon): they need
`uv sync --group voice` once and `enabled = true` in `[agent.voice]` of `config.toml`, see
[agent/README.md](../agent/README.md#voice-questions-experimental-macos-only).

The **console** of the UI (`/admin`: overview, requests, tables, settings) shows the
requests kept in the memory of the agent server, lost when it restarts. With
`enabled = true` in `[agent.admin]`, the agent server saves every request in the store DB,
in the table `<table_prefix>ACTIVITY` that it creates at the first start, and the console
reads them from there, see [agent/README.md](../agent/README.md#console). The console has
no login: protect it in the deployment before running the UI on a shared server.

The agent can send its traces to **OCI APM** (off by default): set
`OCI_APM_DATA_UPLOAD_ENDPOINT` and `OCI_APM_PRIVATE_DATA_KEY` in `.env` and
`enabled = true` in `[agent.telemetry]`. Only names, times, tokens and error types are
sent, never the questions, the SQL or the answers, see
[agent/README.md](../agent/README.md#telemetry-oci-apm).

## 7. Optional: the MCP server

The tools of the agent for any MCP client (Claude Desktop, Claude Code, Cursor, another
agent), over stdio. Install the uv group `mcp` once (with voice questions too:
`uv sync --group voice --group mcp`; a later `uv sync` without the group uninstalls it):

```bash
uv sync --group mcp
```

Then register `scripts/t2sql_mcp.sh`, with its absolute path, in the client, e.g. for
Claude Code:

```bash
claude mcp add text2sql-core -- /path/to/text2sql-core/scripts/t2sql_mcp.sh
```

No new setting: it uses `config.toml`, `.env` and the `[agent]` limits. Details:
[mcp_server/README.md](../mcp_server/README.md).

## Working on the code

| Task | Command |
|---|---|
| tests | `uv run pytest` |
| SQL test battery as tests (DB and models needed) | `uv run pytest -m integration` |
| lint / format | `uv run ruff check .` / `uv run ruff format .` |
| before every commit | `uv run pytest && uv run ruff check . && uv run ruff format --check .` |
| add a dependency (discuss it first, see AGENTS.md) | `uv add <package>` |
| add a dev tool | `uv add --dev <package>` |
| upgrade all dependencies | `uv lock --upgrade && uv sync` |
| upgrade one dependency | `uv lock --upgrade-package <package> && uv sync` |
| change the Python version | edit `.python-version`, then `uv sync` |

`uv add` and `uv lock` update **`uv.lock`: always commit it** together with
`pyproject.toml`, so that everybody gets the same versions. Never edit `uv.lock` by hand.

## Troubleshooting

A database or model error stops the command with a one-line message and, for the known
causes, a hint on what to check:

```text
Database error: ORA-01017: invalid credential or not authorized; logon denied
  hint: wrong user or password in .env, or the account is locked: run `t2sql preflight`
  (run with -v to see the full traceback)
```

Run the same command with `-v` (e.g. `uv run t2sql -v index`) to see the full traceback and
the log. Exit codes: 0 success; 1 invalid SQL, a failed preflight check or a failed eval
case; 2 configuration missing or invalid; 3 database or model error; 130 interrupted.

| Symptom | Likely cause / fix |
|---|---|
| a ✘ in `t2sql preflight` | the line says what is missing and how to fix it |
| `Configuration error: Missing settings ...` | the listed values are empty (in `.env` or `config.toml`, as written in the message); check that `.env` is in the directory you run `t2sql` from |
| `Configuration error: Unknown keys in [...]` | typo in `config.toml`, or a key that belongs in `.env` |
| `Configuration error: [Errno 2] ... config.toml` | not in the project directory: `cd` there or use `--config` |
| connection errors (`DPY-...` / `ORA-...`) at startup | wrong DSN, password or wallet directory/password; with mTLS the DSN must be a service name of the wallet's `tnsnames.ora` |
| `ORA-01017` at connection | wrong user or password, or the account is locked after failed attempts; if the password contains `&` and was set from SQLcl / SQL Developer, run `SET DEFINE OFF` first, then `ALTER USER ... IDENTIFIED BY ... ACCOUNT UNLOCK` |
| `ORA-01031: insufficient privileges` in `t2sql init-store` | the store user needs `CREATE TABLE` and `CREATE SEQUENCE` (the examples table has an IDENTITY column) |
| `Oracle Text index not created` (warning) | `[retrieval] text_search = true` but the store user lacks `CTXAPP`: grant it or set `text_search = false` |
| HTTP 404 / "not found" from the LLM endpoint | the model does not support the Responses API, or it is not available in `[provider] region` |
| `Compartment ID must be provided` | OCI principal without `T2S_OCI_COMPARTMENT_ID` |
| HTTP 401 / 403 with an OCI principal | key, profile or policies: the user or the resource must be allowed to use Generative AI in the compartment |
| error about `temperature` | the model rejects it: set `temperature = "none"` in `[llm]` |
| vector errors after changing `[embeddings] model` | old vectors from another model: follow [Changing the embedding model](advanced-configuration.md#changing-the-embedding-model) |
| `Cases file error: ... is written for schema SH` | the cases file and `[index] schema_owner` name different schemas |
| `more than 1000 rows` in `t2sql eval` | a query of the case returns too many rows: make the question narrower, or raise `[evaluation] max_rows` |
| `the expected SQL fails` in `t2sql eval` | the expected query of the case is wrong or the schema changed: run it in a SQL client |
| `t2sql: command not found` | use `uv run t2sql`, or activate `.venv` |
| `uv sync` cannot download packages | network/proxy: uv honors `HTTPS_PROXY`; or configure a package index mirror |
