"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: Tests for schema retrieval, rank fusion, references, rerank and join paths.
"""

from text2sql_core.indexer import SchemaIndexer
from text2sql_core.models import ForeignKey, IndexedTable
from text2sql_core.retriever import (
    RetrievalConfig,
    SchemaRetriever,
    build_graph,
    complete_join_paths,
    count_references,
    expand_with_references,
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


def test_expand_with_references_adds_only_referenced_tables(sales_schema):
    """Referenced tables are added within the cap; children never."""
    store = _indexed_store(sales_schema)
    tables = store.get_tables("SALES", ["ORDER_ITEMS", "ORDERS", "CUSTOMERS", "PRODUCTS"])
    similarity = {"ORDERS": 0.5, "PRODUCTS": 0.5, "CUSTOMERS": 0.5}

    assert expand_with_references(["ORDER_ITEMS"], tables, 4, similarity) == [
        "ORDERS",
        "PRODUCTS",
    ]
    assert expand_with_references(["ORDER_ITEMS", "PRODUCTS"], tables, 4, similarity) == ["ORDERS"]
    # CUSTOMERS references nothing: the ORDERS that reference it are not added
    assert expand_with_references(["CUSTOMERS"], tables, 4, similarity) == []
    assert expand_with_references(["ORDER_ITEMS"], tables, 0, similarity) == []


def test_expand_with_references_keeps_the_most_similar(sales_schema):
    """Over the cap, the referenced tables most similar to the question win, not the first
    in alphabetical order."""
    store = _indexed_store(sales_schema)
    tables = store.get_tables("SALES", ["ORDER_ITEMS"])

    similarity = {"ORDERS": 0.2, "PRODUCTS": 0.7}
    assert expand_with_references(["ORDER_ITEMS"], tables, 1, similarity) == ["PRODUCTS"]
    assert expand_with_references(["ORDER_ITEMS"], tables, 4, similarity) == [
        "PRODUCTS",
        "ORDERS",
    ]
    # a referenced table with no similarity is not in the index: skipped
    assert expand_with_references(["ORDER_ITEMS"], tables, 4, {"ORDERS": 0.2}) == ["ORDERS"]


def test_count_references_excludes_candidates(sales_schema):
    """Each referenced table, with the number of candidates that reference it."""
    store = _indexed_store(sales_schema)
    tables = store.get_tables("SALES", ["ORDER_ITEMS", "ORDERS"])

    assert count_references(["ORDER_ITEMS"], tables) == {"ORDERS": 1, "PRODUCTS": 1}
    assert count_references(["ORDER_ITEMS", "ORDERS"], tables) == {"CUSTOMERS": 1, "PRODUCTS": 1}


def _fact(name, *parents):
    """An indexed fact table with one foreign key to each parent (twice to the first)."""
    keys = [ForeignKey(name, (f"{p}_ID",), p, ("ID",)) for p in parents]
    keys.append(ForeignKey(name, (f"{parents[0]}_ID2",), parents[0], ("ID",)))
    return IndexedTable(name, f"CREATE TABLE {name} (X NUMBER)", name, keys)


def test_a_table_shared_by_more_candidates_comes_first():
    """A dimension referenced by two candidates beats a more similar one referenced by one;
    a second foreign key to the same table does not count twice."""
    tables = {
        "WEB_SALES": _fact("WEB_SALES", "CALENDAR", "PRODUCTS"),
        "STORE_SALES": _fact("STORE_SALES", "CALENDAR", "STORES"),
    }
    candidates = ["WEB_SALES", "STORE_SALES"]
    similarity = {"CALENDAR": 0.1, "PRODUCTS": 0.9, "STORES": 0.5}

    assert count_references(candidates, tables) == {"CALENDAR": 2, "PRODUCTS": 1, "STORES": 1}
    assert expand_with_references(candidates, tables, 2, similarity) == ["CALENDAR", "PRODUCTS"]


def test_retriever_adds_the_reference_most_similar_to_the_question(sales_schema):
    """With room for one table, the expansion picks the parent the question is about."""
    store = _indexed_store(sales_schema)
    config = RetrievalConfig(
        k_search=1, candidates=1, join_paths=False, rerank=False, max_expanded=1, max_tables=2
    )
    retriever = SchemaRetriever(store, BagOfWordsEmbedder(), "SALES", None, config)
    embedding = store.rows[("SALES", "PRODUCTS")]["emb"]
    # force ORDER_ITEMS as the only search candidate, the embedding points at PRODUCTS
    retriever.search = lambda question, emb=None: [("ORDER_ITEMS", 1.0)]

    contexts = retriever.retrieve("order lines", embedding)

    assert [c.name for c in contexts] == ["ORDER_ITEMS", "PRODUCTS"]


def _order_lines_retriever(store, llm, expand):
    """A retriever with a single candidate, so that only the expansion can add tables."""
    config = RetrievalConfig(k_search=1, candidates=1, join_paths=False, expand_references=expand)
    return SchemaRetriever(store, BagOfWordsEmbedder(), "SALES", llm, config)


def test_referenced_table_reaches_the_rerank(sales_schema):
    """A table the search missed, referenced by a candidate, can be chosen by the rerank."""
    store = _indexed_store(sales_schema)
    llm = ScriptedLLM(['{"tables": ["ORDER_ITEMS", "PRODUCTS"]}'])
    contexts = _order_lines_retriever(store, llm, expand=True).retrieve("order lines amount")

    rerank_prompt = llm.calls[0][1]["content"]
    assert "- ORDER_ITEMS:" in rerank_prompt and "- PRODUCTS:" in rerank_prompt
    assert {c.name: c.reason for c in contexts} == {"ORDER_ITEMS": "rerank", "PRODUCTS": "rerank"}


def test_without_expansion_only_the_search_candidates_reach_the_rerank(sales_schema):
    """With expand_references off the referenced tables are not candidates."""
    store = _indexed_store(sales_schema)
    llm = ScriptedLLM(['{"tables": ["ORDER_ITEMS", "PRODUCTS"]}'])
    contexts = _order_lines_retriever(store, llm, expand=False).retrieve("order lines amount")

    assert [c.name for c in contexts] == ["ORDER_ITEMS"]


def test_rerank_shows_each_candidate_on_one_line(sales_schema):
    """A summary on several lines (text, then business terms) is one line of the list."""
    store = _indexed_store(sales_schema)
    row = store.rows[("SALES", "ORDER_ITEMS")]
    row["summary"] = "Order lines.\nBusiness terms: order items, righe ordine"
    llm = ScriptedLLM(['{"tables": ["ORDER_ITEMS"]}'])
    _order_lines_retriever(store, llm, expand=True).retrieve("order lines amount")

    rerank_prompt = llm.calls[0][1]["content"]
    assert "- ORDER_ITEMS: Order lines. Business terms: order items, righe ordine" in rerank_prompt
