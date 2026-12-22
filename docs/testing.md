# Testing

How the project is tested, and which check to run when. There are three levels:

| Level | Command | Needs | What it answers |
|---|---|---|---|
| Unit tests | `uv run pytest` | nothing (no DB, no LLM) | did a change break the code? |
| Integration tests | `uv run pytest -m integration` | DB and models of `config.toml` and `.env` | does it work with the real services? |
| SQL test battery | `uv run t2sql eval` | DB and models | is the generated SQL as good as before? |

The web UI in `ui/` has its own checks: see [Web UI](#web-ui).

## Before every commit

```bash
uv run pytest && uv run ruff check . && uv run ruff format --check .
```

All three must pass (see [AGENTS.md](../AGENTS.md)). There is no CI yet: these checks are
run by hand.

## Unit tests

pytest, managed by uv like everything else. The tests are in `tests/`, one file per module
(`test_retriever.py` for `retriever.py`, `test_agent.py` for the agent in `agent/`, ...).
They take a few seconds.

They run **without a database or an LLM**, so that they are fast, repeatable and free:

- `tests/fakes.py` has the fakes: `ScriptedLLM` (returns the answers a test gives it, in
  order), `BagOfWordsEmbedder` (deterministic embeddings) and `InMemoryStore` (the vector
  store in memory).
- `tests/conftest.py` has the synthetic schema the tests use (a small sales schema).
- No real data in the tests: no schema dumps, sample rows or query logs of real databases.

Rules:

- Every change in behavior comes with unit tests: a test for the new behavior and, for a
  bug fix, a test that fails without the fix.
- Test functions need only a one-line docstring.
- Run one file, or the tests whose name matches a word:

  ```bash
  uv run pytest tests/test_config.py
  uv run pytest -k pool
  ```

Some tests check the rules of the project rather than the code:

| Test | Checks |
|---|---|
| `test_headers.py` | the module docstring of every Python file (author, date, license, description) |
| `test_docstrings.py` | the Google-style docstrings of functions, methods and classes |
| `test_config.py::test_committed_config_has_no_secrets_or_connections` | `config.toml` has no secrets or connection keys, and keeps the defaults |

The last one reads the `config.toml` of the working directory. If you changed it for a
local schema (another `schema_owner` or `table_prefix`), that test fails: this is expected,
and those changes must not be committed. To check exactly what you are about to commit, run
the checks in a clean copy, e.g. a git worktree with your diff applied and the committed
`config.toml`.

## Integration tests

```bash
uv run pytest -m integration
```

They are in `tests/integration/`, marked `integration` and **deselected by default**
(`addopts` in `pyproject.toml`). Run them from the directory with `config.toml` and `.env`:
they use the real database and models, so they cost tokens and take minutes.

| File | What it does |
|---|---|
| `test_sql_battery.py` | one test per case of `[evaluation] cases_file`: the generated SQL must return the same rows as the expected SQL |
| `test_cohere_embeddings.py` | a real call to a Cohere embedding model of OCI (no database) |

If the configuration cannot be loaded (e.g. a setting is missing from `.env`), the tests are
skipped, not failed; without a cases file the battery has no cases to run.
To run one case of the battery: `uv run pytest -m integration -k <case id>`.
The cases file must match the indexed schema (`[index] schema_owner`): SH cases against a
TPC-DS index all fail. Another configuration file: `T2S_CONFIG=other.toml uv run pytest -m
integration`, used for both the settings and the cases.

## SQL test battery

```bash
uv run t2sql eval examples/sql_cases_tpcds_biz.json --report
```

The battery is the regression test of the **quality**, not of the code: it generates the
SQL of each question, executes the generated and the expected query with the read-only
user, and compares the results. Run it after a change that can affect the generated SQL:
a prompt, a model, the retrieval settings, the hints, the index.

- `--report` saves a JSON report (in `eval-reports/` by default): accuracy, failed cases,
  needed tables that reached the prompt, tokens and time. Compare it with the reports of
  earlier runs.
- An LLM does not give the same answer every time: on the same configuration we saw 20/20
  and 19/20. When the difference is one or two cases, run it twice before drawing a
  conclusion.
- `--only REGEX` runs only some cases (e.g. `--only '^hard_'`).

File format, comparison rules and metrics: [sql-test-battery.md](sql-test-battery.md). The
results so far are in the `eval-*.md` reports in this folder.

## Web UI

The UI in `ui/` has no unit tests yet. From `ui/`:

```bash
npx tsc --noEmit -p .
npm run lint
npm run build
```

Then check the change in the browser, with the agent and the UI running
(`scripts/start_agent_ui.sh`). The test conversations
[agent-chart-test-sh.md](agent-chart-test-sh.md) and
[agent-chart-test-tpcds.md](agent-chart-test-tpcds.md) cover the charts.
