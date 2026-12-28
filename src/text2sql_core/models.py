"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Plain data structures shared across the package.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Column:
    """A column of a table, as read from the data dictionary."""

    name: str
    data_type: str
    nullable: bool = True
    comment: str | None = None
    # NUM_DISTINCT of the optimizer statistics; None if the column has no statistics
    num_distinct: int | None = None


@dataclass(frozen=True)
class ForeignKey:
    """A relation between two tables of the same schema (declared or logical)."""

    from_table: str
    from_columns: tuple[str, ...]
    to_table: str
    to_columns: tuple[str, ...]

    def to_dict(self) -> dict:
        """Convert the relation to a JSON-serializable dict.

        Returns:
            A dict with from_table, from_columns, to_table and to_columns.
        """
        return {
            "from_table": self.from_table,
            "from_columns": list(self.from_columns),
            "to_table": self.to_table,
            "to_columns": list(self.to_columns),
        }

    @classmethod
    def from_dict(cls, data: dict) -> ForeignKey:
        """Build a relation from a dict, normalizing names to upper case.

        Args:
            data: A dict with from_table, from_columns, to_table and to_columns.

        Returns:
            The ForeignKey.
        """
        return cls(
            from_table=data["from_table"].upper(),
            from_columns=tuple(c.upper() for c in data["from_columns"]),
            to_table=data["to_table"].upper(),
            to_columns=tuple(c.upper() for c in data["to_columns"]),
        )


@dataclass
class TableInfo:
    """Metadata of a table (or view) as read from the data dictionary."""

    name: str
    columns: list[Column]
    comment: str | None = None
    primary_key: tuple[str, ...] = ()
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    is_view: bool = False
    # optional business hints (description, sample questions) supplied by the user
    hints: str | None = None
    # column name -> its distinct values, for the low-cardinality text columns
    # ([index] column_values; empty when it is off)
    values: dict[str, list[str]] = field(default_factory=dict)

    def compact_ddl(self) -> str:
        """Render a token-efficient CREATE statement with the comments inline.

        Returns:
            The DDL text, one column or constraint per line.
        """
        kind = "VIEW" if self.is_view else "TABLE"
        header = f"CREATE {kind} {self.name} ("
        if self.comment:
            header += f"  -- {_one_line(self.comment)}"

        # each entry is (definition, comment or None)
        entries: list[tuple[str, str | None]] = []
        for col in self.columns:
            not_null = "" if col.nullable else " NOT NULL"
            entries.append((f"{col.name} {col.data_type}{not_null}", col.comment))
        if self.primary_key:
            entries.append((f"PRIMARY KEY ({', '.join(self.primary_key)})", None))
        for fk in self.foreign_keys:
            references = f"REFERENCES {fk.to_table} ({', '.join(fk.to_columns)})"
            entries.append((f"FOREIGN KEY ({', '.join(fk.from_columns)}) {references}", None))

        lines = [header]
        for i, (definition, comment) in enumerate(entries):
            line = "  " + definition
            if i < len(entries) - 1:
                line += ","
            if comment:
                line += f"  -- {_one_line(comment)}"
            lines.append(line)
        lines.append(");")
        return "\n".join(lines)

    def prompt_ddl(self) -> str:
        """Render the DDL given to the SQL generation: the compact DDL, hints and values.

        The hints and the column values follow the DDL as SQL comments, so that the model
        writing the query sees the conventions they describe (codes, values, flags) and
        writes the values as they are stored, not only the summary.

        Returns:
            The compact DDL, followed by "-- Notes:" with the hint lines if there are
            hints, and by "-- Values:" with one line per column if there are values.
        """
        lines = [self.compact_ddl()]
        if self.hints and self.hints.strip():
            lines.append("-- Notes:")
            lines.extend(f"--   {line.strip()}" for line in self.hints.splitlines() if line.strip())
        if self.values:
            lines.append("-- Values:")
            lines.extend(f"--   {line}" for line in self.values_lines())
        return "\n".join(lines)

    def values_lines(self) -> list[str]:
        """Render the column values, one line per column, in the order of the columns.

        Returns:
            Lines like "STATUS: 'Approved', 'Pending'", as SQL literals; [] if no values.
        """
        lines = []
        for column in self.columns:
            values = self.values.get(column.name)
            if values:
                literals = ", ".join(sql_literal(value) for value in values)
                lines.append(f"{column.name}: {literals}")
        return lines

    def fingerprint(self) -> str:
        """Hash everything that influences the summary, to detect changed tables.

        The values are hashed only when there are some, so the fingerprints of an index
        built without [index] column_values do not change.

        Returns:
            A SHA-256 hex digest of the DDL, the hints and the column values.
        """
        content = {"ddl": self.compact_ddl(), "hints": self.hints or ""}
        if self.values:
            content["values"] = self.values
        payload = json.dumps(content, sort_keys=True)
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def search_text(self, summary: str) -> str:
        """Build the text used by the optional keyword search.

        Args:
            summary: The LLM-generated summary of the table.

        Returns:
            Table name, comments, summary, column names and column comments.
        """
        parts = [self.name, self.comment or "", summary]
        for col in self.columns:
            parts.append(f"{col.name} {col.comment or ''}")
        return "\n".join(part for part in parts if part)


