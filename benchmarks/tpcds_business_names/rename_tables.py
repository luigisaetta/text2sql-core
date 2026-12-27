"""
Author: L. Saetta
Date last modified: 2026-12-27
License: MIT
Description: Rename the TPC-DS tables of the schema TPCDS to business names, or back.

Connects as TPCDS (see db.py). Foreign keys, statistics and the grants follow the rename.
Idempotent: a table already renamed is skipped. Run from the repository root:

    # TPC-DS names -> business names
    PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_tables
    # business names -> TPC-DS names
    PYTHONPATH=benchmarks uv run python -m tpcds_business_names.rename_tables --reverse

Rename the columns back first (rename_columns.py --reverse) and then the tables.
"""

from __future__ import annotations

import argparse

from .db import connect

# TPC-DS name -> business name. Three channels: SHOP (store), CATALOG, ONLINE (web).
BUSINESS_NAMES = {
    "CALL_CENTER": "CONTACT_CENTERS",
    "CATALOG_PAGE": "CATALOG_PAGES",
    "CATALOG_RETURNS": "CATALOG_ORDER_RETURNS",
    "CATALOG_SALES": "CATALOG_ORDER_LINES",
    "CUSTOMER": "CLIENTS",
    "CUSTOMER_ADDRESS": "CLIENT_ADDRESSES",
    "CUSTOMER_DEMOGRAPHICS": "CLIENT_PROFILES",
    "DATE_DIM": "CALENDAR",
    "HOUSEHOLD_DEMOGRAPHICS": "HOUSEHOLD_PROFILES",
    "INCOME_BAND": "INCOME_RANGES",
    "INVENTORY": "STOCK_SNAPSHOTS",
    "ITEM": "PRODUCTS",
    "PROMOTION": "CAMPAIGNS",
    "REASON": "RETURN_REASONS",
    "SHIP_MODE": "DELIVERY_METHODS",
    "STORE": "SHOPS",
    "STORE_RETURNS": "SHOP_RETURNS",
    "STORE_SALES": "SHOP_RECEIPT_LINES",
    "TIME_DIM": "TIME_OF_DAY",
    "WAREHOUSE": "DEPOTS",
    "WEB_PAGE": "SITE_PAGES",
    "WEB_RETURNS": "ONLINE_RETURNS",
    "WEB_SALES": "ONLINE_ORDER_LINES",
    "WEB_SITE": "WEBSITES",
}


def main() -> None:
    """Rename every table that still has the source name."""
    parser = argparse.ArgumentParser(
        description="Rename the TPC-DS tables to business names, or back."
    )
    parser.add_argument("--reverse", action="store_true", help="back to the TPC-DS names")
    args = parser.parse_args()
    pairs = BUSINESS_NAMES.items()
    if args.reverse:
        pairs = [(new, old) for old, new in pairs]
    with connect() as connection:
        cursor = connection.cursor()
        cursor.execute("SELECT table_name FROM user_tables")
        existing = {row[0] for row in cursor}
        for source, target in pairs:
            if target in existing:
                print(f"  {source:<24} -> {target:<24} already done")
            elif source in existing:
                cursor.execute(f"ALTER TABLE {source} RENAME TO {target}")
                print(f"  {source:<24} -> {target}")
            else:
                print(f"  {source:<24} not found")


if __name__ == "__main__":
    main()
