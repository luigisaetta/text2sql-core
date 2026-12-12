"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: SQL test battery: compare the result of the generated SQL with the expected one.

The same question can be answered by different queries, so the two queries are not compared
as text: both are executed (read-only user, read-only check, row limit, timeout) and their
results are compared. Column names, column order and extra columns in the generated result
do not matter; row order matters only for the cases marked "ordered".
This is the only place where generated SQL is executed.
"""

from __future__ import annotations

import datetime
import json
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path

import oracledb

from .config import EvaluationConfig, safe_identifier
from .generator import SQLGenerator
from .indexer import Progress, format_duration
from .sql_guard import check_read_only


@dataclass(frozen=True)
class SQLCase:
    """One test of the battery: a question and a query that answers it correctly."""

    id: str
    question: str
    sql: str
    # True when the question asks for a ranking, so the row order is part of the answer
    ordered: bool = False


@dataclass(frozen=True)
class CaseFile:
    """The content of a cases file: the schema it is written for and its cases."""

    schema_owner: str
    cases: list[SQLCase]


@dataclass(frozen=True)
class QueryResult:
    """Columns and rows returned by a query."""

    columns: list[str]
    rows: list[tuple]


@dataclass
class CaseOutcome:
    """The outcome of one case."""

    case: SQLCase
    passed: bool
    reason: str
    generated_sql: str | None = None
    elapsed_s: float = 0.0


@dataclass
class EvaluationReport:
    """The outcomes of a run of the battery."""

    outcomes: list[CaseOutcome] = field(default_factory=list)
    elapsed_s: float = 0.0

    @property
    def passed(self) -> int:
        """Number of cases passed.

        Returns:
            The count.
        """
        return sum(1 for outcome in self.outcomes if outcome.passed)

    def __str__(self) -> str:
        """Summarize the run on one line.

        Returns:
            Passed cases, total and percentage.
        """
        total = len(self.outcomes)
        percent = round(100 * self.passed / total) if total else 0
        return f"passed {self.passed}/{total} ({percent}%)"


def load_cases(path: str | Path) -> CaseFile:
    """Load a cases file.

    File format:
        {"schema_owner": "SH",
         "cases": [{"id": "...", "question": "...", "sql": "...", "ordered": false}]}

    Args:
        path: The JSON file.

    Returns:
        The schema owner and the cases.

    Raises:
        ValueError: If a case misses a field or two cases have the same id.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    cases = []
    for number, item in enumerate(data.get("cases", []), start=1):
        missing = [key for key in ("id", "question", "sql") if not item.get(key)]
        if missing:
            raise ValueError(f"case {number} of {path}: missing {', '.join(missing)}")
        cases.append(SQLCase(item["id"], item["question"], item["sql"], item.get("ordered", False)))
    ids = Counter(case.id for case in cases)
    duplicated = sorted(case_id for case_id, count in ids.items() if count > 1)
    if duplicated:
        raise ValueError(f"{path}: duplicated case ids {', '.join(duplicated)}")
    return CaseFile(safe_identifier(data.get("schema_owner", "")), cases)


class OracleQueryRunner:
    """Execute a read-only query on the data DB, with a row limit and a timeout."""

    def __init__(self, pool: oracledb.ConnectionPool, max_rows: int, timeout_s: int):
        """Create the runner.

        Args:
            pool: Pool of the read-only data DB user.
            max_rows: Queries returning more rows than this fail.
            timeout_s: Maximum time of a query, in seconds.
        """
        self.pool = pool
        self.max_rows = max_rows
        self.timeout_s = timeout_s

    def run(self, sql: str) -> QueryResult:
        """Execute the query and fetch its rows.

        Args:
            sql: The query; it must pass the read-only check.

        Returns:
            Columns and rows.

        Raises:
            UnsafeSQLError: If the SQL is not a single read-only query.
            ValueError: If the query returns more than max_rows rows.
            oracledb.DatabaseError: If the query fails or takes too long.
        """
        check_read_only(sql)
        with self.pool.acquire() as conn:
            conn.call_timeout = self.timeout_s * 1000
            with conn.cursor() as cur:
                cur.execute(sql)
                columns = [description[0] for description in cur.description]
                rows = cur.fetchmany(self.max_rows + 1)
            conn.rollback()
        if len(rows) > self.max_rows:
            raise ValueError(f"more than {self.max_rows} rows (raise [evaluation] max_rows)")
        return QueryResult(columns, rows)


def normalize_value(value: object, decimals: int) -> object:
    """Make equal values compare equal, whatever query produced them.

    Numbers are rounded (a SUM or an AVG can differ in the last digits), strings lose
    the trailing blanks of CHAR columns, and a date at midnight equals the same DATE.

    Args:
        value: A value from a row.
        decimals: Decimal places kept for numbers.

    Returns:
        The normalized value.
    """
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float, Decimal)):
        return round(float(value), decimals)
    if isinstance(value, str):
        return value.rstrip()
    if isinstance(value, datetime.datetime) and value.time() == datetime.time(0):
        return value.date()
    return value


