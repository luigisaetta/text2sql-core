"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for the read-only SQL guard and SQL extraction from LLM answers.
"""

import pytest

from text2sql_core.sql_guard import SQLValidator, UnsafeSQLError, check_read_only, extract_sql

SAFE = [
    "SELECT * FROM ORDERS",
    "WITH x AS (SELECT 1 a FROM dual) SELECT a FROM x",
    "SELECT o.ORDER_ID FROM ORDERS o JOIN CUSTOMERS c ON c.CUSTOMER_ID = o.CUSTOMER_ID "
    "FETCH FIRST 10 ROWS ONLY",
    "SELECT LAST_UPDATE_DATE, CREATED_BY FROM T",
    "SELECT 'please delete me' AS note FROM dual",
    "SELECT employee_id, LEVEL FROM employees START WITH manager_id IS NULL "
    "CONNECT BY PRIOR employee_id = manager_id",
]

UNSAFE = [
    "DELETE FROM ORDERS",
    "SELECT * FROM ORDERS; DROP TABLE ORDERS",
    "SELECT * FROM ORDERS FOR UPDATE",
    "UPDATE ORDERS SET X = 1",
    "BEGIN NULL; END;",
    "WITH FUNCTION f RETURN NUMBER IS BEGIN RETURN 1; END; SELECT f FROM dual",
    "TRUNCATE TABLE ORDERS",
]


@pytest.mark.parametrize("sql", SAFE)
def test_safe_queries(sql):
    """Read-only queries pass the check."""
    check_read_only(sql)


@pytest.mark.parametrize("sql", UNSAFE)
def test_unsafe_queries(sql):
    """DML, DDL, PL/SQL and multiple statements are rejected."""
    with pytest.raises(UnsafeSQLError):
        check_read_only(sql)


def test_extract_sql_from_fenced_block():
    """The SQL is taken from the ```sql block."""
    text = "Here it is:\n```sql\nSELECT 1 FROM dual;\n```\nThis returns one."
    assert extract_sql(text) == "SELECT 1 FROM dual"


def test_extract_sql_takes_last_block():
    """With several blocks the last one wins."""
    text = "```sql\nSELECT bad\n```\nCorrected:\n```sql\nSELECT good FROM t\n```"
    assert extract_sql(text) == "SELECT good FROM t"


def test_extract_sql_rejects_non_sql():
    """Plain text is not taken as SQL."""
    assert extract_sql("I cannot answer that") is None


def test_validator_without_db_does_static_check_only():
    """Without a pool only the static check runs."""
    v = SQLValidator(None)
    assert v.validate("SELECT 1 FROM dual") is None
    assert "Only SELECT" in v.validate("DELETE FROM t")
