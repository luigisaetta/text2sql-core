"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: Tests of the console helpers and of the banner and summary of t2sql eval.
"""

from pathlib import Path

from text2sql_core.cli import _verdict, eval_banner, eval_summary
from text2sql_core.config import (
    DBSettings,
    EmbeddingSettings,
    LLMSettings,
    ProviderSettings,
    RetrievalConfig,
    Settings,
)
from text2sql_core.console import bar, box, paint
from text2sql_core.evaluation import CaseOutcome, EvaluationReport, SQLCase, check_retrieval
from text2sql_core.models import TokenUsage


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
    assert "Cases        20 " in text and "Only ids     sales " in text and "cases.json" in text
    assert "my-llm (oci, eu-frankfurt-1)" in text and "my-embed" in text
    assert "k_search 15, candidates 12, rerank to 6 tables" in text
    assert "References   up to 6 tables referenced by the candidates" in text
    assert "secret" not in text


def test_eval_summary_and_verdict():
    """The summary counts the cases and lists the failed ones; the verdict follows."""
    report = _report([("a", True), ("b", False), ("c", True), ("d", True)])
    text = eval_summary(report, RetrievalConfig())
    assert "✔ 3 passed   ✘ 1 failed   (4 cases)" in text
    assert "75%" in text
    assert "40s in total, 10s per case" in text
    assert "Failed" in text and " b " in text
    assert "Retrieval" not in text  # no retrieval checks in this report
    assert _verdict(report) == "✘ 1 of 4 cases failed"
    assert _verdict(_report([("a", True)])) == "✔ The case passed"
    assert _verdict(EvaluationReport()).startswith("! No case to run")


def _retrieval_report(ranking):
    """Build a passed case that needs SALES and TIMES, with the given search ranking."""
    report = _report([("a", True)])
    report.outcomes[0].retrieval = check_retrieval(["SALES", "TIMES"], ranking, ["SALES"])
    return report


def test_eval_summary_reports_the_margin_of_the_search():
    """All needed tables within the candidates: how far the farthest is, and the margin."""
    report = _retrieval_report([("SALES", 0.9), ("X", 0.5), ("TIMES", 0.4)])
    text = eval_summary(report, RetrievalConfig(candidates=12))
    assert "1/2 needed tables reached the generation" in text
    assert "passed without a needed table: 1 (check their answers)" in text
    assert "every needed table within the first 3 hits" in text
    assert "the reranker sees the first 12: 9 of margin" in text


def test_eval_summary_advises_on_candidates_and_k_search():
    """A table after the candidates asks for more candidates; one not found, for k_search."""
    report = _retrieval_report([("SALES", 0.9), ("X", 0.5), ("TIMES", 0.4)])
    text = eval_summary(report, RetrievalConfig(candidates=2))
    assert "1 needed tables after hit #2: never reranked" in text
    assert "raise [retrieval] candidates to at least 3" in text

    report = _retrieval_report([("SALES", 0.9)])
    text = eval_summary(report, RetrievalConfig(k_search=1))
    assert "1 needed tables not in the 1 hits" in text
    assert "raise [retrieval] k_search" in text


def test_eval_summary_reports_the_tokens():
    """Total tokens and LLM calls of the run, and the average per case."""
    report = _report([("a", True), ("b", True)])
    report.outcomes[0].usage = TokenUsage(2, 3000, 500, 300)
    report.outcomes[1].usage = TokenUsage(3, 1000, 100, 0)
    text = eval_summary(report, RetrievalConfig())
    assert "4,000 in + 600 out = 4,600" in text
    assert "5 LLM calls, 300 reasoning, 2,300 per case" in text