def compare_results(
    expected: QueryResult, actual: QueryResult, ordered: bool, decimals: int
) -> str | None:
    """Compare the result of the generated query with the expected one.

    Each expected column must match a different column of the generated result with the
    same values (names and position do not matter, extra columns are allowed); then the
    rows, reduced to those columns, must be the same (in the same order if ordered).

    Args:
        expected: Result of the expected query.
        actual: Result of the generated query.
        ordered: Compare the row order too.
        decimals: Decimal places kept for numbers.

    Returns:
        None if the results match, otherwise the reason why not.
    """
    if len(actual.rows) != len(expected.rows):
        return f"expected {_rows(len(expected.rows))}, got {len(actual.rows)}"
    if not expected.rows:
        return None  # both empty
    expected_rows = _normalize_rows(expected.rows, decimals)
    actual_rows = _normalize_rows(actual.rows, decimals)

    mapping, unmatched = _match_columns(expected_rows, actual_rows)
    if unmatched is not None:
        name = expected.columns[unmatched]
        return f"no column of the generated result has the values of {name}"
    projected = [tuple(row[index] for index in mapping) for row in actual_rows]
    if ordered:
        if projected != expected_rows:
            return "same rows, but in a different order"
    elif Counter(projected) != Counter(expected_rows):
        return "the columns have the same values, but they are combined in different rows"
    return None


def _normalize_rows(rows: list[tuple], decimals: int) -> list[tuple]:
    """Normalize every value of the rows.

    Args:
        rows: The rows.
        decimals: Decimal places kept for numbers.

    Returns:
        The normalized rows.
    """
    return [tuple(normalize_value(value, decimals) for value in row) for row in rows]


def _match_columns(
    expected_rows: list[tuple], actual_rows: list[tuple]
) -> tuple[list[int], int | None]:
    """Find, for each expected column, a column of the generated result with the same values.

    Args:
        expected_rows: Normalized expected rows (at least one).
        actual_rows: Normalized generated rows, as many as the expected ones.

    Returns:
        The index of the matching generated column for each expected column, and the
        index of the first expected column without a match (None if all match).
    """
    n_actual = len(actual_rows[0])
    actual_values = [Counter(row[i] for row in actual_rows) for i in range(n_actual)]
    mapping: list[int] = []
    for column in range(len(expected_rows[0])):
        values = Counter(row[column] for row in expected_rows)
        match = next(
            (i for i in range(n_actual) if i not in mapping and actual_values[i] == values),
            None,
        )
        if match is None:
            return mapping, column
        mapping.append(match)
    return mapping, None


class SQLEvaluator:
    """Run the battery: generate the SQL of each case and compare the two results."""

    def __init__(
        self,
        generator: SQLGenerator,
        run_query: Callable[[str], QueryResult],
        config: EvaluationConfig,
    ):
        """Create the evaluator.

        Args:
            generator: Generates the SQL of a question.
            run_query: Executes a read-only query (e.g. OracleQueryRunner.run).
            config: Comparison settings.
        """
        self.generator = generator
        self.run_query = run_query
        self.config = config

    def evaluate(self, case: SQLCase) -> CaseOutcome:
        """Evaluate one case.

        Args:
            case: The case.

        Returns:
            Whether the generated SQL gives the expected result, and why not.
        """
        start = time.perf_counter()
        try:
            expected = self.run_query(case.sql)
        except Exception as e:  # a broken case must not stop the battery
            return CaseOutcome(case, False, f"the expected SQL fails: {_first_line(e)}")

        result = self.generator.generate(case.question)
        outcome = CaseOutcome(case, False, "", result.sql)
        if not result.valid:
            outcome.reason = f"no valid SQL after {result.attempts} attempts: {result.error}"
        else:
            try:
                actual = self.run_query(result.sql)
                difference = compare_results(expected, actual, case.ordered, self.config.decimals)
                outcome.passed = difference is None
                outcome.reason = difference or f"same result ({_rows(len(expected.rows))})"
            except Exception as e:
                outcome.reason = f"the generated SQL fails: {_first_line(e)}"
        outcome.elapsed_s = time.perf_counter() - start
        return outcome

    def run(self, cases: list[SQLCase], progress: Progress | None = None) -> EvaluationReport:
        """Evaluate all the cases, one progress line each.

        Args:
            cases: The cases.
            progress: Receives a line for each case; None is silent.

        Returns:
            The report.
        """
        start = time.perf_counter()
        report = EvaluationReport()
        width = min(30, max((len(case.id) for case in cases), default=0))
        for position, case in enumerate(cases, start=1):
            outcome = self.evaluate(case)
            report.outcomes.append(outcome)
            if progress:
                symbol = "✔" if outcome.passed else "✘"
                counter = f"[{position}/{len(cases)}]".ljust(len(f"[{len(cases)}/{len(cases)}]"))
                progress(
                    f"{counter} {case.id:<{width}} {symbol} {outcome.reason} "
                    f"({format_duration(outcome.elapsed_s)})"
                )
        report.elapsed_s = time.perf_counter() - start
        return report


def _rows(count: int) -> str:
    """Say a number of rows in English.

    Args:
        count: The number of rows.

    Returns:
        "1 row" or "<count> rows".
    """
    return "1 row" if count == 1 else f"{count} rows"


def _first_line(error: Exception) -> str:
    """Keep the first line of an error message (Oracle adds a help link below).

    Args:
        error: The error.

    Returns:
        The first line.
    """
    text = str(error).strip()
    return text.splitlines()[0] if text else type(error).__name__
