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
| [5](#5-first-run) | Create the index, ask a question | depends on the schema size |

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
- An **Oracle Database 23ai** (e.g. Autonomous Database) with the schema to query.
- An **OpenAI-compatible endpoint** with:
  - an LLM that supports the **Responses API**;
  - an embedding model that supports the **Embeddings API**.

  For example OCI Generative AI or OpenAI. Check base URL, authentication and model ids
  in the provider documentation.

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
4. installs text2sql-core itself in editable mode, with the `t2s` command.

Check that everything works (no DB or LLM needed):

```bash
uv run t2s --help
uv run pytest
```

Run every command through `uv run ...`: it always uses the project environment, with no
need to activate it. If you prefer an activated shell: `source .venv/bin/activate`, then
plain `t2s`, `pytest`, `ruff`.

For a runtime-only environment (e.g. a server), skip the dev tools:

```bash
uv sync --no-dev
```

## 3. Prepare the database

Two users with different roles: see [`sql/setup_users.sql`](sql/setup_users.sql), to be
adapted and run by a DBA (as ADMIN).

| User | Role | Privileges |
|---|---|---|
| reader (e.g. `T2S_READER`) | reads the dictionary of the data schema; validates SQL with `EXPLAIN PLAN` | `CREATE SESSION`, `READ` on the tables that may be queried |
| store (e.g. `T2S_STORE`) | owns the index tables (`T2S_SCHEMA_INDEX`, `T2S_EXAMPLES`) | `CREATE SESSION`, `CREATE TABLE`, quota; `CTXAPP` only for the optional keyword search |

A single user can play both roles for a quick test, but keep the reader **read-only**:
the application that executes the generated SQL must use a user like this one.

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
| `config.toml` | yes | models, endpoints, retrieval and generation parameters |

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
| `T2S_LLM_API_KEY` | yes | key of the `[llm]` endpoint |
| `T2S_EMBED_API_KEY` | no | empty = same as `T2S_LLM_API_KEY` |

### `config.toml`

The defaults are ready and use **OCI Generative AI in Frankfurt** (`eu-frankfurt-1`):

```toml
[llm]
base_url = "https://inference.generativeai.eu-frankfurt-1.oci.oraclecloud.com/openai/v1"
model = "openai.gpt-6.1-sol"
temperature = "none"         # the model rejects temperature
max_output_tokens = 8192     # includes the reasoning tokens

[embeddings]
base_url = ""                # empty = same as [llm]
model = "openai.text-embedding-3-large"
```

`T2S_LLM_API_KEY` in `.env` is then an **OCI Generative AI API key** for that region.
For another region change the region in `base_url`; for another provider change
`base_url` and the model ids (on OCI the OpenAI models are named `openai.<model>`).

Optional: `[index] schema_owner` if the tables to index are not owned by the reader
user. Unknown keys are rejected, so typos are reported. Every key is commented in the file.

Check everything with the **preflight**: one line per requirement, with a green ✔, a red
✘ (must be fixed) or a yellow ! (works, but check it):

```bash
uv run t2s preflight --offline   # only config.toml and .env
uv run t2s preflight             # also databases and models
```

| Section | What is checked |
|---|---|
| Files | `.env` and `config.toml` exist, `config.toml` is valid TOML |
| config.toml | no unknown keys, `[llm] model`, `[llm] base_url`, `[embeddings] model`, valid `table_prefix` and `schema_owner` |
| .env | user, password and DSN of each DB user, wallet directory with `tnsnames.ora`, separate store user, API keys |
| Settings | the settings load as for the other commands |
| Database | both connections; the data user sees the schema and is read-only (best effort: direct grants); the store DB is 23ai or later, the index tables exist (or can be created), the schema is indexed, few-shot examples; `CTXAPP` if `text_search = true` |
| Models | one short request to the LLM (Responses API) and one to the embedding model (Embeddings API); the embedding size matches the vectors already in the index |

The exit code is 0 when nothing failed (warnings allowed), 1 otherwise. Secrets are never
printed. Without `--offline` the preflight makes one tiny LLM call and one embedding call.
On a new installation some warnings are expected until phase 1 is done ("run t2s
init-store", "run t2s index").

## 5. First run

Phase 1, indexing (see [Two separate phases](README.md#two-separate-phases)): steps 1-3.
Repeat steps 2-3 every time the target schema changes.
Phase 2, online: steps 4-5.

```bash
# --- phase 1: indexing ---
# 0. check configuration, databases and models
uv run t2s preflight

# 1. create the index tables in the store schema (idempotent)
uv run t2s init-store

# 2. index the schema: one LLM summary + one embedding per table.
#    The first run processes every table; later runs only the changed ones.
uv run t2s -v index
#    useful options: --include/--exclude REGEX, --views,
#    --hints examples/hints.json, --relations examples/relations.json

# 3. optional: few-shot examples (question -> correct SQL)
uv run t2s load-examples examples/few_shot.json

# --- phase 2: online ---
# 4. which tables are selected for a question, and why
uv run t2s schema "total revenue by customer country in 2025"

# 5. generate and validate the SQL (printed, never executed)
uv run t2s sql "total revenue by customer country in 2025"
```

`examples/` contains sample files for a sales schema: write your own for the real schema.
Indexing calls the LLM once per table, so on large schemas start with `--include` on a
subset.

---

## Working on the code

| Task | Command |
|---|---|
| tests | `uv run pytest` |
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

| Symptom | Likely cause / fix |
|---|---|
| a ✘ in `t2s preflight` | the line says what is missing and how to fix it |
| `Configuration error: Missing settings ...` | the listed values are empty (in `.env` or `config.toml`, as written in the message); check that `.env` is in the directory you run `t2s` from |
| `Configuration error: Unknown keys in [...]` | typo in `config.toml`, or a key that belongs in `.env` |
| `Configuration error: [Errno 2] ... config.toml` | not in the project directory: `cd` there or use `--config` |
| connection errors (`DPY-...` / `ORA-...`) at startup | wrong DSN, password or wallet directory/password; with mTLS the DSN must be a service name of the wallet's `tnsnames.ora` |
| `Oracle Text index not created` (warning) | `[retrieval] text_search = true` but the store user lacks `CTXAPP`: grant it or set `text_search = false` |
| HTTP 404 / "not found" from the LLM endpoint | the endpoint or the model does not support the Responses API, or `base_url` is wrong |
| error about `temperature` | the model rejects it: set `temperature = "none"` in `[llm]` |
| vector errors after changing `[embeddings] model` | old vectors from another model: follow "Embeddings must stay consistent" in the README |
| `t2s: command not found` | use `uv run t2s`, or activate `.venv` |
| `uv sync` cannot download packages | network/proxy: uv honors `HTTPS_PROXY`; or configure a package index mirror |
