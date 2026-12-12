# SQL test battery: results

Results of `t2sql eval` on the Oracle SH sample schema with different LLMs. The raw output
of each run is in [`eval-runs/`](eval-runs/).

## Test setup

Common to all the runs:

- **Schema:** Oracle SH (9 tables) on Autonomous Database 23ai.
- **Cases:** `examples/sql_cases_sh_ita.json`, 30 questions in Italian: 20 base cases and
  10 hard ones (`hard_*`: informal wording, joins of up to 6 tables, rankings per group,
  anti-joins).
- **Embeddings:** `openai.text-embedding-3-large` (OCI Generative AI, Frankfurt), unchanged.
- **LLM:** the same model for the table summaries (the index is rebuilt for each model),
  the rerank and the generation.
- **Retrieval:** `k_search = 8`, `candidates = 8`, `rerank = true`, `max_tables = 6`,
  `join_paths = true`, `text_search = false`.
- **Generation:** `max_attempts = 3`; no few-shot examples loaded.
- **Index:** no table hints, no logical relations, no sample rows.

## Results

| Run | Date | LLM | Passed | Accuracy | Base cases | Hard cases | Raw output |
|---|---|---|---|---|---|---|---|
| 1 | 2026-12-12 | `openai.gpt-oss-120b` | 25/30 | 83% | 18/20 | 7/10 | [txt](eval-runs/2026-12-12-gpt-oss-120b-ita.txt) |
| 2 | 2026-12-12 | `openai.gpt-6.1-sol` | 28/30 | 93% | 20/20 | 8/10 | [txt](eval-runs/2026-12-12-gpt-6.1-sol-ita.txt) |

## Comparison

| | gpt-oss-120b | gpt-6.1-sol |
|---|---|---|
| Passed | 25/30 (83%) | **28/30 (93%)** |
| Base cases | 18/20 | **20/20** |
| Hard cases | 7/10 | **8/10** |
| Failed cases | 5 | 2 |
| Failures on data values or Oracle semantics | 4 | 1 |
| Failures from a table missing in the search | 1 | 1 |
| LLM calls | 60 (no retry) | 61 (1 retry) |
| Tokens in total | 106,726 | **72,055** |
| of which reasoning | 18,173 | **1,254** |
| Tokens per case | 3,557 | **2,401** |
| Time in total | **2m 35s** | 3m 10s |
| Time per case | **5.2 s** | 6.3 s |
| Needed tables in the prompt | 71/74 | 70/74 |
| Needed tables not in the 8 hits | 2 | 3 |

### Outcome per case (failed by at least one model)

| Case | gpt-oss-120b | gpt-6.1-sol |
|---|---|---|
| `avg_credit_limit_by_income` | ✘ | ✔ |
| `affinity_card_by_education` | ✘ | ✔ |
| `hard_promo_vs_no_promo_by_region_2001` | ✘ | ✘ |
| `hard_photo_western_europe_h2_2001` | ✘ | ✔ |
| `hard_young_italian_women_photo` | ✔ | ✘ |
| `hard_direct_share_by_region_2001` | ✘ | ✔ |

The other 24 cases pass with both models.

## Analysis

### Failures of gpt-oss-120b

| Case | Cause | Kind |
|---|---|---|
| `avg_credit_limit_by_income` | Added `TRIM(cust_income_level) <> ''`: in Oracle `''` is NULL, so the condition is never true and the query returns 0 rows | Oracle semantics |
| `affinity_card_by_education` | `affinity_card IS NOT NULL` instead of `= 1`: also counts the customers without the card (value 0) | Data meaning (0/1 flag) |
| `hard_promo_vs_no_promo_by_region_2001` | "No promotion" read as `promo_id IS NULL` with a `LEFT JOIN`; in SH it is the promotion 999, category `NO PROMOTION`. The rerank also dropped PROMOTIONS from the prompt, although it was hit #1 | Data meaning + rerank |
| `hard_photo_western_europe_h2_2001` | COUNTRIES was not in the 8 hits, so the model filtered `cust_state_province` with country names: 0 rows | Retrieval (`k_search = 8`) |
| `hard_direct_share_by_region_2001` | `channel_class = 'direct'` instead of `'Direct'`: values are case sensitive, so the share is NULL | Data values |

### Failures of gpt-6.1-sol

| Case | Cause | Kind |
|---|---|---|
| `hard_promo_vs_no_promo_by_region_2001` | Close: it guessed the "NO PROMOTION" convention, but compared `UPPER(TRIM(promo_name)) = 'NO PROMOTION'`, while the name is `NO PROMOTION #` (the category is `NO PROMOTION`) | Data values |
| `hard_young_italian_women_photo` | COUNTRIES was not in the 8 hits. The model said so in a comment ("the country cannot be identified by name in the given schema") and returned the total per `country_id`: 11 rows instead of 1. One retry | Retrieval (`k_search = 8`) |

### Observations

- **No syntax errors.** With both models every failure is about meaning: Oracle semantics,
  data values and codes, missing tables. Validation with `EXPLAIN PLAN` cannot catch them;
  only the test battery, which executes the queries, does.
- **gpt-6.1-sol knows Oracle and the data conventions better.** The 4 failures of
  gpt-oss-120b on `''` = NULL, the 0/1 flag and the value case do not happen with
  gpt-6.1-sol.
- **The data conventions are the main open problem.** The only case failed by both,
  `hard_promo_vs_no_promo_by_region_2001`, depends on a convention that is not in the DDL
  (promotion 999, category `NO PROMOTION`). The same holds for `affinity_card` (0/1) and
  `'Direct'` with gpt-oss-120b: table hints (`--hints`) or column comments with the value
  domains should fix them.
- **`k_search = 8` is lower than the number of SH tables (9).** So the search can leave out
  a needed table (COUNTRIES or TIMES in these runs). Each model lost one case
  for this reason, and not the same one: it is a limit of the setting more than of the
  model. With the default (`k_search = 15`) every SH table is always found, and the
  retrieval is not tested any more: on a schema this small only a lower `k_search` measures
  it.
- **With a missing table the models behave differently.** gpt-oss-120b invented a filter
  (country names on `cust_state_province`); gpt-6.1-sol stated the limit in a comment and
  answered something else. The second is more honest, but the result is wrong for the user
  in both cases.
- **The rerank can drop a needed table.** In run 1 gpt-oss-120b dropped PROMOTIONS, hit #1.
  The model still wrote a query on it (the table exists, so `EXPLAIN PLAN` accepts it), but
  without its columns in the prompt.
- **Cost and time.** gpt-6.1-sol uses a third fewer tokens (72k vs 107k), almost all the
  difference in the reasoning (1.3k vs 18k), but it is about 20% slower per case.

### Suggested next runs

1. The same two models with `k_search = 15`, to separate the generation from the retrieval.
2. A hints file with the SH conventions (promotion 999, `affinity_card`, channel classes),
   to measure how much the hints fix the data-value failures.
3. The English cases (`examples/sql_cases_sh.json`), to see the effect of the language.
