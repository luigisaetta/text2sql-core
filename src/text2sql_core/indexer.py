"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Build and refresh the schema index (summaries + embeddings), incrementally.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

from .introspection import SchemaReader
from .llm import Embedder, LLMClient
from .models import ForeignKey, TableInfo
from .prompts import TABLE_SUMMARY_SYSTEM, TABLE_SUMMARY_USER
from .store import SchemaStore

log = logging.getLogger(__name__)


@dataclass
class IndexReport:
    """What an indexing run did, table by table."""

    indexed: list[str] = field(default_factory=list)
    unchanged: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)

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
    ):
        """Create the indexer.

        Args:
            reader: Reads the data schema.
            store: The schema index.
            llm: Writes the table summaries.
            embedder: Embeds the summaries.
            use_samples: Send a few sample rows to the LLM to improve the summaries.
        """
        self.reader = reader
        self.store = store
        self.llm = llm
        self.embedder = embedder
        self.use_samples = use_samples

    def run(
        self,
        hints: dict[str, str] | None = None,
        relations: list[ForeignKey] | None = None,
        force: bool = False,
    ) -> IndexReport:
        """Index the schema: only new or changed tables; dropped tables are removed.

        Args:
            hints: Table name -> business hints.
            relations: Logical relations to add to the declared foreign keys.
            force: Re-index every table, even if unchanged.

        Returns:
            The report of the run.
        """
        owner = self.reader.owner
        tables = self.reader.read_schema()
        apply_metadata(tables, hints, relations)

        report = IndexReport()
        stored = self.store.get_fingerprints(owner)
        for table in tables:
            if not force and stored.get(table.name) == table.fingerprint():
                report.unchanged.append(table.name)
                continue
            try:
                self._index_table(owner, table)
                report.indexed.append(table.name)
            except Exception as e:  # one bad table must not stop the whole run
                log.error("Failed to index %s: %s", table.name, e)
                report.failed[table.name] = str(e)

        current = {t.name for t in tables}
        report.deleted = sorted(set(stored) - current)
        self.store.delete(owner, report.deleted)
        log.info("Index run completed: %s", report)
        return report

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
        user = TABLE_SUMMARY_USER.format(
            ddl=table.compact_ddl(), hints=table.hints or "none", samples=samples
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
        log.info("Indexed %s", table.name)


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
