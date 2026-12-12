# SQL test battery: gpt-6.3-astra

> **Note.** `openai.gpt-6.3-astra` is available on OCI Generative AI from today,
> 2026-12-12. These results come from a single run and must be investigated further
> before drawing conclusions.

Same test setup as [eval-results.md](eval-results.md): Oracle SH, 30 Italian cases
(`examples/sql_cases_sh_ita.json`), `openai.text-embedding-3-large`, `k_search = 8`,
`candidates = 8`, rerank to 6 tables, `max_attempts = 3`, no few-shot examples, no hints.
The model was used for the table summaries (index rebuilt with it, as in every run), the
rerank and the generation. Raw output:
[`eval-runs/2026-12-12-gpt-6.3-astra-ita.txt`](eval-runs/2026-12-12-gpt-6.3-astra-ita.txt).

## Results

| | gpt-oss-120b | gpt-6.1-sol | gpt-6.3-astra |
|---|---|---|---|
| Passed | 25/30 (83%) | **28/30 (93%)** | 27/30 (90%) |
| Base cases | 18/20 | **20/20** | 19/20 |
| Hard cases | 7/10 | 8/10 | 8/10 |
| Failed cases | 5 | **2** | 3 |
| LLM calls | 60 (no retry) | 61 (1 retry) | 62 (2 retries) |
| Tokens in total | 106,726 | **72,055** | 77,700 |
| of which reasoning | 18,173 | 1,254 | **368** |
| Tokens per case | 3,557 | **2,401** | 2,590 |
| Time per case | **5.2 s** | 6.3 s | 6.7 s |
| Needed tables in the prompt | 71/74 | 70/74 | **72/74** |
| Needed tables not in the 8 hits | 2 | 3 | 2 |

### Outcome per case (failed by at least one model)

| Case | gpt-oss-120b | gpt-6.1-sol | gpt-6.3-astra |
|---|---|---|---|
| `monthly_sales_q4_2001` | ✔ | ✔ | ✘ |
| `avg_credit_limit_by_income` | ✘ | ✔ | ✔ |
| `affinity_card_by_education` | ✘ | ✔ | ✔ |
| `hard_promo_vs_no_promo_by_region_2001` | ✘ | ✘ | ✔ |
| `hard_photo_western_europe_h2_2001` | ✘ | ✔ | ✘ |
| `hard_young_italian_women_photo` | ✔ | ✘ | ✘ |
| `hard_direct_share_by_region_2001` | ✘ | ✔ | ✔ |

## Why the result is surprising

The newest model scores below gpt-6.1-sol, and it is the only one that fails a base case.
It also is the only one that passes `hard_promo_vs_no_promo_by_region_2001`, failed by both
the other models. Its failures are of a different kind: it **invents data values** instead
of stating that it does not know them.

## Analysis

### Failed cases

| Case | Cause | Kind |
|---|---|---|
| `monthly_sales_q4_2001` | Filtered `calendar_quarter_desc = '2001-Q4'`: the real format is `2001-04`, so the query returns 0 rows. A base case, passed by both the other models | Invented value format |
| `hard_photo_western_europe_h2_2001` | COUNTRIES was not in the 8 hits. The model found the Western European countries through a list of city names it made up (Paris, Berlin, Amsterdam, ...) on `cust_city`. One retry | Retrieval + invented values |
| `hard_young_italian_women_photo` | COUNTRIES was not in the 8 hits. The model found Italy through a list of Italian city names (Milano, Roma, ...): none is in SH, so the total is 0 (`NVL`). One retry | Retrieval + invented values |

### What the invented city lists really select

The cities of SH are synthetic and do not match the countries. Checked on the database:

- None of the Italian city names in the generated query (`MILANO`, `ROMA`, `TORINO`,
  `NAPOLI`, `FIRENZE`, `BOLOGNA`) exists in SH. The Italian customers live in cities with
  Dutch names (Helmond, Asten, Bergen op Zoom, ...).
- The Western European list matches Paris, Lyon, Marseille (France), Berlin, Hamburg
  (Germany) and Amsterdam, Rotterdam, which in SH belong to **Italy**. So the query covers
  France, Germany and Italy, while the subregion Western Europe in SH also includes Denmark,
  Spain, the United Kingdom and Turkey.

The generated queries are valid and plausible to a reader, but their filters depend on
values the model never saw: an error that is hard to notice without the test battery.

### Observations

- **Invented values instead of a stated limit.** With COUNTRIES missing, gpt-6.1-sol wrote
  in a comment that the country could not be identified and returned the total per
  `country_id`. gpt-6.3-astra builds a filter from general knowledge (city names), which
  gives a result that looks right. The same pattern explains `'2001-Q4'`: a common format,
  but not the one of this database.
- **Very little reasoning.** 368 reasoning tokens in 62 calls, against 1,254 for
  gpt-6.1-sol and 18,173 for gpt-oss-120b. The library does not set a reasoning effort, so
  the model default is used: a higher effort could change the results.
- **Retrieval is not the difference.** gpt-6.3-astra had the most needed tables in the
  prompt (72/74). Two of its failures still come from COUNTRIES missing in the 8 hits
  (`k_search = 8` on 9 tables); the third is a generation error with all the tables in the
  prompt.
- **Data conventions.** It is the only model that read "no promotion" as the promotion
  category `NO PROMOTION`, and like gpt-6.1-sol it handles `affinity_card = 1` and `'Direct'`.
- **Single run.** The differences between gpt-6.1-sol and gpt-6.3-astra are 1 case out of
  30, within what a repeated run of the same model could change.

### To investigate

- Repeat the run to see how stable the result is.
- Test a higher reasoning effort.
- Test with `k_search = 15` (every SH table in the search), to separate the invented values
  from the missing tables.
