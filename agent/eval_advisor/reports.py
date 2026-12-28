"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Read the JSON reports of t2sql eval and sum up their problems, without an LLM.

The digest is the starting point of the advisor: one line per run, the cases with a
problem in at least one run (failed, or passed without a needed table) and the tables
most often missing from the prompt. The agent reads it, then asks the details it needs.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

# retrieval settings shown in the digest and compared between the runs
RETRIEVAL_KEYS = ("k_search", "candidates", "max_expanded", "max_tables", "text_search")
# index settings shown in the digest and compared between the runs (None in the reports
# written before they were saved)
INDEX_KEYS = ("column_values",)
# the digest lists at most this many cases; case_details gives the others
MAX_DIGEST_CASES = 40


@dataclass
class RunSummary:
    """One report of t2sql eval: what was run and how it went."""

    file: str
    created: str
    model: str
    cases_file: str
    cases: int
    passed: int
    needed_tables: int
    needed_in_prompt: int
    passed_without: list[str]
    input_tokens_per_case: int
    retrieval: dict
    index: dict = field(default_factory=dict)

    @property
    def accuracy_pct(self) -> float:
        """Return the share of passed cases, in percent.

        Returns:
            0 to 100; 0 for a report without cases.
        """
        return 100.0 * self.passed / self.cases if self.cases else 0.0


@dataclass
class CaseRun:
    """The outcome of one case in one run."""

    run: str
    cases_file: str
    passed: bool
    reason: str
    missing: list[str]
    ranks: dict
    prompt_tables: list[str]
    generated_sql: str
    attempts: int


@dataclass
class CaseHistory:
    """A case and its outcome in every run that has it."""

    id: str
    question: str
    expected_sql: str
    runs: list[CaseRun] = field(default_factory=list)

    @property
    def failures(self) -> int:
        """Return the number of runs where the case failed.

        Returns:
            How many runs failed.
        """
        return sum(1 for run in self.runs if not run.passed)

    @property
    def lucky_passes(self) -> int:
        """Return the number of runs where the case passed without a needed table.

        Returns:
            How many runs passed with a needed table missing from the prompt.
        """
        return sum(1 for run in self.runs if run.passed and run.missing)

    @property
    def has_problem(self) -> bool:
        """Tell whether the case failed, or passed without a needed table, in some run.

        Returns:
            True for a case worth looking at.
        """
        return self.failures > 0 or self.lucky_passes > 0

    def latest(self) -> dict[str, str]:
        """Return the outcome of the newest run of each battery that has the case.

        Returns:
            Battery file -> "passed", "passed without <tables>" or "failed".
        """
        outcomes = {}
        for run in self.runs:  # oldest first: the newest run of a battery wins
            if not run.passed:
                outcomes[run.cases_file] = "failed"
            elif run.missing:
                outcomes[run.cases_file] = "passed without " + ", ".join(run.missing)
            else:
                outcomes[run.cases_file] = "passed"
        return outcomes

    @property
    def category(self) -> str:
        """Name the main kind of problem of the case.

        Returns:
            "retrieval" (a needed table was missing when it failed), "lucky pass" (it
            never failed but passed without a needed table), "flaky" (it failed in some
            runs with all the needed tables), "generation" (it always failed with all the
            needed tables) or "ok".
        """
        failed = [run for run in self.runs if not run.passed]
        if any(run.missing for run in failed):
            return "retrieval"
        if not failed:
            return "lucky pass" if self.lucky_passes else "ok"
        if len(failed) < len(self.runs):
            return "flaky"
        return "generation"


@dataclass
class Digest:
    """Everything the advisor knows from the reports, before asking the index."""

    runs: list[RunSummary]
    cases: dict[str, CaseHistory]
    skipped: list[str]

    def problem_cases(self) -> list[CaseHistory]:
        """Return the cases with a problem: first those still failing in the newest runs.

        Returns:
            Cases that failed or passed without a needed table in some run.
        """
        found = [case for case in self.cases.values() if case.has_problem]
        return sorted(found, key=_problem_order)

    def missing_tables(self) -> list[tuple[str, int, int]]:
        """Count, for each table, the runs of a case where it was needed but not in the prompt.

        Returns:
            (table, in failed runs, in passed runs), the most missing first.
        """
        failed: dict[str, int] = defaultdict(int)
        passed: dict[str, int] = defaultdict(int)
        for case in self.cases.values():
            for run in case.runs:
                for table in run.missing:
                    if run.passed:
                        passed[table] += 1
                    else:
                        failed[table] += 1
        names = set(failed) | set(passed)
        ranked = sorted(names, key=lambda name: (-failed[name] - passed[name], name))
        return [(name, failed[name], passed[name]) for name in ranked]

    def setting_differences(self) -> dict[str, list]:
        """Find the model, index and retrieval settings that differ between the runs.

        Returns:
            Setting name -> the values of the runs, in run order.
        """
        columns = {"model": [run.model for run in self.runs]}
        for key in INDEX_KEYS:
            columns[key] = [run.index.get(key) for run in self.runs]
        for key in RETRIEVAL_KEYS:
            columns[key] = [run.retrieval.get(key) for run in self.runs]
        return {key: values for key, values in columns.items() if len(set(map(str, values))) > 1}


