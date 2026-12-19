"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: What the advisor shows and writes: banner, progress, summary and Markdown report.

The fixed labels are in English or Italian (--lang); the texts of the actions are written
by the agent LLM in the same language.
"""

from __future__ import annotations

import sys
import textwrap
import time
from typing import Any, TextIO

from locus.core.events import ThinkEvent, ToolCompleteEvent, ToolStartEvent

from text2sql_core.console import BOLD, BOX_WIDTH, GREEN, RED, YELLOW, bar, box, paint, rule

from .advice import Advice
from .reports import Digest

LABELS = {
    "en": {
        "title": "text2sql eval advisor",
        "reports": "Reports",
        "batteries": "Batteries",
        "models": "Models",
        "schema": "Schema",
        "agent": "Agent model",
        "lang": "Language",
        "problems": "Cases with a problem",
        "reading": "Reading the reports",
        "analysis": "Analysis",
        "step": "step",
        "steps": "steps",
        "skill": "skill activated",
        "overview": "Overview",
        "actions": "Actions in order of priority",
        "cases": "cases",
        "cost": "cost",
        "effect": "effect",
        "written": "Detailed report",
        "done": "done in",
        "runs": "Runs",
        "run": "Run",
        "battery": "Battery",
        "model": "Model",
        "passed": "Passed",
        "in_prompt": "Needed tables in prompt",
        "lucky": "Passed without a needed table",
        "lucky_short": "lucky",
        "tokens": "Input tokens per case",
        "problem_cases": "Cases with a problem",
        "case": "Case",
        "kind": "Kind",
        "failed": "Failed runs",
        "newest": "Newest run of each battery",
        "missing": "Needed tables missing from the prompt",
        "table": "Table",
        "in_failed": "In failed runs",
        "in_passed": "In passed runs",
        "evidence": "Evidence",
        "cause": "Cause",
        "proposal": "Proposal",
        "check": "Check",
        "area": "Area",
        "tables": "Tables",
        "rejected": "Considered and not recommended",
        "settings": "Settings that change between the runs",
        "usage": "Agent usage",
        "skipped": "Files skipped (not eval reports)",
    },
    "it": {
        "title": "text2sql eval advisor",
        "reports": "Report",
        "batteries": "Batterie",
        "models": "Modelli",
        "schema": "Schema",
        "agent": "Modello dell'agent",
        "lang": "Lingua",
        "problems": "Casi con un problema",
        "reading": "Lettura dei report",
        "analysis": "Analisi",
        "step": "passo",
        "steps": "passi",
        "skill": "skill attivato",
        "overview": "Quadro generale",
        "actions": "Azioni in ordine di priorità",
        "cases": "casi",
        "cost": "costo",
        "effect": "effetto",
        "written": "Report dettagliato",
        "done": "fatto in",
        "runs": "Run",
        "run": "Run",
        "battery": "Batteria",
        "model": "Modello",
        "passed": "Passati",
        "in_prompt": "Tabelle necessarie nel prompt",
        "lucky": "Passati senza una tabella necessaria",
        "lucky_short": "fortunati",
        "tokens": "Token in input per caso",
        "problem_cases": "Casi con un problema",
        "case": "Caso",
        "kind": "Tipo",
        "failed": "Run falliti",
        "newest": "Ultimo run di ogni batteria",
        "missing": "Tabelle necessarie assenti dal prompt",
        "table": "Tabella",
        "in_failed": "Nei run falliti",
        "in_passed": "Nei run passati",
        "evidence": "Evidenza",
        "cause": "Causa",
        "proposal": "Proposta",
        "check": "Verifica",
        "area": "Area",
        "tables": "Tabelle",
        "rejected": "Valutati e sconsigliati",
        "settings": "Impostazioni che cambiano fra i run",
        "usage": "Consumo dell'agent",
        "skipped": "File ignorati (non sono report di eval)",
    },
}

COST_COLORS = {"low": GREEN, "medium": YELLOW, "high": RED}


def labels(lang: str) -> dict[str, str]:
    """Return the fixed labels of a language.

    Args:
        lang: "en" or "it".

    Returns:
        Label key -> text.
    """
    return LABELS[lang]


def banner(digest: Digest, info: dict[str, str], lang: str) -> str:
    """Draw the starting banner: what will be analysed and with which model.

    Args:
        digest: The digest of the reports.
        info: "directory", "schema" and "agent_model".
        lang: "en" or "it".

    Returns:
        The banner, on several lines.
    """
    text = labels(lang)
    batteries = sorted({run.cases_file for run in digest.runs})
    models = sorted({run.model for run in digest.runs})
    rows = [
        (text["reports"], f"{len(digest.runs)} in {info['directory']}"),
        (text["batteries"], batteries[0] if batteries else "-"),
    ]
    rows += [("", battery) for battery in batteries[1:]]
    rows += [
        (text["models"], ", ".join(models)),
        (text["schema"], info["schema"]),
        (text["agent"], info["agent_model"]),
        (text["lang"], lang),
        (text["problems"], f"{len(digest.problem_cases())} / {len(digest.cases)}"),
    ]
    return box(text["title"], rows)


class Progress:
    """Print one line for each step of the agent: model turns, skill and tool calls."""

    def __init__(self, lang: str, out: TextIO = sys.stdout, color: bool = False):
        """Prepare the progress lines.

        Args:
            lang: "en" or "it".
            out: Where to print.
            color: Use ANSI colors.
        """
        self.text = labels(lang)
        self.out = out
        self.color = color
        self.started = time.monotonic()
        self.tool_calls = 0

    def __call__(self, event: Any) -> None:
        """Print a line for an event of the agent.

        Args:
            event: A Locus event; the ones that are not steps are ignored.
        """
        if isinstance(event, ThinkEvent) and event.tool_calls:
            self._print(paint(f"  {self.text['step']} {event.iteration}", BOLD, self.color))
        elif isinstance(event, ToolStartEvent):
            self.tool_calls += 1
            self._print("    " + self.describe_call(event.tool_name, event.arguments))
        elif isinstance(event, ToolCompleteEvent) and event.error:
            self._print("      " + paint(f"✗ {event.error[:100]}", RED, self.color))

    def describe_call(self, name: str, arguments: dict) -> str:
        """Describe a tool call on one line.

        Args:
            name: The tool name.
            arguments: Its arguments.

        Returns:
            e.g. "→ search_ranks  CALENDAR, DEPOTS".
        """
        elapsed = f"{time.monotonic() - self.started:5.1f}s"
        if name == "skills":
            skill = arguments.get("skill_name", "")
            return paint(f"📘 {skill} {self.text['skill']}", GREEN, self.color) + f"  {elapsed}"
        if name == "submit_advice":
            detail = f"{len(arguments.get('actions') or [])} actions"
        else:
            detail = arguments.get("case_id") or arguments.get("tables") or ""
        return f"→ {name:<16}{str(detail)[:48]:<50}{paint(elapsed, YELLOW, self.color)}"

    def _print(self, line: str) -> None:
        """Print a line at once.

        Args:
            line: The line.
        """
        print(line, file=self.out, flush=True)


def run_lines(digest: Digest, lang: str) -> list[str]:
    """Describe each run on one line with a bar of its accuracy.

    Args:
        digest: The digest of the reports.
        lang: "en" or "it".

    Returns:
        One line per run, oldest first.
    """
    text = labels(lang)
    lines = []
    for run in digest.runs:
        lines.append(
            f"  {run.created[:16]:<17}{run.cases_file[:30]:<31}"
            f"{bar(run.accuracy_pct / 100, 10)} {run.accuracy_pct:5.1f}%  "
            f"{text['lucky_short']} {len(run.passed_without)}"
        )
    return lines


def summary_text(advice: Advice, lang: str, color: bool = False) -> str:
    """Write the short summary shown on screen at the end.

    Args:
        advice: The answer of the agent.
        lang: "en" or "it".
        color: Use ANSI colors.

    Returns:
        Overview and one short block per action.
    """
    text = labels(lang)
    lines = [rule(text["overview"])]
    lines += textwrap.wrap(
        advice.overview, BOX_WIDTH - 2, initial_indent="  ", subsequent_indent="  "
    )
    lines += ["", rule(text["actions"])]
    for action in sorted(advice.actions, key=lambda item: item.priority):
        cost = action.cost.strip().lower()
        tag = paint(f"[{text['cost']} {cost}]", COST_COLORS.get(cost, BOLD), color)
        lines.append(paint(f"  {action.priority}. {action.title}", BOLD, color) + f"  {tag}")
        cases = ", ".join(action.cases[:4]) + (" …" if len(action.cases) > 4 else "")
        if cases:
            lines.append(f"     {len(action.cases)} {text['cases']}: {cases}")
        effect = textwrap.shorten(action.expected_effect, BOX_WIDTH - 14, placeholder=" …")
        lines.append(f"     {text['effect']}: {effect}")
    return "\n".join(lines)


def markdown_report(advice: Advice, digest: Digest, info: dict[str, Any], lang: str) -> str:
    """Write the detailed report.

    Args:
        advice: The answer of the agent.
        digest: The digest of the reports.
        info: "created", "directory", "schema", "agent_model" and "usage" (text).
        lang: "en" or "it".

    Returns:
        The report as Markdown.
    """
    text = labels(lang)
    parts = [
        f"# {text['title']}",
        "",
        f"- {text['reports']}: {len(digest.runs)} in `{info['directory']}`",
        f"- {text['schema']}: {info['schema']}",
        f"- {text['agent']}: {info['agent_model']} ({info['created']})",
        f"- {text['usage']}: {info['usage']}",
        "",
        f"## {text['overview']}",
        "",
        advice.overview,
        "",
        f"## {text['actions']}",
        "",
    ]
    for action in sorted(advice.actions, key=lambda item: item.priority):
        parts += _action_section(action, text)
    if advice.rejected:
        parts += [f"## {text['rejected']}", ""]
        parts += [f"- {idea}" for idea in advice.rejected]
        parts.append("")
    parts += _runs_section(digest, text)
    parts += _cases_section(digest, text)
    return "\n".join(parts) + "\n"


def _action_section(action: Any, text: dict[str, str]) -> list[str]:
    """Write one action of the report.

    Args:
        action: An Action of the advice.
        text: The labels.

    Returns:
        The Markdown lines.
    """
    lines = [
        f"### {action.priority}. {action.title}",
        "",
        f"- **{text['area']}**: {action.area}; **{text['cost']}**: {action.cost}",
        f"- **{text['cases'].capitalize()}**: {', '.join(f'`{c}`' for c in action.cases) or '-'}",
        f"- **{text['tables']}**: {', '.join(f'`{t}`' for t in action.tables) or '-'}",
        "",
        f"**{text['evidence']}.** {action.evidence}",
        "",
        f"**{text['cause']}.** {action.cause}",
        "",
        f"**{text['proposal']}.**",
        "",
        action.proposal,
        "",
        f"**{text['check']}.**",
        "",
        action.check,
        "",
        f"**{text['effect'].capitalize()}.** {action.expected_effect}",
        "",
    ]
    return lines


def _runs_section(digest: Digest, text: dict[str, str]) -> list[str]:
    """Write the table of the runs, and the settings that change between them.

    Args:
        digest: The digest of the reports.
        text: The labels.

    Returns:
        The Markdown lines.
    """
    lines = [
        f"## {text['runs']}",
        "",
        f"| {text['run']} | {text['battery']} | {text['model']} | {text['passed']} | "
        f"{text['in_prompt']} | {text['lucky']} | {text['tokens']} |",
        "|---|---|---|---|---|---|---|",
    ]
    for run in digest.runs:
        lines.append(
            f"| `{run.file}` | {run.cases_file} | {run.model} | {run.passed}/{run.cases} | "
            f"{run.needed_in_prompt}/{run.needed_tables} | {len(run.passed_without)} | "
            f"{run.input_tokens_per_case} |"
        )
    lines.append("")
    differences = digest.setting_differences()
    if differences:
        lines += [f"{text['settings']}:", ""]
        for key, values in differences.items():
            lines.append(f"- `{key}`: {', '.join(map(str, values))}")
        lines.append("")
    if digest.skipped:
        lines += [f"{text['skipped']}: {', '.join(digest.skipped)}", ""]
    return lines


def _cases_section(digest: Digest, text: dict[str, str]) -> list[str]:
    """Write the tables of the problem cases and of the missing tables.

    Args:
        digest: The digest of the reports.
        text: The labels.

    Returns:
        The Markdown lines.
    """
    lines = [
        f"## {text['problem_cases']}",
        "",
        f"| {text['case']} | {text['kind']} | {text['failed']} | {text['newest']} |",
        "|---|---|---|---|",
    ]
    for case in digest.problem_cases():
        newest = "; ".join(f"{battery}: {outcome}" for battery, outcome in case.latest().items())
        lines.append(
            f"| `{case.id}` | {case.category} | {case.failures}/{len(case.runs)} | {newest} |"
        )
    lines.append("")
    missing = digest.missing_tables()
    if missing:
        lines += [
            f"## {text['missing']}",
            "",
            f"| {text['table']} | {text['in_failed']} | {text['in_passed']} |",
            "|---|---|---|",
        ]
        lines += [f"| `{table}` | {failed} | {passed} |" for table, failed, passed in missing]
        lines.append("")
    return lines
