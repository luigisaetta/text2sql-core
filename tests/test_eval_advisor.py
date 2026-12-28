"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Tests of the eval advisor in agent/eval_advisor: digest, tools, agent, output.
"""

from __future__ import annotations

import io
import json

import pytest
from eval_advisor import cli
from eval_advisor.advice import (
    Advice,
    AdviceBox,
    advise,
    build_agent,
    system_prompt,
    task_prompt,
)
from eval_advisor.output import Progress, banner, markdown_report, summary_text
from eval_advisor.reports import case_details_text, digest_text, load_digest
from eval_advisor.tools import (
    IndexAccess,
    build_tools,
    describe_tables_text,
    hints_text,
    search_ranks_text,
    split_names,
)
from locus.testing import FunctionModel, text, tool_call

from text2sql_core.config import RetrievalConfig

from .fakes import BagOfWordsEmbedder, InMemoryStore

SETTINGS = {
    "llm": {"model": "openai.model-a"},
    "retrieval": {"k_search": 8, "candidates": 8, "max_expanded": 6, "max_tables": 6},
}


def _case(case_id, passed, needed, in_prompt, reason="same result"):
    """Build one case of a report."""
    return {
        "id": case_id,
        "question": f"question of {case_id}",
        "passed": passed,
        "reason": reason,
        "expected_sql": "SELECT 1 FROM DUAL",
        "generated_sql": "SELECT 1 FROM DUAL",
        "attempts": 1,
        "prompt_tables": in_prompt,
        "retrieval": {
            "needed": needed,
            "ranks": {name: 1 for name in needed},
            "in_prompt": [name for name in needed if name in in_prompt],
            "hits": 8,
        },
    }


def _report(created, cases, model="openai.model-a", candidates=8):
    """Build a report of t2sql eval with the given cases."""
    settings = json.loads(json.dumps(SETTINGS))
    settings["llm"]["model"] = model
    settings["retrieval"]["candidates"] = candidates
    passed = sum(1 for case in cases if case["passed"])
    return {
        "created": created,
        "cases_file": "examples/cases_en.json",
        "settings": settings,
        "summary": {
            "cases": len(cases),
            "passed": passed,
            "needed_tables": 4,
            "needed_in_prompt": 3,
            "passed_without_needed_ids": [],
            "usage": {"input_tokens": 1000 * len(cases)},
        },
        "cases": cases,
    }


@pytest.fixture
def reports_dir(tmp_path):
    """Two runs: a retrieval failure fixed, a lucky pass, a flaky case, a solid case."""
    old = _report(
        "2026-12-18T10:00:00",
        [
            _case("sales_2001", False, ["ORDERS", "CALENDAR"], ["ORDERS"], "expected 1 row"),
            _case("lucky", True, ["ORDERS", "CALENDAR"], ["ORDERS"]),
            _case("flaky", True, ["ORDERS"], ["ORDERS"]),
            _case("solid", True, ["ORDERS"], ["ORDERS"]),
        ],
    )
    new = _report(
        "2026-12-19T10:00:00",
        [
            _case("sales_2001", True, ["ORDERS", "CALENDAR"], ["ORDERS", "CALENDAR"]),
            _case("lucky", True, ["ORDERS", "CALENDAR"], ["ORDERS"]),
            _case("flaky", False, ["ORDERS"], ["ORDERS"], "expected 2 rows, got 1"),
            _case("solid", True, ["ORDERS"], ["ORDERS"]),
        ],
        model="openai.model-b",
        candidates=6,
    )
    (tmp_path / "b.json").write_text(json.dumps(old))
    (tmp_path / "a.json").write_text(json.dumps(new))
    (tmp_path / "other.json").write_text(json.dumps({"not": "a report"}))
    return tmp_path


def test_digest_reads_reports_oldest_first_and_skips_other_files(reports_dir):
    """The runs are sorted by creation time; other JSON files are skipped."""
    digest = load_digest(reports_dir)
    assert [run.file for run in digest.runs] == ["b.json", "a.json"]
    assert digest.skipped == ["other.json"]
    assert digest.runs[1].input_tokens_per_case == 1000
    assert digest.runs[0].cases_file == "examples/cases_en.json"


def test_last_keeps_only_the_newest_reports(reports_dir):
    """--last 1 reads only the newest report."""
    digest = load_digest(reports_dir, last=1)
    assert [run.file for run in digest.runs] == ["a.json"]


def test_missing_directory_or_no_report_is_an_error(tmp_path):
    """A missing directory, or one without reports, raises FileNotFoundError."""
    with pytest.raises(FileNotFoundError):
        load_digest(tmp_path / "nowhere")
    with pytest.raises(FileNotFoundError, match="no t2sql eval report"):
        load_digest(tmp_path)


def test_case_categories(reports_dir):
    """Each case gets the kind of its problem."""
    cases = load_digest(reports_dir).cases
    assert cases["sales_2001"].category == "retrieval"
    assert cases["lucky"].category == "lucky pass"
    assert cases["flaky"].category == "flaky"
    assert cases["solid"].category == "ok"
    assert not cases["solid"].has_problem


def test_problem_cases_put_the_current_failures_first(reports_dir):
    """A case failing in the newest run comes before a fixed one."""
    digest = load_digest(reports_dir)
    order = [case.id for case in digest.problem_cases()]
    assert order == ["flaky", "lucky", "sales_2001"]
    assert digest.cases["lucky"].latest() == {"examples/cases_en.json": "passed without CALENDAR"}


def test_missing_tables_and_setting_differences(reports_dir):
    """CALENDAR is counted in failed and passed runs; model and candidates changed."""
    digest = load_digest(reports_dir)
    assert digest.missing_tables() == [("CALENDAR", 1, 2)]
    assert digest.setting_differences() == {
        "model": ["openai.model-a", "openai.model-b"],
        "candidates": [8, 6],
    }


def test_column_values_is_compared_between_the_runs(reports_dir):
    """A change of [index] column_values is a setting difference; old reports give None."""
    for name, value in (("b.json", False), ("a.json", True)):
        path = reports_dir / name
        data = json.loads(path.read_text())
        data["settings"]["index"] = {"column_values": value}
        path.write_text(json.dumps(data))
    digest = load_digest(reports_dir)
    assert digest.setting_differences()["column_values"] == [False, True]
    assert "column_values=True" in digest_text(digest)

    data = json.loads((reports_dir / "b.json").read_text())
    del data["settings"]["index"]
    (reports_dir / "b.json").write_text(json.dumps(data))
    assert load_digest(reports_dir).setting_differences()["column_values"] == [None, True]


def test_digest_text_has_runs_cases_and_tables(reports_dir):
    """The text for the LLM names runs, problem cases and missing tables."""
    content = digest_text(load_digest(reports_dir))
    assert "RUNS (2)" in content
    assert "- candidates: 8, 6" in content
    assert "CASES WITH A PROBLEM (3 of 4)" in content
    assert "flaky [flaky] failed 1/2 runs" in content
    assert "- CALENDAR: 1 failed, 2 passed" in content


def test_case_details_show_every_run(reports_dir):
    """case_details gives the question, the SQL and the missing tables of each run."""
    digest = load_digest(reports_dir)
    content = case_details_text(digest, "sales_2001")
    assert "question of sales_2001" in content
    assert content.count("--- run") == 2
    assert "needed but not in the prompt: CALENDAR" in content
    with pytest.raises(ValueError, match="unknown case id"):
        case_details_text(digest, "nope")


@pytest.fixture
def index(sales_schema):
    """The sales schema in an in-memory index, embedded with the bag of words."""
    store = InMemoryStore()
    embedder = BagOfWordsEmbedder()
    for table in sales_schema:
        summary = f"{table.name.lower()} {table.comment}"
        store.upsert("SALES", table, summary, embedder.embed([summary])[0])
    return IndexAccess(store, embedder, "SALES", RetrievalConfig(k_search=2))


def test_search_ranks_places_every_named_table(index):
    """search_ranks gives the rank of each named table and the first k_search hits."""
    content = search_ranks_text(index, "products catalog", ["PRODUCTS", "MISSING"])
    assert "5 indexed tables; k_search=2" in content
    assert "PRODUCTS: rank 1," in content
    assert "MISSING: not in the index" in content
    assert content.splitlines()[-1].startswith("first 2: PRODUCTS")


def test_describe_tables_shows_references_and_referrers(index):
    """describe_tables lists the referenced tables and those that reference the table."""
    content = describe_tables_text(index, ["ORDERS", "NOPE"])
    assert "references (1): CUSTOMERS" in content
    assert "referenced by: ORDER_ITEMS" in content
    assert "TABLE NOPE: not in the index" in content


def test_hints_text_and_split_names():
    """Hints come from the hints file; names are split and upper-cased."""
    assert split_names(" calendar, ,Orders ") == ["CALENDAR", "ORDERS"]
    assert "no hints file" in hints_text(None, ["CALENDAR"])
    content = hints_text({"CALENDAR": "one row per day"}, ["CALENDAR", "ORDERS"])
    assert content == "CALENDAR: one row per day\nORDERS: (no hint)"


def test_system_prompt_names_the_language():
    """The prompt asks for the chosen language; an unknown one is refused."""
    assert "Write all the texts in Italian" in system_prompt("it")
    assert "eval-diagnosis" in system_prompt("en")
    with pytest.raises(ValueError, match="unsupported language"):
        system_prompt("fr")


ADVICE = {
    "overview": "Two runs; one case still fails.",
    "actions": [
        {
            "priority": 2,
            "title": "Add CALENDAR to the hint",
            "area": "hints",
            "cases": ["lucky"],
            "tables": ["CALENDAR"],
            "evidence": "CALENDAR missing in 2 passed runs",
            "cause": "the question names only a year",
            "proposal": '{"CALENDAR": {"description": "..."}}',
            "check": "uv run t2sql eval --only lucky",
            "expected_effect": "no lucky pass, no extra tokens",
            "cost": "low",
        },
        {
            "priority": 1,
            "title": "Reword the flaky case",
            "area": "cases",
            "cases": ["flaky"],
            "tables": [],
            "evidence": "all tables in the prompt",
            "cause": "ambiguous question",
            "proposal": "one row for each value",
            "check": "uv run t2sql eval --only flaky",
            "expected_effect": "the case passes",
            "cost": "low",
        },
    ],
    "rejected": ["raise max_expanded: more tokens"],
}


def scripted_advisor(messages, tools_offered):
    """Activate the skill, read a case, hand in a wrong advice, fix it, then close."""
    tool_messages = [m for m in messages if m.role == "tool"]
    if not tool_messages:
        return tool_call("skills", skill_name="eval-diagnosis")
    if len(tool_messages) == 1:
        assert "Diagnosing t2sql eval runs" in tool_messages[0].content
        return tool_call("case_details", case_id="flaky")
    if len(tool_messages) == 2:
        return tool_call("submit_advice", overview="x", actions=[{"title": "no"}], rejected=[])
    if len(tool_messages) == 3:
        assert "not saved" in tool_messages[2].content
        return tool_call("submit_advice", **ADVICE)
    assert "saved" in tool_messages[3].content
    return text("Done.")


def test_the_agent_uses_the_skill_and_hands_in_the_advice(reports_dir, index):
    """The agent activates eval-diagnosis, uses a tool and hands in a valid Advice."""
    digest = load_digest(reports_dir)
    out = io.StringIO()
    progress = Progress("en", out)
    box = AdviceBox()
    tools = build_tools(digest, index, None)
    agent = build_agent(FunctionModel(scripted_advisor), tools, "en", box, progress)
    advice, _ = advise(agent, box, digest)
    assert isinstance(advice, Advice)
    assert [action.priority for action in advice.actions] == [2, 1]
    lines = out.getvalue()
    assert "eval-diagnosis skill activated" in lines
    assert "→ case_details    flaky" in lines
    assert "→ submit_advice   2 actions" in lines
    assert progress.tool_calls == 4


def test_an_agent_that_never_hands_in_the_advice_is_an_error(reports_dir, index):
    """Ending the run in prose, without submit_advice, raises a clear error."""
    digest = load_digest(reports_dir)
    box = AdviceBox()
    model = FunctionModel(lambda messages, tools: text("My analysis, in prose."))
    agent = build_agent(model, build_tools(digest, index, None), "en", box)
    with pytest.raises(RuntimeError, match="without calling submit_advice"):
        advise(agent, box, digest)


def test_summary_and_report_in_both_languages(reports_dir):
    """The summary lists the actions by priority; the report has every section."""
    digest = load_digest(reports_dir)
    advice = Advice.model_validate(ADVICE)
    summary = summary_text(advice, "en")
    assert summary.index("1. Reword the flaky case") < summary.index("2. Add CALENDAR")
    assert "1 cases: flaky" in summary
    info = {
        "directory": "reports",
        "schema": "SALES",
        "agent_model": "openai.agent",
        "created": "2026-12-19 10:00",
        "usage": "3 steps",
    }
    report = markdown_report(advice, digest, info, "it")
    assert "## Azioni in ordine di priorità" in report
    assert "### 1. Reword the flaky case" in report
    assert "## Valutati e sconsigliati" in report
    assert "| `flaky` | flaky | 1/2 | examples/cases_en.json: failed |" in report
    assert "| `CALENDAR` | 1 | 2 |" in report
    assert "File ignorati" in report
    assert "text2sql eval advisor" in banner(digest, info, "en")


def test_cli_reports_a_missing_directory(tmp_path, capsys, monkeypatch):
    """A missing reports directory is an input error (exit code 2)."""
    monkeypatch.chdir(tmp_path)
    assert cli.main([str(tmp_path / "nowhere")]) == 2
    assert "reports directory not found" in capsys.readouterr().err


def test_task_prompt_names_the_hints_file_and_the_cases_path(reports_dir):
    """The request gives the hints file and the cases file paths used in the commands."""
    digest = load_digest(reports_dir)
    assert "Hints file of the index: examples/hints.json" in task_prompt(
        digest, "examples/hints.json"
    )
    assert "Hints file: not given" in task_prompt(digest)
    assert "battery=examples/cases_en.json" in task_prompt(digest)
