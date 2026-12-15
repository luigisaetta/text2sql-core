# TPC-DS test battery in Italian: effect of three table hints (2026-12-15)

Two runs of the same battery, before and after adding hints to three tables of TPC-DS.
The model, the retrieval settings and the questions are the same; `k_search` stays at 8 on
purpose, to measure the retrieval and not to hide its gaps behind a larger search.

## In short

- **Accuracy went from 80% to 95%** (16/20 → 19/20).
- **Part of the gain is a fix of the battery, not of the retrieval.** One expected query
  was wrong (`stores_by_state`): on the corrected battery the first run would score 17/20
  (85%). The hints account for the other two cases: **85% → 95%**.
- **The hints fixed the retrieval of the dimensions used as filters.** DATE_DIM and
  TIME_DIM, which a question names only through "month", "year" or "hour", now come up
  in the search; the needed tables missing from the 8 hits went from 9 to 5.
- **The questions in Italian are harder than in English for the retrieval, not for the
  generation:** the English battery passed 20/20 before the hints, with 1 needed table
  missing from the search, against 9 in Italian.
- **The model knows TPC-DS.** Several cases pass even without DATE_DIM in the prompt: the
  model filters the date keys as Julian day numbers, a convention of the TPC-DS data
  generator that the prompt does not show.
- **One failure is left, and it is a data anomaly:** `I_CATEGORY_ID` and `I_CATEGORY` are
  not one to one in ITEM (30 pairs for 11 categories). It is left as a trap.

## Test setup

| | |
|---|---|
| Schema | TPC-DS, scale factor 1: 24 tables, about 19.5M rows, 102 FKs (`DISABLE NOVALIDATE`), schema `TPCDS` on Autonomous Database 23ai |
| Cases | `examples/sql_cases_tpcds_ita.json`: 20 questions in Italian, 10 easy and 10 hard (`hard_*`) |
| LLM | `openai.gpt-6.1-sol` (OCI, eu-frankfurt-1) |
| Embeddings | `openai.text-embedding-3-large` |
| Index | table prefix `T2S_TPCDS_`; summaries in English; no relations, no sample rows, no few-shot examples |
| Retrieval | `k_search = 8`, `candidates = 8`, `expand_references = true` with `max_expanded = 4`, rerank to 6 tables |

The data of both runs comes from the terminal output of `t2sql eval` (no `--report`).

## What changed between the two runs

### 1. Hints for three tables

[`examples/hints_tpcds.json`](../examples/hints_tpcds.json), loaded with
`t2sql index --hints examples/hints_tpcds.json`. Only these three tables were summarized
again (15 s); the other 21 were unchanged. Every fact in the hints was checked on the data.

| Table | What the hint says | Why |
|---|---|---|
| DATE_DIM | It is the calendar to join for any filter or grouping by day, week, month (`D_MOY`), quarter (`D_QOY`) or year (`D_YEAR`); every `*_DATE_SK` column references it; use these columns rather than computing the date from the key | The search did not return it: a question names it only through a filter ("in 2001", "each month"), and the embedding of a question captures its topic, not its filters |
| TIME_DIM | One row per second of the day; join it to group by hour (`T_HOUR`), not by the key | Same reason; without it the model grouped by `SS_SOLD_TIME_SK`, one group per second |
| STORE | Slowly changing dimension: 12 rows for 6 stores, several versions of the same `S_STORE_ID`; count stores with `COUNT(DISTINCT S_STORE_ID)` | The number of rows is not the number of stores |

The hints describe the data, not the test cases, as for SH (see [hints-sh.md](hints-sh.md)).

### 2. A fix of the battery

`stores_by_state` expected `COUNT(*)` on STORE, which counts the versions of the stores
(12), not the stores (6). In the first run the model generated
`COUNT(DISTINCT S_STORE_ID)`, the right answer, and the case failed. The expected query is
now `COUNT(DISTINCT s_store_id)`, in both the English and the Italian battery.

