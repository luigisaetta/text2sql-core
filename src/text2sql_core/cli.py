"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Command line: t2s preflight | init-store | index | load-examples | schema | sql

No command executes the generated SQL. Settings come from config.toml, secrets from .env.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
from pathlib import Path

from dotenv import load_dotenv

from .config import Settings, config_path, read_environment
from .factory import Components, build
from .indexer import load_hints, load_relations
from .models import render_schema
from .preflight import run_preflight

DESCRIPTION = "Index an Oracle schema and generate validated SQL. No command executes the SQL."


def build_parser() -> argparse.ArgumentParser:
    """Define the commands and their options.

    Returns:
        The argument parser.
    """
    parser = argparse.ArgumentParser(prog="t2s", description=DESCRIPTION)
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
    index.add_argument("--views", action="store_true", help="index views too")
    index.add_argument(
        "--samples",
        action="store_true",
        help="send a few (truncated) rows per table to the LLM to improve summaries",
    )

    examples = commands.add_parser("load-examples", help="load few-shot question/SQL examples")
    examples.add_argument("file", type=Path, help='JSON: [{"question": "...", "sql": "..."}]')

    schema = commands.add_parser("schema", help="show the tables selected for a question")
    schema.add_argument("question")

    sql = commands.add_parser("sql", help="generate (and validate) SQL for a question")
    sql.add_argument("question")
    sql.add_argument("--json", action="store_true", help="print the full result as JSON")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command line.

    Args:
        argv: Arguments (None = sys.argv).

    Returns:
        The exit code: 0 on success, 1 if the generated SQL is not valid or a
        preflight check failed, 2 if the configuration is missing or invalid.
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
    components = build(settings)
    try:
        if args.command == "init-store":
            components.store.init_store()
            print("Store ready.")
            return 0
        if args.command == "index":
            return run_index(components, settings.schema_owner, args)
        if args.command == "load-examples":
            return run_load_examples(components, settings.schema_owner, args.file)
        if args.command == "schema":
            return run_schema(components, args.question)
        return run_sql(components, args.question, args.json)
    finally:
        components.close()


def run_index(components: Components, owner: str, args: argparse.Namespace) -> int:
    """Index (or refresh) the data schema and print the report.

    Args:
        components: The components.
        owner: Schema owner.
        args: Parsed options of the index command.

    Returns:
        The exit code.
    """
    hints = load_hints(args.hints) if args.hints else None
    relations = load_relations(args.relations) if args.relations else None
    indexer = components.indexer(owner, args.include, args.exclude, args.views, args.samples)
    print(f"Indexing schema {owner}: phase 1, run it again whenever the schema changes.")
    report = indexer.run(hints, relations, force=args.force, progress=_print_now)
    for name, error in report.failed.items():
        print(f"  FAILED {name}: {error}", file=sys.stderr)
    return 0


def _print_now(line: str) -> None:
    """Print a progress line at once, even when the output is piped.

    Args:
        line: The progress line.
    """
    print(line, flush=True)


def run_load_examples(components: Components, owner: str, path: Path) -> int:
    """Load few-shot examples from a JSON file.

    Args:
        components: The components.
        owner: Schema owner.
        path: JSON file: [{"question": "...", "sql": "..."}].

    Returns:
        The exit code.
    """
    items = json.loads(path.read_text(encoding="utf-8"))
    vectors = components.embedder.embed([item["question"] for item in items])
    for item, vector in zip(items, vectors, strict=True):
        components.store.add_example(owner, item["question"], item["sql"], vector)
    print(f"Loaded {len(items)} examples.")
    return 0


def run_schema(components: Components, question: str) -> int:
    """Print the tables selected for a question, and their DDL.

    Args:
        components: The components.
        question: The user question.

    Returns:
        The exit code.
    """
    contexts = components.retriever.retrieve(question)
    for context in contexts:
        print(f"-- {context.name} ({context.reason}, score={context.score:.4f})")
    print()
    print(render_schema(contexts))
    return 0


def run_sql(components: Components, question: str, as_json: bool) -> int:
    """Generate the SQL for a question and print it (it is not executed).

    Args:
        components: The components.
        question: The user question.
        as_json: Print the full result as JSON.

    Returns:
        0 if the SQL is valid, 1 otherwise.
    """
    result = components.generator.generate(question)
    if as_json:
        print(json.dumps(result.__dict__, indent=2, default=str))
    else:
        print(result.sql or "")
        if not result.valid:
            print(f"-- NOT VALID: {result.error}", file=sys.stderr)
    return 0 if result.valid else 1


if __name__ == "__main__":
    sys.exit(main())
