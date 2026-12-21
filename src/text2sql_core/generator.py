"""
Author: L. Saetta
Date last modified: 2026-12-20
License: MIT
Description: Question -> relevant schema -> SQL, validated with a self-correction loop.

The generated SQL is returned, never executed.
"""

from __future__ import annotations

import logging
import time

from .llm import LLMClient, track_usage
from .models import GenerationResult, TableContext, render_schema
from .prompts import SQL_EXAMPLES_HEADER, SQL_RETRY, SQL_SYSTEM
from .retriever import SchemaRetriever
from .sql_guard import SQLValidator, extract_sql
from .store import SchemaStore

log = logging.getLogger(__name__)


class SQLGenerator:
    """Generate Oracle SQL for a question, using only the relevant part of the schema."""

    def __init__(
        self,
        retriever: SchemaRetriever,
        llm: LLMClient,
        validator: SQLValidator,
        store: SchemaStore,
        n_examples: int = 3,
        max_attempts: int = 3,
    ):
        """Create the generator.

        Args:
            retriever: Selects the tables for the question.
            llm: Writes the SQL.
            validator: Checks the SQL (read-only check + EXPLAIN PLAN).
            store: Provides the few-shot examples.
            n_examples: Number of similar examples added to the prompt (0 = none).
            max_attempts: Generation attempts; after a failure the error is sent back.
        """
        self.retriever = retriever
        self.llm = llm
        self.validator = validator
        self.store = store
        self.n_examples = n_examples
        self.max_attempts = max_attempts

    def generate(self, question: str, extra_instructions: str | None = None) -> GenerationResult:
        """Generate and validate the SQL for a question.

        Args:
            question: The user question.
            extra_instructions: Appended to the prompt, e.g. business rules or today's date.

        Returns:
            The result: SQL (if any), validity, attempts, tables used, last error and the
            LLM tokens of the request (rerank and generation attempts).
        """
        with track_usage() as usage:
            result = self._generate(question, extra_instructions)
        result.usage = usage
        return result

    def _generate(self, question: str, extra_instructions: str | None) -> GenerationResult:
        """Retrieve the schema, then ask the LLM for the SQL until it is valid.

        Args:
            question: The user question.
            extra_instructions: Appended to the prompt.

        Returns:
            The result, without the token usage.
        """
        start = time.perf_counter()
        embedding = self.retriever.embedder.embed_query(question)
        contexts = self.retriever.retrieve(question, embedding=embedding)
        tables = [c.name for c in contexts]
        scores = {c.name: round(c.score, 4) for c in contexts}
        if not contexts:
            return GenerationResult(question, None, False, 0, [], "No relevant tables found")

        messages = self._build_messages(question, contexts, embedding, extra_instructions)
        sql, error = None, None
        for attempt in range(1, self.max_attempts + 1):
            answer = self.llm.complete(messages)
            sql = extract_sql(answer)
            if sql is None:
                error = "No SQL query found in the answer"
            else:
                error = self.validator.validate(sql)
            if error is None:
                elapsed = time.perf_counter() - start
                return GenerationResult(
                    question, sql, True, attempt, tables, None, elapsed, scores=scores
                )

            log.info("Attempt %d failed: %s", attempt, error)
            # keep the conversation: the model sees its answer and the error
            messages.append({"role": "assistant", "content": answer})
            messages.append({"role": "user", "content": SQL_RETRY.format(error=error)})

        elapsed = time.perf_counter() - start
        return GenerationResult(
            question, sql, False, self.max_attempts, tables, error, elapsed, scores=scores
        )

    def _build_messages(
        self,
        question: str,
        contexts: list[TableContext],
        embedding: list[float],
        extra_instructions: str | None,
    ) -> list[dict[str, str]]:
        """Build the prompt: rules, selected schema, extra instructions and examples.

        Args:
            question: The user question.
            contexts: The selected tables.
            embedding: The question embedding (to find similar examples).
            extra_instructions: Optional text appended to the instructions.

        Returns:
            The system and user messages.
        """
        system = SQL_SYSTEM.format(owner=self.retriever.owner, schema=render_schema(contexts))
        if extra_instructions:
            system += f"\n\nAdditional instructions:\n{extra_instructions}"
        if self.n_examples > 0:
            examples = self.store.search_examples(self.retriever.owner, embedding, self.n_examples)
            if examples:
                shots = [f"Question: {e.question}\nSQL:\n{e.sql}" for e in examples]
                system += f"\n\n{SQL_EXAMPLES_HEADER}\n" + "\n\n".join(shots)
        return [{"role": "system", "content": system}, {"role": "user", "content": question}]
