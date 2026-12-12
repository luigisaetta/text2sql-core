"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for incremental indexing, pruning, error isolation, hints and relations.
"""

from text2sql_core.indexer import SchemaIndexer, apply_metadata
from text2sql_core.models import ForeignKey

from .fakes import BagOfWordsEmbedder, InMemoryStore, ScriptedLLM


class FakeReader:
    """SchemaReader replacement returning fixed tables."""

    owner = "SALES"

    def __init__(self, tables):
        """Use the given tables as the schema."""
        self.tables = tables

    def read_schema(self):
        """Return the tables."""
        return self.tables

    def read_samples(self, table):
        """Return a tiny fixed sample."""
        return [("A",), (1,)]


def test_incremental_indexing(sales_schema):
    """Only new or changed tables are summarized again."""
    store = InMemoryStore()
    indexer = SchemaIndexer(FakeReader(sales_schema), store, ScriptedLLM(), BagOfWordsEmbedder())

    first = indexer.run()
    assert len(first.indexed) == 5 and not first.unchanged

    second = indexer.run()
    assert not second.indexed and len(second.unchanged) == 5

    sales_schema[0].hints = "changed"
    third = indexer.run()
    assert third.indexed == ["CUSTOMERS"]


def test_dropped_tables_are_pruned(sales_schema):
    """Tables no longer in the schema leave the index."""
    store = InMemoryStore()
    reader = FakeReader(sales_schema)
    indexer = SchemaIndexer(reader, store, ScriptedLLM(), BagOfWordsEmbedder())
    indexer.run()
    reader.tables = sales_schema[:-1]
    report = indexer.run()
    assert report.deleted == ["EMPLOYEES"]
    assert "EMPLOYEES" not in store.get_fingerprints("SALES")


def test_one_failing_table_does_not_stop_the_run(sales_schema):
    """A failure is reported and the run goes on."""

    class FailingLLM(ScriptedLLM):
        """LLM that fails on PRODUCTS."""

        def complete(self, messages):
            """Fail for PRODUCTS."""
            if "CREATE TABLE PRODUCTS" in messages[1]["content"]:
                raise RuntimeError("boom")
            return "ok"

    store = InMemoryStore()
    report = SchemaIndexer(
        FakeReader(sales_schema), store, FailingLLM(), BagOfWordsEmbedder()
    ).run()
    assert list(report.failed) == ["PRODUCTS"]
    assert len(report.indexed) == 4


def test_samples_sent_only_when_enabled(sales_schema):
    """Sample rows reach the LLM only with use_samples."""
    llm = ScriptedLLM()
    SchemaIndexer(FakeReader(sales_schema[:1]), InMemoryStore(), llm, BagOfWordsEmbedder()).run()
    assert "not available" in llm.calls[0][1]["content"]

    llm = ScriptedLLM()
    SchemaIndexer(
        FakeReader(sales_schema[:1]), InMemoryStore(), llm, BagOfWordsEmbedder(), use_samples=True
    ).run()
    assert "not available" not in llm.calls[0][1]["content"]


def test_logical_relations_and_hints(sales_schema):
    """Hints and logical relations are attached to the tables."""
    rel = ForeignKey("EMPLOYEES", ("EMPLOYEE_ID",), "CUSTOMERS", ("CUSTOMER_ID",))
    apply_metadata(sales_schema, {"PRODUCTS": "Catalog"}, [rel])
    assert rel in sales_schema[4].foreign_keys
    assert sales_schema[3].hints == "Catalog"
