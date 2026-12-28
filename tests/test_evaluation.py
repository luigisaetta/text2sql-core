"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Tests of the SQL test battery: cases file, comparison, evaluator, report.
"""

import datetime
import json
from decimal import Decimal
from pathlib import Path

import pytest

from text2sql_core.config import (
    DBSettings,
    EmbeddingSettings,
    EvaluationConfig,
    LLMSettings,
    ProviderSettings,
    Settings,
)
from text2sql_core.evaluation import (
    QueryResult,
    SQLCase,
    SQLEvaluator,
    check_retrieval,
    compare_results,
    default_report_path,
    load_cases,
    normalize_value,
    passed_without_needed,
    report_as_dict,
    tables_in_sql,
    write_report,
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


def test_tables_in_sql():
    """Tables of the schema, qualified or not; other schemas and WITH names are left out."""
    sql = (
        "WITH totals AS (SELECT cust_id, SUM(amount_sold) a FROM SH.SALES GROUP BY cust_id) "
        "SELECT c.cust_id FROM totals t JOIN customers c ON c.cust_id = t.cust_id "
        "WHERE EXISTS (SELECT 1 FROM SH.COUNTRIES co WHERE co.country_id = c.country_id) "
        "AND c.cust_id IN (SELECT id FROM OTHER.BLACKLIST)"
    )
    assert tables_in_sql(sql, "SH") == ["COUNTRIES", "CUSTOMERS", "SALES"]


def test_dual_is_not_a_needed_table():
    """DUAL is left out, qualified or not, so it never counts as a table missing from the prompt."""
    sql = "SELECT (SELECT COUNT(*) FROM SH.SALES) AS a, (SELECT 1 FROM sys.dual) AS b FROM dual"
    assert tables_in_sql(sql, "SH") == ["SALES"]


def test_tables_of_the_shipped_cases_are_found():
    """Every expected query of the SH file is parsed and has at least one table."""
    for case in load_cases(ROOT / "examples" / "sql_cases_sh.json").cases:
        assert tables_in_sql(case.sql, "SH"), case.id


def test_check_retrieval():
    """Ranks are 1-based; a table out of the hits has no rank."""
    check = check_retrieval(
        ["SALES", "TIMES", "COSTS"], [("TIMES", 0.9), ("X", 0.8), ("SALES", 0.7)], ["SALES"]
    )
    assert check.ranks == {"SALES": 3, "TIMES": 1, "COSTS": None}
    assert check.worst_rank == 3 and check.not_found == ["COSTS"]
    assert check.hits == 3
    assert check.describe(passed=False) == (
        "search: SALES #3, TIMES #1, COSTS not found of 3 hits · prompt 1/3 (missing TIMES, COSTS)"
    )
    assert check.describe(passed=True).endswith("(passed without TIMES, COSTS)")
    assert check.missing == ["TIMES", "COSTS"]


def test_evaluator_measures_the_retrieval_without_changing_the_outcome():
    """The retrieval check is attached to the outcome and shown in the progress line."""
    generator = FakeGenerator({"q1": "SELECT N AS X FROM T"})
    evaluator = SQLEvaluator(
        generator,
        _fake_database,
        EvaluationConfig(),
        search=lambda question: [("OTHER", 0.9), ("T", 0.5)],
        owner="SH",
    )
    lines = []
    report = evaluator.run([SQLCase("same", "q1", "SELECT N FROM T")], lines.append)
    outcome = report.outcomes[0]
    assert outcome.passed
    assert outcome.retrieval.ranks == {"T": 2}
    assert "✔ same result (2 rows) · search: T #2 of 2 hits · prompt 0/1" in lines[0]
    assert "(passed without T)" in lines[0]
    assert passed_without_needed(report) == ["same"]


def _report_settings():
    """Settings with secrets and connection details that must not reach a report."""
    db = DBSettings("reader", "db-secret", "mydb_high", wallet_dir="/private/wallet")
    return Settings(
        data_db=db,
        store_db=db,
        schema_owner="SH",
        provider=ProviderSettings("oci", region="eu-frankfurt-1", compartment_id="ocid1.secret"),
        llm=LLMSettings(model="openai.gpt-x/test"),
        embeddings=EmbeddingSettings(model="emb"),
    )


def test_report_has_settings_summary_and_cases_without_secrets(tmp_path):
    """The report keeps models, totals and each case, but no password, DSN or compartment."""
    generator = FakeGenerator({"q1": "SELECT N AS X FROM T", "q2": None})
    evaluator = SQLEvaluator(
        generator,
        _fake_database,
        EvaluationConfig(),
        search=lambda question: [("T", 0.9)],
        owner="SH",
    )
    cases = [SQLCase("same", "q1", "SELECT N FROM T"), SQLCase("invalid", "q2", "SELECT N FROM T")]
    report = evaluator.run(cases)

    data = report_as_dict(report, _report_settings(), Path("cases.json"), "sa")
    target = tmp_path / "reports" / "run.json"
    write_report(target, data)
    text = target.read_text(encoding="utf-8")

    for secret in ("db-secret", "mydb_high", "/private/wallet", "ocid1.secret", "reader"):
        assert secret not in text
    saved = json.loads(text)
    assert saved["settings"]["llm"]["model"] == "openai.gpt-x/test"
    assert saved["settings"]["provider"] == {
        "name": "oci",
        "auth": "user_principal",
        "region": "eu-frankfurt-1",
    }
    assert saved["settings"]["index"] == {
        "views": False,
        "column_values": False,
        "max_values": 20,
        "values_exclude": None,
    }
    assert saved["only"] == "sa" and saved["schema_owner"] == "SH"
    summary = saved["summary"]
    assert (summary["cases"], summary["passed"], summary["failed"]) == (2, 1, 1)
    assert summary["accuracy_pct"] == 50.0 and summary["failed_ids"] == ["invalid"]
    assert summary["needed_tables"] == 2 and summary["needed_not_in_search"] == 0
    assert summary["passed_without_needed_ids"] == ["same"]  # T never reached the prompt
    first = saved["cases"][0]
    assert first["passed"] and first["attempts"] == 1
    assert first["generated_sql"] == "SELECT N AS X FROM T"
    assert first["retrieval"]["ranks"] == {"T": 1}
    assert saved["cases"][1]["reason"].startswith("no valid SQL")


def test_default_report_path_names_time_model_and_cases():
    """The default name has the time, the model (made safe for a file name) and the cases."""
    path = default_report_path(_report_settings(), Path("examples/sql_cases_sh_ita.json"))
    assert path.parent == Path("eval-reports")
    assert path.name.endswith("-openai.gpt-x-test-sql_cases_sh_ita.json")
    stamp = path.name[:15]
    datetime.datetime.strptime(stamp, "%Y%m%d-%H%M%S")
