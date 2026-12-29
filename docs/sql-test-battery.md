# SQL test battery

`t2sql eval` measures how many questions get a correct SQL. A cases file lists questions with
a query that answers them correctly:

```json
{
  "schema_owner": "SH",
  "cases": [
    {
      "id": "sales_by_year",
      "question": "What is the total amount sold in each calendar year? Order by year.",
      "sql": "SELECT t.calendar_year, SUM(s.amount_sold) FROM SH.SALES s JOIN SH.TIMES t ON t.time_id = s.time_id GROUP BY t.calendar_year ORDER BY t.calendar_year",
      "ordered": true
    }
  ]
}
```

## How results are compared

The same question can be answered by different queries, so they are **not compared as
text**: both the expected and the generated query are executed and their **results** are
compared.

- Column names and column order do not matter, and the generated result may have **extra
  columns** (e.g. an id next to a name). Write expected queries with only the columns the
  question asks for.
- Each expected column must match a generated column with the same values, and the rows,
  reduced to those columns, must be the same.
- Row order matters only with `"ordered": true` (rankings, "order by ...").
- Numbers are compared after rounding (`decimals`), CHAR padding and midnight times are
  ignored.
- Write questions that have **one** right answer: say which columns, which year, how to
  treat NULLs.

## Run it

```bash
uv run t2sql eval                                # cases file of [evaluation] cases_file
uv run t2sql eval my_cases.json --only 'sales'   # another file, only the ids matching a regex
uv run t2sql eval --report                       # also save the run as JSON in eval-reports/
uv run pytest -m integration                     # the same battery as pytest tests
```

`t2sql eval` prints a banner (cases, schema, models, retrieval settings, limits), one line
per case, the details of each failure (question, reason, expected and generated SQL) and a
summary box with the accuracy, the retrieval and the failed ids. The exit code is 0 only if
every case passed, so it can run in CI. Colors are used only on a terminal (set `NO_COLOR` to
turn them off). Each case line also shows its time and LLM tokens, and the summary the total
tokens.

The queries are executed with the read-only data DB user, after `check_read_only`, with
`max_rows` and `timeout_s` from `[evaluation]` in `config.toml`.

## The SH cases

[`examples/sql_cases_sh.json`](../examples/sql_cases_sh.json) has 30 cases for the Oracle
**SH** sample schema: 20 base cases and 10 hard ones (id `hard_*`: informal wording such as
"spend online" or "kind of product", joins of up to 6 tables, rankings per group,
anti-joins). Run only the hard ones with `--only hard_`.
[`examples/sql_cases_sh_ita.json`](../examples/sql_cases_sh_ita.json) has the same cases with
the questions in Italian (same SQL), to measure questions in another language. Do not load
the same questions as few-shot examples, or the score is inflated.

## The TPC-DS cases

[`examples/sql_cases_tpcds.json`](../examples/sql_cases_tpcds.json) has 20 cases for the
**TPC-DS** schema (24 tables, scale factor 1, loaded in a schema `TPCDS`): 10 easy ones
(counts, lists and groupings on one table, sales or returns joined to one dimension) and 10
hard ones (id `hard_*`: three tables, the three sales channels together, rankings per group,
anti-joins, `HAVING`, subqueries). It is a starting point for a schema harder than SH.
[`examples/sql_cases_tpcds_ita.json`](../examples/sql_cases_tpcds_ita.json) has the same
cases with the questions in Italian (same SQL).
[`examples/hints_tpcds.json`](../examples/hints_tpcds.json) has hints for DATE_DIM, TIME_DIM and
STORE (`t2sql index --hints examples/hints_tpcds.json`); their effect on the Italian cases
is in [eval-tpcds-hints-2026-12-15.md](eval-tpcds-hints-2026-12-15.md).
The files `*_tpcds_biz*` ([`sql_cases_tpcds_biz.json`](../examples/sql_cases_tpcds_biz.json),
[`sql_cases_tpcds_biz_ita.json`](../examples/sql_cases_tpcds_biz_ita.json),
[`hints_tpcds_biz.json`](../examples/hints_tpcds_biz.json)) are the same cases and hints for
the TPC-DS schema with the tables and the columns renamed to business names (e.g.
`STORE_SALES.SS_EXT_SALES_PRICE` → `SHOP_RECEIPT_LINES.EXTENDED_SALES_PRICE`), to test
how much the model relies on its prior knowledge of TPC-DS. The renames and the mapping
are in [benchmarks/tpcds_business_names](../benchmarks/tpcds_business_names/README.md).
Index TPCDS (`[index] schema_owner = "TPCDS"`,
with its own `table_prefix` to keep the SH index) and pass the file to `t2sql eval`.

`sql_cases_tpcds_biz_ita.json` and `sql_cases_tpcds_biz.json` have the same 100 cases (same
ids and SQL), with the questions in Italian and in English, so the number of failures is
also the percentage lost:

- cases 1-20: the cases of `sql_cases_tpcds.json` (10 easy, 10 hard);
- cases 21-40 (`medium_*`, `hard_*`, `expert_*`): business concepts defined in the question,
  shares, cohorts, running totals, sales net of returns;
- cases 41-80 (24 `hard_*`, 16 `expert_*`): what the first 40 got wrong, i.e. the latest date
  of the inventory snapshots and the last event per entity, the first item per group, margins
  and ratios defined in the question, comparisons between periods (year over year, same
  quarter, moving average, weekend against weekdays), two roles of the same table (sold and
  ship date, bill and ship address), the current version of a store, income ranges,
  campaigns, and returns linked to their sales;
