# Text-to-SQL explained: the problem, the approach of text2sql-core, and what we learned

A guide for readers who want to understand **why** text-to-SQL is hard, **how**
text2sql-core works, and **which changes**, made after the first version, solved which
problems. The numbers come from the SQL test batteries of this repository; the links point
to the detailed reports.

Contents:

1. [What text-to-SQL is](#1-what-text-to-sql-is)
2. [Why it is hard: the challenges](#2-why-it-is-hard-the-challenges)
3. [The approach of text2sql-core](#3-the-approach-of-text2sql-core)
4. [From the first version to 1.0: what changed and why](#4-from-the-first-version-to-10-what-changed-and-why)
5. [How we measure: the test batteries](#5-how-we-measure-the-test-batteries)
6. [Lessons learned](#6-lessons-learned)
7. [Open problems](#7-open-problems)

---

## 1. What text-to-SQL is

A user asks a question in natural language ("What were the store sales of 2001 by
category?") and the system writes the SQL query that answers it on a real database. An
application then executes the query and shows the rows, a chart or an answer in words.

A large language model (LLM) can write SQL well, **if it knows the schema**: the tables,
their columns, how they join and what the values mean. Most of the work of a text-to-SQL
system is therefore not "writing SQL" but **giving the model the right part of the schema,
with the right knowledge, and checking what it writes**.

## 2. Why it is hard: the challenges

### 2.1 The schema does not fit in the prompt

Real schemas have hundreds or thousands of tables. Putting the whole DDL in the prompt is
expensive, slow and, beyond a certain size, **lowers the accuracy**: the model gets lost
among similar tables. The system must find the few tables a question needs, typically 1 to
5: this is **schema retrieval**, and it is the core problem.

### 2.2 Users do not speak the language of the schema

The user says "store purchases", the table is `SHOP_RECEIPT_LINES` (or, worse,
`SS_TBL_01`). The user says "in 2001", and the table needed is a calendar that the question
never names. The user says "customers in Italy", and the needed table is `COUNTRIES`,
reachable only through `CUSTOMERS.COUNTRY_ID`. A search that compares the words of the
question with the names of the tables misses all three.

Typical cases where retrieval fails:

| The question names... | The table needed | Why a plain search misses it |
|---|---|---|
| a business concept ("receipts") | `SHOP_RECEIPT_LINES` | different words, no shared term |
| a value ("in Italy", "cancelled") | a lookup table (`COUNTRIES`, `STATUS`) | the value is in the data, not in the schema |
| a period ("in 2001", "per month") | the calendar dimension | a calendar looks like no question |
| nothing (a join in between) | a bridge table (`ORDERS` between `CUSTOMERS` and `ORDER_ITEMS`) | the question never mentions it |

### 2.3 The meaning of the data is not in the data dictionary

Even with the right tables, the model must know conventions that no DDL shows:

- codes and their meaning (`promo_id = 999` means "no promotion" in Oracle SH);
- the language and format of values (`'Photo'`, not `'Foto'` for an Italian question);
- surrogate keys versus business codes (`PRODUCT_KEY` versus `PRODUCT_CODE`, both
  "the id of the item" for a user);
- slowly changing dimensions (a store with several versions, one per period);
- which columns hold amounts with or without tax, returns, discounts.

Without this knowledge the SQL is **valid but wrong**: it runs and returns a plausible
result. These are the most dangerous errors, because nothing signals them.

The simplest case is the **writing of a value**: `STATUS = 'APPROVED'` when the data says
`'Approved'`. The DDL shows the type of the column, never its values, so the model guesses,
and a wrong guess returns zero rows without any error. Section
[4.12](#412-after-10-the-values-of-the-code-columns) shows how text2sql-core gives the
values to the model.

### 2.4 Ambiguity of the question

"The best store" by revenue or by profit? "Customers" as people or as rows of a table with
several versions? Many questions admit more than one correct SQL. A system must make
reasonable choices and, in an evaluation, the questions must be precise enough to have one
answer.

### 2.5 The SQL dialect

Each database has its own SQL. In Oracle, for example:

- the empty string `''` **is NULL**, so `WHERE x <> ''` is never true and returns no rows
  (a typical error of models trained mostly on PostgreSQL and MySQL);
- `FETCH FIRST n ROWS ONLY`, not `LIMIT n`;
- dates, intervals and `TO_CHAR` formats differ from other databases.

### 2.6 Security

The model writes code that will run on a production database. A question (or a prompt
injection hidden in the data) can lead to `DELETE`, `DROP`, a `SELECT ... FOR UPDATE` that
locks rows, or a query that reads data the user must not see. The system must make sure
that only read-only queries reach the database, executed with a user that can read only
what it should.

### 2.7 Evaluation

How do we know that the system works? Comparing the generated SQL with the expected SQL as
text is useless: the same answer can be written in many ways. The results must be compared
(the rows), allowing different column names, column order and, when the question asks no
order, row order. And a query can give the right result **for the wrong reason**, e.g. a
shortcut that holds only on the test data. Section 5 explains how we handle this.

### 2.8 Cost and latency

Each question costs LLM calls and tokens. Every improvement that adds a call or makes the
prompt longer must be measured against its gain.

---

## 3. The approach of text2sql-core

text2sql-core is a library for Oracle Database (23ai or later). It works in two phases:
an **offline indexing** of the schema, and an **online** retrieval and generation for each
question. It **never executes the generated SQL**: it returns a validated query, and
executing it is the job of the application.

```
            OFFLINE (t2sql index)                       ONLINE (per question)
 data dictionary ─► compact DDL + comments + keys     question ─► embedding
 hints ───────────► business knowledge per table                     │
 values (opt.) ───► the values of the code columns                   │
 relations ───────► joins that are not FKs                           ▼
                      │                              vector search on the summaries
                      ▼                                              │
           LLM summary + business terms              + tables referenced by the FKs
                      │                                              │
                      ▼                                              ▼
           embedding, stored in Oracle              LLM rerank: the minimal set of tables
           (T2S_SCHEMA_INDEX, VECTOR column)                         │
                                                     + bridge tables (FK graph)
                                                                     │
                                                                     ▼
                                       prompt: only those tables + similar examples
                                                                     │
                                                                     ▼
                                       LLM ─► SQL ─► read-only check ─► EXPLAIN PLAN
                                                         ▲                  │
                                                         └── error, retry ──┘
```

### 3.1 Indexing: describe each table once

For each table of the schema, at indexing time:

1. **Compact DDL** from the data dictionary: columns, types, comments, primary and foreign
   keys. Not the verbose output of `DBMS_METADATA`, but a short form that the model reads
   easily.
2. **Hints** (optional, a JSON file): the business knowledge the dictionary lacks (code
   meanings, conventions, sample questions). They go into the summary and, as notes under
   the DDL, into the SQL prompt.
3. **The values of the code columns** (optional, `[index] column_values`): for the text
   columns with few distinct values (statuses, types, flags), the values as they are
   written in the data. Like the hints, they go into the summary and under the DDL
   ([4.12](#412-after-10-the-values-of-the-code-columns)).
4. **An LLM summary** of the table: what it contains, what it is used for, how it joins,
   and a line of **business terms** in English and Italian.
5. **An embedding** of the summary, stored in Oracle Database in a `VECTOR` column, next to
   the DDL and a **fingerprint**: a later run summarizes again only the tables that
   changed.

The schema is described once; the cost does not depend on the number of questions.

### 3.2 Retrieval: find the few tables a question needs

1. **Vector search**: the embedding of the question is compared with the embeddings of
   the summaries (cosine similarity). It finds tables by meaning, not by name.
2. **Referenced tables**: the tables referenced by the foreign keys of the candidates are
   added (lookup tables, dimensions), ranked, at most `max_expanded`.
3. **LLM rerank**: the LLM sees the question and the summary of each candidate, and picks
   the **minimal set** of tables that together answer the question. It is not a classic
   reranker that scores each table alone: it chooses a set of tables that work together.
4. **Join-path completion**: if two selected tables join only through a third one, the
   bridge table is added from the FK graph.

An optional keyword search (Oracle Text) can be merged with the vector one (Reciprocal
Rank Fusion), for schemas where exact names and codes matter.

### 3.3 Generation: write the SQL and check it

1. The prompt contains **only the selected tables** (DDL, hints and the values of the code
   columns) and the most similar
   **few-shot examples** (question and SQL), found by vector search too.
2. The answer goes through a **read-only check** (`sql_guard`): exactly one `SELECT` or
   `WITH` query, no DML, DDL, PL/SQL or `FOR UPDATE`, parsed with sqlglot and with a
   conservative keyword scan.
3. Then **`EXPLAIN PLAN`**: Oracle compiles the query (names, types, privileges) without
   executing it.
4. If a check fails, the error goes back to the model in the same conversation, up to
   `max_attempts` times.

The result says which tables were used, with their search score, how many attempts were
needed and how many tokens the request cost.

### 3.4 Security by design

- The library **never executes** the generated SQL; only `EXPLAIN PLAN` is allowed.
- Two database users: a **read-only** user for the data schema, another one for the index.
- Every query goes through the read-only check before reaching the database.
- Sample rows are opt-in, never stored in the index and never put in the SQL prompts.
- Configuration (`config.toml`) and secrets (`.env`) are kept apart.

The places that do execute SQL are outside the library and use only the read-only user,
with a row limit and a timeout: the test battery and the SQL agent (which executes only
queries that text2sql-core generated and validated).

### 3.5 What is built on top

- **A conversational SQL agent** (Locus SDK) with a web UI: it describes the tables,
  generates the SQL with text2sql-core, executes it with the read-only user, answers from
  the rows and draws charts.
- **A console and feedback** in the UI: the requests and their signals (e.g. a low
  search similarity), how each table is used, the configuration in use, thumbs up or down
  on every answer.
- **An eval advisor**: an agent that reads the reports of the test battery and proposes,
  with evidence, what to change (hints, settings).

---

## 4. From the first version to 1.0: what changed and why

The first version (2026-12-12) already had the full pipeline of section 3: indexing with
summaries, hints, relations and few-shot examples; vector search, optional keyword search,
LLM rerank and join-path completion; read-only check, `EXPLAIN PLAN` and retries. It was
built following the second version of Pinterest's text-to-SQL (summaries of tables as
vectors, then an LLM selection).

What follows are the changes made while **measuring** it, each with the problem it
solves. Most of them came from a failed case of a test battery.

### 4.1 A test battery that measures the retrieval too

**Problem.** Without a measure, every change is an opinion. And an accuracy number alone
does not say *why* a case fails: the wrong table, a wrong value, a wrong join?

**Change.** `t2sql eval` executes the expected and the generated SQL with the read-only
user and compares the **results**, not the text: column names and order do not matter, row
order only when the question asks for it. It also checks the **retrieval**: for each case,
were the tables of the expected SQL in the prompt, and at which position of the search?
Runs are saved as JSON (`--report`) to compare models and settings.

**Effect.** Every following change was measured before and after. The failures split into
"table not found" (retrieval) and "table found, SQL wrong" (generation, knowledge).

### 4.2 Hints as notes under the DDL

**Problem.** On Oracle SH, most remaining errors were valid queries with a wrong result:
the model did not know a value (`'Foto'` instead of `'Photo'`) or a convention
(promotion 999 means "no promotion").

**Change.** The hints, before used only to write the summaries, are also given to the SQL
generation, as notes under the DDL of each table.

**Effect.** With a hints file for SH, gpt-oss-120b went from 25 and 27 out of 30 to
**30/30** in two runs ([hints-sh.md](hints-sh.md)).

### 4.3 Expansion with the referenced tables

**Problem.** "Photo sales in Western Europe": the question names `COUNTRIES` only through
a value. The vector search never brought `COUNTRIES` among the 8 hits for those
questions, and join-path completion cannot help, because a lookup table is a leaf of the FK
graph, not a bridge.

**Change.** Before the rerank, add the tables referenced by the foreign keys of the
candidates (their "parents", never their "children", which can be many), at most
`max_expanded`.

**Effect.** On the Italian SH battery, gpt-6.1-sol went from **27/30 to 29/30** in both
runs, with no retry left and fewer tokens
([eval-expansion-2026-12-12.md](eval-expansion-2026-12-12.md)).

### 4.4 Ranking the referenced tables

**Problem.** On TPC-DS, a fact table has up to 17 foreign keys. Taken in alphabetical
order, the first dimensions filled `max_expanded` (`CALENDAR`, `CAMPAIGNS`, `CLIENTS`...)
and the one the question was about stayed out. Ranking them by similarity to the question
fixed that, but then the calendar fell out: a question with "in 2001" is not similar to the
summary of a calendar.

**Change, in two steps.**

1. Rank the referenced tables by the similarity of their summary to the question (one more
   query on the index, the question embedding is already there).
2. Before that, rank them by **how many candidates reference them**: a dimension shared by
   all the fact tables among the candidates, typically the calendar, is needed by most
   questions.

And raise the default of `max_expanded` from 4 to 6: on the Italian TPC-DS business
battery the calendar was missing in 25 of the 74 questions that need it with 4, and in 6
with 6, for about 13% more input tokens in the rerank.

### 4.5 Business terms in the summaries

**Problem.** Users ask about "store purchases" or "scontrini"; the table is
`SHOP_RECEIPT_LINES`. A summary describing the columns does not contain those words, so
the vector search cannot connect them.

**Change.** The summary written at indexing time ends with a line of **business terms**,
in English and Italian, that users may use for the table. They are written once and
embedded with the summary: **no extra call at question time**.

**Effect.** The search connects business words to technical tables. It also showed a side
effect: the other dimensions became more similar to the questions and pushed the calendar
out of the expansion (missing in 37 of 74 questions), which led to the ranking by
reference count of 4.4. Improvements interact: each one must be measured with the others.

### 4.6 Not trusting a passed case: "passed without a needed table"

**Problem.** On TPC-DS some cases passed **without the calendar in the prompt**. The model
knew that the TPC-DS date keys are Julian day numbers and computed the year from the key,
e.g. `TO_CHAR(DATE '2001-01-01', 'J')`. The result was right on TPC-DS and would be wrong
on any real schema. The accuracy looked better than the retrieval was.

**Change.** `t2sql eval` counts the cases **passed without a needed table**, says so in the
progress line and lists them in the report.

**Lesson.** A test that passes for the wrong reason is worse than a test that fails.

### 4.7 A schema the model cannot remember

**Problem.** TPC-DS is a public benchmark: its tables (`STORE_SALES`, `DATE_DIM`) and
conventions are in the training data of the models. Good results on it can measure the
**memory** of the model, not the system.

**Change.** A copy of TPC-DS with the 24 tables and the 425 columns renamed to business
names (`STORE_SALES.SS_EXT_SALES_PRICE` becomes `SHOP_RECEIPT_LINES.EXTENDED_SALES_PRICE`,
`DATE_DIM` becomes `CALENDAR`), and batteries of 100 cases in English and Italian, from
easy to expert (business concepts defined in the question, comparisons between periods,
shares, cohorts, running totals, sales net of returns).

**Effect.** Renaming the tables did **not** lower the accuracy and raised the retrieval
(business names are closer to the questions). Renaming the columns showed real ambiguities
("item id": the surrogate `PRODUCT_KEY` or the business `PRODUCT_CODE`?) that were then
fixed in the questions. This battery became the release test of 1.0: **98 of 100** with
`openai.gpt-6.2-sol` ([sql-test-battery.md](sql-test-battery.md#the-tpc-ds-cases)).

### 4.8 Asymmetric embeddings (Cohere)

**Problem.** Some embedding models embed differently what is **stored** (a table summary)
and what **searches** (a short question). Using the same call for both loses accuracy.

**Change.** The `Embedder` Protocol has two methods: `embed` for the stored texts and
`embed_query` for the question. The Cohere models of OCI use `SEARCH_DOCUMENT` and
`SEARCH_QUERY`; for the OpenAI models the two are the same.

### 4.9 Facade schemas: synonyms and views

**Problem.** In real databases the data of one application is spread over several
schemas, often exposed through a "facade" schema of synonyms and views.

**Change.** Synonyms to tables and views of other schemas are indexed under the synonym
name, with the columns, comments and keys of their target; foreign keys between targets
become relations between the synonyms. Views can be indexed too (`[index] views`).

### 4.10 Robustness in production

Smaller changes, each from a real failure:

- **LLM timeout** (`[llm] timeout_s`, 120 s): with the client default (600 s and two
  retries) one stalled answer of the service could block an eval run for 30 minutes.
- **Configurable connection pools** (`[pool]`), **OpenAI-compatible endpoints**
  (`[provider] base_url`).
- **Preflight** (`t2sql preflight`): one line per requirement (configuration, users,
  grants, models) before the first run.
- **Errors in one line with a hint** instead of a traceback.
- **Token counting** per request (`GenerationResult.usage`), to measure the cost of each
  change.

### 4.11 Closing the loop: feedback and diagnosis

**Problem.** After deployment, how do we know which questions fail, and what to change?

**Change.**

- The agent records each request (question, SQL, tables, tokens, feedback; never the rows)
  and computes **signals**: e.g. a low search similarity, a corrected SQL, a re-query. The
  console can list the problem requests first.
- The **eval advisor** reads the reports of the battery and proposes, with evidence and a
  command to check it, the changes to the hints or the settings.

### 4.12 After 1.0: the values of the code columns

**Problem.** A battery of 30 cases on 14 synthetic HR tables added to TPC-DS
([eval-tpcds-hr.md](eval-tpcds-hr.md)) had a perfect retrieval (55 of 55 needed tables in
the prompt) and still failed 4 cases, all for the same reason: the model wrote
`'APPROVED'`, `'PROMOTION'`, `'FILLED'`, `'PASSED'` where the data has `'Approved'`,
`'Promotion'`, `'Filled'`, `'Passed'`. Each query was valid; correcting only the literal
gave the right result. A fifth case passed by chance: the model normalized the column
(`REPLACE(UPPER(TRIM(...)), ' ', '_') = 'ANNUAL_REVIEW'`) instead of knowing the value.
Hints can list the values by hand (section 4.2), but only for the tables someone documents.

**Change.** An option of the index, `[index] column_values` (off by default). For each
table, the text columns that are not keys and have few distinct values (at most 20, by the
optimizer statistics) are read with the read-only user:
`SELECT col, COUNT(*) ... GROUP BY col`, with a row limit and a timeout. A column is kept
only if its values are short and **repeat** (at least 2 rows per value): this tells a code
(`STATUS` of 34,000 absences) from the names of a small table (the managers of 12 shops).
The values go into the summary and under the DDL, as SQL literals:

```text
-- Values:
--   STATUS: 'Approved', 'Cancelled', 'Rejected'
```

It is general: no hand-written hint, any schema. It is also the first time real data
enters the index and the prompts, so it is opt-in, with `values_exclude` for the sensitive
columns, and an explicit exception in the security rules.

**Effect.** On the HR battery, with the same model and settings, **26/30 → 30/30**: the 4
cases pass with the literals as stored, and the fifth passes for the right reason. No case
that passed failed. The cost is about 140 input tokens per question (+4%).

---

## 5. How we measure: the test batteries

| Battery | Schema | Cases | Languages | What it tests |
|---|---|---|---|---|
| `sql_cases_sh*.json` | Oracle SH (9 tables) | 30 (20 base, 10 hard) | English, Italian | generation and data conventions |
| `sql_cases_tpcds*.json` | TPC-DS (24 tables) | 20 | English, Italian | a larger star schema |
| `sql_cases_tpcds_biz*.json` | TPC-DS with business names | 100, easy to expert | English, Italian | retrieval and generation without the help of the model's memory |
| `sql_cases_tpcds_hr*.json` | TPC-DS with business names and 14 synthetic HR tables (38 tables) | 30, easy to expert | English, Italian | two domains in one schema, HR conventions (current assignments, org tree, values of the codes) |

Rules that make the measures trustworthy:

- **Compare results, not text.** Column names and order do not count; row order only if
  the question asks it.
- **Measure the retrieval separately**: needed tables in the prompt, and their position in
  the search alone.
- **Count the cases passed for the wrong reason** (section 4.6).
- **Fix the battery when it is wrong.** Several expected queries were wrong or the
  questions ambiguous (e.g. a store counted with `COUNT(*)` when it has several versions):
  a battery is code, and it has bugs too.
- **Repeat the runs.** LLMs are not deterministic: one run can differ by 1 or 2 cases.
- **Change one thing at a time**, and keep the hints file unchanged during a comparison.

The same battery measures the **model** too. On the TPC-DS business battery,
`openai.gpt-6.2-sol` gave 98 of 100, `openai.gpt-oss-120b` from 76 to 78: the system is
the same, the difference is the model.

---

## 6. Lessons learned

1. **Retrieval is the core problem.** When the right tables are in the prompt, a good model
   writes correct SQL most of the time. Most failures of a weaker system are a missing
   table.
2. **The schema is not enough: knowledge matters.** Comments and hints fix the "valid but
   wrong" queries. Writing good hints for the important tables is the best return on time.
3. **Use the structure of the database.** Foreign keys give, for free, the tables a
   question names only through a value. A pure vector search ignores them.
4. **Write once, use for every question.** Summaries and business terms are computed at
   indexing time: they make each question cheaper, not more expensive.
5. **Validate, never trust.** Read-only check and `EXPLAIN PLAN` catch the errors that the
   model can fix by itself; executing nothing protects the data.
6. **Measure everything, also the cost.** Every change came with a run before and after,
   and its tokens.
7. **Beware of the model's memory.** On public schemas the model can answer from what it
   remembers. Rename, and check the cases that pass without a needed table.
8. **Improvements interact.** Business terms helped the search and, at the same time,
   pushed the calendar out of the expansion. Re-measure after each change.
9. **Show the values, not only the names.** A model that sees `STATUS VARCHAR2(20)` must
   guess how its values are written; a model that sees `'Approved', 'Rejected'` copies
   them. A short list of values, read once at indexing time, removes a whole class of
   silent errors.

## 7. Open problems

- **Very large schemas.** The largest schema tested has 38 tables. On hundreds of tables
  the search matters even more, and it is the next test.
- **Values beyond the code columns.** `[index] column_values` covers the columns with few
  values. A filter on a column with many values (a city, a product name) still depends on
  the model's guess: a lookup of the value at question time would need the data at
  question time too.
- **Dialect rules.** Some Oracle-specific errors (`x <> ''`, which is never true) could be
  prevented by a rule in the generation prompt.
- **Learning from use.** Feedback marked as correct could become new few-shot examples,
  after a human review.
