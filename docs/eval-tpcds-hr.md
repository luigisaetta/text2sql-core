# TPC-DS with synthetic HR tables: step by step evaluation

The TPC-DS schema with business names has 14 synthetic HR tables more (24 → 38 tables, see
[benchmarks/tpcds_hr](../benchmarks/tpcds_hr/README.md)), and a battery of 30 cases on them
([`sql_cases_tpcds_hr_ita.json`](../examples/sql_cases_tpcds_hr_ita.json), the same in
English in [`sql_cases_tpcds_hr.json`](../examples/sql_cases_tpcds_hr.json)). This document
records the runs one step at a time: what was run, what failed and why, what changes
before the next step.

## Steps

| Step | Date | Change | Battery | Passed | Accuracy |
|---|---|---|---|---:|---:|
| [1](#step-1-first-run) | 2026-12-28 | First run, HR tables just indexed | Italian | 21/30 | 70% |
| [2](#step-2-the-battery-fixed) | 2026-12-28 | The 4 battery cases fixed ([action](#action-after-step-1-the-4-battery-cases-fixed)) | Italian | 26/30 | 86.7% |
| [3](#step-3-values-of-the-code-columns) | 2026-12-28 | Values of the code columns in the index ([action](#action-after-step-2-the-values-of-the-code-columns)) | Italian | 30/30 | 100% |

---

## Step 1: first run

**Setup.**
- Model `openai.gpt-6.2-sol` (OCI), embeddings `openai.text-embedding-3-large`.
- Retrieval with the usual settings: `k_search` 8, rerank on, FK expansion and join paths
  on, at most 10 tables, no keyword search.
- The schema TPCDS was indexed with its 38 tables and `hints_tpcds_biz.json`, which has
  hints for `STAFF_ASSIGNMENTS`, `MONTHLY_PAYROLL`, `ORG_UNITS` and `STAFF_MEMBERS`.
  Indexed without `--samples`.
- Report: `eval-reports/20261228-162245-openai.gpt-6.2-sol-sql_cases_tpcds_hr_ita.json`.
- 181 s for 30 cases, 60 LLM calls, 106k input tokens. One attempt per case: every
  generated query was valid at the first try.

**Result: 21/30 (70%).**

| Group | Passed |
|---|---:|
| `easy_*` | 9/10 |
| `medium_*` | 6/10 |
| `hard_*` | 5/8 |
| `expert_*` | 1/2 |

### In short

- **The retrieval is perfect: 55 of 55 needed tables reached the prompt.** No failure comes
  from a missing table. `CALENDAR` was not among the 8 search hits in 6 cases (it is named
  only through "2001", "December"), but the FK expansion added it every time through
  `PAY_DATE_KEY` and `START_DATE_KEY`: the declared foreign keys do their job.
- **The 14 new tables did not confuse the retrieval**: no sales table entered the prompt of an
  HR-only question, and the cross-domain questions got both sides (`SHOP_RECEIPT_LINES` and
  `STAFF_ASSIGNMENTS`). The only table not needed was `CONTACT_CENTERS`, in two shop
  questions, brought by its foreign key from `STAFF_ASSIGNMENTS`: harmless.
- **The model handles the hard structures**: self join for the line managers, `CONNECT BY`
  on the org tree, the assignment valid on a date, `LAG` for the previous salary, rates
  defined in the question.
- **The 9 failures have two causes, and none is a wrong query structure.** Each one was
  checked by running the expected and the generated query (read-only):
  - **5 cases (model): the values of the text columns are unknown.** The model wrote
    `'APPROVED'`, `'PROMOTION'`, `'FILLED'`, `'ANNUAL_REVIEW'`, `'PASSED'`/`'IN_PROGRESS'`
    where the data has `'Approved'`, `'Promotion'`, `'Filled'`, `'Annual review'`,
    `'Passed'`/`'In progress'`. With only the literal corrected, all five give the expected
    result. The summaries in the index say so themselves: *"The DDL does not define the
    status values"*. The only case with a quoted value in the question (`Internal`,
    `Hired`, `hard_internal_fill_share_by_year`) passed.
  - **4 cases (battery): the question allows another right answer.** Two ask for the
    "shop name" of a shop with several versions; one does not say how to show the month;
    one does not say whether to list a department with no staff.

### The failed cases

| Case | Cause | What happened |
|---|---|---|
| `easy_approved_absence_days_by_type_2001` | value | `STATUS = 'APPROVED'` instead of `'Approved'`: 0 rows |
| `medium_promotion_salary_by_year` | value | `CHANGE_REASON = 'PROMOTION'` instead of `'Promotion'`: 0 rows |
| `medium_days_to_fill_by_year` | value | `STATUS = 'FILLED'` instead of `'Filled'`: 0 rows |
| `expert_raise_by_previous_rating_2002` | value | `CHANGE_REASON = 'ANNUAL_REVIEW'` instead of `'Annual review'`: 0 rows. The `LAG` on the salary history was right |
| `hard_course_pass_rate_by_category_2002` | value | `'PASSED'` and `'IN_PROGRESS'`: every share is 0, and the `In progress` rows are not excluded |
| `medium_current_staff_per_shop` | battery | Same counts, other names: see below |
| `hard_shop_sales_per_staff_2001` | battery | Same ratios, other names: see below |
| `medium_sickness_days_by_month_2000` | battery | Same sums, but the month is a date (`2000-01-01`) instead of a number (1-12) |
| `hard_current_staff_by_department_with_teams` | battery | Same counts, plus the closed department (Catalog Order Processing) with 0 |

**The shop names.** `SHOPS` keeps the versions of a store: 12 rows for 6 stores
(`SHOP_CODE`), and the name can change from a version to the next (shop E: *ese*, *anti*,
*cally*). The HR data, like the TPC-DS sales, points to the first version of each store,
so the expected query shows the name of that version (*ese*, *bar*). The model followed the
`SHOPS` hint ("count stores with `COUNT(DISTINCT SHOP_CODE)`"), grouped by store and showed
the name of the current or the valid version (*cally*, *ought*). It is a sound reading of
the question, and arguably the better one, so the battery is what needs fixing.

### Conclusions of step 1

- On a correct battery the first run would score **25/30 (83%)**; the 5 remaining failures
  all come from **the values of the text columns**, not from the retrieval or from the SQL.
- This is a general gap, not specific to the synthetic data: in a real schema the status,
  reason and outcome codes are rarely in the DDL. TPC-DS hid it, because its flags are
  `'Y'`/`'N'` and its battery quotes most values in the questions.

### Next step (proposed)

1. **Fix the 4 battery cases** (same intent, one right answer):
   - shop cases: ask for the shop code (`SHOP_CODE`), the identifier of the store across
     versions, instead of the name;
   - month: "by month number (1-12)";
   - departments: "only the departments with at least one staff member".
2. **Give the model the values of the code columns**, then run again to measure it. In
   order of cost:
   - **reindex with `--samples`**: a few rows per table go to the LLM that writes the
     summaries (never stored, never in the SQL prompts), so the summaries can show how
     values are written. No code change, but 3 rows per table may not show every value;
   - **hints with the values** of `STATUS`, `CHANGE_REASON`, `OUTCOME` and the other code
     columns: certain, but written by hand for each table;
   - a library feature that lists the distinct values of the low-cardinality text columns
     in the index: general, but it puts data values in the prompts, so it must be opt-in
     like `--samples` and needs a decision.

### Action after step 1: the 4 battery cases fixed

Done on 2026-12-28, in both files (`sql_cases_tpcds_hr_ita.json` and
`sql_cases_tpcds_hr.json`), with the same ids so that the steps compare case by case. The
intent of each case is the same; the question now has one right answer. The new expected
queries were run read-only: 6, 6, 12 and 19 rows, the same as before for the counts and the
sums.

| Case | Change of the question | Change of the expected SQL |
|---|---|---|
| `medium_current_staff_per_shop` | asks for the shop code ("the code of the store across its versions") instead of the name | groups by `SHOP_CODE` |
| `hard_shop_sales_per_staff_2001` | asks for the shop code instead of the name | sales and staff joined to `SHOPS` and grouped by `SHOP_CODE` |
| `medium_sickness_days_by_month_2000` | "give the month as a number (1-12)" | none |
| `hard_current_staff_by_department_with_teams` | "leave out the departments with no staff" | none |

The values of the text columns (the other 5 failures) are left as they are for step 2, to
measure the battery fix alone: in step 2 these 5 cases are expected to fail again, and the
4 fixed ones to pass.

---

## Step 2: the battery fixed

**Setup.** The same as step 1 (same model, settings and index: no setting differs between
the two reports); only the 4 cases changed.
Report: `eval-reports/20261228-163241-openai.gpt-6.2-sol-sql_cases_tpcds_hr_ita.json`.
207 s, 60 LLM calls, 104k input tokens; every query valid at the first attempt.

**Result: 26/30 (86.7%)**, against 21/30 in step 1 and 25/30 expected.

| Group | Step 1 | Step 2 |
|---|---:|---:|
| `easy_*` | 9/10 | 9/10 |
| `medium_*` | 6/10 | 8/10 |
| `hard_*` | 5/8 | 7/8 |
| `expert_*` | 1/2 | 2/2 |

### In short

- **The 4 fixed cases pass**, as expected: the generated queries give the shop code, the
  month as a number and leave out the closed department. No case that passed in step 1
  fails now.
- **The retrieval is the same as in step 1**: 55 of 55 needed tables in the prompt,
  `CALENDAR` again brought only by the foreign keys in 6 cases.
- **The values of the text columns are still the only cause of failure.** The 4 failed
  cases are failures of step 1, with the same wrong literals (`'APPROVED'`, `'PROMOTION'`,
  `'FILLED'`, `'PASSED'`/`'IN_PROGRESS'`).
- **One value case passed, but not because the model knew the value.** In
  `expert_raise_by_previous_rating_2002` the model wrote
  `REPLACE(UPPER(TRIM(CHANGE_REASON)), ' ', '_') = 'ANNUAL_REVIEW'`: it normalized the
  column instead of guessing its writing, and `'Annual review'` matches by chance. The
  same case failed in step 1 with `CHANGE_REASON = 'ANNUAL_REVIEW'`. This is run to run
  variance of the model, not a fix: the next runs can lose it again.

### The failed cases

| Case | Literal written | Value in the data |
|---|---|---|
| `easy_approved_absence_days_by_type_2001` | `STATUS = 'APPROVED'` | `'Approved'` |
| `medium_promotion_salary_by_year` | `CHANGE_REASON = 'PROMOTION'` | `'Promotion'` |
| `medium_days_to_fill_by_year` | `STATUS = 'FILLED'` | `'Filled'` |
| `hard_course_pass_rate_by_category_2002` | `OUTCOME = 'PASSED'`, `<> 'IN_PROGRESS'` | `'Passed'`, `'In progress'` |

Each one was checked in step 1: with only the literal corrected, the generated query gives
the expected result.

### Conclusions of step 2

- With a battery that has one right answer per case, **text2sql-core with this model is
  at 26/30 on the HR tables, and the 4 missing cases (5 with the lucky one) have one
  cause: the values of the code columns, which nothing in the index tells the model.**
- The fix of the battery is closed: the next steps change only how the model learns the
  values, so that their effect can be measured alone.

### Next step (proposed)

Give the model the values of the code columns, choosing among the options of step 1:
- **reindex with `--samples`** (no code change; the summaries see 3 rows per table and may
  show how values are written, but not every value);
- **hints with the values** of `ABSENCES.STATUS`, `SALARY_CHANGES.CHANGE_REASON`,
  `OPEN_POSITIONS.STATUS`, `COURSE_ENROLLMENTS.OUTCOME` and the other code columns (certain,
  by hand);
- **a library feature** that lists the distinct values of the low-cardinality text
  columns in the index (general; data values in the prompts, so opt-in and to be decided).

`--samples` is the cheapest to try first: if it fixes the 4 cases, the summaries are
enough; if not, the gap measures how much a value list would add.

### Action after step 2: the values of the code columns

Of the three options, the third was chosen: a library feature, general for any schema,
rather than a `--samples` reindex (3 rows may not show every value) or values written by
hand in the hints. The change is described in [step 3](#step-3-values-of-the-code-columns).

---

## Step 3: values of the code columns

**Status: done, 30/30 (100%).** Report:
`eval-reports/20261228-165305-openai.gpt-6.2-sol-sql_cases_tpcds_hr_ita.json`.

### What changed

A new option of the index, `[index] column_values` (off by default; `t2sql index --values`
for one run), described in
[Values of the code columns](advanced-configuration.md#values-of-the-code-columns):

| Part | Change |
|---|---|
| Reading (`introspection.py`) | `NUM_DISTINCT` is read with the columns; `SchemaReader.read_column_values` reads, for each candidate column, `SELECT col, COUNT(*) ... GROUP BY col FETCH FIRST 21 ROWS ONLY`, with the read-only data user and a timeout of 30 s |
| Which columns | text columns, not in the primary key nor in a foreign key, not matching `values_exclude`, at most `max_values` (20) values, none longer than 40 characters, and values that repeat (at least 2 rows per value on average) |
| Index (`indexer.py`, `models.py`) | the values are read at step 1 of `t2sql index`, for every table; they are given to the LLM that writes the summary and stored under the DDL, in a `-- Values:` block; they are part of the fingerprint only when there are some |
| SQL prompt | no change to the prompt: the stored DDL, with its `-- Values:` block, is what the generation already receives |
| Configuration | `column_values`, `max_values`, `values_exclude` in `[index]`; shown on the Settings page of the console |
| Rules | AGENTS.md: an exception, opt-in, to the rule on data in the index and in the prompts |

With the option on, only the tables with values get a new fingerprint and are indexed
again; the others are left as they are. The first test, before the rule on repeated
values, listed 129 columns: every column of the small tables, the names of the managers of
the 12 shops and their addresses among them. The rule leaves them out (105 columns).

### Read-only check on the database

The reading was run on the 38 tables, without writing the index: 105 columns listed in
13 s. The 4 columns of the cases failed in step 2 are there, with the values as stored:

```text
ABSENCES.STATUS: 'Approved', 'Cancelled', 'Rejected'
SALARY_CHANGES.CHANGE_REASON: 'Annual review', 'Hire', 'Market adjustment', 'Promotion'
OPEN_POSITIONS.STATUS: 'Cancelled', 'Filled', 'Open'
COURSE_ENROLLMENTS.OUTCOME: 'Failed', 'In progress', 'Passed', 'Withdrawn'
```

In the prompt they appear under the DDL of their table:

```text
CREATE TABLE ABSENCES (
  ...
);
-- Values:
--   STATUS: 'Approved', 'Cancelled', 'Rejected'
```

### How to run it

Same model, settings, hints and battery as step 2; only `column_values = true` in
`[index]`. The index is rebuilt with the same hints file (without it every table would
change fingerprint and lose its hints); `--force` is not needed:

```bash
uv run t2sql index --hints examples/hints_tpcds_biz.json
uv run t2sql eval examples/sql_cases_tpcds_hr_ita.json --report
```

### Expected

- The 4 value cases pass: `easy_approved_absence_days_by_type_2001`,
  `medium_promotion_salary_by_year`, `medium_days_to_fill_by_year`,
  `hard_course_pass_rate_by_category_2002`.
- `expert_raise_by_previous_rating_2002` passes because the model knows the value, not by
  the normalization of step 2.
- To check: that no other case changes, and how many input tokens the values add to the
  prompts (step 2: 104,145 input tokens).

### Result

**30/30 (100%)**, against 26/30 in step 2. The settings are the same as in step 2 (the
two reports have the same settings); only the index changed. The reports of steps 1-3
were written before the reports saved the `[index]` settings: they do not say that step 3
had `column_values = true`; the reports written since then do.

| | Step 2 | Step 3 |
|---|---:|---:|
| Passed | 26/30 | **30/30** |
| `easy_*` / `medium_*` / `hard_*` / `expert_*` | 9/10, 8/10, 7/8, 2/2 | 10/10, 10/10, 8/8, 2/2 |
| Needed tables in the prompt | 55/55 | 55/55 |
| Needed tables not found by the search (added by the foreign keys) | 6 | 6 |
| Queries valid at the first attempt | 30/30 | 30/30 |
| LLM calls | 60 | 60 |
| Input tokens | 104,145 | 108,385 (+4.1%) |
| Output tokens (reasoning) | 5,032 (377) | 5,276 (575) |
| Time | 207 s | 157 s |

**The 4 failed cases pass, with the values as stored:**

| Case | Step 2 | Step 3 |
|---|---|---|
| `easy_approved_absence_days_by_type_2001` | `'APPROVED'` | `'Approved'` |
| `medium_promotion_salary_by_year` | `'PROMOTION'` | `'Promotion'` |
| `medium_days_to_fill_by_year` | `'FILLED'` | `'Filled'` |
| `hard_course_pass_rate_by_category_2002` | `'PASSED'`, `'IN_PROGRESS'` | `'Passed'`, `'In progress'` |

**`expert_raise_by_previous_rating_2002` passes for the right reason:** the query compares
`CHANGE_REASON = 'Annual review'`, the value as stored, instead of the normalization
`REPLACE(UPPER(TRIM(...)), ' ', '_') = 'ANNUAL_REVIEW'` that made it pass by chance in
step 2.

**No case that passed in step 2 fails now**, and the retrieval is the same.

**Cost of the values:** 4,240 input tokens more over 30 questions, about 140 per question
(+4.1%): the `-- Values:` blocks of the tables in the prompt. The difference per case goes
from -400 to +400 tokens, because the tables indexed again have new summaries, which can
change the few-shot examples or the tables of the prompt. The time is lower, but the time
of a run depends mostly on the latency of the model: it is not an effect of the change.

### Conclusions of step 3

- **On the HR tables text2sql-core with this model answers all 30 cases.** The 3 steps
  removed two causes of failure, one at a time:
  - step 1 → 2: 4 cases of the battery with more than one right answer (a fix of the
    battery, not of the library);
  - step 2 → 3: the values of the code columns, which nothing in the index gave to the
    model (a fix of the library, `[index] column_values`).
- The values cost little (about 140 tokens per question) and remove a whole class of
  errors: a valid query with a wrong literal, which gives a wrong result without any
  error.
- **Limits of the result.** It is one run: the model varies from run to run (step 2 had a
  case passed by chance), so a repeat run tells how stable 30/30 is. The battery was
  written knowing the data, and the schema is synthetic and clean. The values help only
  where a question names a code value: other failures of a real schema (ambiguous
  questions, missing tables) are not touched.

### Next step (proposed)

- Run the battery again, with the same index, to measure the variance.
- Turn on `column_values` for the other batteries (TPC-DS, SH), to check that it breaks
  nothing that passed and to count the cases it fixes.
