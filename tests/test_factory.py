"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Tests of Text2SQL: build() wiring, from_config, delegation, closing (no DB).
"""

import os
from dataclasses import replace

from text2sql_core import factory
from text2sql_core.config import (
    DBSettings,
    EmbeddingSettings,
    GenerationConfig,
    LLMSettings,
    PoolConfig,
    ProviderSettings,
    RetrievalConfig,
    Settings,
)


class FakePool:
    """Connection pool stand-in that records close()."""

    def __init__(self, settings, min_size=1, max_size=4):
        """Remember which settings and sizes created the pool."""
        self.settings = settings
        self.sizes = (min_size, max_size)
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
    """The parts share clients and pools and get their settings."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    settings = _settings()
    t2sql = factory.build(settings)

    assert t2sql.settings is settings

    assert t2sql.store_pool is t2sql.data_pool
    assert t2sql.retriever.config.max_tables == 4
    assert t2sql.retriever.config.text_search is False
    assert t2sql.retriever.embedder is t2sql.embedder
    assert t2sql.generator.llm is t2sql.llm
    assert t2sql.generator.store is t2sql.store
    assert t2sql.generator.n_examples == 2
    assert t2sql.generator.max_attempts == 5
    assert t2sql.embedder.batch_size == 8
    assert t2sql.store.text_search_enabled is False
    assert t2sql.generator.validator.pool is t2sql.data_pool

    t2sql.close()
    assert t2sql.data_pool.closed


def test_pools_get_the_configured_sizes(monkeypatch):
    """Both pools are created with the [pool] sizes."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    settings = replace(_settings(store_user="store"), pool=PoolConfig(min_size=2, max_size=8))
    t2sql = factory.build(settings)
    assert t2sql.data_pool.sizes == (2, 8)
    assert t2sql.store_pool.sizes == (2, 8)
    t2sql.close()


def test_separate_store_user_gets_its_own_pool(monkeypatch):
    """A different store user means a second pool, closed too."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    t2sql = factory.build(_settings(store_user="store", text_search=True))
    assert t2sql.store_pool is not t2sql.data_pool
    assert t2sql.store.text_search_enabled is True
    t2sql.close()
    assert t2sql.data_pool.closed and t2sql.store_pool.closed


class Recorder:
    """Stand-in that records the arguments of each call and returns a fixed value."""

    def __init__(self, value="done"):
        """Start with no calls."""
        self.value = value
        self.calls = []

    def __call__(self, *args, **kwargs):
        """Record a call."""
        self.calls.append((args, kwargs))
        return self.value


def test_from_config_loads_env_and_settings(monkeypatch, tmp_path):
    """from_config reads .env without overriding, then loads the settings and builds."""
    env_file = tmp_path / ".env"
    env_file.write_text("T2S_TEST_FACADE=from-file\n")
    # setenv first, so pytest removes the variable that load_dotenv sets at the end
    monkeypatch.setenv("T2S_TEST_FACADE", "")
    monkeypatch.delenv("T2S_TEST_FACADE")
    settings = _settings()
    load = Recorder(settings)
    monkeypatch.setattr(factory.Settings, "load", load)
    monkeypatch.setattr(factory, "create_pool", FakePool)

    t2sql = factory.Text2SQL.from_config("my.toml", env_file=env_file)

    assert load.calls == [(("my.toml",), {})]
    assert t2sql.settings is settings
    assert os.environ["T2S_TEST_FACADE"] == "from-file"


def test_with_block_closes_the_pools(monkeypatch):
    """Leaving the with block closes both pools, also after an error."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    try:
        with factory.build(_settings(store_user="store")) as t2sql:
            raise RuntimeError("boom")
    except RuntimeError:
        pass
    assert t2sql.data_pool.closed and t2sql.store_pool.closed


def test_retrieve_and_generate_delegate(monkeypatch):
    """retrieve() and generate() call the retriever and the generator."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    t2sql = factory.build(_settings())
    t2sql.retriever.retrieve = Recorder(["SALES"])
    t2sql.generator.generate = Recorder("result")

    assert t2sql.retrieve("q") == ["SALES"]
    assert t2sql.generate("q", "rule") == "result"
    assert t2sql.generator.generate.calls == [(("q", "rule"), {})]


def test_index_uses_the_configured_owner(monkeypatch):
    """index() reads [index] schema_owner with the filters and runs the indexer."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    reader = Recorder("reader")
    indexer = Recorder()
    indexer.run = Recorder("report")
    monkeypatch.setattr(factory, "SchemaReader", reader)
    monkeypatch.setattr(factory, "SchemaIndexer", lambda *args: indexer)
    t2sql = factory.build(_settings())

    report = t2sql.index(include="^S", force=True, progress=print)

    assert report == "report"
    assert reader.calls == [((t2sql.data_pool, "SALES", "^S", None, False), {})]
    assert indexer.run.calls == [((None, None), {"force": True, "progress": print})]


def test_index_reads_views_from_config_or_flag(monkeypatch):
    """[index] views = true reads the views; views=True forces them for one run."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    reader = Recorder("reader")
    indexer = Recorder()
    indexer.run = Recorder("report")
    monkeypatch.setattr(factory, "SchemaReader", reader)
    monkeypatch.setattr(factory, "SchemaIndexer", lambda *args: indexer)

    t2sql = factory.build(replace(_settings(), index_views=True))
    t2sql.index()
    t2sql = factory.build(_settings())
    t2sql.index(views=True)

    assert [call[0][4] for call in reader.calls] == [True, True]


def test_index_lists_column_values_from_config_or_flag(monkeypatch):
    """[index] column_values or values=True pass max_values to the indexer; else 0."""
    monkeypatch.setattr(factory, "create_pool", FakePool)
    monkeypatch.setattr(factory, "SchemaReader", Recorder("reader"))
    created = []

    def make_indexer(*args):
        """Record the arguments of the indexer."""
        indexer = Recorder()
        indexer.run = Recorder("report")
        created.append(args)
        return indexer

    monkeypatch.setattr(factory, "SchemaIndexer", make_indexer)
    factory.build(_settings()).index()
    factory.build(_settings()).index(values=True)
    configured = replace(_settings(), column_values=True, max_values=8, values_exclude="NAME$")
    factory.build(configured).index()

    assert [args[5:] for args in created] == [(0, None), (20, None), (8, "NAME$")]


def test_make_embedder_picks_the_implementation(monkeypatch):
    """openai.* models use the OpenAI SDK client, cohere.* models an OCI SDK client."""
    oci = ProviderSettings("oci", "user_principal", region="eu-frankfurt-1", compartment_id="c")
    monkeypatch.setattr(factory, "create_oci_inference_client", lambda provider: "oci-client")

    openai_model = EmbeddingSettings(model="openai.text-embedding-3-large")
    embedder = factory.make_embedder(openai_model, oci, "openai-client")
    assert isinstance(embedder, factory.OpenAICompatibleEmbedder)
    assert embedder.client == "openai-client"

    cohere_model = EmbeddingSettings(model="cohere.embed-v4.0", batch_size=64)
    embedder = factory.make_embedder(cohere_model, oci, "openai-client")
    assert isinstance(embedder, factory.OCICohereEmbedder)
    assert embedder.client == "oci-client"
    assert embedder.compartment_id == "c"
    assert embedder.batch_size == 64


def test_make_llm_passes_the_timeout():
    """The [llm] timeout_s reaches the LLM client."""
    llm = factory.make_llm(LLMSettings(model="llm", timeout_s=90), client=object())
    assert llm.timeout_s == 90
