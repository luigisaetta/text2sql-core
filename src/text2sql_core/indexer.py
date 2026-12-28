"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Build and refresh the schema index (summaries + embeddings), incrementally.
"""

from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .introspection import SchemaReader
from .llm import Embedder, LLMClient, track_usage
from .models import ForeignKey, TableInfo, TokenUsage
from .prompts import TABLE_SUMMARY_SYSTEM, TABLE_SUMMARY_USER
from .store import SchemaStore

log = logging.getLogger(__name__)

# receives one line of progress for the user (e.g. print); None means silent
Progress = Callable[[str], None]

# longest table name used to align the per-table progress lines
NAME_WIDTH = 30


@dataclass
class IndexReport:
    """What an indexing run did, table by table."""

    indexed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    # LLM tokens of the table summaries
    usage: TokenUsage = field(default_factory=TokenUsage)

    def __str__(self) -> str:
        """Summarize the report on one line.

        Returns:
            Counts of indexed, unchanged, deleted and failed tables.
        """
        return (
            f"indexed={len(self.indexed)} unchanged={len(self.unchanged)} "
            f"deleted={len(self.deleted)} failed={len(self.failed)}"
        )


def load_hints(path: str | Path) -> dict[str, str]:
    """Load business hints for the tables.

    File format: {"TABLE": {"description": "...", "sample_questions": ["..."]}}

    Args:
        path: The JSON file.

    Returns:
        Table name (upper case) -> hint text.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    hints = {}
    for table, hint in data.items():
        lines = []
        if hint.get("description"):
            lines.append(hint["description"])
        for question in hint.get("sample_questions", []):
            lines.append(f"- {question}")
        hints[table.upper()] = "\n".join(lines)
    return hints


def load_relations(path: str | Path) -> list[ForeignKey]:
    """Load logical relations not declared as constraints (common in data warehouses).

    File format: [{"from_table": "...", "from_columns": [...], "to_table": "...",
    "to_columns": [...]}]

    Args:
        path: The JSON file.

    Returns:
        The relations.
    """
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return [ForeignKey.from_dict(item) for item in data]


def apply_metadata(
    tables: list[TableInfo],
    hints: dict[str, str] | None = None,
    relations: list[ForeignKey] | None = None,
) -> None:
    """Attach hints and logical relations to the tables (in place).

    Args:
        tables: Tables read from the dictionary.
        hints: Table name -> hint text.
        relations: Logical relations; ignored if a table is not in the list.
    """
    by_name = {t.name.upper(): t for t in tables}
    for name, hint in (hints or {}).items():
        if name in by_name:
            by_name[name].hints = hint
    for relation in relations or []:
        table = by_name.get(relation.from_table)
        if table is None or relation.to_table not in by_name:
            continue
        if relation not in table.foreign_keys:
            table.foreign_keys.append(relation)


