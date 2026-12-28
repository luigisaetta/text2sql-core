"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: The t2sql command line: preflight, init-store, index, load-examples, schema, sql, eval.

Only t2sql eval executes generated SQL (the test battery, read-only user). Settings come from
config.toml, secrets from .env.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import sys
import textwrap
import traceback
from dataclasses import asdict
from pathlib import Path

from dotenv import load_dotenv

from .config import RetrievalConfig, Settings, config_path, read_environment
from .console import GREEN, RED, bar, box, paint, rule, use_color
from .errors import explain_error
from .evaluation import (
    EvaluationReport,
    OracleQueryRunner,
    SQLEvaluator,
    default_report_path,
    load_cases,
    passed_without_needed,
    report_as_dict,
    write_report,
)
from .factory import Text2SQL, build
from .indexer import format_duration, load_hints, load_relations
from .models import TokenUsage, render_schema
from .preflight import run_preflight

DESCRIPTION = (
    "Index an Oracle schema and generate validated SQL. "
    "Only the eval command executes the SQL, to compare it with the expected one."
)


def build_parser() -> argparse.ArgumentParser:
    """Define the commands and their options.

    Returns:
        The argument parser.
    """
    parser = argparse.ArgumentParser(prog="t2sql", description=DESCRIPTION)
    parser.add_argument("-v", "--verbose", action="store_true")
    parser.add_argument(
        "--config",
        type=Path,
        help="configuration file (default: $T2S_CONFIG or ./config.toml); secrets come from .env",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    preflight = commands.add_parser(
        "preflight", help="check configuration, databases and models, one line per requirement"
    )
    preflight.add_argument(
        "--offline", action="store_true", help="check only the configuration files"
    )

    commands.add_parser("init-store", help="create the index tables in the store schema")

    index = commands.add_parser("index", help="index (or refresh) the data schema")
    index.add_argument("--force", action="store_true", help="re-summarize all tables")
    index.add_argument("--hints", type=Path, help="JSON file with table descriptions")
    index.add_argument("--relations", type=Path, help="JSON file with logical relations")
    index.add_argument("--include", help="regex: only tables matching")
    index.add_argument("--exclude", help="regex: skip tables matching")
    index.add_argument(
        "--views", action="store_true", help="index views too (default: [index] views)"
    )
    index.add_argument(
        "--samples",
        action="store_true",
        help="send a few (truncated) rows per table to the LLM to improve summaries",
    )
    index.add_argument(
        "--values",
        action="store_true",
        help="list the values of the low-cardinality text columns (default: [index] column_values)",
    )

    examples = commands.add_parser("load-examples", help="load few-shot question/SQL examples")
    examples.add_argument("file", type=Path, help='JSON: [{"question": "...", "sql": "..."}]')

    schema = commands.add_parser("schema", help="show the tables selected for a question")
    schema.add_argument("question")

    sql = commands.add_parser("sql", help="generate (and validate) SQL for a question")
    sql.add_argument("question")
    sql.add_argument("--json", action="store_true", help="print the full result as JSON")

    evaluate = commands.add_parser(
        "eval", help="test battery: generate the SQL of each case and compare the results"
    )
    evaluate.add_argument(
        "file", nargs="?", type=Path, help="cases file (default: [evaluation] cases_file)"
    )
    evaluate.add_argument("--only", help="regex: run only the cases whose id matches")
    evaluate.add_argument(
        "--report",
        nargs="?",
        const="",
        metavar="FILE",
        help="save the run as JSON (default name: eval-reports/<time>-<model>-<cases>.json)",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv: Arguments (None = sys.argv).

    Returns:
        The exit code: 0 on success, 1 if the generated SQL is not valid, a preflight
        check or an eval case failed, 2 if the configuration is missing or invalid,
        3 if the database or a model raised an error, 130 if interrupted.
    """
    args = build_parser().parse_args(argv)
    logging.basicConfig(
        level=logging.INFO if args.verbose else logging.WARNING,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # secrets from .env in the current directory, like config.toml
    env_file = Path.cwd() / ".env"
    load_dotenv(env_file)
    if args.command == "preflight":
        # checks the configuration itself, so it runs before Settings.load
        return run_preflight(
            config_path(args.config), env_file, read_environment(), sys.stdout, args.offline
        )
    try:
        settings = Settings.load(args.config)
    except (OSError, ValueError) as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        return 2
    try:
        return run_command(args, settings)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as e:  # one clear message instead of a traceback
        print(explain_error(e), file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        else:
            print("  (run with -v to see the full traceback)", file=sys.stderr)
        return 3


def run_command(args: argparse.Namespace, settings: Settings) -> int:
    """Build the Text2SQL and run a command that needs them.

    Args:
        args: The parsed command line.
        settings: The loaded settings.

    Returns:
        The exit code of the command.
    """
    t2sql = build(settings)
    try:
        if args.command == "init-store":
            t2sql.store.init_store()
            print("Store ready.")
            return 0
        if args.command == "index":
            return run_index(t2sql, args)
        if args.command == "load-examples":
            return run_load_examples(t2sql, settings.schema_owner, args.file)
        if args.command == "schema":
            return run_schema(t2sql, args.question)
        if args.command == "eval":
            return run_eval(t2sql, settings, args.file, args.only, args.report)
        return run_sql(t2sql, args.question, args.json)
    finally:
        t2sql.close()


def run_index(t2sql: Text2SQL, args: argparse.Namespace) -> int:
    """Index (or refresh) the data schema ([index] schema_owner) and print the report.

    Args:
        t2sql: The Text2SQL (pools, store, models).
        args: Parsed options of the index command.

    Returns:
        The exit code.
    """
    hints = load_hints(args.hints) if args.hints else None
    relations = load_relations(args.relations) if args.relations else None
    owner = t2sql.settings.schema_owner
    print(f"Indexing schema {owner}: phase 1, run it again whenever the schema changes.")
    report = t2sql.index(
        args.include,
        args.exclude,
        args.views,
        args.samples,
        hints,
        relations,
        force=args.force,
        progress=_print_now,
        values=args.values,
    )
    for name, error in report.failed.items():
        print(f"  FAILED {name}: {error}", file=sys.stderr)
    return 0


def _print_now(line: str) -> None:
    """Print a progress line at once, even when the output is piped.

    Args:
        line: The progress line.
    """
    print(line, flush=True)


def run_load_examples(t2sql: Text2SQL, owner: str, path: Path) -> int:
    """Load few-shot examples from a JSON file.

    Args:
        t2sql: The Text2SQL (pools, store, models).
        owner: Schema owner.
        path: JSON file: [{"question": "...", "sql": "..."}].

    Returns:
        The exit code.
    """
    items = json.loads(path.read_text(encoding="utf-8"))
    vectors = t2sql.embedder.embed([item["question"] for item in items])
    for item, vector in zip(items, vectors, strict=True):
        t2sql.store.add_example(owner, item["question"], item["sql"], vector)
    print(f"Loaded {len(items)} examples.")
    return 0


def run_schema(t2sql: Text2SQL, question: str) -> int:
    """Print the tables selected for a question, and their DDL.

    Args:
        t2sql: The Text2SQL (pools, store, models).
        question: The user question.

    Returns:
        The exit code.
    """
    contexts = t2sql.retriever.retrieve(question)
    for context in contexts:
        print(f"-- {context.name} ({context.reason}, score={context.score:.4f})")
    print()
    print(render_schema(contexts))
    return 0


def run_sql(t2sql: Text2SQL, question: str, as_json: bool) -> int:
    """Generate the SQL for a question and print it (it is not executed).

    Args:
        t2sql: The Text2SQL (pools, store, models).
        question: The user question.
        as_json: Print the full result as JSON.

    Returns:
        0 if the SQL is valid, 1 otherwise.
    """
    result = t2sql.generator.generate(question)
    if as_json:
        print(json.dumps(asdict(result), indent=2, default=str))
    else:
        print(result.sql or "")
        if not result.valid:
            print(f"-- NOT VALID: {result.error}", file=sys.stderr)
        # on stderr, so that stdout is only the SQL
        print(f"-- {result.usage}", file=sys.stderr)
    return 0 if result.valid else 1


def run_eval(
    t2sql: Text2SQL,
    settings: Settings,
    path: Path | None,
    only: str | None,
    report_file: str | None = None,
) -> int:
    """Run the SQL test battery: a banner, one line per case, the failures and a summary.

    Args:
        t2sql: The Text2SQL (pools, store, models).
        settings: The settings ([evaluation] and the schema owner).
        path: The cases file, or None for the one in config.toml.
        only: Regex on the case ids, or None for all the cases.
        report_file: Where to save the JSON report: None = not saved, "" = default name.

    Returns:
        0 if every case passed, 1 otherwise, 2 if the cases file is not usable.
    """
    path = path or Path(settings.evaluation.cases_file)
    try:
        case_file = load_cases(path)
    except (OSError, ValueError) as e:
        print(f"Cases file error: {e}", file=sys.stderr)
        return 2
    if case_file.schema_owner and case_file.schema_owner != settings.schema_owner:
        print(
            f"Cases file error: {path} is written for schema {case_file.schema_owner}, "
            f"but [index] schema_owner is {settings.schema_owner}",
            file=sys.stderr,
        )
        return 2
    cases = [case for case in case_file.cases if not only or re.search(only, case.id)]

    color = use_color(sys.stdout)
    config = settings.evaluation
    runner = OracleQueryRunner(t2sql.data_pool, config.max_rows, config.timeout_s)
    evaluator = SQLEvaluator(
        t2sql.generator,
        runner.run,
        config,
        search=t2sql.retriever.search,
        owner=settings.schema_owner,
    )
    print(eval_banner(settings, path, len(cases), only))
    print()
    report = evaluator.run(cases, progress=lambda line: _print_now(_paint_symbols(line, color)))
    for outcome in report.outcomes:
        if not outcome.passed:
            print()
            print(paint(rule(f"✘ {outcome.case.id}"), RED, color))
            print(f"  question:  {outcome.case.question}")
            print(f"  reason:    {outcome.reason}")
            print(f"  tokens:    {outcome.usage}")
            print(_indent("expected:", outcome.case.sql))
            print(_indent("generated:", outcome.generated_sql or "(none)"))
    print()
    print(eval_summary(report, settings.retrieval))
    print(paint(_verdict(report), GREEN if _all_passed(report) else RED, color))
    if report_file is not None:
        target = Path(report_file) if report_file else default_report_path(settings, path)
        write_report(target, report_as_dict(report, settings, path, only))
        print(f"Report saved to {target}")
    return 0 if _all_passed(report) else 1


def eval_banner(settings: Settings, path: Path, n_cases: int, only: str | None) -> str:
    """Describe the run before it starts: cases, schema, models and comparison settings.

    Args:
        settings: The settings.
        path: The cases file.
        n_cases: Number of cases to run.
        only: The id filter, or None.

    Returns:
        The banner box.
    """
    provider = settings.provider.name
    if settings.provider.region:
        provider += f", {settings.provider.region}"
    config = settings.evaluation
    retrieval = settings.retrieval
    search = f"k_search {retrieval.k_search}, candidates {retrieval.candidates}, "
    if retrieval.rerank:
        search += f"rerank to {retrieval.max_tables} tables"
    else:
        search += f"no rerank, first {retrieval.max_tables} tables"
    rows = [
        ("Cases", str(n_cases)),
        ("File", str(path)),
        ("Schema", settings.schema_owner),
        ("LLM", f"{settings.llm.model} ({provider})"),
        ("Embeddings", settings.embeddings.model),
        ("Retrieval", search),
        ("References", _references_text(retrieval)),
        ("Compare", f"results of expected vs generated SQL, {config.decimals} decimals"),
        ("Limits", f"{config.max_rows} rows and {config.timeout_s}s per query"),
    ]
    if only:
        rows.insert(1, ("Only ids", only))
    return box("text2sql-core · SQL test battery", rows)


def _references_text(retrieval: RetrievalConfig) -> str:
    """Describe the expansion of the candidates with the referenced tables.

    Args:
        retrieval: The [retrieval] settings.

    Returns:
        e.g. "up to 4 tables referenced by the candidates", or "off".
    """
    if not retrieval.expand_references:
        return "off"
    return f"up to {retrieval.max_expanded} tables referenced by the candidates"


def eval_summary(report: EvaluationReport, retrieval: RetrievalConfig) -> str:
    """Summarize a run: passed and failed cases, accuracy, retrieval, time and the failed ids.

    Args:
        report: The report of the run.
        retrieval: The [retrieval] settings used in the run.

    Returns:
        The summary box.
    """
    total = len(report.outcomes)
    failed = [outcome.case.id for outcome in report.outcomes if not outcome.passed]
    fraction = report.passed / total if total else 0.0
    average = format_duration(report.elapsed_s / total) if total else "-"
    rows = [
        ("Result", f"✔ {report.passed} passed   ✘ {len(failed)} failed   ({total} cases)"),
        ("Accuracy", f"{round(100 * fraction)}%   {bar(fraction, 30)}"),
        ("Time", f"{format_duration(report.elapsed_s)} in total, {average} per case"),
    ]
    rows.extend(_token_rows(report.usage, total))
    rows.extend(_retrieval_rows(report, retrieval))
    if failed:
        lines = textwrap.wrap(", ".join(failed), width=55)
        rows.append(("Failed", lines[0]))
        rows.extend(("", line) for line in lines[1:])
    return box("Summary", rows)


def _token_rows(usage: TokenUsage, n_cases: int) -> list[tuple[str, str]]:
    """Summarize the LLM tokens of a run.

    Args:
        usage: Total usage of the run.
        n_cases: Number of cases.

    Returns:
        Rows for the summary box; none if no LLM call was counted.
    """
    if not usage.calls:
        return []
    per_case = usage.total_tokens // n_cases if n_cases else 0
    return [
        (
            "Tokens",
            f"{usage.input_tokens:,} in + {usage.output_tokens:,} out = {usage.total_tokens:,}",
        ),
        (
            "",
            f"{usage.calls} LLM calls, {usage.reasoning_tokens:,} reasoning, {per_case:,} per case",
        ),
    ]


def _retrieval_rows(report: EvaluationReport, retrieval: RetrievalConfig) -> list[tuple[str, str]]:
    """Summarize the retrieval checks of a run, in plain words, with an advice.

    Args:
        report: The report of the run.
        retrieval: The [retrieval] settings used in the run.

    Returns:
        Rows for the summary box; none if no case has a retrieval check.
    """
    checks = [outcome.retrieval for outcome in report.outcomes if outcome.retrieval]
    if not checks:
        return []
    needed = sum(len(check.needed) for check in checks)
    in_prompt = sum(len(check.in_prompt) for check in checks)
    ranks = [rank for check in checks for rank in check.ranks.values() if rank is not None]
    not_found = sum(len(check.not_found) for check in checks)
    farthest = max(ranks, default=0)
    candidates = retrieval.candidates
    beyond = sum(1 for rank in ranks if rank > candidates)

    rows = [("Prompt", f"{in_prompt}/{needed} needed tables reached the generation")]
    lucky = len(passed_without_needed(report))
    if lucky:
        rows.append(("", f"passed without a needed table: {lucky} (check their answers)"))
    if not_found:
        rows.append(("Search", f"{not_found} needed tables not in the {retrieval.k_search} hits"))
        rows.append(("Advice", "raise [retrieval] k_search, or improve the table hints"))
    elif beyond:
        rows.append(("Search", f"{beyond} needed tables after hit #{candidates}: never reranked"))
        rows.append(("Advice", f"raise [retrieval] candidates to at least {farthest}"))
    else:
        rows.append(("Search", f"every needed table within the first {farthest} hits"))
        rows.append(
            ("", f"the reranker sees the first {candidates}: {candidates - farthest} of margin")
        )
    return rows


def _percent(part: int, total: int) -> str:
    """Format a ratio as a percentage.

    Args:
        part: The part.
        total: The total.

    Returns:
        e.g. "97%"; "-" if total is 0.
    """
    return f"{round(100 * part / total)}%" if total else "-"


def _all_passed(report: EvaluationReport) -> bool:
    """Tell whether every case passed (an empty run does not pass).

    Args:
        report: The report of the run.

    Returns:
        True if there was at least one case and all passed.
    """
    return bool(report.outcomes) and report.passed == len(report.outcomes)


def _verdict(report: EvaluationReport) -> str:
    """The final line of a run.

    Args:
        report: The report of the run.

    Returns:
        A one-line verdict.
    """
    total = len(report.outcomes)
    if not total:
        return "! No case to run: check the cases file and --only"
    if _all_passed(report):
        return f"✔ All {total} cases passed" if total > 1 else "✔ The case passed"
    return f"✘ {total - report.passed} of {total} cases failed"


def _paint_symbols(line: str, color: bool) -> str:
    """Color the ✔ and ✘ symbols of a progress line.

    Args:
        line: The progress line.
        color: False returns the line unchanged.

    Returns:
        The line.
    """
    line = line.replace("✔", paint("✔", GREEN, color))
    return line.replace("✘", paint("✘", RED, color))


def _indent(title: str, sql: str) -> str:
    """Indent a query under a title, for the failure details.

    Args:
        title: The title line.
        sql: The query.

    Returns:
        The indented text.
    """
    lines = [f"  {title}"] + [f"    {line}" for line in sql.strip().splitlines()]
    return "\n".join(lines)


if __name__ == "__main__":
    sys.exit(main())
