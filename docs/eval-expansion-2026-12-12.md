# SQL test battery: effect of the referenced tables expansion

Runs of 2026-12-12 with `expand_references = true` (`max_expanded = 4`), compared with the
runs of the same day without it ([eval-summary-2026-12-12.md](eval-summary-2026-12-12.md)).
Two models, two runs each per configuration. Data from the reports of `t2sql eval --report`:
`eval-reports/<model>_ita_k8_r<N>.json` (without) and `<model>_ita_k8-ref4_r<N>.json` (with).

## In short

- **gpt-6.1-sol goes from 27/30 to 29/30 in both runs.** The two cases that failed for the
  missing COUNTRIES now pass, and no retry is needed any more.
- **gpt-oss-120b improves less: from 25.5 to 26.0 on average.** It also recovers the
  COUNTRIES cases (3 of 4), but its errors on data values remain.
- **The needed tables now reach the rerank.** COUNTRIES, never in the 8 search hits for
  those questions, is added to the candidates and chosen by the rerank.
- **Cost:** for gpt-6.1-sol tokens and time go down (no more retries); for gpt-oss-120b the
  input tokens grow by about 15%, because its rerank keeps more tables.
- The only case still failed by both models is `hard_promo_vs_no_promo_by_region_2001`:
  a data convention, not a retrieval problem.

## Test setup

The same as the runs without expansion: Oracle SH (9 tables), 30 Italian cases
(`examples/sql_cases_sh_ita.json`), `openai.text-embedding-3-large`, `k_search = 8`,
`candidates = 8`, rerank to 6 tables, join paths on, `max_attempts = 3`, no few-shot
examples, no hints, index rebuilt with each LLM. The only change:
`expand_references = true`, `max_expanded = 4`.

On SH the expansion can add at most one table to the 8 candidates (the schema has 9), so
these runs measure the effect on accuracy more than the cost on a large schema.

## Results

### Accuracy

| Model | Expansion | r1 | r2 | Average | Base cases | Hard cases |
|---|---|---|---|---|---|---|
| gpt-6.1-sol | off | 27/30 | 27/30 | 27.0 (90.0%) | 20, 20 | 7, 7 |
| gpt-6.1-sol | **on** | **29/30** | **29/30** | **29.0 (96.7%)** | 20, 20 | 9, 9 |
| gpt-oss-120b | off | 27/30 | 24/30 | 25.5 (85.0%) | 20, 19 | 7, 5 |
| gpt-oss-120b | **on** | 25/30 | 27/30 | 26.0 (86.7%) | 19, 19 | 6, 8 |

### Cost and time (average of the two runs)

| Model | Expansion | Tokens per run | Input | Reasoning | Retries | Tables in the prompt per case | Time per case |
|---|---|---|---|---|---|---|---|
| gpt-6.1-sol | off | 76,579 | 69,442 | 2,355 | 2 | 2.35 | 7.4 s |
| gpt-6.1-sol | on | **73,693** | 68,493 | 779 | **0** | 2.33 | **6.0 s** |
| gpt-oss-120b | off | 108,648 | 85,699 | 17,775 | 0.5 | 2.57 | 6.7 s |
| gpt-oss-120b | on | 118,735 | 98,289 | 15,119 | 0 | 3.09 | 5.2 s |

Times depend also on the load of the service: they are indicative.

### Outcome per case

The cases failed at least once in these 8 runs; the other 23 always pass.

| Case | sol off r1 | sol off r2 | sol on r1 | sol on r2 | oss off r1 | oss off r2 | oss on r1 | oss on r2 |
|---|---|---|---|---|---|---|---|---|
| `hard_photo_western_europe_h2_2001` | ✘ | ✘ | **✔** | **✔** | ✘ | ✘ | ✘ | **✔** |
| `hard_young_italian_women_photo` | ✘ | ✘ | **✔** | **✔** | ✔ | ✘ | ✔ | ✔ |
| `hard_top3_german_cities_electronics_2000` | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ | ✔ | ✔ |
| `hard_promo_vs_no_promo_by_region_2001` | ✘ | ✘ | ✘ | ✘ | ✘ | ✘ | ✘ | ✘ |
| `hard_direct_share_by_region_2001` | ✔ | ✔ | ✔ | ✔ | ✘ | ✘ | ✘ | ✘ |
| `affinity_card_by_education` | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ | ✘ | ✘ |
| `hard_affinity_card_spend_2000` | ✔ | ✔ | ✔ | ✔ | ✔ | ✔ | ✘ | ✔ |

## Analysis

### The cases of the missing table are fixed

Without the expansion the three cases that need COUNTRIES failed 8 times out of 12 (two
models, two runs, three cases); with the expansion they fail once out of 12. The search
ranks are the same as before (COUNTRIES is still not in the 8 hits: the expansion acts
after the search), but CUSTOMERS references COUNTRIES, so COUNTRIES becomes a candidate and
the rerank chooses it.

The only failure left among them is a different error:
`hard_photo_western_europe_h2_2001` of gpt-oss-120b r1 has all the needed tables in the
prompt, but filters `prod_category = 'Foto'`: it translated the value of the Italian
question, while the category is `Photo`.

For gpt-6.1-sol the expansion also removes the retries: without it, the two COUNTRIES cases
needed a second attempt each.

### The remaining failures are data values and conventions

| Failure | gpt-6.1-sol (on) | gpt-oss-120b (on) |
|---|---|---|
| "No promotion" is the promotion 999 (`NO PROMOTION`) | 2 of 2 | 2 of 2 |
| `channel_class = 'direct'` instead of `'Direct'` | 0 | 2 of 2 |
| `affinity_card IS NOT NULL` instead of `= 1` | 0 | 3 of 4 (two cases) |
| Category value translated (`'Foto'`) | 0 | 1 |

None of them depends on the retrieval: the right tables are in the prompt. In the promotion
case gpt-oss-120b also drops PROMOTIONS in the rerank, and computes the two totals with
`promo_id` NULL or 0, values that do not exist. These failures need the data conventions in
the context (table hints with the value domains), not more tables.

### Cost

- **gpt-6.1-sol:** the rerank keeps the same number of tables (2.33 per case), the input
  tokens are about the same, and without retries the total goes down by about 4% and the
  time by almost 20%.
- **gpt-oss-120b:** its rerank keeps more tables with the expansion (3.09 per case instead
  of 2.57), also some not needed (TIMES where a date range is enough, once COSTS). The
  generation prompt is larger and the input tokens grow by about 15%. The cap still holds:
  never more than `max_tables` tables.
- The extra line in the rerank prompt (one table here) is a small part of these totals; on
  a large schema the cost of the expansion is at most `max_expanded` lines per question.

## Conclusions

- The expansion fixes the failures caused by a lookup table that the search misses, with
  both models: it is worth keeping on by default.
- With gpt-6.1-sol it brings the battery to 29/30 with lower cost; the last failure is a
  data convention.
- With gpt-oss-120b the gain is smaller, because most of its failures are on data values;
  its rerank is also less selective, so the expansion costs it more tokens.
