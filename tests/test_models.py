"""
Author: L. Saetta
Date last modified: 2026-12-28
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


def test_prompt_ddl_lists_the_column_values_in_column_order():
    """The values follow the notes, one line per column, as quoted SQL literals."""
    t = TableInfo("T", [Column("STATUS", "VARCHAR2(20)"), Column("KIND", "CHAR(1)")])
    t.hints = "Status of the row."
    t.values = {"KIND": ["A", "B"], "STATUS": ["Approved", "O'Neil"]}
    assert t.prompt_ddl() == (
        t.compact_ddl() + "\n-- Notes:\n--   Status of the row.\n-- Values:\n"
        "--   STATUS: 'Approved', 'O''Neil'\n--   KIND: 'A', 'B'"
    )


def test_fingerprint_includes_the_values_only_when_there_are_some():
    """Without values the fingerprint is as before; new values change it."""
    t = TableInfo("T", [Column("STATUS", "VARCHAR2(20)")])
    fp = t.fingerprint()
    t.values = {}
    assert t.fingerprint() == fp
    t.values = {"STATUS": ["Approved"]}
    with_values = t.fingerprint()
    assert with_values != fp
    t.values = {"STATUS": ["Approved", "Rejected"]}
    assert t.fingerprint() != with_values
