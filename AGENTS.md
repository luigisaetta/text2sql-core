# AGENTS.md

Rules for anyone (human or AI coding agent) working on this repository.
This file is updated over time: when a new rule is agreed, add it here.

## 1. Attribution

- **Never add AI attribution**: no `Co-Authored-By` lines, no "Generated with ..." text,
  no mention of AI tools in commits, PR descriptions, code, comments or docs.
- Author of the code is **L. Saetta**.

## 2. Python file header

Every Python file (`src/`, `tests/`, `examples/`) starts with this module docstring:

```python
"""
Author: L. Saetta
Date last modified: YYYY-MM-DD
License: MIT
Description: One line saying what the module does.

Optional: further details (design notes, pipeline steps, caveats).
"""
```

- Update **Date last modified** whenever you change the file.
- Keep **Description** to one line. Put any detail after a blank line.
- `tests/test_headers.py` enforces the format.

## 3. Readability first

- Write code that a human can **read, understand and modify**. Readability wins over
  cleverness and over brevity.
- **Do not over-engineer**: no abstractions, layers, options or generic mechanisms that the
  current needs don't require. Prefer plain functions and simple classes; add a Protocol
  or a config option only when there is a real second use.
- Keep functions short and focused; split long ones into well-named helpers.
- Use explicit names; avoid nested comprehensions, tricky one-liners and hidden side effects.
- Comment the *why* when it isn't obvious, not the *what*.

## 4. Docstrings

Every function and method has a **Google-style docstring**:

```python
def find_tables(question: str, k: int = 10) -> list[str]:
    """Find the tables most relevant to a question.

    Args:
        question: The user question in natural language.
        k: Maximum number of tables to return.

    Returns:
        Table names, most relevant first.

    Raises:
        ValueError: If k is not positive.
    """
```

- A one-line summary first, then `Args:`, `Returns:` and `Raises:` when they apply.
- Classes have a docstring describing their role; `__init__` documents its arguments.
- Test functions need only the one-line summary (pytest fixtures are not documented).
- `tests/test_docstrings.py` enforces these rules.

## 5. Language and style

- Code, comments, docstrings, README and commit messages in **English**.
- Python >= 3.11, type hints on public functions, `from __future__ import annotations`.
- Formatting and lint with **ruff** (`ruff format`, `ruff check`); line length 100.
- Keep dependencies minimal: discuss before adding a new one. No LangChain.
  The SQL agent and the eval advisor in `agent/` use the **Locus SDK** (`locus-sdk`, uv
  group `agent`): their dependencies are not dependencies of the library. The advisor
  only reads (reports, index, hints): it executes no SQL. The MCP server in `mcp_server/`
  publishes the agent tools with the `mcp` extra of `locus-sdk` (uv group `mcp`, not
  installed by default) and adds no code of its own to them. The Select AI comparison in
  `benchmarks/` uses only the library and the database (`DBMS_CLOUD_AI`). The web UI in `ui/` is Next.js (npm),
  with Recharts for the charts.
- **Voice questions** in the agent UI are **experimental and macOS only** (Apple Silicon):
  the speech is transcribed locally by Cohere Transcribe 2.0 nano with **mlx-audio** (uv
  group `voice`, not installed by default). This is the only local model of the project,
  and it lives only in `agent/` and `ui/`: the library never uses it, and the rule on
  API-only models below applies to the library's LLM and embeddings.
- All prompts live in `src/text2sql_core/prompts.py`.
- Only **LLM and embedding models accessible via API** are supported. Two providers are
  built in, **OCI Generative AI** and **OpenAI**, with one SDK client shared by the LLM
  and the embeddings (`llm.create_openai_client`); other API providers go through the
  Protocols in `llm.py`.
