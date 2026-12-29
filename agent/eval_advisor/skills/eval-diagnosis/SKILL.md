---
name: eval-diagnosis
description: Use when analysing the reports of t2sql eval runs, to find why cases fail or pass without a needed table, and to decide which fixes (case wording, hints, retrieval settings, generation) to apply first.
---

# Diagnosing t2sql eval runs

This is what we learned improving text2sql-core on large schemas. Use it to explain the
problems of the runs and to propose fixes in order of priority.

## 1. The pipeline and its knobs

For each question text2sql-core does:

1. **Vector search** on the table summaries: `k_search` hits (default 15). With
   `text_search = true`, an Oracle Text search too, merged with RRF.
2. The first **`candidates`** hits are kept (default 12).
3. **Expansion**: the tables referenced by the candidates (foreign keys) are added, up to
   **`max_expanded`** (default 6). They are ranked first by **how many candidates
   reference them**, then by the similarity of their summary to the question.
4. **LLM rerank**: keeps up to **`max_tables`** (default 6) of the candidates plus the
   expanded tables.
5. **Join paths**: bridge tables between the kept ones are added (`max_hops`).
6. **Generation**: one LLM call with the DDL and summaries of the kept tables, then
   `EXPLAIN PLAN`; up to `max_attempts` attempts.

What each table is in the search: the embedded text is the table name, its LLM summary
and its columns. A hint (`--hints file.json`, `description` and `sample_questions`)
changes the search **only through the summary** written at indexing time. The summary ends
with a "Business terms:" line (English and Italian synonyms). Changing a hint or the
summary prompt needs a reindex: `uv run t2sql index --force --hints <file>`.

Token cost (measured on TPC-DS with 25 tables, 2 LLM calls per question): about 4,300
input tokens per question; most of the growth comes from the rerank, which sees every
candidate and expanded table. Two more expanded tables cost about +13%. With
`[index] column_values` on, the `-- Values:` blocks add about 140 input tokens per
question on the HR tables and about 430 on the TPC-DS sales tables (+10%); `values_exclude`
removes the columns that no question filters.

## 2. Reading a report

- `passed` compares the **results** of the expected and generated SQL, not their text.
  `reason` says why a case failed: missing column values, number of rows, an error.
- `retrieval.needed`: the tables of the expected SQL. `retrieval.ranks`: their rank in the
  vector search (`null` = not among the `k_search` hits; it can still reach the prompt by
  expansion). `retrieval.in_prompt`: the needed tables that reached the prompt.
- **Passed without a needed table** (lucky pass): the case passed but a needed table was
  not in the prompt. Treat it as a hidden retrieval failure: on a customer schema the same
  shortcut gives a wrong answer. Example: on TPC-DS the date keys are Julian day numbers, so
  without `CALENDAR` the model filters a year with `TO_CHAR(DATE '2001-01-01', 'J')`; this
  works only on TPC-DS.
- `summary.needed_in_prompt / needed_tables` is the retrieval recall of the run.
- `usage.input_tokens / cases` is the cost per question.

## 3. How to analyse

1. Read the digest: which runs, which battery (language), which model and settings.
2. Look first at the cases **still failing or still lucky in the newest run** of each
   battery. A case that failed in old runs and passes now is already solved: mention it
   only as evidence of what worked.
3. For a retrieval case (a needed table missing): call `case_details`, then
   `search_ranks` with the question and the missing tables, then `describe_tables` on the
   missing table and on the fact table that references it. Decide in which step it was
   lost (see section 4).
4. For a generation case (all needed tables in the prompt): compare the expected and the
   generated SQL with `case_details`. Decide whether the question is ambiguous, the
   expected SQL is debatable, or the model is wrong.
5. Use `table_hints` before proposing a hint change, so the proposal edits the current text.
6. Compare runs only with the same model: changing the model and a setting together hides
   the effect of the setting. The same holds for the schema and the index: if tables were
   added and `column_values` changed between two runs, their effects cannot be told apart;
   say so, and propose a run that changes only one of them.

