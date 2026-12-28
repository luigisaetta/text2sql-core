# Hints for the SH sample schema

[`examples/hints_sh.json`](../examples/hints_sh.json) is a hints file for the Oracle SH
(Sales History) sample schema. It describes the conventions of the data that the data
dictionary does not show, so that the model writing the SQL follows them instead of
guessing.

## Why

In the test battery runs without hints, most of the failures not caused by the retrieval
were valid queries with a wrong result, because the model did not know a value or a
convention:

| What the model wrote | What the data says |
|---|---|
| `promo_id IS NULL` or `promo_name = 'NO PROMOTION'` for "no promotion" | the sale has `PROMO_ID 999`, category `'NO PROMOTION'`, name `'NO PROMOTION #'` |
| `channel_class = 'direct'` | the value is `'Direct'` (case sensitive) |
| `affinity_card IS NOT NULL` | `AFFINITY_CARD` is 0 or 1, never NULL |
| `calendar_quarter_desc = '2001-Q4'` | the format is `'2001-04'` |
| `prod_category = 'Foto'` (from an Italian question) | the categories are in English: `'Photo'` |
| a filter on `cust_city` or a `country_id` from memory | the cities are synthetic: the country is `COUNTRY_ID` joined to `COUNTRIES` |

Some of these errors are a value written differently (`'direct'`, `'Foto'`): since then,
`[index] column_values` can read such values from the data
([values of the code columns](advanced-configuration.md#values-of-the-code-columns)).
The others are conventions that no list of values shows (promotion 999, a flag that is
never NULL, the cities): they still need a hint. The SH results in this page were measured
with hints only.

The table comment of PROMOTIONS also suggests an outer join ("without a PK-FK relationship
with the facts table, to show outer join functionality"), which explains the
`promo_id IS NULL` answers: the hint says that every sale has a promotion row.

## What it contains

One entry per table, with a `description` only:

| Table | Hints |
|---|---|
| SALES | revenue and quantity columns, date range, `PROMO_ID 999` = no promotion |
| PROMOTIONS | the `NO PROMOTION` row, no outer join needed, the values of `PROMO_CATEGORY` |
| CHANNELS | the values of `CHANNEL_DESC` and `CHANNEL_CLASS` and how they group |
| PRODUCTS | the values of `PROD_CATEGORY`, in English |
| CUSTOMERS | gender and income level values; the country is `COUNTRY_ID`, not the city |
| COUNTRIES | names in English, the values of region and subregion, no hard-coded ids |
| TIMES | the formats of month and quarter descriptions, day names and numbers |
| SUPPLEMENTARY_DEMOGRAPHICS | only 4,500 customers; `AFFINITY_CARD` and the product columns are 0/1 flags |
| COSTS | needed only for costs, prices and margins, not for revenue |

Every value in the file was checked on the database.

The hints describe the **data**, not the test cases: they do not contain the questions of
the battery nor their SQL, and `sample_questions` is left out on purpose, so that the score
measures what the model does with knowledge of the schema, not with the answers.

## How to load it

The hints are read by `t2sql index` (format: see [Hints](advanced-configuration.md#hints)):

```bash
uv run t2sql index --hints examples/hints_sh.json
```

- Only the tables whose hints changed are indexed again (the hints are part of the
  fingerprint of a table): `--force` is not needed.
- Each indexed table gets a new summary from the LLM of `config.toml`: run it with the
  model you are going to test, as for any index rebuild.
- Pass the same file at every `t2sql index`: a run without `--hints` indexes the tables
  again without their hints.
- To rebuild the whole index with a new model, keeping the hints:

  ```bash
  uv run t2sql index --hints examples/hints_sh.json --force
  ```

## How to check it

`t2sql schema` prints the DDL that the SQL generation receives, with the hints as notes:

```bash
uv run t2sql schema "revenue without promotions in 2001 by region"
```

```text
CREATE TABLE PROMOTIONS (  -- dimension table without a PK-FK relationship ...
  PROMO_ID NUMBER(6) NOT NULL,  -- primary key column
  ...
);
-- Notes:
--   PROMO_ID 999 is the row for 'no promotion': PROMO_CATEGORY = 'NO PROMOTION', ...
```

## How to measure the effect

Run the battery with a report name that says the hints are loaded, to compare it with the
runs without:

```bash
uv run t2sql eval examples/sql_cases_sh_ita.json --report eval-reports/gpt-6.1-sol_ita_k8-ref4-hints_r1.json
```

Keep the file unchanged during a comparison: a change to the hints changes the results, and
the report does not record which hints were loaded.

## Results

First measure, on 2026-12-12: gpt-oss-120b, Italian battery (30 cases: 20 base, 10 hard),
`k_search = 8`, `candidates = 8`, rerank on, references expansion on (`max_expanded = 4`),
index rebuilt with the same model. The only change between the two pairs of runs is
`--hints examples/hints_sh.json`.

| Run | Passed | Base | Hard | Tokens (in / out / reasoning) | Time |
|---|---|---|---|---|---|
| no hints, r1 | 25/30 | 19 | 6 | 97.4k / 20.4k / 15.0k | 152 s |
| no hints, r2 | 27/30 | 19 | 8 | 99.2k / 20.5k / 15.2k | 159 s |
| **hints, r1** | **30/30** | 20 | 10 | 108.1k / 18.8k / 14.0k | 150 s |
| **hints, r2** | **30/30** | 20 | 10 | 106.4k / 19.1k / 14.1k | 144 s |

No retries in any run; the retrieval is the same (73 of the 74 needed tables in the prompt).

The reports (in `eval-reports/`, not committed) are `gpt-oss-120b_ita_k8-ref4_r1.json` and
`_r2.json` without hints, `gpt-oss-120b_ita_k8-ref4-hints_r1.json` and `_r2.json` with hints.

### The cases that changed

| Case | No hints (r1, r2) | Hints (r1, r2) | What the SQL with hints does |
|---|---|---|---|
| affinity_card_by_education | ✘ ✘ | ✔ ✔ | `affinity_card = 1` |
| hard_promo_vs_no_promo_by_region_2001 | ✘ ✘ | ✔ ✔ | `PROMO_ID = 999` / `PROMO_ID <> 999` |
| hard_direct_share_by_region_2001 | ✘ ✘ | ✔ ✔ | `channel_class = 'Direct'` |
| hard_photo_western_europe_h2_2001 | ✘ ✔ | ✔ ✔ | `PROD_CATEGORY = 'Photo'` |
| hard_affinity_card_spend_2000 | ✘ ✔ | ✔ ✔ | `affinity_card = 1` (it was `IS NOT NULL`) |

The three cases that failed in both runs without hints were exactly the conventions of the
table in *Why* (promotion 999, `'Direct'`, the 0/1 flag): with the notes in the DDL the model
uses the right value every time. The cases that failed only once (the Italian `'Foto'`, the
affinity spend) became stable too.

### Cost

- **Input tokens +9%** (about 98k to 107k per run): the notes are part of the DDL of every
  prompt that contains the table.
- **Output and reasoning tokens −7%**: with the values written in the schema the model
  reasons less about them.
- Total tokens +6%, time about the same (−5%, within the normal variation).

### How far the result goes

- One model, two runs per side, one small public schema, questions in Italian only.
- 30/30 saturates the battery: it shows that the remaining errors are gone, not how much
  margin is left.
- The hints were written after reading the failures of the runs without hints. They describe
  the data (every value was checked on the database) and contain no question nor SQL of the
  battery, but they cover exactly the conventions that the battery exercises: on new questions
  the gain is expected to be smaller.
- For comparison, gpt-6.1-sol without hints, same settings, scored 29/30 twice, failing only
  the promotion case. The hints close the gap between the two models on this battery; the
  same runs with hints on the other models are still to be done.
