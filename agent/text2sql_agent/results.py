"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Read-only execution of a generated query and a bounded cache of the queries.

The agent LLM never sends SQL to execute: generate_sql stores the validated query under an
id, execute_sql runs the query stored under that id. So only SQL generated and validated
by text2sql-core reaches the database, always after check_read_only.
"""

from __future__ import annotations

import datetime as dt
import secrets
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from decimal import Decimal

import oracledb

from text2sql_core.sql_guard import check_read_only


@dataclass
class QueryRows:
    """Rows of an executed query, cut at the row limit."""

    columns: list[str]
    rows: list[list]
    truncated: bool  # True if the query returned more rows than the limit
    elapsed_s: float = 0.0


@dataclass
class StoredQuery:
    """A validated query and, once executed, its rows."""

    question: str
    sql: str
    tables: list[str] = field(default_factory=list)
    result: QueryRows | None = None


class QueryCache:
    """Keep the last validated queries, by id, for execute_sql and for the UI."""

    def __init__(self, max_entries: int = 200):
        """Create an empty cache.

        Args:
            max_entries: Queries kept; the oldest is dropped when the cache is full.
        """
        self.max_entries = max_entries
        self._queries: OrderedDict[str, StoredQuery] = OrderedDict()
        self._lock = threading.Lock()

    def put(self, query: StoredQuery) -> str:
        """Store a query and return its new id.

        Args:
            query: The validated query.

        Returns:
            A random id, hard to guess.
        """
        query_id = secrets.token_urlsafe(9)
        with self._lock:
            self._queries[query_id] = query
            while len(self._queries) > self.max_entries:
                self._queries.popitem(last=False)
        return query_id

    def get(self, query_id: str) -> StoredQuery | None:
        """Return a stored query.

        Args:
            query_id: The id returned by put.

        Returns:
            The query, or None if it is unknown or was dropped.
        """
        with self._lock:
            return self._queries.get(query_id)


def run_read_only(
    pool: oracledb.ConnectionPool, sql: str, max_rows: int, timeout_s: int
) -> QueryRows:
    """Execute a query with the read-only data DB user, a row limit and a timeout.

    Args:
        pool: Pool of the read-only data DB user.
        sql: The query; it must pass the read-only check.
        max_rows: Rows fetched; the others are not read.
        timeout_s: Maximum time of the query, in seconds.

    Returns:
        Columns and rows, as JSON-ready values.

    Raises:
        UnsafeSQLError: If the SQL is not a single read-only query.
        oracledb.DatabaseError: If the query fails or takes too long.
    """
    check_read_only(sql)
    with pool.acquire() as conn:
        conn.call_timeout = timeout_s * 1000
        with conn.cursor() as cur:
            cur.execute(sql)
            columns = [description[0] for description in cur.description]
            rows = cur.fetchmany(max_rows + 1)
        conn.rollback()
    truncated = len(rows) > max_rows
    json_rows = [[to_json_value(value) for value in row] for row in rows[:max_rows]]
    return QueryRows(columns, json_rows, truncated)


def to_json_value(value: object) -> object:
    """Convert a value fetched from Oracle to a value that JSON can carry.

    Args:
        value: A column value.

    Returns:
        int or float for numbers, ISO text for dates, text for anything else
        that is not a JSON type.
    """
    if value is None or isinstance(value, bool | int | float | str):
        return value
    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, dt.datetime | dt.date):
        return value.isoformat()
    return str(value)
