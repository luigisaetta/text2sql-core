"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Wire the components from Settings. Applications can also build them by hand.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import oracledb

from .config import EmbeddingSettings, LLMSettings, Settings
from .db import create_pool
from .generator import SQLGenerator
from .indexer import SchemaIndexer
from .introspection import SchemaReader
from .llm import OpenAICompatibleEmbedder, OpenAIResponsesLLM, create_openai_client
from .retriever import SchemaRetriever
from .sql_guard import SQLValidator
from .store import OracleSchemaStore


@dataclass
class Components:
    """All the ready-to-use components, sharing the same pools and clients."""

    data_pool: oracledb.ConnectionPool
    store_pool: oracledb.ConnectionPool
    store: OracleSchemaStore
    llm: OpenAIResponsesLLM
    embedder: OpenAICompatibleEmbedder
    retriever: SchemaRetriever
    generator: SQLGenerator

    def indexer(
        self,
        owner: str,
        include: str | None = None,
        exclude: str | None = None,
        include_views: bool = False,
        use_samples: bool = False,
    ) -> SchemaIndexer:
        """Create an indexer for a schema.

        Args:
            owner: Schema owner.
            include: Regex: only tables whose name matches are indexed.
            exclude: Regex: tables whose name matches are skipped.
            include_views: Index views too.
            use_samples: Send a few sample rows to the LLM to improve the summaries.

        Returns:
            The indexer.
        """
        reader = SchemaReader(self.data_pool, owner, include, exclude, include_views)
        return SchemaIndexer(reader, self.store, self.llm, self.embedder, use_samples)

    def close(self) -> None:
        """Close the connection pools."""
        self.data_pool.close()
        if self.store_pool is not self.data_pool:
            self.store_pool.close()


def make_llm(llm: LLMSettings, client: Any) -> OpenAIResponsesLLM:
    """Create the LLM.

    Args:
        llm: The [llm] settings.
        client: The SDK client (see llm.create_openai_client).

    Returns:
        The [llm] model.
    """
    return OpenAIResponsesLLM(
        llm.model,
        client,
        temperature=llm.temperature,
        max_output_tokens=llm.max_output_tokens,
    )


def make_embedder(embeddings: EmbeddingSettings, client: Any) -> OpenAICompatibleEmbedder:
    """Create the embedder.

    Args:
        embeddings: The [embeddings] settings.
        client: The SDK client (see llm.create_openai_client).

    Returns:
        The [embeddings] model.
    """
    return OpenAICompatibleEmbedder(
        embeddings.model,
        client,
        batch_size=embeddings.batch_size,
    )


def build(settings: Settings) -> Components:
    """Create all the components from the settings.

    Args:
        settings: The settings (see Settings.load).

    Returns:
        The components. Call close() when done.
    """
    data_pool = create_pool(settings.data_db)
    if settings.store_db == settings.data_db:
        store_pool = data_pool
    else:
        store_pool = create_pool(settings.store_db)

    # the same text_search setting creates the Oracle Text index and enables its use
    store = OracleSchemaStore(store_pool, settings.table_prefix, settings.retrieval.text_search)
    # one SDK client for the LLM and the embeddings: same provider, same authentication
    client = create_openai_client(settings.provider)
    llm = make_llm(settings.llm, client)
    embedder = make_embedder(settings.embeddings, client)
    retriever = SchemaRetriever(store, embedder, settings.schema_owner, llm, settings.retrieval)
    generator = SQLGenerator(
        retriever,
        llm,
        SQLValidator(data_pool),
        store,
        n_examples=settings.generation.n_examples,
        max_attempts=settings.generation.max_attempts,
    )
    return Components(data_pool, store_pool, store, llm, embedder, retriever, generator)
