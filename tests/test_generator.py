"""
Author: L. Saetta
Date last modified: 2026-12-20
License: MIT
Description: Tests for the SQL generation loop: validation, self-correction, few-shot examples.
"""

from text2sql_core.generator import SQLGenerator
from text2sql_core.retriever import RetrievalConfig, SchemaRetriever
from text2sql_core.sql_guard import SQLValidator

from .fakes import BagOfWordsEmbedder, ScriptedLLM
from .test_retriever import _indexed_store


class FakeValidator(SQLValidator):
    """Static checks + a fake EXPLAIN that rejects unknown columns."""

    def __init__(self, bad_tokens=("WRONG_COL",)):
        """Reject queries containing any of `bad_tokens`."""
        super().__init__(None)
        self.bad_tokens = bad_tokens

    def validate(self, sql):
        """Return an ORA-00904-like error for the bad tokens."""
        error = super().validate(sql)
        if error:
            return error
        for tok in self.bad_tokens:
            if tok in sql:
                return f'ORA-00904: "{tok}": invalid identifier'
        return None


def _generator(sales_schema, answers, **kw):
    """Build a generator on the indexed sales schema with scripted answers."""
    store = _indexed_store(sales_schema)
    retriever = SchemaRetriever(
        store, BagOfWordsEmbedder(), "SALES", None, RetrievalConfig(rerank=False)
    )
    llm = ScriptedLLM(answers)
    return SQLGenerator(retriever, llm, FakeValidator(), store, **kw), llm, store


def test_valid_on_first_attempt(sales_schema):
    """A valid answer is returned after one attempt."""
    gen, llm, _ = _generator(sales_schema, ["```sql\nSELECT NAME FROM CUSTOMERS\n```"])
    result = gen.generate("list customer names")
    assert result.valid and result.attempts == 1
    assert result.sql == "SELECT NAME FROM CUSTOMERS"
    assert "CUSTOMERS" in result.tables
    assert "CREATE TABLE CUSTOMERS" in llm.calls[0][0]["content"]


def test_result_reports_the_search_score_of_each_table(sales_schema):
    """Every table of the prompt has its search score; the best is above zero."""
    gen, _, _ = _generator(sales_schema, ["```sql\nSELECT NAME FROM CUSTOMERS\n```"])
    result = gen.generate("list customer names")
    assert set(result.scores) == set(result.tables)
    assert max(result.scores.values()) > 0


def test_prompt_asks_for_schema_qualified_tables(sales_schema):
    """The prompt names the schema owner, so the SQL runs as any read-only user."""
    gen, llm, _ = _generator(sales_schema, ["```sql\nSELECT NAME FROM SALES.CUSTOMERS\n```"])
    gen.generate("list customer names")
    assert "FROM SALES.TABLE_NAME" in llm.calls[0][0]["content"]


def test_self_correction_with_db_error(sales_schema):
    """The DB error is sent back and the second answer is used."""
    gen, llm, _ = _generator(
        sales_schema,
        ["```sql\nSELECT WRONG_COL FROM CUSTOMERS\n```", "```sql\nSELECT NAME FROM CUSTOMERS\n```"],
    )
    result = gen.generate("list customer names")
    assert result.valid and result.attempts == 2
    retry_message = llm.calls[1][-1]["content"]
    assert "ORA-00904" in retry_message


def test_unsafe_sql_is_never_returned_as_valid(sales_schema):
    """DML is never accepted, whatever the attempts."""
    gen, _, _ = _generator(sales_schema, ["```sql\nDELETE FROM CUSTOMERS\n```"] * 3)
    result = gen.generate("remove all customers")
    assert not result.valid and result.attempts == 3
    assert "Only SELECT" in result.error


def test_few_shot_examples_in_prompt(sales_schema):
    """The most similar example is added to the prompt."""
    gen, llm, store = _generator(sales_schema, ["```sql\nSELECT 1 FROM dual\n```"])
    emb = BagOfWordsEmbedder()
    q = "how many customers per country"
    store.add_example(
        "SALES", q, "SELECT COUNTRY, COUNT(*) FROM CUSTOMERS GROUP BY COUNTRY", emb.embed([q])[0]
    )
    gen.generate("number of customers by country")
    assert "GROUP BY COUNTRY" in llm.calls[0][0]["content"]


def test_result_reports_the_tokens_of_the_request(sales_schema):
    """A retry costs one more LLM call; the usage of each request is its own."""
    gen, _, _ = _generator(
        sales_schema,
        ["```sql\nSELECT WRONG_COL FROM CUSTOMERS\n```", "```sql\nSELECT NAME FROM CUSTOMERS\n```"],
    )
    result = gen.generate("list customer names")
    assert result.usage.calls == 2  # no rerank in these tests: two attempts
    assert result.usage.input_tokens == 200 and result.usage.output_tokens == 40
    # no scripted answer left: three failed attempts, counted apart from the first request
    assert gen.generate("list customer names").usage.calls == 3


def test_hints_reach_the_generation_prompt(sales_schema):
    """The hints of a selected table are in the prompt of the generation, under its DDL."""
    sales_schema[0].hints = "COUNTRY holds ISO codes, e.g. 'IT' for Italy."
    gen, llm, _ = _generator(sales_schema, ["```sql\nSELECT NAME FROM CUSTOMERS\n```"])
    gen.generate("list customer names")
    prompt = llm.calls[0][0]["content"]
    assert "-- Notes:\n--   COUNTRY holds ISO codes, e.g. 'IT' for Italy." in prompt
    assert "Follow the comments and the notes of the schema" in prompt
