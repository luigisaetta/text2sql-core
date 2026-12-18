"""
Author: L. Saetta
Date last modified: 2026-12-18
License: MIT
Description: Test doubles: in-memory store, deterministic embedder, scripted LLM.
"""

from __future__ import annotations

import math
import re
import zlib
from types import SimpleNamespace

from text2sql_core.llm import record_usage
from text2sql_core.models import Example, ForeignKey, IndexedTable, TableInfo

# usage reported by every ScriptedLLM call, shaped like the Responses API one
FAKE_USAGE = SimpleNamespace(
    input_tokens=100, output_tokens=20, output_tokens_details=SimpleNamespace(reasoning_tokens=5)
)


class BagOfWordsEmbedder:
    """Deterministic toy embedding: hashed bag of words (same result in every run)."""

    dim = 64

    def embed(self, texts):
        """Return a normalized hashed bag-of-words vector per text."""
        out = []
        for text in texts:
            v = [0.0] * self.dim
            for tok in re.findall(r"[a-z0-9]+", text.lower()):
                # crc32, not hash(): str hashes change between runs (PYTHONHASHSEED)
                v[zlib.crc32(tok.encode()) % self.dim] += 1.0
            norm = math.sqrt(sum(x * x for x in v)) or 1.0
            out.append([x / norm for x in v])
        return out

    def embed_query(self, text):
        """Return the vector of a question (the same as for the stored texts)."""
        return self.embed([text])[0]


def cosine(a, b):
    """Return the dot product of two normalized vectors."""
    return sum(x * y for x, y in zip(a, b, strict=True))


class ScriptedLLM:
    """Returns queued answers; records the messages it received."""

    def __init__(self, answers=None, default="summary"):
        """Queue the answers; `default` is returned once the queue is empty."""
        self.answers = list(answers or [])
        self.default = default
        self.calls = []

    def complete(self, messages):
        """Record the messages and return the next queued answer."""
        self.calls.append(messages)
        record_usage(FAKE_USAGE)
        return self.answers.pop(0) if self.answers else self.default


class InMemoryStore:
    """SchemaStore kept in dicts and lists, with naive search."""

    def __init__(self):
        """Start with an empty index and no examples."""
        self.rows: dict[tuple[str, str], dict] = {}
        self.examples: list[tuple[str, Example, list[float]]] = []
        self.upserts = 0

    def get_fingerprints(self, owner):
        """Return table name -> fingerprint for the owner."""
        return {n: r["fp"] for (o, n), r in self.rows.items() if o == owner}

    def upsert(self, owner, table: TableInfo, summary, embedding):
        """Store the table as OracleSchemaStore would."""
        self.upserts += 1
        self.rows[(owner, table.name)] = {
            "ddl": table.prompt_ddl(),
            "summary": summary,
            "text": table.search_text(summary).upper(),
            "fks": list(table.foreign_keys),
            "fp": table.fingerprint(),
            "emb": embedding,
        }

    def delete(self, owner, names):
        """Remove the given tables."""
        for n in names:
            self.rows.pop((owner, n), None)

    def vector_search(self, owner, embedding, k):
        """Rank the tables by cosine similarity."""
        hits = [(n, cosine(r["emb"], embedding)) for (o, n), r in self.rows.items() if o == owner]
        return sorted(hits, key=lambda x: x[1], reverse=True)[:k]

    def text_search(self, owner, question, k):
        """Rank the tables by number of question words found in their text."""
        tokens = {t.upper() for t in re.findall(r"[A-Za-z0-9_]{3,}", question)}
        hits = []
        for (o, n), r in self.rows.items():
            if o != owner:
                continue
            score = sum(1 for t in tokens if t in r["text"])
            if score:
                hits.append((n, float(score)))
        return sorted(hits, key=lambda x: x[1], reverse=True)[:k]

    def similarities(self, owner, embedding, names):
        """Return name -> cosine similarity for the stored tables with the given names."""
        return {
            n: cosine(r["emb"], embedding)
            for (o, n), r in self.rows.items()
            if o == owner and n in names
        }

    def get_tables(self, owner, names):
        """Return the stored tables with the given names."""
        return {
            n: IndexedTable(n, r["ddl"], r["summary"], r["fks"])
            for (o, n), r in self.rows.items()
            if o == owner and n in names
        }

    def get_foreign_keys(self, owner) -> list[ForeignKey]:
        """Return all the stored relations."""
        return [fk for (o, _), r in self.rows.items() if o == owner for fk in r["fks"]]

    def add_example(self, owner, question, sql, embedding):
        """Store a few-shot example."""
        self.examples.append((owner, Example(question, sql), embedding))

    def search_examples(self, owner, embedding, k):
        """Rank the examples by cosine similarity."""
        hits = [(cosine(e, embedding), ex) for o, ex, e in self.examples if o == owner]
        return [ex for _, ex in sorted(hits, key=lambda x: x[0], reverse=True)[:k]]
