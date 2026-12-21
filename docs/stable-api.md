# Stable API

What an application can rely on. From 1.0 these parts change only with a new major version
(Semantic Versioning). In 0.9.x they are already meant to stay as they are: a change, if
needed before 1.0, will be listed in the [CHANGELOG](../CHANGELOG.md) with what to do.

Everything not listed here is **internal**: it may change in any release, without notice.

## Python API

Import from the package root, `text2sql_core`:

| Name | What you can rely on |
|---|---|
| `Text2SQL` | `Text2SQL.from_config(config=None, env_file=None)`, `retrieve(question)`, `generate(question, extra_instructions=None)`, `index(...)` with the keyword arguments `include`, `exclude`, `views`, `samples`, `hints`, `relations`, `force`, `progress`, `close()`, use as a context manager (`with`) |
| `Settings` | `Settings.load(path=None)`, and the sections and fields that mirror `config.toml` |
| `build` | `build(settings)` → `Text2SQL` |
| `GenerationResult` | the fields `question`, `sql`, `valid`, `attempts`, `tables`, `error`, `elapsed_s`, `usage`, `scores` |
| `TableContext` | the fields `name`, `ddl`, `summary`, `score`, `reason` |
| `IndexReport` | the fields `indexed`, `unchanged`, `deleted`, `failed`, `usage` |
| `check_read_only` | `check_read_only(sql)`: returns nothing, raises `UnsafeSQLError` |
| `UnsafeSQLError` | a subclass of `ValueError` |
| `load_hints`, `load_relations` | read the hints and relations files, for `Text2SQL.index` |

From `text2sql_core.llm`: `track_usage()`, a context manager that yields the LLM tokens of
its block (`calls`, `input_tokens`, `output_tokens`, `reasoning_tokens`, `total_tokens`).

New fields, new optional arguments and new functions may be added in a minor release:
code that uses only the names above keeps working.

**Advanced and internal.** The package root also exports the building blocks used by
`Text2SQL` (`SchemaReader`, `SchemaIndexer`, `SchemaRetriever`, `SQLGenerator`,
`SQLValidator`, `SchemaStore`, `OracleSchemaStore`, `RetrievalConfig`, `TableInfo`,
`render_schema`), and `Text2SQL` exposes them as attributes (`retriever`, `generator`,
`store`, `llm`, `embedder`, `data_pool`, ...). They are available for advanced uses, but
their signatures are not part of the stable API yet.

## Command line

- The commands `preflight`, `init-store`, `index`, `load-examples`, `schema`, `sql`, `eval`,
  and their options as shown by `t2sql <command> --help`.
- The global options `--config` and `-v`, and the `T2S_CONFIG` variable.
- The JSON printed by `t2sql sql --json`: its keys are those of `GenerationResult`.
- The exit code of `t2sql eval`: 0 only if every case passed.

The text printed to the console (progress lines, banners, boxes) is for people and may
change: do not parse it.

## Configuration

- The sections and keys of `config.toml`; a key may get a new default in a minor release,
  listed in the CHANGELOG.
- The names of the variables in `.env` (see [`.env.example`](../.env.example)).

## File formats

- Hints: [`examples/hints.json`](../examples/hints.json).
- Logical relations: [`examples/relations.json`](../examples/relations.json).
- Few-shot examples: [`examples/few_shot.json`](../examples/few_shot.json).
- Test cases of `t2sql eval`: [`examples/sql_cases_sh.json`](../examples/sql_cases_sh.json).

## The index in the database

The index tables (`T2S_SCHEMA_INDEX`, `T2S_EXAMPLES`, with the configured prefix) belong
to the library: do not read or write them directly. If a release changes them, the
CHANGELOG says so and gives the steps (usually `t2sql init-store` and `t2sql index --force`).

## Not covered

The SQL agent (`agent/`) and the web UI (`ui/`) are applications built on the library, not
part of its API: they may change in any release.
