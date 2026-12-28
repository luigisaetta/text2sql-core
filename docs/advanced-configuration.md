# Advanced configuration and tuning

A first setup works with the defaults of `config.toml`. This page covers what you can add
or change afterwards, to improve the accuracy on a real schema or to adapt the library to an
application. The basic setup is in [`setup.md`](setup.md).

What improves accuracy most, roughly in order:

1. good **comments** on tables and columns in the database, or **[hints](#hints)** with the
   meaning of codes and the conventions of the data;
2. the **[values of the code columns](#values-of-the-code-columns)** (`[index]
   column_values`), so that the filters use the values as stored, with no hand-written
   list;
3. **[logical relations](#logical-relations)** where FK constraints are missing;
4. a few dozen **[few-shot examples](#few-shot-examples)** covering typical questions;
5. an **evaluation set** ([SQL test battery](sql-test-battery.md)) to measure the changes.

## Indexing options

`t2sql index` options:

| Option | Meaning |
|---|---|
| `--hints FILE` | business knowledge on the tables, see [Hints](#hints) |
| `--relations FILE` | joins that are not FK constraints, see [Logical relations](#logical-relations) |
| `--include` / `--exclude REGEX` | index only some tables; the others stay in the index |
| `--views` | index the views too, for this run (to always index them: `[index] views = true`) |
| `--samples` | send a few truncated rows to the LLM to improve the summaries (never stored, never in SQL prompts) |
| `--values` | list the values of the code columns, for this run (to always list them: `[index] column_values = true`), see [Values of the code columns](#values-of-the-code-columns) |
| `--force` | index every table again, changed or not |

A run with `--include` / `--exclude` (or without `--views`) updates only the tables it reads.
On a large schema, start with `--include` on a subset: indexing calls the LLM once per table.

### Views and synonyms: one schema over several

The index reads one schema, `[index] schema_owner`. To query tables of several schemas,
build a **facade schema** that exposes them with synonyms and views, and index it:

```sql
-- in the facade schema (e.g. ANALYTICS)
CREATE SYNONYM sales FOR sh.sales;
CREATE SYNONYM store FOR tpcds.store;
CREATE VIEW top_customers AS SELECT ... FROM sh.customers ...;
```

- **Synonyms** are always indexed, under the synonym name, with the columns, comments,
  primary key and foreign keys of their target. A foreign key between two targets becomes
  a relation between the two synonyms, also when the targets are in different schemas. The
  generated SQL uses the facade names only (`FROM ANALYTICS.SALES`).
- Synonyms that are **not indexed**: those to an object of the facade schema itself (the
  object is indexed directly), a second synonym to a target already exposed by another one
  (the first in alphabetical order wins), synonyms over a database link, synonyms of
  synonyms, and synonyms whose target the data DB user cannot see.
- **Views** of the facade schema are indexed with `[index] views = true` (or `--views`).
  A view has no primary or foreign key, unless view constraints are declared
  (`ALTER VIEW ... ADD CONSTRAINT ... RELY DISABLE NOVALIDATE`): otherwise give its joins as
  [logical relations](#logical-relations).

The data DB user needs `SELECT` on the targets of the synonyms (a synonym grants nothing),
and the facade owner needs the grants `WITH GRANT OPTION` to let others read its views.

Views are off by default because in a schema that has both a table and a view over it
(e.g. `SALES` and `V_SALES`), the search finds both: they take two places among the
candidates and the LLM has to choose between two almost equal objects. With views, index a
schema where each object appears once, such as a facade.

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

## Values of the code columns

The DDL says that `ABSENCES.STATUS` is a `VARCHAR2(20)`, not that it holds `'Approved'`
and not `'APPROVED'`. Without the values the model guesses how they are written, and a
wrong guess gives a valid query with a wrong result (often no rows). The hints can give the
values by hand; `[index] column_values` reads them from the data:

```toml
[index]
column_values = true   # off by default
max_values = 20        # columns with at most this many distinct values
values_exclude = ''    # regex on "TABLE.COLUMN": columns never read
```

At indexing time, for each table:

- the **candidates** are the text columns (`VARCHAR2`, `NVARCHAR2`, `CHAR`, `NCHAR`) that
  are not in the primary key nor in a foreign key, do not match `values_exclude`, and have
  at most `max_values` distinct values according to the optimizer statistics
  (`ALL_TAB_COLUMNS.NUM_DISTINCT`; a column without statistics is a candidate);
- for each candidate the data DB user runs
  `SELECT col, COUNT(*) FROM table WHERE col IS NOT NULL GROUP BY col FETCH FIRST max_values + 1 ROWS ONLY`,
  with a timeout of 30 seconds; the column is listed only if it has at most `max_values`
  values, none longer than 40 characters, and its values **repeat**: at least 2 rows per
  value on average. This leaves out the names and the addresses of a small table (12 shops
  with 12 managers), which are not codes. The trailing blanks of `CHAR` values are
  removed;
- the values are given to the LLM that writes the summary, and stored in the index under
  the DDL, so the SQL generation sees them:

```text
CREATE TABLE ABSENCES (
  ...
);
-- Values:
--   STATUS: 'Approved', 'Cancelled', 'Rejected'
```

The model then writes `STATUS = 'Approved'` instead of guessing `'APPROVED'`. On the HR
battery this took the accuracy from 26/30 to **30/30** with the same model and settings,
for about 140 input tokens more per question
([step 3](eval-tpcds-hr.md#step-3-values-of-the-code-columns)). `t2sql schema "question"`
shows the `-- Values:` blocks as the model sees them.

**Values and hints.** The values say *how* a code is written; the hints say *what* it
means (`'S'` = shipped) and the conventions that are not values (a flag that is 0 or 1,
a special row). With `column_values` on, the hints no longer need to list the values of
the code columns: keep in them the meanings and the rules.

The values are read again at every `t2sql index`, for all the tables (one query per
candidate column), before the comparison with the index: a table whose values changed is
indexed again. Turning the option on (or off) changes the fingerprint of the tables with
values, so the next run indexes them again; the others stay as they are.

**Data in the index and in the prompts.** These are values of the data: they are stored
in the index and sent to the LLM. Codes and statuses are rarely sensitive, but a column
with few values can be (a department, a nationality): exclude it with `values_exclude`.
Write the regex in single quotes in `config.toml`, so that a backslash stays a backslash:

```toml
values_exclude = '^STAFF_MEMBERS\.(GENDER|NATIONALITY)$'
```

On a large table the query of a column with few values reads the whole table: the
timeout leaves out a column that takes too long (a warning in the log).

## Business terms in the summaries

The search compares the question with the summary of each table, but users rarely use the
names of the tables: they ask about "store purchases" when the table is
`SHOP_RECEIPT_LINES`. So the summary written at indexing time ends with a line of business
terms, in English and in Italian:

```text
... joins PRODUCTS on PRODUCT_KEY and CALENDAR on SOLD_DATE_KEY.
Business terms: store sales, store purchases, receipts, tickets, in-store sales, vendite in negozio, scontrini, ...
```

The terms are written by the LLM from the DDL, the comments and the hints, and they cost
nothing at question time: they are part of the summary, embedded once. The prompt is
`TABLE_SUMMARY_SYSTEM` in `prompts.py`. Changing it does not change the fingerprint of the
tables: run `t2sql index --force` to write the summaries again. When a term is still missing
for an important table, add it to its hints.

## Hints

A hints file adds, for some tables, what the data dictionary does not say: the meaning of
codes and flags, the exact values of a column (case included), the conventions of the data.
These are the most common causes of a valid query with a wrong result: a filter on
`'direct'` when the value is `'Direct'`, `FLAG IS NOT NULL` when the flag is 0 or 1, a
missing value that is not NULL but a special row. The values of the code columns can also
be read from the data, with no file: see
[values of the code columns](#values-of-the-code-columns).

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

The format is in [`examples/hints.json`](../examples/hints.json) (a fictitious sales schema).
A complete file for the SH sample schema is
[`examples/hints_sh.json`](../examples/hints_sh.json), explained in [hints-sh.md](hints-sh.md).

## Logical relations

`--relations FILE` declares joins that are not FK constraints. This is typical of data
warehouses and essential for the join-path completion and for the
[referenced tables](#referenced-tables): logical relations count as foreign keys. The format
is in [`examples/relations.json`](../examples/relations.json).

## Few-shot examples

`t2sql load-examples FILE` stores examples (question → correct SQL) in `T2S_EXAMPLES`; the
most similar ones go into the prompt of the generation (`[generation] n_examples`, default 3).
The format is in [`examples/few_shot.json`](../examples/few_shot.json). Do not reuse the
questions of the test battery, or its score is inflated. `load-examples` adds rows and does
not replace them.

## Retrieval

`[retrieval]` in `config.toml`:

| Parameter | Default | Meaning |
|---|---|---|
| `k_search` | 15 | hits read from each search |
| `text_search` | false | optional keyword search (Oracle Text) |
| `candidates` | 12 | tables shown to the reranker, from the search |
| `expand_references` | true | add the tables referenced by the candidates' foreign keys |
| `max_expanded` | 6 | at most this many tables added by `expand_references`, the most similar to the question |
| `max_tables` | 6 | tables selected |
| `rerank` | true | LLM rerank on/off |
| `join_paths`, `max_hops` | true, 2 | bridge-table completion |
| `max_total_tables` | 10 | hard cap including bridges |

### Keyword search

Off by default: only the vector search on the table summaries is used. The keyword search
uses Oracle Text on table and column names, comments and summaries, to catch exact names and
codes; its results are merged with the vector ones using Reciprocal Rank Fusion. To enable
it, grant `CTXAPP` to the store user, set `text_search = true` and run `t2sql init-store`
again to create the Oracle Text index.

### How the rerank works

It is not a classic reranker (e.g. a cross-encoder that scores each document): it is a
prompt to the same LLM that writes the SQL.

1. The search returns up to `k_search` tables; the first `candidates` go to the rerank.
2. The LLM receives the question and, for each candidate, its summary and the tables it
   references.
3. It answers with JSON, `{"tables": [...]}`: the **minimum set** of tables needed to
   answer, including those needed for the joins, at most `max_tables`.
4. Names not among the candidates and duplicates are discarded. If the call fails or the
   answer is unusable, the first `max_tables` tables of the search ranking are used.

Choosing a set of tables that work together, rather than sorting them by relevance, is why
an LLM is used here. The prompt is `RERANK_SYSTEM` / `RERANK_USER` in
[`prompts.py`](../src/text2sql_core/prompts.py). Set `rerank = false` to skip it and use the
search ranking directly.

### Referenced tables

The vector search compares the whole question with the summary of each table. When the
question names a table only through one of its values ("customers living in Italy",
"cancelled orders"), the similarity is weak and the table can fall out of the candidates:
the generation then has the foreign key column (e.g. `COUNTRY_ID`) but not the names, and
the model either says it cannot filter or makes up the filter. The join-path completion
cannot help, because it adds only the bridge tables between two selected tables, and a
lookup table is a leaf of the FK graph.

`expand_references` adds the tables referenced by the foreign keys of the candidates (the
"parents", never the tables that reference a candidate, which can be many), before the
rerank. A fact table can reference more dimensions than `max_expanded` (e.g. 17 foreign
keys), so the referenced tables are ranked and the best `max_expanded` are kept:

1. first the tables referenced by more candidates. A dimension shared by the fact tables
   among the candidates, typically the calendar, is needed by most questions, but a
   question names it only by a value ("in 2001"), so its summary is not similar to it;
2. then by the similarity of their summary to the question (the question embedding is
   already computed: one more query on the index).

The default of `max_expanded`, 6, comes from the Italian TPC-DS business battery (ranked
by similarity only): with 4 the calendar was left out of 25 of the 74 questions that need
it, with 6 only of 6, for about 13% more input tokens. What it costs:

- **Rerank prompt:** one line per added table (its summary), about 100 to 150 tokens each,
  so at most `max_expanded` lines more. The other LLM calls do not change.
- **Generation prompt:** unchanged in size: the rerank still selects at most `max_tables`.
- **Growth is bounded:** only referenced tables are added (a lookup table rarely references
  others), and never more than `max_expanded`.

Turn it off (`expand_references = false`) to measure the search alone. Without the rerank
(`rerank = false`) the added tables come after the search candidates, so they reach the
prompt only if there is room within `max_tables`.

## Generation and models

- `[generation]`: `n_examples` (3) few-shot examples in the prompt, `max_attempts` (3)
  generation attempts. What happens on a failure: [errors-and-retries.md](errors-and-retries.md).
- `[llm]`: `model`, `temperature` (`"none"` = not sent, for models that reject it),
  `max_output_tokens` (reasoning included), `timeout_s` (120): the maximum wait for one
  answer. A call that times out is retried by the SDK (twice), so a stalled answer costs
  about two minutes instead of blocking the run; raise it only for models that think for
  minutes. Requests are sent with `store=false`.
- `[embeddings]`: `model`, `batch_size`. On OCI the first part of `model` picks the API:
  `openai.*` (e.g. `openai.text-embedding-3-large`) the OpenAI-compatible Embeddings API,
  `cohere.*` (e.g. `cohere.embed-v4.0`) the OCI Python SDK (`embed_text`), with an OCI
  principal (not `api_key`). For Cohere, the table summaries and the few-shot examples are
  embedded as `SEARCH_DOCUMENT` and the question as `SEARCH_QUERY`, and at most 96 texts
  are sent per request whatever `batch_size` says. Model availability depends on the
  region.
- `[index]`: `schema_owner` (default: the data DB user), `table_prefix` of the index tables.
- `[pool]`: `min_size` (1) and `max_size` (4) of the connection pools. The data DB and
  the store DB have one pool each (one only if they are the same user), opened once and
  shared by all the requests: vector searches, `EXPLAIN PLAN`, the agent queries. Requests
  beyond `max_size` wait for a free connection: raise it when the agent serves many users.

The LLM cost of phase 1 grows with the number of tables (one call per new or changed table);
the cost of phase 2 grows with the number of questions (one rerank call plus one generation
call per attempt).

### Changing the embedding model

The index, the questions and the few-shot examples must use the same embedding model
(vectors of different models are not comparable, and may even have a different size: e.g.
3072 for `openai.text-embedding-3-large`, 1536 for `cohere.embed-v4.0`). After changing
`[embeddings] model`:

1. `t2sql index --force` to re-embed every table;
2. delete the old examples (`DELETE FROM T2S_EXAMPLES`, as the store user);
3. `t2sql load-examples ...` again.

### Other providers

Only LLM and embedding models accessible via API are supported; OCI Generative AI and OpenAI
are built in. For another API provider, implement the two small Protocols in `llm.py`
(`LLMClient.complete`, `Embedder.embed` and `Embedder.embed_query`: the first embeds the
texts to store, the second the question).

## Configuration file

`t2sql` reads `config.toml` and `.env` from the current directory. Another configuration
file can be used with `t2sql --config path/to/file.toml ...` or `T2S_CONFIG`: useful to
compare settings with the test battery. Unknown keys are rejected, so typos are reported.

## Library: advanced use

To adjust the settings in code, load them and pass them to `build`:

```python
settings = Settings.load()  # after load_dotenv()
settings = replace(settings, retrieval=replace(settings.retrieval, max_tables=5))
t2sql = build(settings)
```

The parts stay available: `t2sql.retriever`, `t2sql.generator`, `t2sql.store`, `t2sql.llm`,
`t2sql.embedder`, `t2sql.data_pool`, `t2sql.settings`. The retriever can be used on its own,
e.g. as a tool of an existing agent.

### Tokens

Every result carries the LLM tokens of its request (rerank and generation attempts, from the
Responses API `usage`; embeddings are not counted):

```python
result = t2sql.generate(question)
print(result.usage)  # 2 LLM calls, 3,120 in + 450 out (300 reasoning) = 3,570 tokens
```

`t2sql sql` prints the same line on stderr (and `usage` in `--json`), `t2sql index` after the
summaries, `t2sql eval` per case and in total. To count any other block of code:
`with track_usage() as usage: ...` (in `text2sql_core.llm`). The meter is per request, so
concurrent requests sharing the same `Text2SQL` are counted apart.
