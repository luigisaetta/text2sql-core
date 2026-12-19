"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: The tools of the advisor: case details, the schema index and the hints.

All of them only read: the reports, the index (summaries, relations, vector search) and
the hints file. No tool reads the data, generates or executes SQL, or calls an LLM; the
search embeds the question, as the retrieval of text2sql-core does.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from locus.tools import tool

from text2sql_core.config import RetrievalConfig
from text2sql_core.llm import Embedder
from text2sql_core.store import SchemaStore

from .reports import Digest, case_details_text

# a table summary longer than this is cut in describe_tables
MAX_SUMMARY_CHARS = 1500


@dataclass
class IndexAccess:
    """What the index tools read: the store, the embedder and the retrieval settings."""

    store: SchemaStore
    embedder: Embedder
    owner: str
    retrieval: RetrievalConfig


def split_names(tables: str) -> list[str]:
    """Split a comma-separated list of table names.

    Args:
        tables: e.g. "calendar, SHOP_RETURNS".

    Returns:
        The names, upper case, without blanks.
    """
    return [name.strip().upper() for name in tables.split(",") if name.strip()]


def search_ranks_text(index: IndexAccess, question: str, tables: list[str]) -> str:
    """Rank all the indexed tables for a question, as the vector search does.

    Args:
        index: The index access.
        question: The question, as worded in the case.
        tables: Tables to locate in the ranking (e.g. the needed ones).

    Returns:
        The rank and similarity of each named table, the first k_search tables and the
        cut-offs of the retrieval settings.
    """
    total = len(index.store.get_fingerprints(index.owner))
    embedding = index.embedder.embed_query(question)
    ranking = index.store.vector_search(index.owner, embedding, max(total, 1))
    position = {name: (rank, score) for rank, (name, score) in enumerate(ranking, start=1)}
    settings = index.retrieval
    lines = [
        f"{total} indexed tables; k_search={settings.k_search} (vector hits), "
        f"candidates={settings.candidates} (kept for the rerank), "
        f"max_expanded={settings.max_expanded} (referenced tables added), "
        f"max_tables={settings.max_tables} (kept by the rerank)"
    ]
    for name in tables:
        if name in position:
            rank, score = position[name]
            lines.append(f"{name}: rank {rank}, similarity {score:.3f}")
        else:
            lines.append(f"{name}: not in the index")
    top = ", ".join(f"{name} {score:.3f}" for name, score in ranking[: settings.k_search])
    lines.append(f"first {settings.k_search}: {top}")
    return "\n".join(lines)


def describe_tables_text(index: IndexAccess, tables: list[str]) -> str:
    """Describe indexed tables: summary, columns, the tables they reference and their referrers.

    Args:
        index: The index access.
        tables: The table names.

    Returns:
        One block per table, as text for the agent LLM.
    """
    found = index.store.get_tables(index.owner, tables)
    referrers: dict[str, set[str]] = defaultdict(set)
    for fk in index.store.get_foreign_keys(index.owner):
        referrers[fk.to_table].add(fk.from_table)
    blocks = []
    for name in tables:
        table = found.get(name)
        if table is None:
            blocks.append(f"TABLE {name}: not in the index")
            continue
        parents = sorted({fk.to_table for fk in table.foreign_keys})
        blocks.append(
            "\n".join(
                [
                    f"TABLE {name}",
                    f"summary: {table.summary[:MAX_SUMMARY_CHARS]}",
                    f"columns: {table.ddl}",
                    f"references ({len(parents)}): {', '.join(parents) or 'none'}",
                    f"referenced by: {', '.join(sorted(referrers[name])) or 'none'}",
                ]
            )
        )
    return "\n\n".join(blocks)


def hints_text(hints: dict[str, str] | None, tables: list[str]) -> str:
    """Return the current hints of tables, from the hints file of the index.

    Args:
        hints: Table name -> hint text; None if no hints file was given.
        tables: The table names.

    Returns:
        The hint of each table, or why there is none.
    """
    if hints is None:
        return "no hints file was given (--hints): the current hints are unknown"
    lines = []
    for name in tables:
        lines.append(f"{name}: {hints.get(name, '(no hint)')}")
    return "\n".join(lines)


def build_tools(digest: Digest, index: IndexAccess, hints: dict[str, str] | None) -> list:
    """Create the tools of the advisor.

    Args:
        digest: The digest of the reports.
        index: The schema index access.
        hints: The hints of the index, or None.

    Returns:
        The Locus tools: case_details, search_ranks, describe_tables, table_hints.
    """

    @tool(read_only=True)
    def case_details(case_id: str) -> str:
        """Show one case in every run: question, expected SQL, generated SQL and tables.

        Args:
            case_id: The id of the case, as in the digest.

        Returns:
            The case in every run, as text.
        """
        return case_details_text(digest, case_id)

    @tool(read_only=True)
    def search_ranks(question: str, tables: str) -> str:
        """Rank all the indexed tables for a question with the vector search of the index.

        Use it to see whether a needed table is found and how far it is from the cut.

        Args:
            question: The question, as worded in the case.
            tables: Comma-separated table names to locate in the ranking.

        Returns:
            The rank and similarity of each table, the first hits and the cut-offs.
        """
        return search_ranks_text(index, question, split_names(tables))

    @tool(read_only=True)
    def describe_tables(tables: str) -> str:
        """Describe indexed tables: summary, columns, referenced tables and referrers.

        Args:
            tables: Comma-separated table names.

        Returns:
            One block per table.
        """
        return describe_tables_text(index, split_names(tables))

    @tool(read_only=True)
    def table_hints(tables: str) -> str:
        """Show the current hints of tables, from the hints file of the index.

        Args:
            tables: Comma-separated table names.

        Returns:
            The hint of each table.
        """
        return hints_text(hints, split_names(tables))

    return [case_details, search_ranks, describe_tables, table_hints]