Nothing else changed: same model, same retrieval settings, same questions.

## Results

| | Run 1 (no hints) | Run 2 (hints) |
|---|---|---|
| Passed | 16/20 | **19/20** |
| Accuracy | 80% | **95%** |
| Accuracy on the corrected battery | 85% (17/20) | **95%** |
| Needed tables in the prompt | 33/39 | 35/39 |
| Needed tables not in the 8 search hits | 9 | 5 |
| Time | 2m 54s (8.7 s per case) | 2m 46s (8.3 s per case) |
| Tokens | 66,089 (3,304 per case) | 66,838 (3,341 per case) |
| Reasoning tokens | 1,486 | 1,025 |

The hints add almost nothing to the cost: the prompts grow by about 40 tokens per case.

### The cases that changed

| Case | Run 1 | Run 2 | What changed |
|---|---|---|---|
| `stores_by_state` | ✘ the expected query was wrong | ✔ | battery fix (the generated SQL was already right) |
| `hard_monthly_store_sales_2001` | ✘ DATE_DIM missing from the prompt: the model computed the month from the key as a Julian day and returned `'2001-01'` instead of `1` | ✔ DATE_DIM #8 of 8 hits | DATE_DIM hint |
| `hard_store_sales_by_hour` | ✘ TIME_DIM missing from the prompt: the model grouped by the time key, over 1000 rows | ✔ TIME_DIM #4 of 8 hits | TIME_DIM hint |
| `items_by_category` | ✘ | ✘ | unchanged: see below |

### Position of DATE_DIM and TIME_DIM in the search

| Case | Run 1 | Run 2 |
|---|---|---|
| `store_sales_by_year` | not found | #8 |
| `web_sales_quantity_2001` | not found | #6 |
| `hard_monthly_store_sales_2001` | not found | #8 |
| `hard_store_sales_by_hour` (TIME_DIM) | not found | #4 |
| `hard_channel_totals_2001` | not found | not found |
| `hard_top3_web_categories_2000` | not found | not found |
| `hard_best_catalog_item_per_category_2001` | not found | not found |
| `hard_top5_returned_items_2001` | not found | not found |

DATE_DIM is still at the limit: #8 of 8 in two cases, and not found in the four hard cases
that join three or more tables, where the fact tables and ITEM take the first places.
These cases pass anyway: either DATE_DIM reaches the prompt through the foreign keys, or
the model filters the date key as a Julian day without it.

## The failure left

`items_by_category` ("Quanti articoli ci sono in ciascuna categoria di articoli?"): the
model groups by `I_CATEGORY_ID` and `I_CATEGORY`, assuming they are one to one. In the
TPC-DS data they are not: 30 pairs for 11 categories. The model cannot know it from the
DDL; a hint on ITEM would fix it, but the case is kept as a trap for a data anomaly.

## Notes

- **Prior knowledge of the schema.** TPC-DS has been public since 2006, and its DDL and
  queries are widely published. The Julian day filter on the `*_DATE_SK` keys is the
  clearest sign that the model knows the schema: it works because `D_DATE_SK` is the
  Julian day of `D_DATE` in all 73,049 rows, which nothing in the prompt says. The
  results on TPC-DS therefore overrate the generation; the retrieval is less affected.
- **The English battery was not run again** after the fix of `stores_by_state`. In its
  run before the hints the model generated `COUNT(*)`, which matched the old expected
  query; with the new one it may fail unless the STORE hint changes the generated SQL.
- **One run per configuration.** On SH, two runs of the same model differ by up to 3
  cases out of 30 ([eval-summary-2026-12-12.md](eval-summary-2026-12-12.md)): a
  difference of one case between two runs is within the noise.

## Possible next steps

- Run the English battery again with the hints, and both batteries twice.
- An obfuscated copy of the schema (views with neutral table and column names), to
  measure how much of the accuracy comes from the prior knowledge of TPC-DS.
- Harder questions: informal wording, business terms that the schema does not state.
