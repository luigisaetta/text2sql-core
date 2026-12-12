"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests of the console helpers and of the banner and summary of t2s eval.
"""

from pathlib import Path

from text2sql_core.cli import _verdict, eval_banner, eval_summary
from text2sql_core.config import (
    DBSettings,
    EmbeddingSettings,
    LLMSettings,
    ProviderSettings,
    Settings,
)
from text2sql_core.console import bar, box, paint
from text2sql_core.evaluation import CaseOutcome, EvaluationReport, SQLCase


def _report(results):
    """Build a report with one outcome per (id, passed) pair."""
    outcomes = [
        CaseOutcome(SQLCase(case_id, "q", "SELECT 1 FROM dual"), passed, "r")
        for case_id, passed in results
    ]
    return EvaluationReport(outcomes, elapsed_s=40.0)


def test_box_lines_have_the_same_width():
    """Every line of a box is as wide as the box; long values are shortened on the left."""
    text = box("Title", [("Cases", "20 from " + "x/" * 60 + "cases.json"), ("Schema", "SH")])
    lines = text.splitlines()
    assert {len(line) for line in lines} == {74}
    assert "…" in lines[1] and lines[1].endswith("cases.json │")


def test_bar_and_paint():
    """The bar has a fixed width; colors are added only when enabled."""
    assert bar(0.5, 10) == "█████░░░░░"
    assert bar(1.5, 4) == "████"
    assert paint("ok", "32", False) == "ok"
    assert paint("ok", "32", True) == "\033[32mok\033[0m"


def test_eval_banner_names_cases_schema_and_models():
    """The banner shows what is going to run."""
    settings = Settings(
        data_db=DBSettings("reader", "secret", "db_high"),
        store_db=DBSettings("reader", "secret", "db_high"),
        schema_owner="SH",
        provider=ProviderSettings("oci", "user_principal", region="eu-frankfurt-1"),
        llm=LLMSettings(model="my-llm"),
        embeddings=EmbeddingSettings(model="my-embed"),
    )
    text = eval_banner(settings, Path("cases.json"), 20, "sales")
    assert "20 (ids matching 'sales')" in text and "cases.json" in text
    assert "my-llm (oci, eu-frankfurt-1)" in text and "my-embed" in text
    assert "secret" not in text


def test_eval_summary_and_verdict():
    """The summary counts the cases and lists the failed ones; the verdict follows."""
    report = _report([("a", True), ("b", False), ("c", True), ("d", True)])
    text = eval_summary(report)
    assert "✔ 3 passed   ✘ 1 failed   (4 cases)" in text
    assert "75%" in text
    assert "40s in total, 10s per case" in text
    assert "Failed" in text and " b " in text
    assert _verdict(report) == "✘ 1 of 4 cases failed"
    assert _verdict(_report([("a", True)])) == "✔ The case passed"
    assert _verdict(EvaluationReport()).startswith("! No case to run")
