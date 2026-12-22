# Install text2sql-core in your application

This page is for developers who want to use text2sql-core as a library in their own
application. To work on text2sql-core itself, or to run the SQL agent and its web UI, clone
the repository and follow [`setup.md`](setup.md) instead.

What you get: the `text2sql_core` Python package and the `t2sql` command. The SQL agent and
the web UI are not part of the package.

## 1. Requirements

- Python 3.11 or later, and [uv](https://docs.astral.sh/uv/) (recommended).
- An **Oracle Database**, release **23ai or later**, with the schema to query, and two DB users: a **read-only user**
  for the data schema and a user for the index (see [`sql/setup_users.sql`](../sql/setup_users.sql)).
- Access to the models on **OCI Generative AI** or **OpenAI**: an LLM with the Responses API
  and an embedding model with the Embeddings API.

The details of each requirement are in [`setup.md`](setup.md), sections 1 and 3.

## 2. Add the package to your project

From a release tag of the repository (you need read access to it):

```bash
uv add "text2sql-core @ git+https://github.com/luigisaetta/text2sql-core@v1.0.0"
```

Or from a wheel file, when it is delivered as a file:

```bash
uv add ./text2sql_core-1.0.0-py3-none-any.whl
```

The wheel is built from a clone of the repository with `uv build --wheel` (in `dist/`).

Always pin a release: the [CHANGELOG](../CHANGELOG.md) lists what changes between them.

## 3. Add the configuration files

The package does not contain the configuration files: copy them from the same release into
the directory your application runs from.

| File | What to do |
|---|---|
| [`config.toml`](../config.toml) | copy it as it is: it has ready defaults; set `[index] schema_owner` to your data schema |
| [`.env.example`](../.env.example) | copy it as `.env` and fill in the DB connections, the passwords and `T2S_OCI_COMPARTMENT_ID` or `T2S_API_KEY` |

Never commit `.env`: it holds the secrets. The provider and the authentication are chosen in
`config.toml` (see the [README](../README.md#quick-start), step 3).

## 4. Check and build the index

From the directory with `config.toml` and `.env`:

```bash
uv run t2sql preflight      # one ✔ or ✘ per requirement: fix the ✘ and run it again
uv run t2sql init-store     # create the index tables (once)
uv run t2sql index          # describe every table of the schema (again after each change)
uv run t2sql sql "a question on your data"   # try it: the validated SQL, not executed
```

`t2sql preflight --offline` checks only the files, without connecting to the database or the
models.

## 5. Use it in your code

```python
from text2sql_core import Text2SQL

with Text2SQL.from_config() as t2sql:  # reads .env and config.toml
    result = t2sql.generate("Total amount sold by country in 2001")
    if result.valid:
        print(result.sql)  # your application decides whether and how to execute it
    else:
        print(result.error)
```

Create one `Text2SQL` when the application starts and share it: it holds the connection
pools. The library never executes the generated SQL. If your application does, follow the
rules in [Security](../README.md#security): a read-only user, a row limit and a timeout.

What you can rely on between releases (classes, fields, commands, configuration keys, file
formats) is in [docs/stable-api.md](stable-api.md). A complete example is
[`examples/use_as_library.py`](../examples/use_as_library.py).

## 6. Improve the accuracy

The defaults are fine to start. Then:

- write a hints file with the meaning of codes and the exact values of the columns, and add
  the logical relations that are not FK constraints;
- load a few dozen few-shot examples of typical questions;
- write a set of test cases and measure each change with `t2sql eval`.

How: [docs/advanced-configuration.md](advanced-configuration.md) and
[docs/sql-test-battery.md](sql-test-battery.md).

## 7. Upgrade to a new release

1. Read the [CHANGELOG](../CHANGELOG.md) entries since your release.
2. Change the tag (or the wheel file) in your `pyproject.toml` and run `uv sync`.
3. Compare your `config.toml` with the one of the new release, for new keys.
4. If the CHANGELOG says so, rebuild the index (`t2sql init-store`, `t2sql index --force`).
