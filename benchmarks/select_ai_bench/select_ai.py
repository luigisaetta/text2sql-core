"""
Author: L. Saetta
Date last modified: 2026-12-21
License: MIT
Description: Select AI as an SQL generator for SQLEvaluator: showsql, then the usual checks.

Select AI (DBMS_CLOUD_AI.GENERATE with action showsql) only returns the SQL: it does not
execute it. The SQL then goes through check_read_only and EXPLAIN PLAN, as the SQL of
text2sql-core. Select AI reports neither its tokens nor the tables it chose: the tokens
stay 0 and the tables are the ones named in the SQL.
"""

from __future__ import annotations

import time

import oracledb

from text2sql_core.evaluation import tables_in_sql
from text2sql_core.models import GenerationResult
from text2sql_core.sql_guard import SQLValidator, extract_sql

GENERATE_SQL = """
BEGIN
  :answer := DBMS_CLOUD_AI.GENERATE(
    prompt => :question, profile_name => :profile, action => 'showsql');
END;"""

# FORCE: no error if the profile does not exist yet
CREATE_PROFILE_SQL = """
BEGIN
  DBMS_CLOUD_AI.DROP_PROFILE(profile_name => :profile, force => TRUE);
  DBMS_CLOUD_AI.CREATE_PROFILE(profile_name => :profile, attributes => :attributes);
END;"""


def create_profile(pool: oracledb.ConnectionPool, profile: str, attributes: str) -> None:
    """Create the Select AI profile, replacing the one with the same name.

    Args:
        pool: Pool of the data DB user: the profile is created in its schema.
        profile: The profile name.
        attributes: The attributes as JSON (see config.profile_attributes).
    """
    with pool.acquire() as conn, conn.cursor() as cur:
        cur.execute(CREATE_PROFILE_SQL, profile=profile, attributes=attributes)


class SelectAIGenerator:
    """Generate the SQL of a question with Select AI; same interface as SQLGenerator."""

    def __init__(
        self,
        pool: oracledb.ConnectionPool,
        profile: str,
        owner: str,
        timeout_s: int,
        validator: SQLValidator | None = None,
    ):
        """Create the generator.

        Args:
            pool: Pool of the data DB user, the owner of the profile.
            profile: The Select AI profile name.
            owner: The schema owner, to find the tables in the generated SQL.
            timeout_s: Maximum wait for one Select AI answer, in seconds.
            validator: Checks the SQL (read-only, EXPLAIN PLAN); None for one on the pool.
        """
        self.pool = pool
        self.profile = profile
        self.owner = owner
        self.timeout_s = timeout_s
        self.validator = validator or SQLValidator(pool)

    def ask(self, question: str) -> str:
        """Ask Select AI for the SQL of a question.

        Args:
            question: The question in natural language.

        Returns:
            The answer of Select AI, as it is.

        Raises:
            oracledb.DatabaseError: If the call fails (credential, model, timeout).
        """
        with self.pool.acquire() as conn:
            conn.call_timeout = self.timeout_s * 1000
            with conn.cursor() as cur:
                answer = cur.var(oracledb.DB_TYPE_CLOB)
                cur.execute(GENERATE_SQL, answer=answer, question=question, profile=self.profile)
                value = answer.getvalue()
        if value is None:
            return ""
        return value.read() if hasattr(value, "read") else str(value)

    def generate(self, question: str) -> GenerationResult:
        """Generate and validate the SQL of a question.

        Args:
            question: The question in natural language.

        Returns:
            The result; valid is False if Select AI fails or its SQL does not pass the checks.
        """
        start = time.perf_counter()
        sql, error = self._sql_or_error(question)
        tables = tables_in_sql(sql, self.owner) if sql else []
        return GenerationResult(
            question=question,
            sql=sql,
            valid=error is None,
            attempts=1,
            tables=tables,
            error=error,
            elapsed_s=time.perf_counter() - start,
        )

    def _sql_or_error(self, question: str) -> tuple[str | None, str | None]:
        """Ask Select AI and check its SQL.

        Args:
            question: The question in natural language.

        Returns:
            The SQL (None if there is none) and the error (None if the SQL is valid).
        """
        try:
            answer = self.ask(question)
        except oracledb.DatabaseError as e:
            first_line = (str(e).strip().splitlines() or [""])[0]
            return None, f"Select AI failed: {first_line}"
        sql = extract_sql(answer)
        if sql is None:
            return None, f"no SQL in the Select AI answer: {answer.strip()[:200]}"
        return sql, self.validator.validate(sql)
