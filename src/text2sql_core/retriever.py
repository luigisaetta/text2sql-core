"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: Select the portion of the schema relevant to a question.

Steps:
1. search: vector similarity on the table summaries; optionally (text_search=True, off
   by default) also keyword search with Oracle Text, merged with Reciprocal Rank Fusion;
   the first hits are the candidates;
2. references (expand_references, on by default): the tables referenced by the foreign
   keys of the candidates are added to them, up to max_expanded: first those referenced
   by more candidates, then the most similar to the question. A question often names a
   lookup table only by a value ("in Italy", "shipped orders"), so the search misses it;
3. rerank (optional): the LLM picks the needed tables among the candidates and answers
   in JSON; names are validated, and the search ranking is used if the answer is unusable;
4. join paths: tables needed to connect the selected ones through foreign keys
   (bridge tables) are added even if the search missed them.
"""

from __future__ import annotations

import json
import logging
import re
from collections import defaultdict, deque

from .config import RetrievalConfig
from .llm import Embedder, LLMClient
from .models import ForeignKey, IndexedTable, TableContext
from .prompts import RERANK_SYSTEM, RERANK_USER
from .store import SchemaStore

log = logging.getLogger(__name__)

# standard constant of Reciprocal Rank Fusion
RRF_K = 60


def reciprocal_rank_fusion(rankings: list[list[str]]) -> list[tuple[str, float]]:
    """Merge several rankings: items ranked high in more rankings come first.

    Args:
        rankings: Lists of names, best first.

    Returns:
        (name, fused score), best first. With one ranking the order is unchanged.
    """
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        for position, name in enumerate(ranking):
            scores[name] += 1.0 / (RRF_K + position + 1)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)


def build_graph(foreign_keys: list[ForeignKey]) -> dict[str, set[str]]:
    """Build an undirected graph of the tables linked by foreign keys.

    Args:
        foreign_keys: All the relations.

    Returns:
        Table name -> names of the directly linked tables.
    """
    graph: dict[str, set[str]] = defaultdict(set)
    for fk in foreign_keys:
        if fk.from_table == fk.to_table:
            continue
        graph[fk.from_table].add(fk.to_table)
        graph[fk.to_table].add(fk.from_table)
    return graph


def shortest_path(
    graph: dict[str, set[str]], start: str, end: str, max_hops: int
) -> list[str] | None:
    """Find the shortest join path between two tables (breadth-first search).

    Args:
        graph: The FK graph.
        start: First table.
        end: Second table.
        max_hops: Maximum number of joins.

    Returns:
        [start, ..., end], or None if there is no path within max_hops.
    """
    if start == end:
        return [start]
    queue = deque([[start]])
    visited = {start}
    while queue:
        path = queue.popleft()
        if len(path) - 1 >= max_hops:
            continue
        for neighbor in graph.get(path[-1], set()):
            if neighbor == end:
                return path + [neighbor]
            if neighbor not in visited:
                visited.add(neighbor)
                queue.append(path + [neighbor])
    return None


def complete_join_paths(
    selected: list[str], graph: dict[str, set[str]], max_hops: int, max_total: int
) -> list[str]:
    """Add the bridge tables needed to join each pair of selected tables.

    Args:
        selected: The selected tables.
        graph: The FK graph.
        max_hops: Maximum joins between two selected tables.
        max_total: Maximum number of tables in the result.

    Returns:
        The selected tables followed by the added bridge tables.
    """
    result = list(selected)
    for i, first in enumerate(selected):
        for second in selected[i + 1 :]:
            if second in graph.get(first, set()):
                continue  # already directly joinable
            path = shortest_path(graph, first, second, max_hops)
            if path is None:
                continue
            for bridge in path[1:-1]:
                if bridge not in result and len(result) < max_total:
                    result.append(bridge)
    return result


def expand_with_references(
    candidates: list[str],
    tables: dict[str, IndexedTable],
    max_added: int,
    similarity: dict[str, float],
) -> list[str]:
    """Pick the tables referenced by the foreign keys of the candidates, not candidates yet.

    Only the referenced tables (the "parents": lookup and dimension tables) are added, never
    the tables that reference a candidate, which can be many. A fact table can reference
    many dimensions, more than max_added, so they are ranked:

    1. by the number of candidates that reference them: a dimension shared by the fact
       tables among the candidates (a calendar) is needed by most questions, even when the
       question names it only by a value ("in 2001") and so is not similar to it;
    2. then by similarity to the question.

    Args:
        candidates: The candidate tables, best first.
        tables: The candidate tables loaded from the index (with their foreign keys).
        max_added: Maximum number of tables to add.
        similarity: Referenced table -> similarity to the question; a table missing here
            is not in the index and is skipped.

    Returns:
        The tables to add, best first (ties in alphabetical order).
    """
    counts = count_references(candidates, tables)
    referenced = [name for name in counts if name in similarity]
    ranked = sorted(referenced, key=lambda name: (-counts[name], -similarity[name], name))
    return ranked[:max_added]


def count_references(candidates: list[str], tables: dict[str, IndexedTable]) -> dict[str, int]:
    """Count, for each table referenced by the candidates, how many candidates reference it.

    Args:
        candidates: The candidate tables.
        tables: The candidate tables loaded from the index (with their foreign keys).

    Returns:
        Referenced table (not a candidate) -> number of candidates referencing it, sorted
        by table name.
    """
    counts: dict[str, int] = defaultdict(int)
    for name in candidates:
        table = tables.get(name)
        if table is None:
            continue
        for parent in {fk.to_table for fk in table.foreign_keys}:
            if parent not in candidates:
                counts[parent] += 1
    return dict(sorted(counts.items()))


def parse_rerank(answer: str, candidates: list[str]) -> list[str]:
    """Read the {"tables": [...]} answer of the reranker, keeping only known candidates.

    Args:
        answer: The LLM answer.
        candidates: The tables shown to the LLM.

    Returns:
        The chosen candidates (original spelling, no duplicates); [] if unusable.
    """
    match = re.search(r"\{.*\}", answer, re.DOTALL)
    if not match:
        return []
    try:
        names = json.loads(match.group(0)).get("tables", [])
    except (json.JSONDecodeError, AttributeError):
        return []
    if not isinstance(names, list):
        return []

    by_upper_name = {c.upper(): c for c in candidates}
    chosen = []
    for name in names:
        if not isinstance(name, str):
            continue
        candidate = by_upper_name.get(name.strip().upper())
        if candidate and candidate not in chosen:
            chosen.append(candidate)
    return chosen


class SchemaRetriever:
    """Find the tables needed to answer a question."""

    def __init__(
        self,
        store: SchemaStore,
        embedder: Embedder,
        owner: str,
        llm: LLMClient | None = None,
        config: RetrievalConfig | None = None,
    ):
        """Create the retriever.

        Args:
            store: The schema index.
            embedder: Embeds the question.
            owner: Schema owner.
            llm: Used for the rerank; without it the search ranking is used.
            config: Tuning parameters.
        """
        self.store = store
        self.embedder = embedder
        self.owner = owner
        self.llm = llm
        self.config = config or RetrievalConfig()
        self._graph: dict[str, set[str]] | None = None

    def retrieve(self, question: str, embedding: list[float] | None = None) -> list[TableContext]:
        """Select the tables for a question.

        Args:
            question: The user question.
            embedding: The question embedding, if already computed.

        Returns:
            The selected tables, most relevant first, then the bridge tables.
        """
        if embedding is None:
            embedding = self.embedder.embed_query(question)

        ranking = self.search(question, embedding)
        if not ranking:
            return []
        scores = dict(ranking)
        candidates = [name for name, _ in ranking[: self.config.candidates]]
        tables = self.store.get_tables(self.owner, candidates)
        if self.config.expand_references:
            candidates = self._add_references(candidates, tables, embedding)
        log.info("Candidates: %s", candidates)

        selected, reason = self._select(question, candidates, tables)

        final = selected
        if self.config.join_paths:
            final = complete_join_paths(
                selected, self.fk_graph(), self.config.max_hops, self.config.max_total_tables
            )
            bridges = [name for name in final if name not in tables]
            tables.update(self.store.get_tables(self.owner, bridges))

        contexts = []
        for name in final:
            table = tables.get(name)
            if table is None:
                continue
            contexts.append(
                TableContext(
                    name=name,
                    ddl=table.ddl,
                    summary=table.summary,
                    score=scores.get(name, 0.0),
                    reason=reason if name in selected else "join-path",
                )
            )
        log.info("Selected tables: %s", [(c.name, c.reason) for c in contexts])
        return contexts

    def _add_references(
        self, candidates: list[str], tables: dict[str, IndexedTable], embedding: list[float]
    ) -> list[str]:
        """Add to the candidates the tables their foreign keys reference, the best ranked.

        See expand_with_references; the similarity of the referenced tables is computed
        in the index, and the added tables are loaded from it.

        Args:
            candidates: The candidate tables, best first.
            tables: The candidate tables loaded from the index; updated with the added ones.
            embedding: The question embedding.

        Returns:
            The candidates followed by the added tables.
        """
        referenced = list(count_references(candidates, tables))
        if not referenced:
            return candidates
        similarity = self.store.similarities(self.owner, embedding, referenced)
        names = expand_with_references(candidates, tables, self.config.max_expanded, similarity)
        if not names:
            return candidates
        tables.update(self.store.get_tables(self.owner, names))
        added = [name for name in names if name in tables]
        log.info("Referenced tables added to the candidates: %s", added)
        return candidates + added

    def fk_graph(self) -> dict[str, set[str]]:
        """Return the FK graph of the indexed tables, loaded once and then cached.

        Returns:
            The graph (see build_graph).
        """
        if self._graph is None:
            self._graph = build_graph(self.store.get_foreign_keys(self.owner))
        return self._graph

    def refresh_graph(self) -> None:
        """Forget the cached FK graph (call it after re-indexing in a long-running process)."""
        self._graph = None

    def search(
        self, question: str, embedding: list[float] | None = None
    ) -> list[tuple[str, float]]:
        """Run the vector search and, if enabled, the keyword search (no rerank).

        This is the first step of retrieve(); the test battery uses it to see where the
        needed tables rank.

        Args:
            question: The user question.
            embedding: The question embedding, if already computed.

        Returns:
            (table name, score), best first, at most k_search tables per search.
        """
        if embedding is None:
            embedding = self.embedder.embed_query(question)
        k = self.config.k_search
        vector_hits = self.store.vector_search(self.owner, embedding, k)
        if not self.config.text_search:
            return vector_hits

        text_hits = self.store.text_search(self.owner, question, k)
        return reciprocal_rank_fusion(
            [[name for name, _ in vector_hits], [name for name, _ in text_hits]]
        )

    def _select(
        self, question: str, candidates: list[str], tables: dict[str, IndexedTable]
    ) -> tuple[list[str], str]:
        """Choose the tables among the candidates: rerank if possible, else the top ones.

        Args:
            question: The user question.
            candidates: Candidate tables, best first.
            tables: The candidate tables loaded from the index.

        Returns:
            (selected tables, reason): reason is "rerank" or "retrieval".
        """
        max_tables = self.config.max_tables
        if self.config.rerank and self.llm is not None and len(candidates) > 1:
            reranked = self._rerank(question, candidates, tables)
            if reranked:
                return reranked[:max_tables], "rerank"
            log.warning("Rerank unusable, using the search ranking")
        return candidates[:max_tables], "retrieval"

    def _rerank(
        self, question: str, candidates: list[str], tables: dict[str, IndexedTable]
    ) -> list[str]:
        """Ask the LLM which candidates are needed.

        Args:
            question: The user question.
            candidates: Candidate tables, best first.
            tables: The candidate tables loaded from the index.

        Returns:
            The tables chosen by the LLM; [] if the call fails or the answer is unusable.
        """
        lines = []
        for name in candidates:
            table = tables.get(name)
            if table is None:
                continue
            # one line per candidate: the summary ends with a "Business terms:" line
            summary = " ".join(table.summary.split())
            line = f"- {name}: {summary}"
            referenced = sorted({fk.to_table for fk in table.foreign_keys})
            if referenced:
                line += f" (references: {', '.join(referenced)})"
            lines.append(line)

        user = RERANK_USER.format(
            question=question, candidates="\n".join(lines), max_tables=self.config.max_tables
        )
        messages = [
            {"role": "system", "content": RERANK_SYSTEM},
            {"role": "user", "content": user},
        ]
        try:
            answer = self.llm.complete(messages)
        except Exception as e:
            log.warning("Rerank call failed: %s", e)
            return []
        return parse_rerank(answer, candidates)
