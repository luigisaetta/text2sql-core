# TPC-DS with business names

The TPC-DS schema is public, so an LLM may have seen its tables and columns (`STORE_SALES`,
`SS_EXT_SALES_PRICE`, ...) in its training data. To test how much text2sql-core relies on
that prior knowledge, the tables and the columns of the schema `TPCDS` are renamed to
business names, and the test batteries and the hints are rewritten with the same names:

| TPC-DS | Business names |
|---|---|
| `STORE_SALES.SS_EXT_SALES_PRICE` | `SHOP_RECEIPT_LINES.EXTENDED_SALES_PRICE` |
| `DATE_DIM.D_MOY` | `CALENDAR.MONTH` |
| `CUSTOMER.C_CUSTOMER_ID` | `CLIENTS.CLIENT_CODE` |

The batteries are `examples/sql_cases_tpcds_biz.json` and `sql_cases_tpcds_biz_ita.json`,
the hints `examples/hints_tpcds_biz.json` (see [docs/sql-test-battery.md](../../docs/sql-test-battery.md)).

| File | Role |
|---|---|
| `rename_tables.py` | The 24 table names (`BUSINESS_NAMES`) and their rename, or back |
| `rename_columns.py` | The rules for the column names and the rename of the columns, or back |
| `column_names.json` | The mapping in use: 24 tables, 425 columns |
| `make_business_files.py` | Adds the new TPC-DS cases and hints to the business files, renamed |
| `db.py` | The connection as the owner `TPCDS` |

## The rules for the columns

- Drop the table prefix (`SS_`, `CS_`, `D_`, ...).
- `_SK` (surrogate key) becomes `_KEY`, `_ID` (business code) becomes `_CODE`.
- The entities take the names of the business tables (`CUSTOMER` → `CLIENT`, `ITEM` →
  `PRODUCT`, `STORE` → `SHOP`, ...) and the abbreviations are written out (`EXT` →
  `EXTENDED`, `AMT` → `AMOUNT`, ...).
- A few names are fixed by hand (`OVERRIDES` in `rename_columns.py`), e.g. `D_MOY` →
  `MONTH`, `D_DOW` → `WEEKDAY_NUMBER`, `REC_START_DATE` → `VALID_FROM`.

`column_names.json` is generated from these rules and checked against the database (no
duplicate in a table, no Oracle reserved word, at most 128 characters); a unit test checks
that every name in it still follows the rules.

## Run

The scripts connect as `TPCDS`, the owner of the tables, with the password of
`T2S_DATA_DB_PASSWORD` and the DSN and the wallet of the data DB in `.env`: renaming needs
`ALTER` on the tables, which the read-only data user does not have. Foreign keys,
statistics and grants follow the rename. The scripts are idempotent. From the repository
root, on a `TPCDS` schema loaded with the TPC-DS names:

```bash
PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_tables
PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_columns
```

Back to the TPC-DS names, first the columns and then the tables:

```bash
PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_columns --reverse
PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_tables --reverse
```

After a rename, reindex the schema (`t2sql index`). The business batteries and hints are
the reference: some questions and the `CALENDAR` hint were edited by hand for the business
names. To add to them the cases and hints added later to the TPC-DS files (what is already
there is kept):

```bash
PYTHONPATH=benchmarks uv run python -m tpcds_business_names.make_business_files
```

Loading TPC-DS (the `dsdgen` data and the DDL of the TPC-DS kit, under the TPC EULA) is not
part of this folder.
