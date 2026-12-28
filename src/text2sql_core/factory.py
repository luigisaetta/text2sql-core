"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Text2SQL, the entry point of the library: retrieve the schema, generate SQL, index.

    with Text2SQL.from_config() as t2sql:
        result = t2sql.generate("total amount sold by country in 2001")

build(settings) wires the same object from Settings made in code. The parts (pools, store,
models, retriever, generator) stay available as attributes for advanced uses.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import oracledb
from dotenv import load_dotenv

from .config import EmbeddingSettings, LLMSettings, ProviderSettings, Settings, embedding_api
from .db import create_pool
from .generator import SQLGenerator
from .indexer import IndexReport, Progress, SchemaIndexer
from .introspection import SchemaReader
from .llm import (
    Embedder,
    OCICohereEmbedder,
    OpenAICompatibleEmbedder,
    OpenAIResponsesLLM,
    create_oci_inference_client,
    create_openai_client,
)
from .models import ForeignKey, GenerationResult, TableContext
from .retriever import SchemaRetriever
from .sql_guard import SQLValidator
from .store import OracleSchemaStore


@dataclass
class Text2SQL:
    """Retrieve the relevant schema, generate validated SQL and index the schema.

    The SQL is never executed. Use it in a `with` block, or call close(), to release the
    connection pools.
    """

    settings: Settings
    data_pool: oracledb.ConnectionPool
    store_pool: oracledb.ConnectionPool
    store: OracleSchemaStore
    llm: OpenAIResponsesLLM
    embedder: Embedder
    retriever: SchemaRetriever
    generator: SQLGenerator

    @classmethod
    def from_config(
        cls, config: str | Path | None = None, env_file: str | Path | None = None
    ) -> Text2SQL:
        """Load .env and config.toml, then create the pools, the clients and the parts.

        Args:
            config: The TOML file; default: $T2S_CONFIG, or config.toml in the current
                directory.
            env_file: The .env file with DB connections and secrets; default: .env in
                the current directory. Variables already set are not overwritten.

        Returns:
            The ready Text2SQL.

        Raises:
            FileNotFoundError: If the configuration file does not exist.
            ValueError: If a setting is missing, unknown or invalid.
        """
        load_dotenv(env_file or Path.cwd() / ".env")
        return build(Settings.load(config))

    def retrieve(self, question: str) -> list[TableContext]:
        """Find the tables needed to answer a question (phase 2, no SQL generated).

        Args:
            question: The question in natural language.

        Returns:
            The selected tables with DDL and summary, most relevant first.
        """
        return self.retriever.retrieve(question)

    def generate(self, question: str, extra_instructions: str | None = None) -> GenerationResult:
        """Generate and validate the SQL for a question (phase 2); the SQL is not executed.

        Args:
            question: The question in natural language.
            extra_instructions: Appended to the prompt, e.g. business rules.

        Returns:
            SQL, validity, attempts, tables, last error, time and LLM tokens.
        """
        return self.generator.generate(question, extra_instructions)

    def index(
        self,
        include: str | None = None,
        exclude: str | None = None,
        views: bool = False,
        samples: bool = False,
        hints: dict[str, str] | None = None,
        relations: list[ForeignKey] | None = None,
        force: bool = False,
        progress: Progress | None = None,
        values: bool = False,
    ) -> IndexReport:
        """Index (or refresh) the schema of [index] schema_owner (phase 1).

        Args:
            include: Regex: only tables whose name matches are indexed.
            exclude: Regex: tables whose name matches are skipped.
            views: Index views too, even if [index] views is false.
            samples: Send a few sample rows to the LLM to improve the summaries.
            hints: Table name -> business hints (see indexer.load_hints).
            relations: Logical relations (see indexer.load_relations).
            force: Re-index every table, even if unchanged.
            progress: Receives a line per step and per table, e.g. print.
            values: List the values of the low-cardinality text columns, even if
                [index] column_values is false.

        Returns:
            What the run did, with its LLM tokens.
        """
        include_views = views or self.settings.index_views
        owner = self.settings.schema_owner
        use_values = values or self.settings.column_values
        indexer = self.indexer(owner, include, exclude, include_views, samples, use_values)
        return indexer.run(hints, relations, force=force, progress=progress)

    def indexer(
        self,
        owner: str,
        include: str | None = None,
        exclude: str | None = None,
        include_views: bool = False,
        use_samples: bool = False,
        use_values: bool = False,
    ) -> SchemaIndexer:
        """Create an indexer for a schema (index() uses it on [index] schema_owner).

        Args:
            owner: Schema owner.
            include: Regex: only tables whose name matches are indexed.
            exclude: Regex: tables whose name matches are skipped.
            include_views: Index views too.
            use_samples: Send a few sample rows to the LLM to improve the summaries.
            use_values: List the values of the low-cardinality text columns, with
                [index] max_values and values_exclude.

        Returns:
            The indexer.
        """
        reader = SchemaReader(self.data_pool, owner, include, exclude, include_views)
        max_values = self.settings.max_values if use_values else 0
        return SchemaIndexer(
            reader,
            self.store,
            self.llm,
            self.embedder,
            use_samples,
            max_values,
            self.settings.values_exclude,
        )

    def close(self) -> None:
        """Close the connection pools."""
        self.data_pool.close()
        if self.store_pool is not self.data_pool:
            self.store_pool.close()

    def __enter__(self) -> Text2SQL:
        """Use the object in a `with` block.

        Returns:
            The object itself.
        """
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Close the pools at the end of the `with` block.

        Args:
            exc_info: The exception of the block, if any (not handled here).
        """
        self.close()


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
        timeout_s=llm.timeout_s,
    )


def make_embedder(
    embeddings: EmbeddingSettings, provider: ProviderSettings, client: Any
) -> Embedder:
    """Create the embedder, chosen by the first part of the model name (see embedding_api).

    `openai.*` models (and OpenAI ids) use the OpenAI SDK client; `cohere.*` models of OCI
    use a client of the OCI SDK, created here.

    Args:
        embeddings: The [embeddings] settings.
        provider: The provider settings.
        client: The OpenAI SDK client (see llm.create_openai_client).

    Returns:
        The [embeddings] model.

    Raises:
        EmbeddingModelError: If the model is not supported with this provider.
    """
    if embedding_api(provider, embeddings.model) == "cohere":
        return OCICohereEmbedder(
            embeddings.model,
            create_oci_inference_client(provider),
            provider.compartment_id or "",
            batch_size=embeddings.batch_size,
        )
    return OpenAICompatibleEmbedder(
        embeddings.model,
        client,
        batch_size=embeddings.batch_size,
    )


def build(settings: Settings) -> Text2SQL:
    """Create a Text2SQL from settings (e.g. loaded and then adjusted in code).

    Args:
        settings: The settings (see Settings.load).

    Returns:
        The Text2SQL; use it in a `with` block or call close() when done.
    """
    pool = settings.pool
    data_pool = create_pool(settings.data_db, pool.min_size, pool.max_size)
    if settings.store_db == settings.data_db:
        store_pool = data_pool
    else:
        store_pool = create_pool(settings.store_db, pool.min_size, pool.max_size)

    # the same text_search setting creates the Oracle Text index and enables its use
    store = OracleSchemaStore(store_pool, settings.table_prefix, settings.retrieval.text_search)
    # one SDK client for the LLM and the embeddings: same provider, same authentication
    client = create_openai_client(settings.provider)
    llm = make_llm(settings.llm, client)
    embedder = make_embedder(settings.embeddings, settings.provider, client)
    retriever = SchemaRetriever(store, embedder, settings.schema_owner, llm, settings.retrieval)
    generator = SQLGenerator(
        retriever,
        llm,
        SQLValidator(data_pool),
        store,
        n_examples=settings.generation.n_examples,
        max_attempts=settings.generation.max_attempts,
    )
    return Text2SQL(settings, data_pool, store_pool, store, llm, embedder, retriever, generator)
