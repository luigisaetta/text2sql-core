"""
Author: L. Saetta
Date last modified: 2026-12-23
License: MIT
Description: The requests of the agent saved in the store DB, for the admin pages.

One table, <table_prefix>ACTIVITY, in the schema of the index (the store user): one row
per request with its JSON record (question, queries, SQL, tables, tokens, answer, never
the rows of the results) and the feedback of the user. It is created at the first start
with [agent.admin] enabled. The writes go through one background thread, in order: the
answer to the user never waits for the database, and a feedback is never written before
its request. A failed write is logged and dropped: the agent keeps working. The requests
older than [agent.admin] retention_days are deleted once a day, at the first save.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import oracledb

from text2sql_core.config import safe_identifier

log = logging.getLogger(__name__)

ORA_NAME_ALREADY_USED = 955
NOTE_CHARS = 2000  # longest feedback note saved


def history_table_name(prefix: str) -> str:
    """Return the name of the table of the saved requests.

    Args:
        prefix: The prefix of the index tables, e.g. "T2S_".

    Returns:
        The table name, e.g. "T2S_ACTIVITY".

    Raises:
        ValueError: If the prefix is not a simple Oracle identifier.
    """
    return f"{safe_identifier(prefix)}ACTIVITY"


def read_detail(detail: Any) -> dict[str, Any]:
    """Read the JSON record of a request as fetched from the detail column.

    Args:
        detail: The fetched value. On Oracle 23ai python-oracledb returns a column with an
            IS JSON check already parsed (a dict); otherwise a string, bytes or a LOB.

    Returns:
        The record as a dict.
    """
    if isinstance(detail, dict):
        return detail
    if hasattr(detail, "read"):
        detail = detail.read()
    return json.loads(detail)


def parse_time(text: str) -> dt.datetime:
    """Read the ISO start time of a request as a naive UTC datetime.

    Args:
        text: The time, e.g. "2026-12-20T10:15:00+00:00".

    Returns:
        The datetime in UTC, without time zone (as stored in a TIMESTAMP column).
    """
    moment = dt.datetime.fromisoformat(text)
    if moment.tzinfo is not None:
        moment = moment.astimezone(dt.UTC).replace(tzinfo=None)
    return moment


class OracleHistory:
    """The saved requests of one schema, in a table of the store DB."""

    def __init__(self, pool: oracledb.ConnectionPool, prefix: str, owner: str, retention_days: int):
        """Bind the history to a pool and a schema.

        Args:
            pool: The pool of the store DB.
            prefix: The prefix of the index tables.
            owner: The data schema whose requests are saved.
            retention_days: Older requests are deleted.
        """
        self.pool = pool
        self.table = history_table_name(prefix)
        self.owner = owner
        self.retention_days = retention_days
        self._cleaned_on: dt.date | None = None
        self._writer = ThreadPoolExecutor(max_workers=1, thread_name_prefix="history")

    def init_table(self) -> None:
        """Create the table and its index if they do not exist."""
        create_table = f"""
            CREATE TABLE {self.table} (
              id            VARCHAR2(64) NOT NULL,
              schema_owner  VARCHAR2(128) NOT NULL,
              started_at    TIMESTAMP NOT NULL,
              feedback      NUMBER(1),
              feedback_note VARCHAR2({NOTE_CHARS}),
              detail        CLOB CONSTRAINT {self.table}_DJ CHECK (detail IS JSON),
              CONSTRAINT {self.table}_PK PRIMARY KEY (id))"""
        create_index = f"CREATE INDEX {self.table}_TS ON {self.table}(schema_owner, started_at)"
        with self.pool.acquire() as conn, conn.cursor() as cur:
            for ddl in (create_table, create_index):
                try:
                    cur.execute(ddl)
                except oracledb.DatabaseError as error:
                    if error.args[0].code != ORA_NAME_ALREADY_USED:
                        raise

    def save(self, request: dict[str, Any]) -> None:
        """Queue the saving of a finished request.

        Args:
            request: The request as JSON (see activity.RequestRecord.as_dict).
        """
        today = dt.date.today()
        if self._cleaned_on != today:
            self._cleaned_on = today
            self._writer.submit(self._logged, self._delete_older, self.retention_days)
        self._writer.submit(self._logged, self._insert, request)

    def set_feedback(self, request_id: str, rating: int, note: str) -> None:
        """Queue the saving of the feedback of the user on a request.

        Args:
            request_id: The id of the request.
            rating: 1 (thumbs up) or -1 (thumbs down).
            note: An optional comment.
        """
        self._writer.submit(self._logged, self._update_feedback, request_id, rating, note)

    def load(self, days: int) -> list[dict[str, Any]]:
        """Read the requests of the last days, the newest first.

        Args:
            days: How many days back.

        Returns:
            The requests as JSON, with their feedback.
        """
        sql = f"""
            SELECT detail, feedback, feedback_note FROM {self.table}
             WHERE schema_owner = :o
               AND started_at >= SYS_EXTRACT_UTC(SYSTIMESTAMP) - NUMTODSINTERVAL(:d, 'DAY')
             ORDER BY started_at DESC"""
        requests = []
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, o=self.owner, d=days)
            for detail, feedback, note in cur:
                request = read_detail(detail)
                request["feedback"] = int(feedback) if feedback is not None else None
                request["feedback_note"] = note or ""
                requests.append(request)
        return requests

    def close(self) -> None:
        """Finish the queued writes."""
        self._writer.shutdown(wait=True)

    def _logged(self, write, *args) -> None:
        """Run a write, logging its error instead of raising it.

        Args:
            write: The method that writes.
            *args: Its arguments.
        """
        try:
            write(*args)
        except Exception as error:  # a lost row must never stop the agent
            log.warning("Could not save the activity in %s: %s", self.table, error)

    def _insert(self, request: dict[str, Any]) -> None:
        """Insert a request.

        Args:
            request: The request as JSON.
        """
        sql = f"""
            INSERT INTO {self.table} (id, schema_owner, started_at, feedback, feedback_note,
                                      detail)
            VALUES (:id, :o, :t, :f, :n, :d)"""
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.setinputsizes(d=oracledb.DB_TYPE_CLOB)
            cur.execute(
                sql,
                id=request["id"],
                o=self.owner,
                t=parse_time(request["started_at"]),
                f=request.get("feedback"),
                n=(request.get("feedback_note") or "")[:NOTE_CHARS] or None,
                d=json.dumps(request, default=str),
            )
            conn.commit()

    def _update_feedback(self, request_id: str, rating: int, note: str) -> None:
        """Write the feedback of a request.

        Args:
            request_id: The id of the request.
            rating: 1 or -1.
            note: The comment, possibly empty.
        """
        sql = f"UPDATE {self.table} SET feedback = :f, feedback_note = :n WHERE id = :id"
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, f=rating, n=note[:NOTE_CHARS] or None, id=request_id)
            conn.commit()

    def _delete_older(self, days: int) -> None:
        """Delete the requests older than some days.

        Args:
            days: The retention, in days.
        """
        sql = f"""
            DELETE FROM {self.table}
             WHERE started_at < SYS_EXTRACT_UTC(SYSTIMESTAMP) - NUMTODSINTERVAL(:d, 'DAY')"""
        with self.pool.acquire() as conn, conn.cursor() as cur:
            cur.execute(sql, d=days)
            conn.commit()
