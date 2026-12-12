"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests of the SQL test battery: cases file, result comparison and evaluator.
"""

import datetime
import json
from decimal import Decimal
from pathlib import Path

import pytest

from text2sql_core.config import EvaluationConfig
from text2sql_core.evaluation import (
    QueryResult,
    SQLCase,
    SQLEvaluator,
    compare_results,
    load_cases,
    normalize_value,
)
from text2sql_core.models import GenerationResult

ROOT = Path(__file__).resolve().parent.parent


def _result(columns, rows):
    """Build a query result."""
    return QueryResult(list(columns), list(rows))


def test_shipped_cases_file_is_valid():
    """The SH cases file loads, with unique ids and read-only queries."""
    case_file = load_cases(ROOT / "examples" / "sql_cases_sh.json")
    assert case_file.schema_owner == "SH"
    assert len(case_file.cases) >= 10
    for case in case_file.cases:
        assert case.sql.upper().startswith(("SELECT", "WITH"))


def test_cases_file_errors(tmp_path):
    """A case without SQL and duplicated ids are rejected."""
    path = tmp_path / "cases.json"
    path.write_text(json.dumps({"cases": [{"id": "a", "question": "q"}]}), encoding="utf-8")
    with pytest.raises(ValueError, match="missing sql"):
        load_cases(path)

    case = {"id": "a", "question": "q", "sql": "SELECT 1 FROM dual"}
    path.write_text(json.dumps({"cases": [case, case]}), encoding="utf-8")
    with pytest.raises(ValueError, match="duplicated case ids a"):
        load_cases(path)


def test_normalize_value():
    """Numbers are rounded, CHAR padding and midnight times are ignored."""
    assert normalize_value(Decimal("10.004"), 2) == normalize_value(10, 2)
    assert normalize_value("AB  ", 2) == "AB"
    midnight = datetime.datetime(2001, 1, 1)
    assert normalize_value(midnight, 2) == datetime.date(2001, 1, 1)
    assert normalize_value(None, 2) is None


def test_names_order_and_extra_columns_do_not_matter():
    """Same values with other names, another column order and an extra column match."""
    expected = _result(["COUNTRY", "TOTAL"], [("Italy", 10.0), ("France", 20.0)])
    actual = _result(
        ["SUM_AMOUNT", "COUNTRY_ID", "COUNTRY_NAME"],
        [(20.001, 2, "France"), (10, 1, "Italy")],
    )
    assert compare_results(expected, actual, ordered=False, decimals=2) is None


def test_different_row_count_or_values_fail():
    """A missing row or a different value is reported."""
    expected = _result(["C", "N"], [("a", 1), ("b", 2)])
    assert "expected 2 rows, got 1" in compare_results(
        expected, _result(["C", "N"], [("a", 1)]), False, 2
    )
    reason = compare_results(expected, _result(["C", "N"], [("a", 1), ("b", 3)]), False, 2)
    assert "values of N" in reason


def test_values_combined_in_other_rows_fail():
    """The same column values paired differently are not the same answer."""
    expected = _result(["C", "N"], [("a", 1), ("b", 2)])
    actual = _result(["C", "N"], [("a", 2), ("b", 1)])
    assert "different rows" in compare_results(expected, actual, False, 2)


def test_row_order_matters_only_when_ordered():
    """Reversed rows match an unordered case and fail an ordered one."""
    expected = _result(["C"], [("a",), ("b",)])
    actual = _result(["C"], [("b",), ("a",)])
    assert compare_results(expected, actual, ordered=False, decimals=2) is None
    assert "different order" in compare_results(expected, actual, ordered=True, decimals=2)


def test_empty_results_match():
    """Two empty results are the same answer."""
    assert compare_results(_result(["C"], []), _result(["X", "Y"], []), False, 2) is None


class FakeGenerator:
    """Return a fixed SQL (or a failure) for each question."""

    def __init__(self, answers):
        """Map each question to its SQL; None means no valid SQL."""
        self.answers = answers

    def generate(self, question):
        """Return the scripted result."""
        sql = self.answers[question]
        error = None if sql else "ORA-00942: table or view does not exist"
        return GenerationResult(question, sql, sql is not None, 1, [], error)


def _fake_database(sql):
    """Execute a query of the fake database: only the known texts answer."""
    results = {
        "SELECT N FROM T": _result(["N"], [(1,), (2,)]),
        "SELECT N AS X FROM T": _result(["X"], [(2,), (1,)]),
        "SELECT 1 FROM T": _result(["ONE"], [(1,), (1,)]),
    }
    if sql not in results:
        raise RuntimeError("ORA-00904: invalid identifier\nHelp: https://example")
    return results[sql]


def test_evaluator_reports_each_kind_of_outcome():
    """Pass, wrong result, no valid SQL, failing generated SQL and broken expected SQL."""
    cases = [
        SQLCase("same", "q1", "SELECT N FROM T"),
        SQLCase("wrong", "q2", "SELECT N FROM T"),
        SQLCase("invalid", "q3", "SELECT N FROM T"),
        SQLCase("fails", "q4", "SELECT N FROM T"),
        SQLCase("broken", "q5", "SELECT BAD FROM T"),
    ]
    generator = FakeGenerator(
        {
            "q1": "SELECT N AS X FROM T",
            "q2": "SELECT 1 FROM T",
            "q3": None,
            "q4": "SELECT Z FROM T",
            "q5": "SELECT N FROM T",
        }
    )
    lines = []
    report = SQLEvaluator(generator, _fake_database, EvaluationConfig()).run(cases, lines.append)

    reasons = {outcome.case.id: outcome.reason for outcome in report.outcomes}
    assert [outcome.passed for outcome in report.outcomes] == [True, False, False, False, False]
    assert reasons["same"] == "same result (2 rows)"
    assert "values of N" in reasons["wrong"]
    assert reasons["invalid"].startswith("no valid SQL after 1 attempts")
    assert reasons["fails"] == "the generated SQL fails: ORA-00904: invalid identifier"
    assert reasons["broken"].startswith("the expected SQL fails")
    assert str(report) == "passed 1/5 (20%)"
    assert lines[0].startswith("[1/5] same") and "✔" in lines[0]
    assert "✘" in lines[1]