- cases 81-100 (`medium_*`): medium difficulty, one aggregation over two or three tables with
  a filter on a year or an attribute (carrier, gender, day name, web site, catalog page type,
  household data).

The runs before 2026-12-18 had only the first 40 cases in Italian and the first 20 in
English: compare them with the same ids, not with the total. The files with the original
TPC-DS names (`sql_cases_tpcds.json`, `sql_cases_tpcds_ita.json`) keep their 20 cases.

### TPC-DS with synthetic HR tables

[benchmarks/tpcds_hr](../benchmarks/tpcds_hr/README.md) adds 14 synthetic HR tables to the
TPC-DS schema with business names (24 → 38 tables): org units, roles, staff, assignments,
salaries, payroll, absences, reviews, training, positions and applications of 1998-2002,
linked to the shops, depots, contact centers and calendar of TPC-DS. They make the schema
larger and mix two domains with look-alike names, as in real schemas.
[`sql_cases_tpcds_hr.json`](../examples/sql_cases_tpcds_hr.json) and
[`sql_cases_tpcds_hr_ita.json`](../examples/sql_cases_tpcds_hr_ita.json) have the same 30
cases (same ids and SQL) in English and in Italian:

- 10 `easy_*`: one table, or two with a filter;
- 10 `medium_*`: a join with `CALENDAR` through a `*_DATE_KEY`, the current assignments,
  groups by month or year;
- 10 `hard_*` and `expert_*`: the line managers (self join), the org unit tree
  (`CONNECT BY`), the assignment valid on a date, store sales per staff member of a shop,
  the raise from the previous salary (`LAG`), rates defined in the question.

`hints_tpcds_biz.json` has the hints of four HR tables too. With the HR tables loaded, run
`sql_cases_tpcds_biz*.json` again to see how the 14 new tables affect the sales questions.
The Italian battery scored 95/100 (97/100 with 24 tables): see [step 4](eval-tpcds-hr.md#step-4-the-sales-battery-with-the-hr-tables-and-the-values).

The runs of this battery, one change at a time, are in [eval-tpcds-hr.md](eval-tpcds-hr.md):
21/30 at the first run, 26/30 with 4 ambiguous cases fixed, **30/30** with
`[index] column_values` (the 4 remaining failures were values of code columns written
differently from the data).

## Reports

`--report` saves the run as JSON, to compare runs (models, settings) later: the settings
that change the results (provider, models, `[index]` views and column values,
`[retrieval]`, `[generation]`, `[evaluation]`),
the summary (accuracy, time, tokens, retrieval totals, failed ids) and every case (question,
outcome, reason, expected and generated SQL, attempts, tables in the prompt, search ranks,
tokens). Without a file name it is `eval-reports/<time>-<model>-<cases file>.json`;
`--report run.json` chooses the file.

The `[index]` settings are those of `config.toml` at the time of the run: they describe
the index only if it was indexed again after the last change of them.

No DB connection, compartment or secret is written. `eval-reports/` is in `.gitignore`: the
reports may contain the questions and the queries of a real schema, so commit only the ones
on public sample schemas, such as SH.

To compare settings (e.g. another model, no rerank), keep a copy of `config.toml` and run
`t2sql --config other.toml eval`: the banner shows the settings of the run.

To analyse a set of reports and get the fixes in order of priority, use the
[eval advisor](eval-advisor.md).

## Retrieval

The battery also measures the retrieval, without changing the outcome of a case. The tables
of the expected SQL (found with sqlglot) are the *needed* ones. Each line says where they
are in the search hits, before the rerank (#1 = the most similar table), and how many reached
the prompt of the generation:

```text
✔ same result (4 rows) · search: SALES #1, TIMES #4 of 9 hits · prompt 1/2 (passed without TIMES)
```

"Needed" means used by the expected query. A passed case can do without one in two ways:

- with a different correct query (here a date range on `SALES.TIME_ID` instead of a join
  with `TIMES`);
- with a shortcut that holds only for this data. In TPC-DS the date keys are Julian day
  numbers, so without the calendar the model can filter a year with
  `TO_CHAR(DATE '2001-01-01', 'J')`: the result is right on TPC-DS, wrong on a schema whose
  keys are plain surrogates.

Such cases make the accuracy look better than the retrieval is: the summary counts them,
and the report lists them in `summary.passed_without_needed_ids`.

The summary says it in plain words. The reranker sees only the first `[retrieval]
candidates` hits, so a needed table after them can never be chosen:

```text
│  Prompt      43/45 needed tables reached the generation                │
│              passed without a needed table: 2 (check their answers)    │
│  Search      every needed table within the first 9 hits                │
│              the reranker sees the first 12: 3 of margin               │
```

When a needed table is after the candidates, or not in the `k_search` hits at all, the
summary says which setting to raise. On a small schema the search returns every table; on a
large one the margin is what tells whether `candidates` and `k_search` are enough. To test
the search alone, run with `rerank = false` and a small `candidates` (a separate config file:
`t2sql --config test.toml eval`).

## Settings

`[evaluation]` in `config.toml`:

| Parameter | Default | Meaning |
|---|---|---|
| `cases_file` | `examples/sql_cases_sh.json` | cases file used without an explicit file |
| `max_rows` | 1000 | a query returning more rows fails |
| `timeout_s` | 60 | maximum time of each query |
| `decimals` | 2 | numbers are compared after rounding |