def _problem_order(case: CaseHistory) -> tuple:
    """Sort key of the problem cases: still failing, then still lucky, then most failed.

    Args:
        case: The case history.

    Returns:
        The key: the cases that need work now come first.
    """
    latest = list(case.latest().values())
    failing_now = sum(1 for outcome in latest if outcome == "failed")
    lucky_now = sum(1 for outcome in latest if outcome.startswith("passed without"))
    return (-failing_now, -lucky_now, -case.failures, -case.lucky_passes, case.id)


def load_digest(directory: str | Path, last: int | None = None) -> Digest:
    """Read the reports of a directory and sum them up.

    Args:
        directory: Where the JSON reports of t2sql eval --report are.
        last: Read only the newest reports (by creation time); None reads all.

    Returns:
        The digest; files that are not eval reports are listed in skipped.

    Raises:
        FileNotFoundError: If the directory does not exist or has no report.
    """
    folder = Path(directory)
    if not folder.is_dir():
        raise FileNotFoundError(f"reports directory not found: {folder}")
    reports, skipped = [], []
    for path in sorted(folder.glob("*.json")):
        data = _read_report(path)
        if data is None:
            skipped.append(path.name)
        else:
            reports.append((path.name, data))
    reports.sort(key=lambda item: str(item[1].get("created", "")))
    if last is not None:
        reports = reports[-last:]
    if not reports:
        raise FileNotFoundError(f"no t2sql eval report in {folder}")
    runs = [_run_summary(name, data) for name, data in reports]
    cases: dict[str, CaseHistory] = {}
    for name, data in reports:
        _add_cases(cases, name, data)
    return Digest(runs, cases, skipped)


def _read_report(path: Path) -> dict | None:
    """Read a JSON file if it is a report of t2sql eval.

    Args:
        path: The file.

    Returns:
        The report, or None for another kind of file or an unreadable one.
    """
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and "summary" in data and "cases" in data:
        return data
    return None


def _run_summary(name: str, data: dict) -> RunSummary:
    """Describe one report.

    Args:
        name: The file name.
        data: The report.

    Returns:
        The summary of the run.
    """
    summary = data["summary"]
    settings = data.get("settings", {})
    cases = int(summary.get("cases", 0))
    input_tokens = int(summary.get("usage", {}).get("input_tokens", 0))
    return RunSummary(
        file=name,
        created=str(data.get("created", "")),
        model=str(settings.get("llm", {}).get("model", "")),
        cases_file=str(data.get("cases_file", "")),
        cases=cases,
        passed=int(summary.get("passed", 0)),
        needed_tables=int(summary.get("needed_tables", 0)),
        needed_in_prompt=int(summary.get("needed_in_prompt", 0)),
        passed_without=list(summary.get("passed_without_needed_ids", [])),
        input_tokens_per_case=round(input_tokens / cases) if cases else 0,
        retrieval=dict(settings.get("retrieval", {})),
        index=dict(settings.get("index", {})),
    )


def _add_cases(cases: dict[str, CaseHistory], name: str, data: dict) -> None:
    """Add the outcome of every case of one report to the case histories.

    The same case id in two batteries (e.g. the English and the Italian one) is one
    history: its runs tell the battery apart.

    Args:
        cases: Case id -> history, updated in place.
        name: The file name of the report.
        data: The report.
    """
    # the path as given to t2sql eval, so that the proposed commands can be run as they are
    cases_file = str(data.get("cases_file", ""))
    for case in data["cases"]:
        retrieval = case.get("retrieval") or {}
        needed = retrieval.get("needed", [])
        in_prompt = set(retrieval.get("in_prompt", []))
        history = cases.setdefault(
            case["id"], CaseHistory(case["id"], case.get("question", ""), "")
        )
        # the newest wording wins: the reports are read oldest first
        history.question = case.get("question", history.question)
        history.expected_sql = case.get("expected_sql", history.expected_sql)
        history.runs.append(
            CaseRun(
                run=name,
                cases_file=cases_file,
                passed=bool(case.get("passed")),
                reason=str(case.get("reason", "")),
                missing=[table for table in needed if table not in in_prompt],
                ranks=dict(retrieval.get("ranks", {})),
                prompt_tables=list(case.get("prompt_tables", [])),
                generated_sql=str(case.get("generated_sql") or ""),
                attempts=int(case.get("attempts", 0)),
            )
        )


