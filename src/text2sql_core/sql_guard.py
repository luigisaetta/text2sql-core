"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Guardrails for generated SQL (read-only check and EXPLAIN PLAN validation).

Nothing in this package ever executes the generated query.

Two layers:
1. static check: exactly one read-only query (sqlglot parse, with a conservative
   keyword scan that also covers Oracle syntax sqlglot does not understand);
2. EXPLAIN PLAN on the data DB, which validates names, types and privileges without
   running the query.

These checks are a safety net, not a security boundary: the application that executes
SQL must connect with a read-only user and enforce row-level security in the database.
"""

from __future__ import annotations

import logging
import re

import oracledb
import sqlglot
from sqlglot import exp

log = logging.getLogger(__name__)

# statement types that must not appear anywhere in the parsed query
_FORBIDDEN_NODES = (
    exp.Insert,
    exp.Update,
    exp.Delete,
    exp.Merge,
    exp.Create,
    exp.Drop,
    exp.Alter,
    exp.Command,
    exp.Lock,  # SELECT ... FOR UPDATE
)

# keywords that must not appear outside string literals and comments
_FORBIDDEN_WORDS = re.compile(
    r"\b(INSERT|UPDATE|DELETE|MERGE|CREATE|DROP|ALTER|TRUNCATE|GRANT|REVOKE|EXECUTE|EXEC|"
    r"BEGIN|DECLARE|CALL|COMMIT|ROLLBACK|LOCK|RENAME|PURGE|FLASHBACK)\b"
    r"|\bFOR\s+UPDATE\b|\bWITH\s+(FUNCTION|PROCEDURE)\b",
    re.IGNORECASE,
)

_STARTS_LIKE_QUERY = re.compile(r"^(SELECT|WITH)\b", re.IGNORECASE)


class UnsafeSQLError(ValueError):
    """The SQL is not a single read-only query."""


def extract_sql(text: str) -> str | None:
    """Extract the SQL from an LLM answer.

    The content is NOT checked here: check_read_only and SQLValidator do that.

    Args:
        text: The LLM answer.

    Returns:
        The last fenced code block, or the whole text if it starts like a query;
        None if no SQL is found. The trailing semicolon is removed.
    """
    blocks = re.findall(r"```(?:sql|SQL)?\s*\n?(.*?)```", text, re.DOTALL)
    if blocks:
        sql = blocks[-1].strip().rstrip(";").strip()
        return sql or None
    sql = text.strip().rstrip(";").strip()
    if _STARTS_LIKE_QUERY.match(sql):
        return sql
    return None


def check_read_only(sql: str) -> None:
    """Check that the SQL is exactly one read-only SELECT (or WITH ... SELECT) query.

    Args:
        sql: The query.

    Raises:
        UnsafeSQLError: If the SQL is not a single read-only query.
    """
    cleaned = _strip_literals_and_comments(sql).strip()
    if not _STARTS_LIKE_QUERY.match(cleaned):
        raise UnsafeSQLError("Only SELECT / WITH queries are allowed")
    if ";" in cleaned.rstrip(";"):
        raise UnsafeSQLError("Multiple statements are not allowed")

    _check_parsed_query(sql)

    match = _FORBIDDEN_WORDS.search(cleaned)
    if match:
        raise UnsafeSQLError(f"Forbidden keyword: {match.group(0).upper()}")


class SQLValidator:
    """Validate generated SQL: static read-only check, then EXPLAIN PLAN on the data DB."""

    def __init__(self, pool: oracledb.ConnectionPool | None):
        """Create the validator.

        Args:
            pool: Pool of the read-only data DB user; None runs only the static check.
        """
        self.pool = pool

    def validate(self, sql: str) -> str | None:
        """Validate a query without executing it.

        Args:
            sql: The query.

        Returns:
            None if valid, otherwise an error message that can be sent back to the LLM.
        """
        try:
            check_read_only(sql)
        except UnsafeSQLError as e:
            return str(e)
        if self.pool is None:
            return None
        try:
            with self.pool.acquire() as conn, conn.cursor() as cur:
                cur.execute(f"EXPLAIN PLAN FOR {sql}")
                conn.rollback()  # EXPLAIN PLAN writes to PLAN_TABLE: discard it
        except oracledb.DatabaseError as e:
            (error,) = e.args
            return error.message.strip()
        return None


def _check_parsed_query(sql: str) -> None:
    """Parse the SQL with sqlglot and reject anything that is not a single query.

    If sqlglot cannot parse the SQL (Oracle syntax it does not support) the check is
    skipped: the keyword scan in check_read_only still applies.

    Args:
        sql: The query.

    Raises:
        UnsafeSQLError: If the parsed SQL is not a single read-only query.
    """
    try:
        statements = [s for s in sqlglot.parse(sql, read="oracle") if s is not None]
    except sqlglot.errors.ParseError:
        return
    if len(statements) != 1:
        raise UnsafeSQLError("Exactly one statement is required")
    statement = statements[0]
    if not isinstance(statement, exp.Query):
        raise UnsafeSQLError(f"Statement type not allowed: {type(statement).__name__}")
    forbidden = next(statement.find_all(*_FORBIDDEN_NODES), None)
    if forbidden is not None:
        raise UnsafeSQLError(f"Forbidden construct: {type(forbidden).__name__}")


def _strip_literals_and_comments(sql: str) -> str:
    """Blank out comments, string literals and quoted identifiers before the keyword scan.

    Args:
        sql: The query.

    Returns:
        The query with comments removed and literals/quoted names emptied.
    """
    sql = re.sub(r"--[^\n]*", " ", sql)
    sql = re.sub(r"/\*.*?\*/", " ", sql, flags=re.DOTALL)
    sql = re.sub(r"'(?:[^']|'')*'", "''", sql)
    return re.sub(r'"(?:[^"]|"")*"', '""', sql)