class SchemaIndexer:
    """Summarize each table with the LLM, embed the summary and store it in the index."""

    def __init__(
        self,
        reader: SchemaReader,
        store: SchemaStore,
        llm: LLMClient,
        embedder: Embedder,
        use_samples: bool = False,
        max_values: int = 0,
        values_exclude: str | None = None,
    ):
        """Create the indexer.

        Args:
            reader: Reads the data schema.
            store: The schema index.
            llm: Writes the table summaries.
            embedder: Embeds the summaries.
            use_samples: Send a few sample rows to the LLM to improve the summaries.
            max_values: List the distinct values of the text columns that have at most
                this many ([index] column_values); 0 lists none.
            values_exclude: Regex on "TABLE.COLUMN": columns whose values are never read.
        """
        self.reader = reader
        self.store = store
        self.llm = llm
        self.embedder = embedder
        self.use_samples = use_samples
        self.max_values = max_values
        self.values_exclude = re.compile(values_exclude, re.IGNORECASE) if values_exclude else None

    def run(
        self,
        hints: dict[str, str] | None = None,
        relations: list[ForeignKey] | None = None,
        force: bool = False,
        progress: Progress | None = None,
    ) -> IndexReport:
        """Index the schema: only new or changed tables; tables dropped from it are removed.

        Args:
            hints: Table name -> business hints.
            relations: Logical relations to add to the declared foreign keys.
            force: Re-index every table, even if unchanged.
            progress: Receives a line for each step and each table; None is silent.

        Returns:
            The report of the run.
        """
        say = progress or _silent
        start = time.perf_counter()
        owner = self.reader.owner

        say(f"[1/4] Reading the data dictionary of {owner} ...")
        tables = self.reader.read_schema()
        apply_metadata(tables, hints, relations)
        say(f"      {_describe_schema(tables)} ({format_duration(time.perf_counter() - start)})")
        if self.max_values:
            self._read_values(tables, say)

        say("[2/4] Comparing with the index ...")
        report = IndexReport()
        stored = self.store.get_fingerprints(owner)
        to_index = []
        for table in tables:
            if not force and stored.get(table.name) == table.fingerprint():
                report.unchanged.append(table.name)
            else:
                to_index.append(table)
        # only tables gone from the schema: those skipped by the filters stay indexed
        report.deleted = sorted(set(stored) - self.reader.existing_names())
        say(
            f"      {len(to_index)} to index, {len(report.unchanged)} unchanged, "
            f"{len(report.deleted)} to remove"
        )

        say(self._summary_step_title(len(to_index)))
        with track_usage() as usage:
            self._index_tables(owner, to_index, report, say)
        report.usage = usage
        if usage.calls:
            say(f"      LLM: {usage}")

        say("[4/4] Removing dropped tables ...")
        self.store.delete(owner, report.deleted)
        say(f"      {', '.join(report.deleted) if report.deleted else 'none'}")

        say(f"Done in {format_duration(time.perf_counter() - start)}: {report}")
        log.info("Index run completed: %s", report)
        return report

    def _read_values(self, tables: list[TableInfo], say: Progress) -> None:
        """Read the values of the low-cardinality text columns of every table (in place).

        Done for all the tables, before the comparison with the index: a table whose
        values changed has a new fingerprint and is indexed again.

        Args:
            tables: The tables read from the dictionary.
            say: Receives the progress line.
        """
        start = time.perf_counter()
        for table in tables:
            table.values = self.reader.read_column_values(
                table, self.max_values, self.values_exclude
            )
        columns = sum(len(table.values) for table in tables)
        with_values = sum(1 for table in tables if table.values)
        took = format_duration(time.perf_counter() - start)
        say(f"      values of {columns} text columns in {with_values} tables ({took})")

    def _summary_step_title(self, count: int) -> str:
        """Title of step 3, saying which models work on how many tables.

        Args:
            count: Number of tables to index.

        Returns:
            The progress line.
        """
        if count == 0:
            return "[3/4] Summarizing and embedding: nothing to do, the index is up to date"
        samples = ", with sample rows" if self.use_samples else ""
        return (
            f"[3/4] Summarizing (LLM) and embedding {count} tables{samples}; "
            "this is the longest step ..."
        )

    def _index_tables(
        self, owner: str, tables: list[TableInfo], report: IndexReport, say: Progress
    ) -> None:
        """Index the tables one by one, with a progress line and an estimate of the time left.

        Args:
            owner: Schema owner.
            tables: The tables to index.
            report: Updated with the indexed and failed tables.
            say: Receives the progress lines.
        """
        start = time.perf_counter()
        width = min(NAME_WIDTH, max((len(t.name) for t in tables), default=0))
        for position, table in enumerate(tables, start=1):
            table_start = time.perf_counter()
            try:
                self._index_table(owner, table)
                report.indexed.append(table.name)
                outcome = "✔"
            except Exception as e:  # one bad table must not stop the whole run
                log.error("Failed to index %s: %s", table.name, e)
                report.failed[table.name] = str(e)
                outcome = f"✘ {e}"
            elapsed = time.perf_counter() - start
            took = format_duration(time.perf_counter() - table_start)
            line = f"      [{position}/{len(tables)}] {table.name:<{width}} {outcome} ({took})"
            remaining = len(tables) - position
            if remaining:
                left = format_duration(elapsed / position * remaining)
                line += f"  about {left} left"
            say(line)

    def summarize(self, table: TableInfo) -> str:
        """Ask the LLM for a short description of the table.

        Args:
            table: The table.

        Returns:
            The summary.
        """
        samples = "not available"
        if self.use_samples:
            rows = self.reader.read_samples(table)
            if rows:
                samples = "\n".join(" | ".join(str(v) for v in row) for row in rows)
        values = "\n".join(table.values_lines()) or "not available"
        user = TABLE_SUMMARY_USER.format(
            ddl=table.compact_ddl(), hints=table.hints or "none", values=values, samples=samples
        )
        messages = [
            {"role": "system", "content": TABLE_SUMMARY_SYSTEM},
            {"role": "user", "content": user},
        ]
        return self.llm.complete(messages).strip()

    def _index_table(self, owner: str, table: TableInfo) -> None:
        """Summarize, embed and store one table.

        Args:
            owner: Schema owner.
            table: The table.
        """
        summary = self.summarize(table)
        embedding = self.embedder.embed([embedding_text(table, summary)])[0]
        self.store.upsert(owner, table, summary, embedding)
        log.debug("Indexed %s", table.name)


def _silent(line: str) -> None:
    """Discard a progress line (used when no progress function is given).

    Args:
        line: The progress line.
    """


def _describe_schema(tables: list[TableInfo]) -> str:
    """Describe what was read from the dictionary, for the progress output.

    Args:
        tables: The tables (and views) read.

    Returns:
        Counts of tables, views, columns and foreign keys.
    """
    views = sum(1 for t in tables if t.is_view)
    columns = sum(len(t.columns) for t in tables)
    foreign_keys = sum(len(t.foreign_keys) for t in tables)
    text = f"{len(tables) - views} tables"
    if views:
        text += f", {views} views"
    return f"{text}, {columns} columns, {foreign_keys} foreign keys"


def format_duration(seconds: float) -> str:
    """Format a duration for people: 0.4s, 12s, 3m 05s, 1h 02m.

    Args:
        seconds: The duration.

    Returns:
        The short text.
    """
    if seconds < 10:
        return f"{seconds:.1f}s"
    total = round(seconds)
    if total < 60:
        return f"{total}s"
    minutes, secs = divmod(total, 60)
    if minutes < 60:
        return f"{minutes}m {secs:02d}s"
    hours, minutes = divmod(minutes, 60)
    return f"{hours}h {minutes:02d}m"


def embedding_text(table: TableInfo, summary: str) -> str:
    """Build the text that is embedded for a table.

    Args:
        table: The table.
        summary: Its summary.

    Returns:
        Table name, summary and column names.
    """
    columns = ", ".join(c.name for c in table.columns)
    return f"Table {table.name}\n{summary}\nColumns: {columns}"
