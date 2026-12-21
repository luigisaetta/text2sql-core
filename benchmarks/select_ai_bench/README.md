# Select AI comparison

Compares text2sql-core with **Oracle Select AI** (`DBMS_CLOUD_AI`, Autonomous Database)
on the same SQL test batteries: the same cases, the same comparison of the results and
the same report format as `t2sql eval`. Only the generator changes: Select AI writes the
SQL instead of text2sql-core. `t2sql eval` and the library are not changed: this folder
only uses their public parts (`load_cases`, `SQLEvaluator`, `OracleQueryRunner`,
`SQLValidator`, `report_as_dict`).

| File | Role |
|---|---|
| `setup_admin.sql` | One-time grants, run as ADMIN |
| `select_ai.toml` | The Select AI profile (models, options) and the run timeout |
| `config.py` | Reads `select_ai.toml`, builds the profile attributes |
| `select_ai.py` | Creates the profile; Select AI as an SQL generator |
| `cli.py` | The commands `profile`, `ask`, `eval` |
| `comments_add.sql`, `comments_remove.sql` | The comments added to TPCDS for the comparison (see below) |

## How Select AI is used

- The profile uses `object_list_mode = "automated"`: Select AI picks the relevant tables
  with a vector search on their metadata (its own vector index, built with its own
  embedding model, `cohere.embed-v4.0` by default). text2sql-core keeps its own index
  and its own `[embeddings]` model.
- `object_list` names only the schema of `[index] schema_owner`, so Select AI never sees
  the index tables of text2sql-core (`<prefix>SCHEMA_INDEX`, ...).
- The SQL is asked with `DBMS_CLOUD_AI.GENERATE(..., action => 'showsql')`: Select AI
  returns it without executing it. Then it goes through `check_read_only` and
  `EXPLAIN PLAN`, like the SQL of text2sql-core, and the battery executes it with the
  read-only checks, the row limit and the timeout of `[evaluation]`.
- One attempt per question: Select AI has no repair loop.
- Select AI reports neither its tokens nor the tables it chose: in the report the tokens
  are 0 and `prompt_tables` are the tables named in its SQL.
- Select AI does not see the hints of text2sql-core, only names, types, keys and comments.

## Setup

1. As ADMIN, run `setup_admin.sql` (replace `T2S_TEST` with your data DB user):
   `EXECUTE` on `DBMS_CLOUD_AI` and `DBMS_CLOUD_PIPELINE` (for the vector index of the
   automated mode), and the access to OCI Generative AI, with the resource
   principal (dynamic group and policy in OCI IAM) or with an API signing key.
2. Check `select_ai.toml` (profile name, credential, region, models).
3. Create the profile, in the schema of the data DB user:

   ```bash
   scripts/select_ai_eval.sh profile
   ```

4. Wait about a minute: Select AI builds its vector index in the background, and until
   then every question fails with "No matching results found from vector search".
5. Try one question (it shows the SQL, it does not run it):

   ```bash
   scripts/select_ai_eval.sh ask "Total net sales by year"
   ```

Change the LLM by editing `model` in `select_ai.toml` and running `profile` again.

## Comments added to TPCDS

TPCDS had no table or column comments. In the first run (27/100) the automated table
selection of Select AI almost never picked CALENDAR, and the model read the surrogate
date keys as YYYYMMDD dates. On 2026-12-21 comments were added to CALENDAR and to every
`*_DATE_KEY` column:

| File | Role |
|---|---|
| `comments_add.sql` | Adds the comments (run as TPCDS) |
| `comments_remove.sql` | Removes them: TPCDS goes back to no comments |

After adding or removing them, recreate the profile (`scripts/select_ai_eval.sh profile`),
so that Select AI rebuilds its vector index. `t2sql index` reads the comments too: a
reindex while they are present changes the text2sql-core index.

## Run

```bash
scripts/select_ai_eval.sh eval examples/sql_cases_tpcds_biz.json --report
```

`--only REGEX` runs some cases. The report goes to
`eval-reports/<time>-select-ai-<model>-<cases>.json`, with `"generator": "select_ai"`
and the Select AI settings. Compare it with a `t2sql eval --report` run with the same
LLM.

## Security

- The battery executes the SQL written by Select AI: only with the read-only data DB
  user, after `check_read_only`, with a row limit and a timeout, as `t2sql eval`.
- `setup_admin.sql` grants `EXECUTE` on `DBMS_CLOUD_AI` to the data DB user: a generated
  `SELECT` could then call Select AI (an LLM call, with its cost). `check_read_only` does
  not block function calls, so use this on a test database, not on the user of a
  production application.
- No secret is written in `select_ai.toml`: the credential is the resource principal or a
  credential created in the database by you.
