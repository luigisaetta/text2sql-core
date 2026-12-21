"""
Author: L. Saetta
Date last modified: 2026-12-21
License: MIT
Description: Tests of the Select AI comparison (benchmarks/select_ai_bench), with a fake DB.
"""

from __future__ import annotations

import json
from pathlib import Path

import oracledb
import pytest
from select_ai_bench.cli import report_path, select_ai_report
from select_ai_bench.config import SelectAIConfig, load_config, profile_attributes
from select_ai_bench.select_ai import SelectAIGenerator, create_profile

from text2sql_core.config import (
    DBSettings,
    EmbeddingSettings,
    EvaluationConfig,
    LLMSettings,
    ProviderSettings,
    Settings,
)
from text2sql_core.evaluation import QueryResult, SQLCase, SQLEvaluator


class FakeClob:
    """A CLOB returned by an out bind."""

    def __init__(self, text):
        """Create the fake."""
        self.text = text

    def read(self):
        """Return the whole text."""
        return self.text


class FakeVar:
    """An out bind variable."""

    def __init__(self):
        """Create the fake."""
        self.value = None

    def getvalue(self):
        """Return the value set by the PL/SQL block."""
        return self.value


class FakeCursor:
    """Cursor that answers GENERATE with a scripted text, or fails."""

    def __init__(self, db):
        """Create the fake."""
        self.db = db

    def __enter__(self):
        """Enter the with block."""
        return self

    def __exit__(self, *exc):
        """Leave the with block."""
        return False

    def var(self, db_type):
        """Create an out bind variable."""
        return FakeVar()

    def execute(self, sql, **binds):
        """Record the call and set the answer of Select AI."""
        self.db.calls.append((sql, {k: v for k, v in binds.items() if k != "answer"}))
        if self.db.error:
            raise oracledb.DatabaseError(self.db.error)
        if "answer" in binds:
            binds["answer"].value = FakeClob(self.db.answer)


class FakeConnection:
    """Connection of the fake pool."""

    def __init__(self, db):
        """Create the fake."""
        self.db = db
        self.call_timeout = 0

    def __enter__(self):
        """Enter the with block."""
        return self

    def __exit__(self, *exc):
        """Leave the with block."""
        return False

    def cursor(self):
        """Open a cursor."""
        self.db.timeouts.append(self.call_timeout)
        return FakeCursor(self.db)


class FakePool:
    """Pool whose connections answer with a scripted Select AI text."""

    def __init__(self, answer="", error=None):
        """Create the fake."""
        self.answer = answer
        self.error = error
        self.calls = []
        self.timeouts = []

    def acquire(self):
        """Return a connection."""
        return FakeConnection(self)


class FakeValidator:
    """Validator with a fixed verdict, recording the checked SQL."""

    def __init__(self, error=None):
        """Create the fake."""
        self.error = error
        self.checked = []

    def validate(self, sql):
        """Return the fixed verdict."""
        self.checked.append(sql)
        return self.error


def _generator(pool, validator=None):
    """Build Select AI on a fake pool."""
    return SelectAIGenerator(pool, "T2S_SELECT_AI", "SH", 30, validator or FakeValidator())


def test_generator_returns_the_checked_sql_of_select_ai():
    """The SQL comes out of the answer, is validated and names its tables; values are bound."""
    pool = FakePool("```sql\nSELECT s.amount FROM sh.sales s;\n```")
    validator = FakeValidator()
    result = _generator(pool, validator).generate("Total sales?")
    assert result.valid
    assert result.sql == "SELECT s.amount FROM sh.sales s"
    assert validator.checked == [result.sql]
    assert result.tables == ["SALES"]
    assert result.attempts == 1
    sql, binds = pool.calls[0]
    assert "action => 'showsql'" in sql
    assert binds == {"question": "Total sales?", "profile": "T2S_SELECT_AI"}
    assert pool.timeouts == [30_000]


def test_generator_reports_sql_that_does_not_pass_the_checks():
    """SQL refused by the validator is kept, but the result is not valid."""
    validator = FakeValidator("ORA-00942: table or view does not exist")
    result = _generator(FakePool("SELECT x FROM nowhere"), validator).generate("q")
    assert not result.valid
    assert result.sql == "SELECT x FROM nowhere"
    assert "ORA-00942" in result.error