def digest_text(digest: Digest) -> str:
    """Write the digest as compact text for the agent LLM.

    Args:
        digest: The digest of the reports.

    Returns:
        Runs, setting differences, problem cases and missing tables, one item per line.
    """
    lines = [f"RUNS ({len(digest.runs)}), oldest first:"]
    for run in digest.runs:
        index = [f"{key}={run.index.get(key)}" for key in INDEX_KEYS]
        retrieval = [f"{key}={run.retrieval.get(key)}" for key in RETRIEVAL_KEYS]
        settings = " ".join(index + retrieval)
        lines.append(
            f"- {run.file}: model={run.model} battery={run.cases_file} "
            f"passed {run.passed}/{run.cases} ({run.accuracy_pct:.0f}%), "
            f"needed tables in prompt {run.needed_in_prompt}/{run.needed_tables}, "
            f"passed without a needed table {len(run.passed_without)}, "
            f"input tokens per case {run.input_tokens_per_case}, {settings}"
        )
    differences = digest.setting_differences()
    if differences:
        lines.append("SETTINGS THAT CHANGE BETWEEN THE RUNS (in run order):")
        for key, values in differences.items():
            lines.append(f"- {key}: {', '.join(map(str, values))}")
    problems = digest.problem_cases()
    lines.append(f"CASES WITH A PROBLEM ({len(problems)} of {len(digest.cases)}):")
    for case in problems[:MAX_DIGEST_CASES]:
        lines.append(_case_line(case))
    if len(problems) > MAX_DIGEST_CASES:
        lines.append(f"- ... {len(problems) - MAX_DIGEST_CASES} more: ask case_details")
    missing = digest.missing_tables()
    if missing:
        lines.append("NEEDED TABLES MISSING FROM THE PROMPT (case runs failed / passed):")
        for table, failed, passed in missing:
            lines.append(f"- {table}: {failed} failed, {passed} passed")
    return "\n".join(lines)


def _case_line(case: CaseHistory) -> str:
    """Describe a problem case on one line.

    Args:
        case: The case history.

    Returns:
        Id, category, failures, missing tables and the last failure reason.
    """
    missing = sorted({table for run in case.runs for table in run.missing})
    latest = "; ".join(f"{battery}: {outcome}" for battery, outcome in case.latest().items())
    failed = [run for run in case.runs if not run.passed]
    reason = failed[-1].reason if failed else "passed"
    text = (
        f"- {case.id} [{case.category}] failed {case.failures}/{len(case.runs)} runs, "
        f"lucky passes {case.lucky_passes}, newest run of each battery: {latest}"
    )
    if missing:
        text += f", missing {', '.join(missing)}"
    return text + f"; last reason: {reason[:160]}"


def case_details_text(digest: Digest, case_id: str) -> str:
    """Describe one case in every run: question, expected SQL and each generated SQL.

    Args:
        digest: The digest of the reports.
        case_id: The id of the case.

    Returns:
        The details, as text for the agent LLM.

    Raises:
        ValueError: If no report has the case.
    """
    case = digest.cases.get(case_id)
    if case is None:
        raise ValueError(f"unknown case id {case_id!r}: use an id from the digest")
    lines = [
        f"CASE {case.id} [{case.category}]",
        f"question (newest wording): {case.question}",
        f"expected SQL: {case.expected_sql}",
    ]
    for run in case.runs:
        outcome = "PASSED" if run.passed else "FAILED"
        ranks = ", ".join(f"{name}={rank}" for name, rank in run.ranks.items())
        lines.append(f"--- run {run.run} ({run.cases_file}): {outcome}, reason: {run.reason}")
        lines.append(f"vector search ranks of the needed tables (None = not found): {ranks}")
        lines.append(f"tables in the prompt: {', '.join(run.prompt_tables)}")
        if run.missing:
            lines.append(f"needed but not in the prompt: {', '.join(run.missing)}")
        lines.append(f"attempts: {run.attempts}; generated SQL: {run.generated_sql}")
    return "\n".join(lines)
