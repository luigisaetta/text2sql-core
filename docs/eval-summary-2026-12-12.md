# SQL test battery: summary of the runs of 2026-12-12

Four LLMs on OCI Generative AI, two runs each, on the same 30 cases. The data comes from the
reports of `t2sql eval --report` (`eval-reports/<model>_ita_k8_r<N>.json`).
The effect of `expand_references`, added afterwards, is in
[eval-expansion-2026-12-12.md](eval-expansion-2026-12-12.md).

## In short

- **The four models are close.** gpt-6.1-terra has the best average (27.5/30), gpt-6.1-sol
  and gpt-6.3-astra follow (27.0/30), gpt-oss-120b is last (25.5/30).
- **The difference between two runs of the same model is larger than between models.**
  gpt-oss-120b goes from 27 to 24, gpt-6.3-astra from 26 to 28: one run per model is not
  enough to rank them.
- **Most failures are not about the model.** 16 of the 26 failures come from one table,
  COUNTRIES, that the search does not return with `k_search = 8` (SH has 9 tables).
- **The rest are data conventions the DDL does not show:** the promotion 999
  `NO PROMOTION`, the 0/1 flag `affinity_card`, the value `'Direct'`, the format
  `2001-04` of the quarters.
- **No query was rejected by the validation in the end.** Every failure is a valid query
  with a wrong meaning: only the test battery, which executes the queries, finds them.

## Test setup

| | |
|---|---|
| Schema | Oracle SH (9 tables), Autonomous Database 23ai |
| Cases | `examples/sql_cases_sh_ita.json`: 30 questions in Italian, 20 base and 10 hard (`hard_*`) |
| LLMs | `openai.gpt-6.1-sol`, `openai.gpt-6.1-terra`, `openai.gpt-6.3-astra`, `openai.gpt-oss-120b` (OCI, eu-frankfurt-1) |
| Index | rebuilt with each LLM (table summaries); no hints, no relations, no sample rows |
| Embeddings | `openai.text-embedding-3-large`, the same for every run |
| Retrieval | `k_search = 8`, `candidates = 8`, rerank to `max_tables = 6`, join paths on, no keyword search |
| Generation | `max_attempts = 3`, no few-shot examples, temperature not sent, `max_output_tokens = 8192` |
| Runs | 2 per model (`r1`, `r2`), 8 in total |

## Results

### Accuracy

| Model | r1 | r2 | Average | Base cases (r1, r2) | Hard cases (r1, r2) |
|---|---|---|---|---|---|
| gpt-6.1-terra | 27/30 | 28/30 | **27.5 (91.7%)** | 20, 20 | 7, 8 |
| gpt-6.1-sol | 27/30 | 27/30 | 27.0 (90.0%) | 20, 20 | 7, 7 |
| gpt-6.3-astra | 26/30 | 28/30 | 27.0 (90.0%) | 19, 20 | 7, 8 |
| gpt-oss-120b | 27/30 | 24/30 | 25.5 (85.0%) | 20, 19 | 7, 5 |

Without the two cases that no model can answer for the missing COUNTRIES (see below), on 28
cases:

| Model | r1 | r2 |
|---|---|---|
| gpt-6.1-terra | 27/28 | **28/28** |
| gpt-6.1-sol | 27/28 | 27/28 |
| gpt-6.3-astra | 26/28 | **28/28** |
| gpt-oss-120b | 26/28 | 24/28 |

### Cost and time (average of the two runs)

| Model | Tokens per run | Reasoning tokens | LLM calls | Retries | Time per case |
|---|---|---|---|---|---|
| gpt-6.3-astra | **74,465** | **433** | 62 | 2 | **6.7 s** |
| gpt-6.1-sol | 76,579 | 2,355 | 62 | 2 | 7.4 s |
| gpt-6.1-terra | 82,894 | 4,501 | 71.5 | 11.5 | 8.0 s |
| gpt-oss-120b | 108,648 | 17,775 | 60.5 | 0.5 | 6.7 s |

A case makes 2 LLM calls (rerank and generation) plus one for each retry.

### Outcome per case

The 7 cases failed at least once; the other 23 pass in all 8 runs.

| Case | sol r1 | sol r2 | terra r1 | terra r2 | astra r1 | astra r2 | oss r1 | oss r2 |
|---|---|---|---|---|---|---|---|---|
| `hard_photo_western_europe_h2_2001` | ✘ | ✘ | ✘ | ✘ | ✘ | ✘ | ✘ | ✘ |
| `hard_young_italian_women_photo` | ✘ | ✘ | ✘ | ✘ | ✘ | ✘ | ✔ | ✘ |
| `hard_promo_vs_no_promo_by_region_2001` | ✘ | ✘ | ✘ | ✔ | ✘ | ✔ | ✘ | ✘ |
| `hard_direct_share_by_region_2001` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ | ✘ |
| `hard_top3_german_cities_electronics_2000` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ |
| `monthly_sales_q4_2001` | ✔ | ✔ | ✔ | ✔ | ✘ | ✔ | ✔ | ✔ |
| `affinity_card_by_education` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ |

