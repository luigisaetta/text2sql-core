"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests of the store helpers that need no database.
"""

import json

from text2sql_core.models import ForeignKey
from text2sql_core.store import _parse_foreign_keys

RELATION = {
    "from_table": "sales",
    "from_columns": ["cust_id"],
    "to_table": "customers",
    "to_columns": ["cust_id"],
}
EXPECTED = [ForeignKey("SALES", ("CUST_ID",), "CUSTOMERS", ("CUST_ID",))]


def test_foreign_keys_from_text():
    """The fk_json column read as text is decoded."""
    assert _parse_foreign_keys(json.dumps([RELATION])) == EXPECTED


def test_foreign_keys_already_decoded():
    """On 23ai the IS JSON column arrives as a list, which is used as is."""
    assert _parse_foreign_keys([RELATION]) == EXPECTED


def test_no_foreign_keys():
    """A NULL column or an empty list gives no relations."""
    assert _parse_foreign_keys(None) == []
    assert _parse_foreign_keys([]) == []
