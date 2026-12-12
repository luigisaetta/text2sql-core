"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for compact DDL rendering, hint notes and table fingerprints.
"""

from text2sql_core.models import Column, TableInfo


def test_compact_ddl_contains_comments_pk_fk(sales_schema):
    """The DDL has the comments, PK and FK."""
    ddl = sales_schema[1].compact_ddl()
    assert ddl.startswith("CREATE TABLE ORDERS (  -- Sales orders header")
    assert "PRIMARY KEY (ORDER_ID)," in ddl
    assert "FOREIGN KEY (CUSTOMER_ID) REFERENCES CUSTOMERS (CUSTOMER_ID)" in ddl
    assert ddl.endswith(");")


def test_column_comment_and_not_null():
    """Column comments are inline, on one line."""
    t = TableInfo("T", [Column("A", "NUMBER", nullable=False, comment="the\nkey")])
    assert "A NUMBER NOT NULL  -- the key" in t.compact_ddl()


def test_fingerprint_changes_with_ddl_and_hints(sales_schema):
    """Changing the hints changes the fingerprint."""
    t = sales_schema[0]
    fp = t.fingerprint()
    t.hints = "Customer master"
    assert t.fingerprint() != fp


def test_prompt_ddl_adds_the_hints_as_notes():
    """The hints follow the DDL as SQL comments; without hints the DDL is unchanged."""
    t = TableInfo("T", [Column("FLAG", "NUMBER")])
    assert t.prompt_ddl() == t.compact_ddl()
    t.hints = "FLAG: 1 = yes, 0 = no.\n\n- How many rows have the flag?"
    assert t.prompt_ddl() == (
        t.compact_ddl()
        + "\n-- Notes:\n--   FLAG: 1 = yes, 0 = no.\n--   - How many rows have the flag?"
    )
