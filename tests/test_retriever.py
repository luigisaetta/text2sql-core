"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for schema retrieval, rank fusion, rerank and join-path completion.
"""

from text2sql_core.indexer import SchemaIndexer
from text2sql_core.retriever import (
    RetrievalConfig,
    SchemaRetriever,
    build_graph,
    complete_join_paths,
    parse_rerank,
    reciprocal_rank_fusion,
    shortest_path,
)

from .fakes import BagOfWordsEmbedder, InMemoryStore, ScriptedLLM
from .test_indexer import FakeReader


def _indexed_store(tables):
    """Index the tables into an in-memory store with a fake LLM."""
    store = InMemoryStore()
    llm = ScriptedLLM()
    llm.complete = lambda messages: "Table about " + messages[1]["content"][:200]
    SchemaIndexer(FakeReader(tables), store, llm, BagOfWordsEmbedder()).run()
    return store


def test_rrf_rewards_agreement():
    """A table found by both searches ranks first."""
    fused = reciprocal_rank_fusion([["A", "B", "C"], ["B", "D"]])
    assert fused[0][0] == "B"


def test_shortest_path_and_join_completion(sales_schema):
    """Bridge tables are found within max_hops."""
    fks = [fk for t in sales_schema for fk in t.foreign_keys]
    graph = build_graph(fks)
    assert shortest_path(graph, "CUSTOMERS", "PRODUCTS", 3) == [
        "CUSTOMERS",
        "ORDERS",
        "ORDER_ITEMS",
        "PRODUCTS",
    ]
    assert shortest_path(graph, "CUSTOMERS", "PRODUCTS", 2) is None
    # CUSTOMERS and ORDER_ITEMS are linked only through ORDERS (bridge table)
    assert complete_join_paths(["CUSTOMERS", "ORDER_ITEMS"], graph, 2, 10) == [
        "CUSTOMERS",
        "ORDER_ITEMS",
        "ORDERS",
    ]
    assert complete_join_paths(["CUSTOMERS", "EMPLOYEES"], graph, 2, 10) == [
        "CUSTOMERS",
        "EMPLOYEES",
    ]


def test_parse_rerank_validates_names():
    """Unknown names, duplicates and bad JSON are discarded."""
    answer = 'Sure: {"tables": ["orders", "GHOST", "CUSTOMERS", "orders"]}'
    assert parse_rerank(answer, ["ORDERS", "CUSTOMERS"]) == ["ORDERS", "CUSTOMERS"]
    assert parse_rerank("no json here", ["ORDERS"]) == []
    assert parse_rerank('{"tables": "ORDERS"', ["ORDERS"]) == []


def test_retrieve_with_rerank_adds_bridge_table(sales_schema):
    """The bridge table is added after the rerank."""
    store = _indexed_store(sales_schema)
    llm = ScriptedLLM(['{"tables": ["CUSTOMERS", "ORDER_ITEMS"]}'])
    retriever = SchemaRetriever(store, BagOfWordsEmbedder(), "SALES", llm)
    contexts = retriever.retrieve("total amount of order items by customer country")
    names = {c.name: c.reason for c in contexts}
    assert names["CUSTOMERS"] == "rerank"
    assert names["ORDER_ITEMS"] == "rerank"
    assert names["ORDERS"] == "join-path"
    assert "EMPLOYEES" not in names


def test_retrieve_falls_back_when_rerank_is_garbage(sales_schema):
    """An unusable rerank keeps the ranking."""
    store = _indexed_store(sales_schema)
    retriever = SchemaRetriever(
        store,
        BagOfWordsEmbedder(),
        "SALES",
        ScriptedLLM(["I think ORDERS?"]),
        RetrievalConfig(max_tables=2, join_paths=False),
    )
    contexts = retriever.retrieve("employees salary")
    assert len(contexts) == 2
    assert all(c.reason == "retrieval" for c in contexts)
    assert contexts[0].name == "EMPLOYEES"


def test_retrieve_empty_index():
    """An empty index returns no tables."""
    retriever = SchemaRetriever(InMemoryStore(), BagOfWordsEmbedder(), "SALES")
    assert retriever.retrieve("anything") == []


class CountingStore(InMemoryStore):
    """In-memory store counting the keyword searches."""

    def __init__(self):
        """Start with zero keyword searches."""
        super().__init__()
        self.text_calls = 0

    def text_search(self, owner, question, k):
        """Count the call, then search."""
        self.text_calls += 1
        return super().text_search(owner, question, k)


def _counting_store(tables):
    """Build a CountingStore with the indexed tables."""
    store = CountingStore()
    store.rows = _indexed_store(tables).rows
    return store


def test_text_search_off_by_default_uses_vector_only(sales_schema):
    """By default only vector search is used."""
    store = _counting_store(sales_schema)
    retriever = SchemaRetriever(
        store, BagOfWordsEmbedder(), "SALES", None, RetrievalConfig(join_paths=False)
    )
    assert retriever.config.text_search is False
    contexts = retriever.retrieve("employees salary")
    assert store.text_calls == 0
    vector_order = [
        n
        for n, _ in store.vector_search(
            "SALES", BagOfWordsEmbedder().embed(["employees salary"])[0], 15
        )
    ]
    assert [c.name for c in contexts] == vector_order[: len(contexts)]


def test_text_search_used_when_enabled(sales_schema):
    """Keyword search runs when enabled."""
    store = _counting_store(sales_schema)
    retriever = SchemaRetriever(
        store,
        BagOfWordsEmbedder(),
        "SALES",
        None,
        RetrievalConfig(text_search=True, join_paths=False),
    )
    retriever.retrieve("employees salary")
    assert store.text_calls == 1
