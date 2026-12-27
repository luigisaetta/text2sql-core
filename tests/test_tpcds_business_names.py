"""
Author: L. Saetta
Date last modified: 2026-12-27
License: MIT
Description: Tests of the business names of TPC-DS: the mapping and the rewritten queries.
"""

from __future__ import annotations

import json
from pathlib import Path

from tpcds_business_names.make_business_files import business_battery, rename_text
from tpcds_business_names.rename_columns import MAPPING_FILE, business_name
from tpcds_business_names.rename_tables import BUSINESS_NAMES

EXAMPLES = Path(__file__).resolve().parent.parent / "examples"


def test_the_saved_mapping_follows_the_rules():
    """Every column of column_names.json is the business name given by the rules."""
    mapping = json.loads(MAPPING_FILE.read_text())
    assert sorted(mapping) == sorted(BUSINESS_NAMES.values())
    for columns in mapping.values():
        for old, new in columns.items():
            assert business_name(old) == new


def test_business_names_of_some_columns():
    """The prefix is dropped, keys and codes renamed, abbreviations written out."""
    assert business_name("SS_EXT_SALES_PRICE") == "EXTENDED_SALES_PRICE"
    assert business_name("D_MOY") == "MONTH"
    assert business_name("C_CUSTOMER_ID") == "CLIENT_CODE"
    assert business_name("WS_SHIP_MODE_SK") == "DELIVERY_METHOD_KEY"


def test_a_query_is_rewritten_with_the_business_names():
    """Qualified tables and all the columns take the new names."""
    sql = (
        "SELECT ss_ext_sales_price FROM tpcds.store_sales"
        " JOIN TPCDS.DATE_DIM ON ss_sold_date_sk = d_date_sk"
    )
    assert rename_text(sql) == (
        "SELECT EXTENDED_SALES_PRICE FROM TPCDS.SHOP_RECEIPT_LINES"
        " JOIN TPCDS.CALENDAR ON SOLD_DATE_KEY = DATE_KEY"
    )


def test_the_business_batteries_match_the_tpcds_ones():
    """The cases shared with the TPC-DS batteries have the rewritten SQL."""
    for name in ["sql_cases_tpcds.json", "sql_cases_tpcds_ita.json"]:
        source = json.loads((EXAMPLES / name).read_text())["cases"]
        target = json.loads((EXAMPLES / name.replace("tpcds", "tpcds_biz")).read_text())
        business = {case["id"]: case["sql"] for case in target["cases"]}
        for case in source:
            assert business[case["id"]] == rename_text(case["sql"])


def test_the_business_battery_keeps_its_cases_and_adds_the_new_ones():
    """Cases edited for the business names stay; new TPC-DS cases come renamed."""
    source = {
        "description": "TPC-DS.",
        "cases": [
            {"id": "a", "question": "Items?", "sql": "SELECT i_item_id FROM tpcds.item"},
            {"id": "b", "question": "Stores?", "sql": "SELECT s_store_name FROM tpcds.store"},
        ],
    }
    current = {
        "description": "Business, by hand.",
        "cases": [{"id": "a", "question": "Products, by hand?", "sql": "SELECT 1"}],
    }
    merged = business_battery(source, current)
    assert merged["description"] == "Business, by hand."
    assert merged["cases"][0] == current["cases"][0]
    assert merged["cases"][1]["sql"] == "SELECT SHOP_NAME FROM TPCDS.SHOPS"
    created = business_battery(source, None)
    assert created["description"].startswith("TPC-DS. Same cases")
    assert [case["id"] for case in created["cases"]] == ["a", "b"]