## 4. Causes, signals and fixes (cheapest first)

| Cause | Signal | Fix |
|---|---|---|
| Ambiguous question | all needed tables in the prompt; the generated SQL answers another reading (rounding, one row per value vs one row with columns, an id vs a code, an inclusive interval, LEFT vs INNER JOIN, rows with NULL attributes) | Reword the question in **every** battery (all languages), keeping the expected SQL; name what is ambiguous (e.g. "one row for each value of the flag", "without rounding", "the item code") |
| Debatable expected SQL | the generated SQL is a fair answer and the expected one makes an arbitrary choice | Fix the expected SQL (validate it only with EXPLAIN PLAN) or the wording |
| Table not found by the search, named by the question | rank `null` or just above `k_search`; the summary lacks the user's words | Add business words to the hint `description` and 2-4 generic `sample_questions`; reindex with `--force`. Only then consider a larger `k_search`/`candidates` (more tokens) or `text_search` |
| Dimension not named by the question | e.g. `CALENDAR` for "in 2001": similarity cannot find it; it reaches the prompt only by expansion | Check how many tables the fact table references (`describe_tables`): if more than `max_expanded`, the dimension may be cut. The count-first ranking fixed `CALENDAR`; a hint "needed by every question that names a time period" helps the rerank. Raise `max_expanded` only if needed (+tokens) |
| Expanded but dropped by the rerank | in the candidates or expanded, not in the prompt | Hint that says when the table is needed; check `max_tables` |
| Empty expected answer | the expected SQL is an aggregate or a filter with no matching row: the generated SQL is right but returns `0` (often with `NVL`/`COALESCE`) or a slightly different empty result, and the case fails; the filtered value is missing from the `-- Values:` block of the column (`describe_tables`), e.g. `CHANNEL_TV = 'Y'` when the values are only `'N'` | Fix the battery: reword the question (and the expected SQL) to ask about a value that the data has. It is not a fault of the library: do not propose hints or settings |
| Table pushed out by a larger schema | after tables were added to the schema, a needed table has a rank in an older run and `None` in a newer run of the same battery (`case_details`), with the same question and settings; often a dimension that was already near `k_search` | It is a retrieval effect of the larger schema, not of the case. First a hint on the lost table (business words) so it ranks higher; then a larger `k_search`/`candidates` (more tokens). Check with `search_ranks` which tables now come first |
| Wrong value of a code column | all needed tables in the prompt; the query is valid but filters on a literal written differently from the data (`'APPROVED'` for `'Approved'`, `'IN_PROGRESS'` for `'In progress'`), often with 0 rows or fewer rows than expected | If the run had `column_values=False` (the digest shows it for each run; `None` in reports written before it was saved: then check whether the DDL in `describe_tables` has a `-- Values:` block for the column): turn on `column_values` in `[index]` and reindex with the same hints file (`uv run t2sql index --hints <file>`), a general fix for every code column. If the column has more than `max_values` values or is excluded, a hint with its values |
| Missing bridge table | two kept tables, no join between them | `join_paths = true`, `max_hops` |
| Flaky case | passes in some runs and fails in others with the same tables | Model variability: 2-3 cases change between runs; a difference of 1-2 points is not significant (on 100 cases, 97 against 95 with 2 cases lost and none gained is within the noise). Reword if the question is ambiguous; otherwise repeat the runs before acting |
| Dummy query | with a table missing, the model writes `CAST(NULL AS NUMBER)` or a comment instead of saying it cannot answer | Fix the retrieval; a change of the generation prompt is a separate decision |
| Stalled or slow runs | very high `elapsed_s` | `[llm] timeout_s` (default 120 s, then 2 retries) |
| Model limit | the same error with all the tables and a clear question, also with a stronger model | Try a stronger model on those cases (same settings), or few-shot examples |

## 5. Lessons from the TPC-DS work (examples)