- LLM calls use the **OpenAI Responses API** (`client.responses.create`); embeddings use
  the **Embeddings API** (`client.embeddings.create`). Do not use Chat Completions.
  One exception: the **Cohere embedding models of OCI** (`cohere.*`) are not served by the
  OpenAI-compatible endpoint, so they use the **OCI Python SDK** (`oci`,
  `GenerativeAiInferenceClient.embed_text`). `factory.make_embedder` picks the
  implementation from the first part of `[embeddings] model` (`openai.` or `cohere.`).

## 6. Security (non-negotiable)

- The library **never executes generated SQL**. Only `EXPLAIN PLAN` is allowed for validation.
  There are **three exceptions**, all only with the read-only data DB user, after
  `check_read_only`, with a row limit and a timeout:
  - the SQL test battery (`evaluation.py`, `t2sql eval`): it executes the expected and the
    generated queries to compare their results;
  - the SQL agent in `agent/` (not part of the library): it executes only the queries that
    text2sql-core generated and validated, by id; its LLM never sends SQL to execute.
    The MCP server in `mcp_server/` publishes the same tools (same code, stdio only): its
    client never sends SQL to execute either;
  - the Select AI comparison in `benchmarks/select_ai_bench/` (not part of the library):
    it runs the test battery with the SQL written by Oracle Select AI (`showsql`), through
    `SQLEvaluator`, without changing `t2sql eval`.

  Nothing else may execute generated SQL.
- Every generated query goes through `sql_guard.check_read_only` before reaching the DB.
- Configuration is split in two: **`config.toml`** (committed) holds models, endpoints and
  tuning parameters with ready defaults; **`.env`** (never committed) holds the **DB
  connections** (user, DSN, wallet directory), the **OCI compartment** and the **secrets**
  (passwords, API key).
  Add a new setting to `config.toml` and `config.py`; use a new environment variable only
  for a secret or a connection detail. `.env.example` has empty values only.
- Never hard-code credentials, DSNs, OCIDs, IPs, private hostnames or local paths in the
  code or in `config.toml`. Public service endpoints (e.g. the OCI Generative AI URL of a
  region) and the SDK default `~/.oci/config` are allowed.
- SQL values are always bound (`:name`). Identifiers that cannot be bound (table names,
  prefixes, model names) go through `config.safe_identifier` or are quoted from the dictionary.
- Do not commit data: no schema dumps, sample rows or query logs from real databases
  in tests or examples. Use the synthetic fixtures in `tests/conftest.py`. The public
  Oracle sample schemas (e.g. SH) may be used in examples and test batteries.
- Sample rows are opt-in (`--samples`): they are only used to write summaries, never
  stored in the index and never put in SQL prompts.
- One exception, also opt-in (`[index] column_values`, off by default, or
  `t2sql index --values`): the **distinct values of the low-cardinality text columns**
  (codes, statuses: at most `max_values`, short, repeated, never key columns, never the
  columns of `values_exclude`) are stored in the index and shown in the SQL prompt under the DDL.

## 7. Environment and tests

- **uv is the only tool** for the Python version, the virtual environment and the
  dependencies (see `docs/setup.md`). No conda, no `pip install`. Run commands with `uv run`.
- Add dependencies with `uv add` (dev tools: `uv add --dev`) and **commit `uv.lock`**
  together with `pyproject.toml`. Never edit `uv.lock` by hand.
- Every change in behavior comes with unit tests. Tests must run **without a database
  or an LLM**: use the fakes in `tests/fakes.py`.
  Only `tests/integration/` (marker `integration`, deselected by default) uses the real
  database and models: `uv run pytest -m integration`.
- Before committing:
  `uv run pytest && uv run ruff check . && uv run ruff format --check .` must pass.
- Keep `docs/setup.md` and `README.md` up to date when the setup, the configuration, the
  commands or their output change.
- CLI errors are printed by `errors.py` (one line and a hint, traceback only with `-v`):
  add a hint there for a new known error instead of catching it in the command.

## 8. Git

- Small, focused commits with a clear message. No secrets, `.env`, wallets or `.venv`.
- Don't rewrite published history without agreement.
