"""
Author: L. Saetta
Date last modified: 2026-12-21
License: MIT
Description: Command line of the Select AI comparison: create the profile, ask, run a battery.

Run from the repository root (config.toml and .env are read from there):
scripts/select_ai_eval.sh profile | ask "question" | eval CASES_FILE [--only RE] [--report]
The battery runs as t2sql eval does (same cases, comparison and report format), with
Select AI in place of the text2sql-core generator; t2sql eval itself is not changed.
"""

from __future__ import annotations

import argparse
import datetime as dt
import re
import sys
import traceback
from pathlib import Path

import oracledb
from dotenv import load_dotenv

from text2sql_core.config import Settings
from text2sql_core.console import GREEN, RED, paint, rule, use_color
from text2sql_core.db import create_pool
from text2sql_core.errors import explain_error
from text2sql_core.evaluation import (
    REPORTS_DIR,
    EvaluationReport,
    OracleQueryRunner,
    SQLEvaluator,
    load_cases,
    report_as_dict,
    write_report,
)

from .config import SelectAIConfig, load_config, profile_attributes
from .select_ai import SelectAIGenerator, create_profile


def build_parser() -> argparse.ArgumentParser:
    """Define the command line options.

    Returns:
        The argument parser.
    """
    parser = argparse.ArgumentParser(
        prog="select_ai_bench", description="Compare Select AI with text2sql-core."
    )
    parser.add_argument("--config", help="the Select AI settings (default: select_ai.toml)")
    parser.add_argument("-v", "--verbose", action="store_true", help="full tracebacks")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("profile", help="create (or replace) the Select AI profile")
    ask = commands.add_parser("ask", help="show the SQL of one question, without running it")
    ask.add_argument("question")
    run = commands.add_parser("eval", help="run an SQL test battery with Select AI")
    run.add_argument("cases_file", help="the cases file, e.g. examples/sql_cases_tpcds_biz.json")
    run.add_argument("--only", help="regex on the case ids")
    run.add_argument("--report", action="store_true", help="save the run as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run one command.

    Args:
        argv: The arguments; None for the command line.

    Returns:
        The exit code: 0 if everything passed, 1 otherwise, 2 for a usage error.
    """
    args = build_parser().parse_args(argv)
    load_dotenv(Path.cwd() / ".env")
    try:
        settings = Settings.load()
        config = load_config(args.config)
        pool = create_pool(settings.data_db)
        try:
            return run_command(args, settings, config, pool)
        finally:
            pool.close()
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 1
    except Exception as error:  # one clear message instead of a traceback
        print(explain_error(error), file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        return 1


def run_command(
    args: argparse.Namespace,
    settings: Settings,
    config: SelectAIConfig,
    pool: oracledb.ConnectionPool,
) -> int:
    """Run the chosen command.

    Args:
        args: The parsed arguments.
        settings: The text2sql-core settings (data DB user, schema, [evaluation]).
        config: The Select AI settings.
        pool: Pool of the data DB user.

    Returns:
        The exit code.
    """
    owner = settings.schema_owner
    if args.command == "profile":
        attributes = profile_attributes(config, owner, settings.provider.compartment_id)
        create_profile(pool, config.name, attributes)
        print(f"Profile {config.name} created: {config.model}, schema {owner}")
        if config.object_list_mode == "automated":
            # the vector index is built in the background: until then every question fails
            print("Wait about a minute before the first question: Select AI builds its index.")
        return 0
    generator = SelectAIGenerator(pool, config.name, owner, config.timeout_s)
    if args.command == "ask":
        print(generator.ask(args.question))
        return 0
    return run_battery(args, settings, config, pool, generator)


def run_battery(
    args: argparse.Namespace,
    settings: Settings,
    config: SelectAIConfig,
    pool: oracledb.ConnectionPool,
    generator: SelectAIGenerator,
) -> int:
    """Run the battery with Select AI: one line per case, the failures, a summary.

    Args:
        args: The parsed arguments (cases_file, only, report).
        settings: The text2sql-core settings.
        config: The Select AI settings.
        pool: Pool of the data DB user (read-only queries only).
        generator: Select AI.

    Returns:
        0 if every case passed, 1 otherwise, 2 if the cases file is not usable.
    """
    path = Path(args.cases_file)
    case_file = load_cases(path)
    if case_file.schema_owner and case_file.schema_owner != settings.schema_owner:
        raise ValueError(
            f"{path} is written for schema {case_file.schema_owner}, "
            f"but [index] schema_owner is {settings.schema_owner}"
        )
    cases = [case for case in case_file.cases if not args.only or re.search(args.only, case.id)]
    eval_config = settings.evaluation
    runner = OracleQueryRunner(pool, eval_config.max_rows, eval_config.timeout_s)
    # no search step: Select AI does not tell which tables it considered
    evaluator = SQLEvaluator(generator, runner.run, eval_config, owner=settings.schema_owner)
    print(f"Select AI {config.name}: {config.model}, {len(cases)} cases of {path}")
    print()
    report = evaluator.run(cases, progress=lambda line: print(line, flush=True))
    color = use_color(sys.stdout)
    print_failures(report, color)
    passed = report.passed
    total = len(report.outcomes)
    print()
    print(paint(summary_line(report), GREEN if passed == total else RED, color))
    if args.report:
        target = report_path(config, path)
        write_report(target, select_ai_report(report, settings, config, path, args.only))
        print(f"Report saved to {target}")
    return 0 if passed == total else 1


def print_failures(report: EvaluationReport, color: bool) -> None:
    """Print each failed case: question, reason, expected and generated SQL.

    Args:
        report: The outcomes of the run.
        color: Whether to use colors.
    """
    for outcome in report.outcomes:
        if outcome.passed:
            continue
        print()
        print(paint(rule(f"✘ {outcome.case.id}"), RED, color))
        print(f"  question:  {outcome.case.question}")
        print(f"  reason:    {outcome.reason}")
        print(f"  expected:  {outcome.case.sql}")
        print(f"  generated: {outcome.generated_sql or '(none)'}")


def summary_line(report: EvaluationReport) -> str:
    """Say how many cases passed and how long the run took.

    Args:
        report: The outcomes of the run.

    Returns:
        e.g. "Select AI: 80/100 passed (80.0%) in 912.3 s".
    """
    total = len(report.outcomes)
    accuracy = 100 * report.passed / total if total else 0.0
    return (
        f"Select AI: {report.passed}/{total} passed ({accuracy:.1f}%) in {report.elapsed_s:.1f} s"
    )


def select_ai_report(
    report: EvaluationReport,
    settings: Settings,
    config: SelectAIConfig,
    cases_file: Path,
    only: str | None,
) -> dict:
    """Describe the run in the format of t2sql eval, with the Select AI settings.

    Args:
        report: The outcomes of the run.
        settings: The text2sql-core settings (only [evaluation] matters here).
        config: The Select AI settings.
        cases_file: The cases file.
        only: The id filter, or None.

    Returns:
        The report of report_as_dict, with generator "select_ai" and its own settings.
    """
    data = report_as_dict(report, settings, cases_file, only)
    data["generator"] = "select_ai"
    data["settings"] = {
        "provider": {"name": "oci", "region": config.region},
        "llm": {"model": config.model},
        "embeddings": {"model": config.embedding_model},
        "select_ai": config.as_dict(),
        "evaluation": data["settings"]["evaluation"],
    }
    return data


def report_path(config: SelectAIConfig, cases_file: Path) -> Path:
    """Name a report after the time, Select AI, the LLM and the cases file.

    Args:
        config: The Select AI settings (the LLM model).
        cases_file: The cases file.

    Returns:
        e.g. eval-reports/20261221-153000-select-ai-openai.gpt-oss-120b-sql_cases_x.json
    """
    stamp = dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    model = re.sub(r"[^A-Za-z0-9._-]", "-", config.model)
    return REPORTS_DIR / f"{stamp}-select-ai-{model}-{cases_file.stem}.json"