- Ranking the referenced tables by similarity alone dropped `CALENDAR` from 33 of 74
  cases: the question names a year, not the calendar. Ranking first by the number of
  candidates that reference a table (a structural signal, no extra tokens) fixed it.
- Each improvement of the other tables pushed `CALENDAR` down: after a change, check the
  tables that the questions never name.
- Business terms in the summaries fixed the questions in business words ("store
  purchase" for `SHOP_RECEIPT_LINES`) without a new search step: they cost only at
  indexing time and a few tokens in the rerank.
- `max_expanded` from 4 to 6 reduced the missing `CALENDAR` from 25 to 6 cases, at +13%
  tokens. Prefer fixes that do not add tables to the prompt.
- Accuracy alone was misleading: 98% with 25 lucky passes. Always look at the lucky
  passes and at `needed_in_prompt`.
- The remaining failures after the retrieval fixes were mostly ambiguous questions.
- On the 14 synthetic HR tables (38 tables in all) the battery went from 21/30 to 30/30
  in three steps: 4 ambiguous cases reworded, then `column_values`, which fixed 4 literals
  written differently from the data (`'APPROVED'` for `'Approved'`) with no hint.
- The same 14 tables pushed 12 needed tables (mostly `CALENDAR`) out of the 8 search hits
  of the sales battery; the foreign keys brought almost all of them back (241/243 needed
  tables in the prompt). When a schema grows, look at the dimensions first.
- With the values in the prompt, the model sees when a filter cannot match (`NVL(..., 0)`
  for a flag value that does not exist): a case with an empty expected answer then fails
  although the SQL is right.

## 6. Priorities

Rank the actions by **impact first, then cost and risk**:

- Impact: the number of cases fixed in the newest runs (a lucky pass counts as a failure),
  counted in every battery; a fix shared by many cases (a hint of a dimension used
  everywhere) comes before a single-case fix.
- Cost: rewording a case or editing a hint (low) < a setting that adds tokens (medium) < a
  code or prompt change (high). Say the token impact of every proposal.
- Risk: a change that may move other tables out of the prompt (a longer summary, a new
  ranking) needs a full run of all the batteries afterwards.
- Propose one change at a time with the command to measure it, on the same model.

Do not propose: executing generated SQL outside `t2sql eval`; benchmarks with small
schemas (they do not represent the customers' schemas); putting sample rows in prompts or
in the index; adding tables to the prompt as the first answer to every miss.

## 7. How to write a proposal

Make each proposal ready to apply:

- **Hint**: the JSON entry for the hints file, e.g.
  `{"CALENDAR": {"description": "...", "sample_questions": ["...", "..."]}}`, then
  `uv run t2sql index --force --hints <file>` with the real path of the hints file.
  Write the hint **in the language of the hints file** (usually English), even when the
  failing battery is in another language: the "Business terms" line of the summary adds
  the Italian words. Keep the sample questions generic (not the failing case word by
  word), or the eval measures a hint written for its own question.
  `--force` rewrites **every** summary with the LLM, so other tables may move too: after a
  reindex run all the batteries, not only the fixed case.
- **Setting**: the `config.toml` lines, e.g. `[retrieval] candidates = 6`.
- **Case wording**: the case id, the battery file and the new question, for each language.
  Write it as a business user would ask it: add only the words that remove the ambiguity
  ("one row for each value of the flag", "without rounding", "counting a return on day 0
  too", "only the lines with a return date"). Never dictate the SQL (no TRUNC, JOIN types,
  date subtraction or column names that the user would not know), and keep it about as
  short as the original: a question that spells out the query no longer tests the
  model. If the ambiguity cannot be removed in plain words, propose to change the expected
  SQL instead.
- **Check**: the command to measure the fix, with the cases file path as written in the
  digest (e.g. `examples/...json`), e.g.
  `uv run t2sql eval <cases file> --only '<id1>|<id2>' --report`, or
  `uv run t2sql -v schema "<question>"` to see the tables added at each step.
