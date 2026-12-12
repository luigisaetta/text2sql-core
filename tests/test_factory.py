"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests that build() wires the components correctly (no DB, no network).
"""

from text2sql_core import factory
from text2sql_core.config import (
    DBSettings,
    EmbeddingSettings,
    GenerationConfig,
    LLMSettings,
    ProviderSettings,
    RetrievalConfig,
    Settings,
)


class FakePool:
    """Connection pool stand-in that records close()."""

    def __init__(self, settings):
        """Remember which settings created the pool."""
        self.settings = settings
        self.closed = False

    def close(self):
        """Mark the pool as closed."""
        self.closed = True


def _settings(store_user="reader", text_search=False):
    """Build settings with a fake API key, so the SDK clients can be created offline."""
    data = DBSettings("reader", "x", "db_high")
    store = DBSettings(store_user, "x", "db_high")
    return Settings(
        data_db=data,
        store_db=store,
        schema_owner="SALES",
        provider=ProviderSettings("openai", "api_key", api_key="test-key"),
        llm=LLMSettings(model="llm"),
        embeddings=EmbeddingSettings(model="emb", batch_size=8),
        retrieval=RetrievalConfig(max_tables=4, text_search=text_search),
        generation=GenerationConfig(n_examples=2, max_attempts=5),
    )


def test_build_wiring(monkeypatch):
    """Components share clients and pools and get their settings."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    components = factory.build(_settings())

    assert components.store_pool is components.data_pool
    assert components.retriever.config.max_tables == 4
    assert components.retriever.config.text_search is False
    assert components.retriever.embedder is components.embedder
    assert components.generator.llm is components.llm
    assert components.generator.store is components.store
    assert components.generator.n_examples == 2
    assert components.generator.max_attempts == 5
    assert components.embedder.batch_size == 8
    assert components.store.text_search_enabled is False
    assert components.generator.validator.pool is components.data_pool

    components.close()
    assert components.data_pool.closed


def test_separate_store_user_gets_its_own_pool(monkeypatch):
    """A different store user means a second pool, closed too."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    components = factory.build(_settings(store_user="store", text_search=True))
    assert components.store_pool is not components.data_pool
    assert components.store.text_search_enabled is True
    components.close()
    assert components.data_pool.closed and components.store_pool.closed