@dataclass
class IndexedTable:
    """A table as stored in the schema index."""

    name: str
    ddl: str
    summary: str
    foreign_keys: list[ForeignKey] = field(default_factory=list)


@dataclass
class TableContext:
    """A table selected for a question, with the reason it was selected."""

    name: str
    ddl: str
    summary: str
    score: float = 0.0
    reason: str = "retrieval"  # retrieval | rerank | join-path


@dataclass
class Example:
    """A few-shot example: a question and the correct SQL."""

    question: str
    sql: str


@dataclass
class TokenUsage:
    """Tokens used by the LLM calls (Responses API) of a request or of a run."""

    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0  # reasoning tokens included
    reasoning_tokens: int = 0

    @property
    def total_tokens(self) -> int:
        """Input plus output tokens.

        Returns:
            The total.
        """
        return self.input_tokens + self.output_tokens

    def add(self, other: TokenUsage) -> None:
        """Add the tokens of another usage to this one (in place).

        Args:
            other: The usage to add.
        """
        self.calls += other.calls
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.reasoning_tokens += other.reasoning_tokens

    def __str__(self) -> str:
        """Describe the usage on one line.

        Returns:
            e.g. "2 LLM calls, 3,120 in + 450 out (300 reasoning) = 3,570 tokens".
        """
        calls = "1 LLM call" if self.calls == 1 else f"{self.calls} LLM calls"
        reasoning = f" ({self.reasoning_tokens:,} reasoning)" if self.reasoning_tokens else ""
        return (
            f"{calls}, {self.input_tokens:,} in + {self.output_tokens:,} out{reasoning} "
            f"= {self.total_tokens:,} tokens"
        )


@dataclass
class GenerationResult:
    """Outcome of SQL generation for one question."""

    question: str
    sql: str | None
    valid: bool
    attempts: int
    tables: list[str]
    error: str | None = None
    elapsed_s: float = 0.0
    # LLM tokens of the request: rerank and generation attempts
    usage: TokenUsage = field(default_factory=TokenUsage)
    # search score of each table of the prompt: the cosine similarity to the question
    # (Reciprocal Rank Fusion score with text_search); 0 for expanded and bridge tables
    scores: dict[str, float] = field(default_factory=dict)


def render_schema(contexts: list[TableContext]) -> str:
    """Render the selected tables as the schema section of a prompt.

    Args:
        contexts: The tables selected for the question.

    Returns:
        The DDL of the tables, separated by blank lines.
    """
    return "\n\n".join(c.ddl for c in contexts)


def sql_literal(value: str) -> str:
    """Write a text value as an Oracle string literal.

    Args:
        value: The text.

    Returns:
        The value in single quotes, with inner quotes doubled.
    """
    return "'" + value.replace("'", "''") + "'"


def _one_line(text: str) -> str:
    """Collapse whitespace and newlines into single spaces.

    Args:
        text: Any text.

    Returns:
        The text on one line.
    """
    return " ".join(text.split())
