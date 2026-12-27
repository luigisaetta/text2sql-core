"""
Author: L. Saetta
Date last modified: 2026-12-27
License: MIT
Description: Rename the TPC-DS columns of the schema TPCDS to business names, or back.

Run after rename_tables. The mapping is generated from the TPC-DS names with the rules
below, checked (no duplicate in a table, no Oracle reserved word, at most 128 chars) and
saved in column_names.json, which make_business_files and --reverse read. The committed
column_names.json is the mapping in use: it is not regenerated while it exists.

    # only print the mapping
    PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_columns --plan
    # TPC-DS names -> business names
    PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_columns
    # business names -> TPC-DS names
    PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_columns --reverse

Rules: drop the table prefix (SS_, CS_, D_, ...); _SK (surrogate key) -> _KEY, _ID
(business code) -> _CODE; the entities take the names of the business tables (CUSTOMER ->
CLIENT, ITEM -> PRODUCT, STORE -> SHOP, ...); the abbreviations are written out.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import oracledb

from .db import connect

HERE = Path(__file__).resolve().parent
MAPPING_FILE = HERE / "column_names.json"

# Whole column names (without the prefix) that the word rules would make wrong or unclear.
OVERRIDES = {
    "DATE": "CALENDAR_DATE",
    "TIME": "SECOND_OF_DAY",
    "DOW": "WEEKDAY_NUMBER",
    "MOY": "MONTH",
    "DOM": "DAY_OF_MONTH",
    "QOY": "QUARTER",
    "FIRST_DOM": "FIRST_DAY_OF_MONTH_KEY",
    "LAST_DOM": "LAST_DAY_OF_MONTH_KEY",
    "SAME_DAY_LY": "SAME_DAY_LAST_YEAR_KEY",
    "SAME_DAY_LQ": "SAME_DAY_LAST_QUARTER_KEY",
    "REC_START_DATE": "VALID_FROM",
    "REC_END_DATE": "VALID_TO",
    "DEMO_SK": "PROFILE_KEY",
    "TAX_PRECENTAGE": "TAX_PERCENTAGE",
    "SQ_FT": "SQUARE_FEET",
    "WAREHOUSE_SQ_FT": "SQUARE_FEET",
    "CHANNEL_DMAIL": "CHANNEL_DIRECT_MAIL",
    "SIZE": "PRODUCT_SIZE",
    "STORE_CREDIT": "STORE_CREDIT",
}

# Word (or pair of words) -> replacement, applied left to right.
WORDS = {
    ("CALL", "CENTER"): "CONTACT_CENTER",
    ("SHIP", "MODE"): "DELIVERY_METHOD",
    ("WEB", "PAGE"): "SITE_PAGE",
    ("WEB", "SITE"): "WEBSITE",
    ("INCOME", "BAND"): "INCOME_RANGE",
    ("CUSTOMER",): "CLIENT",
    ("CUST",): "CLIENT",
    ("CDEMO",): "CLIENT_PROFILE",
    ("HDEMO",): "HOUSEHOLD_PROFILE",
    ("ADDR",): "ADDRESS",
    ("ITEM",): "PRODUCT",
    ("PROMO",): "CAMPAIGN",
    ("STORE",): "SHOP",
    ("WAREHOUSE",): "DEPOT",
    ("EXT",): "EXTENDED",
    ("AMT",): "AMOUNT",
    ("INC",): "WITH",
    ("MKT",): "MARKET",
    ("DEP",): "DEPENDENTS",
    ("FY",): "FISCAL",
    ("SEQ",): "SEQUENCE",
    ("MANUFACT",): "MANUFACTURER",
    ("DESC",): "DESCRIPTION",
    ("SK",): "KEY",
    ("ID",): "CODE",
}


def business_name(column: str) -> str:
    """Return the business name of a TPC-DS column.

    Args:
        column: The TPC-DS column name, e.g. SS_EXT_SALES_PRICE.

    Returns:
        The new name, e.g. EXTENDED_SALES_PRICE.
    """
    rest = column.split("_", 1)[1]
    if rest in OVERRIDES:
        return OVERRIDES[rest]
    words = rest.split("_")
    result = []
    i = 0
    while i < len(words):
        pair = tuple(words[i : i + 2])
        if len(pair) == 2 and pair in WORDS:
            result.append(WORDS[pair])
            i += 2
        else:
            result.append(WORDS.get((words[i],), words[i]))
            i += 1
    return "_".join(result)


def reserved_names(cursor, names: set[str]) -> set[str]:
    """Return the names that Oracle does not accept as identifiers.

    V$RESERVED_WORDS is not readable by TPCDS: each name is checked by parsing a query
    that uses it as a column name (parse only, nothing is executed).

    Args:
        cursor: An open cursor.
        names: The candidate names.

    Returns:
        The names rejected by the parser.
    """
    rejected = set()
    for name in sorted(names):
        try:
            cursor.parse(f"SELECT {name} FROM (SELECT 1 AS {name} FROM dual)")
        except oracledb.DatabaseError:
            rejected.add(name)
    return rejected


def build_mapping(cursor) -> dict[str, dict[str, str]]:
    """Build and check the mapping table -> {TPC-DS column -> business column}.

    Args:
        cursor: An open cursor as TPCDS, on tables with the TPC-DS column names.

    Returns:
        The mapping, per table.

    Raises:
        ValueError: If a name is duplicated in a table, reserved, or too long.
    """
    cursor.execute("SELECT table_name, column_name FROM user_tab_columns ORDER BY 1, column_id")
    mapping: dict[str, dict[str, str]] = {}
    for table, column in cursor.fetchall():
        mapping.setdefault(table, {})[column] = business_name(column)
    reserved = reserved_names(cursor, {n for cols in mapping.values() for n in cols.values()})
    problems = []
    for table, columns in mapping.items():
        names = list(columns.values())
        problems += [f"{table}.{n}: duplicate" for n in set(names) if names.count(n) > 1]
        problems += [f"{table}.{n}: reserved word" for n in names if n in reserved]
        problems += [f"{table}.{n}: too long" for n in names if len(n) > 128]
    if problems:
        raise ValueError("bad mapping:\n  " + "\n  ".join(problems))
    return mapping


def rename(cursor, mapping: dict[str, dict[str, str]], reverse: bool) -> None:
    """Rename the columns that still have the source name.

    Args:
        cursor: An open cursor as TPCDS.
        mapping: The mapping table -> {TPC-DS column -> business column}.
        reverse: True to go back to the TPC-DS names.
    """
    cursor.execute("SELECT table_name, column_name FROM user_tab_columns")
    existing = set(cursor.fetchall())
    done = skipped = 0
    for table, columns in mapping.items():
        for old, new in columns.items():
            source, target = (new, old) if reverse else (old, new)
            if (table, target) in existing:
                skipped += 1
                continue
            cursor.execute(f"ALTER TABLE {table} RENAME COLUMN {source} TO {target}")
            done += 1
        print(f"  {table:<24} {len(columns):>3} columns")
    print(f"renamed {done}, already done {skipped}")


def main() -> None:
    """Write the mapping, then rename the columns (or only print the mapping)."""
    parser = argparse.ArgumentParser(
        description="Rename the TPC-DS columns to business names, or back."
    )
    parser.add_argument("--reverse", action="store_true", help="back to the TPC-DS names")
    parser.add_argument("--plan", action="store_true", help="only write and print the mapping")
    args = parser.parse_args()
    with connect() as connection:
        cursor = connection.cursor()
        if args.reverse or MAPPING_FILE.exists():
            mapping = json.loads(MAPPING_FILE.read_text())
        else:
            mapping = build_mapping(cursor)
            MAPPING_FILE.write_text(json.dumps(mapping, indent=2) + "\n")
            print(f"mapping of {sum(map(len, mapping.values()))} columns in {MAPPING_FILE.name}")
        if args.plan:
            for table, columns in mapping.items():
                print(table)
                for old, new in columns.items():
                    print(f"    {old:<28} {new}")
            return
        rename(cursor, mapping, args.reverse)


if __name__ == "__main__":
    main()
