"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: The command line of the advisor: banner, progress, summary and report file.

Run from the repository root (config.toml and .env are read from there):
PYTHONPATH=agent uv run python -m eval_advisor [reports dir] [--lang it] [--hints FILE]
It opens only the pool of the index (store) DB user: the data are never read.
"""

from __future__ import annotations

import argparse
import datetime as dt
import logging
import sys
import traceback
from pathlib import Path

from dotenv import load_dotenv
from text2sql_agent.model import agent_model_name, build_model

from text2sql_core.config import Settings
from text2sql_core.console import BOLD, GREEN, paint, rule, use_color
from text2sql_core.db import create_pool
from text2sql_core.errors import explain_error
from text2sql_core.factory import make_embedder
from text2sql_core.indexer import load_hints
from text2sql_core.llm import create_openai_client
from text2sql_core.store import OracleSchemaStore

from .advice import LANGUAGES, AdviceBox, advise, build_agent
from .output import Progress, banner, labels, markdown_report, run_lines, summary_text
from .reports import load_digest
from .tools import IndexAccess, build_tools

DEFAULT_REPORTS_DIR = "eval-reports"


def build_parser() -> argparse.ArgumentParser:
    """Define the command line options.

    Returns:
        The argument parser.
    """
    parser = argparse.ArgumentParser(
        prog="eval_advisor",
        description="Analyse t2sql eval reports and suggest the actions to improve them.",
    )
    parser.add_argument(
        "directory",
        nargs="?",
        default=DEFAULT_REPORTS_DIR,
        help=f"directory of the JSON reports (default: {DEFAULT_REPORTS_DIR})",
    )
    parser.add_argument("--last", type=int, help="read only the newest N reports")
    parser.add_argument(
        "--lang", choices=sorted(LANGUAGES), default="en", help="language of the output"
    )
    parser.add_argument("--hints", help="the hints file of the index, e.g. examples/hints.json")
    parser.add_argument("--out", help="the Markdown report (default: <directory>/advice-<time>.md)")
    parser.add_argument("--config", help="config.toml (default: ./config.toml)")
    parser.add_argument("-v", "--verbose", action="store_true", help="full tracebacks")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the advisor.

    Args:
        argv: Arguments (None = sys.argv).

    Returns:
        0 on success, 2 for a configuration or input error, 3 if the database or a model
        raised an error, 130 if interrupted.
    """
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.WARNING)
    load_dotenv(Path.cwd() / ".env")
    try:
        digest = load_digest(args.directory, args.last)
        hints = load_hints(args.hints) if args.hints else None
        settings = Settings.load(args.config)
    except (OSError, ValueError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2
    try:
        return run(args, settings, digest, hints)
    except KeyboardInterrupt:
        print("\nInterrupted.", file=sys.stderr)
        return 130
    except Exception as error:  # one clear message instead of a traceback
        print(explain_error(error), file=sys.stderr)
        if args.verbose:
            traceback.print_exc()
        else:
            print("  (run with -v to see the full traceback)", file=sys.stderr)
        return 3


def run(args: argparse.Namespace, settings: Settings, digest, hints) -> int:
    """Show the banner, run the analysis, then show the summary and write the report.

    Args:
        args: The parsed command line.
        settings: The loaded settings.
        digest: The digest of the reports.
        hints: The hints of the index, or None.

    Returns:
        The exit code: 0.
    """
    color = use_color(sys.stdout)
    text = labels(args.lang)
    started = dt.datetime.now()
    info = {
        "directory": args.directory,
        "schema": settings.schema_owner,
        "agent_model": agent_model_name(settings),
        "created": started.strftime("%Y-%m-%d %H:%M"),
    }
    print(banner(digest, info, args.lang))
    print()
    print(rule(text["reading"]))
    print("\n".join(run_lines(digest, args.lang)))
    print()
    print(rule(text["analysis"]))
    pool = create_pool(settings.store_db, 1, 1)
    try:
        store = OracleSchemaStore(pool, settings.table_prefix, settings.retrieval.text_search)
        client = create_openai_client(settings.provider)
        embedder = make_embedder(settings.embeddings, settings.provider, client)
        index = IndexAccess(store, embedder, settings.schema_owner, settings.retrieval)
        progress = Progress(args.lang, sys.stdout, color)
        box = AdviceBox()
        tools = build_tools(digest, index, hints)
        agent = build_agent(build_model(settings), tools, args.lang, box, progress)
        advice, result = advise(agent, box, digest, args.hints)
    finally:
        pool.close()
    metrics = result.metrics
    seconds = (dt.datetime.now() - started).total_seconds()
    info["usage"] = (
        f"{metrics.iterations} {text['steps']}, {metrics.tool_calls} tool, "
        f"{metrics.prompt_tokens} input + {metrics.completion_tokens} output tokens, "
        f"{seconds:.0f} s"
    )
    print()
    print(summary_text(advice, args.lang, color))
    out = Path(args.out or Path(args.directory) / f"advice-{started:%Y%m%d-%H%M%S}.md")
    out.write_text(markdown_report(advice, digest, info, args.lang), encoding="utf-8")
    print()
    print(paint(f"{text['written']}: {out}", GREEN, color))
    print(paint(f"{text['usage']}: {info['usage']}", BOLD, color))
    return 0
