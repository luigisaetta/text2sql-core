"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: Tests for incremental indexing, pruning, error isolation, hints and relations.
"""

from text2sql_core.indexer import SchemaIndexer, apply_metadata, format_duration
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

    def existing_names(self):
        """Return the names of the tables: the schema is just these tables."""
        return {table.name for table in self.tables}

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


def test_progress_reports_each_step_and_table(sales_schema):
    """Each step and each table get a progress line; the second run has nothing to do."""
    indexer = SchemaIndexer(
        FakeReader(sales_schema), InMemoryStore(), ScriptedLLM(), BagOfWordsEmbedder()
    )
    lines = []
    indexer.run(progress=lines.append)

    text = "\n".join(lines)
    for step in ("[1/4]", "[2/4]", "[3/4]", "[4/4]"):
        assert step in text
    assert "5 to index, 0 unchanged, 0 to remove" in text
    assert sum("✔" in line for line in lines) == 5
    assert "[5/5] " in text and "left" in text
    assert lines[-1].startswith("Done in ")

    lines.clear()
    indexer.run(progress=lines.append)
    assert any("nothing to do" in line for line in lines)


def test_progress_shows_a_failed_table(sales_schema):
    """A failing table is marked with ✘ and its error."""

    class FailingLLM(ScriptedLLM):
        """LLM that always fails."""

        def complete(self, messages):
            """Fail."""
            raise RuntimeError("boom")

    lines = []
    SchemaIndexer(
        FakeReader(sales_schema[:1]), InMemoryStore(), FailingLLM(), BagOfWordsEmbedder()
    ).run(progress=lines.append)
    assert any("✘ boom" in line for line in lines)


def test_format_duration():
    """Durations are short and readable."""
    assert format_duration(0.42) == "0.4s"
    assert format_duration(12.4) == "12s"
    assert format_duration(185) == "3m 05s"
    assert format_duration(3720) == "1h 02m"


def test_report_counts_the_tokens_of_the_summaries(sales_schema):
    """One LLM call per indexed table; nothing when every table is unchanged."""
    indexer = SchemaIndexer(
        FakeReader(sales_schema), InMemoryStore(), ScriptedLLM(), BagOfWordsEmbedder()
    )
    lines = []
    first = indexer.run(progress=lines.append)
    assert first.usage.calls == 5 and first.usage.total_tokens == 600
    assert any(line.strip().startswith("LLM: 5 LLM calls") for line in lines)
    assert indexer.run().usage.calls == 0


def test_filtered_run_keeps_the_tables_it_did_not_read(sales_schema):
    """A run that reads only some tables (e.g. --include) removes none of the others."""
    store = InMemoryStore()
    reader = FakeReader(sales_schema)
    indexer = SchemaIndexer(reader, store, ScriptedLLM(), BagOfWordsEmbedder())
    indexer.run()

    class FilteredReader(FakeReader):
        """Reads one table, while the schema still has all of them."""

        def existing_names(self):
            """Every table of the schema exists."""
            return {table.name for table in sales_schema}

    filtered = SchemaIndexer(
        FilteredReader(sales_schema[:1]), store, ScriptedLLM(), BagOfWordsEmbedder()
    )
    report = filtered.run(force=True)
    assert report.deleted == [] and report.indexed == [sales_schema[0].name]
    assert len(store.get_fingerprints("SALES")) == len(sales_schema)


def test_summary_asks_for_business_terms_and_keeps_them(sales_schema):
    """The summary prompt asks for the business terms; they are kept in the summary."""
    llm = ScriptedLLM(["Customers of the shop.\nBusiness terms: clients, buyers, clienti"])
    store = InMemoryStore()
    SchemaIndexer(FakeReader(sales_schema[:1]), store, llm, BagOfWordsEmbedder()).run()

    assert "Business terms:" in llm.calls[0][0]["content"]
    summary = store.get_tables("SALES", ["CUSTOMERS"])["CUSTOMERS"].summary
    assert summary.endswith("Business terms: clients, buyers, clienti")