def test_generator_reports_a_failed_select_ai_call():
    """A database error of GENERATE becomes the error of the result, not an exception."""
    result = _generator(FakePool(error="ORA-20000: credential not found\nmore")).generate("q")
    assert not result.valid
    assert result.sql is None
    assert result.error == "Select AI failed: ORA-20000: credential not found"


def test_generator_reports_an_answer_without_sql():
    """An answer that is not a query is not valid."""
    result = _generator(FakePool("Sorry, I cannot answer.")).generate("q")
    assert not result.valid
    assert "no SQL" in result.error


def test_profile_attributes_restrict_select_ai_to_the_schema():
    """The profile names the whole schema, the models and the flags as Select AI expects."""
    config = SelectAIConfig(model="openai.gpt-oss-120b", constraints=True, comments=False)
    attributes = json.loads(profile_attributes(config, "TPCDS", "ocid1.compartment.x"))
    assert attributes["provider"] == "oci"
    assert attributes["object_list"] == [{"owner": "TPCDS"}]
    assert attributes["object_list_mode"] == "automated"
    assert attributes["model"] == "openai.gpt-oss-120b"
    assert attributes["embedding_model"] == "cohere.embed-v4.0"
    assert attributes["constraints"] == "true"
    assert attributes["comments"] == "false"
    assert attributes["oci_compartment_id"] == "ocid1.compartment.x"
    no_compartment = json.loads(profile_attributes(config, "TPCDS", None))
    assert "oci_compartment_id" not in no_compartment


def test_create_profile_binds_name_and_attributes():
    """The profile is replaced with bound values only."""
    pool = FakePool()
    create_profile(pool, "T2S_SELECT_AI", '{"provider": "oci"}')
    sql, binds = pool.calls[0]
    assert "DROP_PROFILE" in sql and "CREATE_PROFILE" in sql
    assert binds == {"profile": "T2S_SELECT_AI", "attributes": '{"provider": "oci"}'}


def test_committed_config_loads():
    """select_ai.toml is valid and holds no secrets or connection details."""
    config = load_config()
    assert config.object_list_mode == "automated"
    text = Path("benchmarks/select_ai_bench/select_ai.toml").read_text()
    assert "ocid1." not in text and "password" not in text.lower()


def test_config_rejects_unknown_keys_and_modes(tmp_path):
    """A typo or a wrong mode is an error, not a silent default."""
    typo = tmp_path / "typo.toml"
    typo.write_text('[profile]\nmodle = "x"\n')
    with pytest.raises(ValueError, match="modle"):
        load_config(typo)
    mode = tmp_path / "mode.toml"
    mode.write_text('[profile]\nobject_list_mode = "some"\n')
    with pytest.raises(ValueError, match="object_list_mode"):
        load_config(mode)


def _settings():
    """Settings with secrets that must not reach a report."""
    db = DBSettings("reader", "db-secret", "mydb_high")
    return Settings(
        data_db=db,
        store_db=db,
        schema_owner="SH",
        provider=ProviderSettings("oci", region="eu-frankfurt-1", compartment_id="ocid1.secret"),
        llm=LLMSettings(model="openai.gpt-x"),
        embeddings=EmbeddingSettings(model="emb"),
    )


def test_battery_runs_with_select_ai_and_reports_its_settings():
    """SQLEvaluator takes Select AI as generator; the report names Select AI, not text2sql."""
    pool = FakePool("SELECT n FROM sh.t")

    def run_query(sql):
        """Return the same rows for every query."""
        return QueryResult(["N"], [(1,)])

    evaluator = SQLEvaluator(_generator(pool), run_query, EvaluationConfig(), owner="SH")
    report = evaluator.run([SQLCase("c1", "q1", "SELECT n FROM sh.t")])
    assert report.passed == 1
    config = SelectAIConfig()
    data = select_ai_report(report, _settings(), config, Path("cases.json"), None)
    assert data["generator"] == "select_ai"
    assert data["settings"]["llm"] == {"model": config.model}
    assert data["settings"]["select_ai"]["name"] == "T2S_SELECT_AI"
    assert data["summary"]["passed"] == 1
    text = json.dumps(data)
    assert "db-secret" not in text and "ocid1.secret" not in text and "openai.gpt-x" not in text


def test_report_path_names_select_ai_and_the_model():
    """Select AI reports are told apart from the t2sql eval ones by their name."""
    path = report_path(SelectAIConfig(model="openai.gpt-oss-120b"), Path("x/cases_a.json"))
    assert path.name.endswith("-select-ai-openai.gpt-oss-120b-cases_a.json")