## Analysis

### Causes of the 26 failures

| Cause | Failures | Cases |
|---|---|---|
| COUNTRIES not in the 8 hits of the search | 16 | `hard_photo_western_europe_h2_2001` (8), `hard_young_italian_women_photo` (7), `hard_top3_german_cities_electronics_2000` (1) |
| Convention "no promotion" = promotion 999 | 6 | `hard_promo_vs_no_promo_by_region_2001` |
| Data values: `'direct'` instead of `'Direct'`, `affinity_card IS NOT NULL` instead of `= 1` | 3 | `hard_direct_share_by_region_2001` (2), `affinity_card_by_education` (1) |
| Invented value format: `'2001-Q4'` instead of `'2001-04'` | 1 | `monthly_sales_q4_2001` |

### The missing table: COUNTRIES

For the questions on "Western Europe" and "Italy" the vector search never returns COUNTRIES
among its 8 hits, in any run. Without it the prompt has `CUSTOMERS.COUNTRY_ID` but not the
names and regions of the countries. Each model reacts in its own way:

| Model | What it does without COUNTRIES |
|---|---|
| gpt-6.1-sol | States the limit in a SQL comment and returns totals per `country_id`; once it returns a single row with an error message as text. Once it filters `country_id = 52780`, from memory |
| gpt-6.1-terra | Like gpt-6.1-sol: states the limit, groups per `country_id`, once returns an error message as text, once filters `country_id = 52780` |
| gpt-6.3-astra | Builds the filter from lists of city names it makes up (Paris, Berlin, Roma, Milano, ...) |
| gpt-oss-120b | Uses a wrong column (`cust_state_province = 'Italy'`), an ISO code (`country_id = 276` for Germany) or no geographic filter at all |

Checked on the database:

- `52780` is **Ireland** in SH (Italy is `52770`), and `276` is not an SH id (Germany is
  `52776`).
- The cities of SH are synthetic: the Italian customers live in cities with Dutch names, and
  Amsterdam and Rotterdam belong to Italy. So a filter on real city names selects other
  countries, or none.

The answers that state the limit are the most honest, but they are still wrong for the
user. The query that returns an error message as text is a valid query: an application
would show the message as if it were data. The invented filters (ids from memory, city
names) are the worst case: the result looks right.

With `k_search = 15` (more than the 9 tables) these cases measure the generation and not the
search, as for the other 28 cases. On a schema this small a lower `k_search` is what tests
the retrieval at all.

### Data conventions

`hard_promo_vs_no_promo_by_region_2001` passes only twice (gpt-6.1-terra r2, gpt-6.3-astra
r2), both times with `promo_id = 999`, the SH convention for "no promotion". The other runs
compare the name with `'NO PROMOTION'`, while the name is `'NO PROMOTION #'` (the category
is `'NO PROMOTION'`); gpt-oss-120b also drops PROMOTIONS in the rerank. The same model gets
it right in one run and wrong in the next: the convention is not in the DDL, the model
guesses it.

`'Direct'`, `affinity_card = 1` and `2001-04` are the same kind of problem: values that the
model cannot see. gpt-oss-120b misses them more often; gpt-6.3-astra invents a common
format (`2001-Q4`) once. Table hints with the value domains (`--hints`) are the expected
fix.

### Stability

- gpt-6.1-sol is the most stable: the same 3 failures in both runs.
- gpt-6.3-astra and gpt-6.1-terra change by 1 or 2 cases between runs (the promotion case,
  the quarter format).
- gpt-oss-120b changes the most: from 3 to 6 failures, with new errors on data values
  (`affinity_card`) and on the missing table.

### Cost and retries

- gpt-6.3-astra is the cheapest and fastest, with almost no reasoning (about 430 tokens per
  run).
- gpt-oss-120b uses about 40% more tokens than the others, mostly reasoning (about 18k per
  run), without better results.
- gpt-6.1-terra retries 10 to 13 times per run, even on simple base cases
  (`quantity_by_channel_2001`, `top5_products_2000`), and the retried cases then pass. The
  report keeps the number of attempts but not the errors of the failed ones: the cause is
  visible only in the log (`t2sql -v eval`).

## Conclusions

- On SH, with these settings, the four models are within 2 cases of each other on average:
  the choice depends more on cost, time and stability than on accuracy.
- The largest gain is not in the model but in the context: the missing table (search
  settings) and the data conventions (hints) explain 25 of the 26 failures.
- Two runs per model are the minimum to compare models: one run can change the ranking.
