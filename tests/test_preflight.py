"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests of the preflight checks, with fake connections and models (no DB, no network).
"""

import io
from types import SimpleNamespace

import pytest

from text2sql_core import preflight
from text2sql_core.config import (
    DBSettings,
    EmbeddingSettings,
    LLMSettings,
    ProviderSettings,
    RetrievalConfig,
    Settings,
)
from text2sql_core.preflight import FAIL, PASS, WARN, Report

from .fakes import BagOfWordsEmbedder, ScriptedLLM

GOOD_CONFIG = """
[provider]
name = "openai"
auth = "api_key"

[llm]
model = "my-llm"

[embeddings]
model = "my-embed"

[index]
schema_owner = "SALES"
"""

GOOD_ENVIRONMENT = {
    "T2S_DATA_DB_USER": "reader",
    "T2S_DATA_DB_PASSWORD": "data-secret",
    "T2S_DATA_DB_DSN": "db_high",
    "T2S_STORE_DB_USER": "store",
    "T2S_STORE_DB_PASSWORD": "store-secret",
    "T2S_STORE_DB_DSN": "db_high",
    "T2S_API_KEY": "llm-secret",
}


class FakeCursor:
    """Cursor that answers each query with the rows of the first matching key."""

    def __init__(self, answers):
        """Keep the answers: SQL fragment -> rows."""
        self.answers = answers
        self.rows = []

    def __enter__(self):
        """Return the cursor itself."""
        return self

    def __exit__(self, *exc):
        """Do not swallow exceptions."""
        return False

    def execute(self, sql, *args, **kwargs):
        """Select the rows of the first key contained in the SQL."""
        for fragment, rows in self.answers.items():
            if fragment in sql:
                self.rows = rows
                return
        raise AssertionError(f"unexpected query: {sql}")

    def fetchone(self):
        """Return the first row."""
        return self.rows[0]

    def fetchall(self):
        """Return all the rows."""
        return self.rows


class FakeConnection:
    """Connection with a version and scripted query answers."""

    def __init__(self, answers, version="23.6.0.24.10"):
        """Keep the answers and the version."""
        self.answers = answers
        self.version = version
        self.closed = False

    def cursor(self):
        """Return a scripted cursor."""
        return FakeCursor(self.answers)

    def close(self):
        """Record the close."""
        self.closed = True


class FailingLLM:
    """LLM whose calls always fail, with the API key in the message."""

    def complete(self, messages):
        """Raise an authentication error."""
        raise RuntimeError("401 - Incorrect API key provided: llm-secret")


def _environment(**overrides):
    """Return the good environment with some values replaced."""
    environment = dict.fromkeys(preflight.SECRET_VARIABLES)
    environment.update(GOOD_ENVIRONMENT)
    environment.update(overrides)
    return environment


def _settings(text_search=False):
    """Build settings with separate data and store users."""
    return Settings(
        data_db=DBSettings("reader", "data-secret", "db_high"),
        store_db=DBSettings("store", "store-secret", "db_high"),
        schema_owner="SALES",
        provider=ProviderSettings("openai", "api_key", api_key="llm-secret"),
        llm=LLMSettings(model="my-llm"),
        embeddings=EmbeddingSettings(model="my-embed"),
        retrieval=RetrievalConfig(text_search=text_search),
    )


def _data_answers(objects=5, privileges=("CREATE SESSION",), object_privileges=()):
    """Answers of the data DB queries."""
    return {
        "all_objects": [(objects,)],
        "session_privs": [(p,) for p in privileges],
        "user_tab_privs": [(p,) for p in object_privileges],
    }


def _store_answers(
    tables=("T2S_SCHEMA_INDEX", "T2S_EXAMPLES"),
    indexed=(10, 64),
    examples=3,
    privileges=("CREATE SESSION", "CREATE TABLE", "CREATE SEQUENCE"),
):
    """Answers of the store DB queries."""
    return {
        "user_tables": [(t,) for t in tables],
        "session_privs": [(p,) for p in privileges],
        "session_roles": [],
        "VECTOR_DIMENSION_COUNT": [indexed],
        "T2S_EXAMPLES": [(examples,)],
    }


def _connector(data_answers, store_answers):
    """Return a connect function that serves the data or the store fake by user."""

    def connect_to(db_settings):
        """Open the fake connection of the user."""
        if db_settings.user == "reader":
            return FakeConnection(data_answers)
        return FakeConnection(store_answers)

    return connect_to


def _statuses(report):
    """Map each check name to its status."""
    return {result.name: result.status for result in report.results}


@pytest.fixture
def config_file(tmp_path):
    """Write a complete config.toml."""
    path = tmp_path / "config.toml"
    path.write_text(GOOD_CONFIG, encoding="utf-8")
    return path


def test_report_prints_symbols_and_masks_secrets():
    """Each result is a line with its symbol; secret values never appear."""
    out = io.StringIO()
    report = Report(out, secrets=["s3cret"])
    report.add(PASS, "first")
    report.add(FAIL, "second", "wrong key s3cret")
    report.add(WARN, "third", "optional")
    report.print_summary()

    text = out.getvalue()
    assert "  ✔ first\n" in text
    assert "  ✘ second: wrong key ***\n" in text
    assert "  ! third: optional\n" in text
    assert "s3cret" not in text
    assert "1 passed, 1 failed, 1 warnings." in text


def test_report_colors_only_when_asked():
    """ANSI colors are added only with color=True."""
    plain, colored = io.StringIO(), io.StringIO()
    Report(plain).add(PASS, "x")
    Report(colored, color=True).add(PASS, "x")
    assert "\033[" not in plain.getvalue()
    assert "\033[32m✔\033[0m" in colored.getvalue()


def test_offline_run_with_good_configuration_passes(tmp_path, config_file):
    """A complete configuration passes offline, with no database or model call."""
    env_file = tmp_path / ".env"
    env_file.write_text("", encoding="utf-8")
    out = io.StringIO()

    code = preflight.run_preflight(config_file, env_file, _environment(), out, offline=True)

    assert code == 0
    assert "✘" not in out.getvalue()
    assert "skipped (--offline)" in out.getvalue()
    assert "data-secret" not in out.getvalue()


def test_missing_configuration_file_fails(tmp_path):
    """A missing config file is a failure and the settings are not loaded."""
    out = io.StringIO()
    code = preflight.run_preflight(
        tmp_path / "none.toml", tmp_path / ".env", _environment(), out, offline=True
    )
    assert code == 1
    assert "✘ configuration file" in out.getvalue()
    assert "✘ settings: the configuration file is missing" in out.getvalue()


def test_invalid_toml_fails(tmp_path):
    """A file that is not valid TOML is reported."""
    path = tmp_path / "config.toml"
    path.write_text("[llm\nmodel = ", encoding="utf-8")
    report = Report(io.StringIO())
    assert preflight.check_files(report, path, tmp_path / ".env") is None
    assert _statuses(report)["TOML syntax"] == FAIL


def test_each_missing_value_has_its_own_line():
    """Missing models, unknown keys and a bad prefix are reported one by one."""
    report = Report(io.StringIO())
    preflight.check_config(report, {"llm": {"modle": "x"}, "index": {"table_prefix": "T2S-"}})
    statuses = _statuses(report)
    assert statuses["sections and keys"] == FAIL
    assert statuses["[llm] model"] == FAIL
    assert statuses["[provider] name"] == PASS
    assert statuses["[provider] auth"] == PASS
    assert statuses["[embeddings] model"] == FAIL
    assert statuses["[index] table_prefix"] == FAIL


def test_environment_checks_each_variable(tmp_path):
    """Each missing variable fails; an empty store user is only a warning."""
    report = Report(io.StringIO())
    environment = _environment(
        T2S_DATA_DB_PASSWORD=None,
        T2S_STORE_DB_USER=None,
        T2S_API_KEY=None,
        T2S_DATA_DB_WALLET_DIR=str(tmp_path),
    )
    preflight.check_environment(report, environment, ("openai", "api_key"))
    statuses = _statuses(report)
    assert statuses["T2S_DATA_DB_USER"] == PASS
    assert statuses["T2S_DATA_DB_PASSWORD"] == FAIL
    assert statuses["T2S_DATA_DB_WALLET_DIR"] == FAIL
    assert statuses["T2S_STORE_DB_USER"] == WARN
    assert statuses["T2S_API_KEY"] == FAIL
    assert statuses["T2S_OCI_COMPARTMENT_ID"] == PASS
    details = {result.name: result.detail for result in report.results}
    assert details["T2S_DATA_DB_USER"] == "reader"
    assert details["T2S_DATA_DB_PASSWORD"] == "missing: add it to .env"


def test_wallet_directory_with_tnsnames_passes(tmp_path):
    """A wallet directory containing tnsnames.ora passes."""
    (tmp_path / "tnsnames.ora").write_text("", encoding="utf-8")
    report = Report(io.StringIO())
    environment = _environment(T2S_DATA_DB_WALLET_DIR=str(tmp_path))
    preflight.check_environment(report, environment, ("openai", "api_key"))
    assert _statuses(report)["T2S_DATA_DB_WALLET_DIR"] == PASS
    details = {result.name: result.detail for result in report.results}
    assert details["T2S_DATA_DB_PASSWORD"] == "set"
    assert details["T2S_STORE_DB_PASSWORD"] == "set"


def test_databases_all_good():
    """Visible schema, read-only user, index tables and content: all pass."""
    report = Report(io.StringIO())
    connect_to = _connector(_data_answers(), _store_answers())
    dimension = preflight.check_databases(report, _settings(), connect_to)
    assert dimension == 64
    assert report.count(FAIL) == 0
    assert report.count(WARN) == 0


def test_data_user_with_write_privileges_is_a_warning():
    """System and object privileges beyond reading are listed in a warning."""
    report = Report(io.StringIO())
    answers = _data_answers(
        privileges=("CREATE SESSION", "CREATE TABLE"), object_privileges=["INSERT"]
    )
    connect_to = _connector(answers, _store_answers())
    preflight.check_databases(report, _settings(), connect_to)
    result = next(r for r in report.results if r.name == "data DB: read-only user")
    assert result.status == WARN
    assert "CREATE TABLE" in result.detail
    assert "INSERT on objects" in result.detail


def test_empty_schema_and_missing_index_tables():
    """No visible table fails; missing index tables tell to run init-store."""
    report = Report(io.StringIO())
    connect_to = _connector(_data_answers(objects=0), _store_answers(tables=()))
    dimension = preflight.check_databases(report, _settings(), connect_to)
    statuses = _statuses(report)
    assert dimension is None
    assert statuses["data DB: tables of SALES"] == FAIL
    assert statuses["store DB: index tables"] == WARN
    assert "init-store" in report.results[-1].detail


def test_missing_index_tables_without_create_sequence_fail():
    """The examples table needs CREATE SEQUENCE (IDENTITY column): its absence is a failure."""
    report = Report(io.StringIO())
    store = _store_answers(tables=(), privileges=("CREATE SESSION", "CREATE TABLE"))
    preflight.check_databases(report, _settings(), _connector(_data_answers(), store))
    result = next(r for r in report.results if r.name == "store DB: index tables")
    assert result.status == FAIL
    assert "GRANT CREATE SEQUENCE" in result.detail


def test_old_database_version_and_missing_ctxapp_fail():
    """A store DB before 23ai fails, and so does text_search without CTXAPP."""
    report = Report(io.StringIO())

    def connect_to(db_settings):
        """Serve a 19c store database."""
        answers = _data_answers() if db_settings.user == "reader" else _store_answers()
        return FakeConnection(answers, version="19.21.0.0.0")

    preflight.check_databases(report, _settings(text_search=True), connect_to)
    statuses = _statuses(report)
    assert statuses["store DB: version (23ai or later, VECTOR type)"] == FAIL
    assert statuses["store DB: CTXAPP role (text_search = true)"] == FAIL


def test_connection_error_is_a_failed_line():
    """A connection error becomes a failed check, without the password."""
    report = Report(io.StringIO(), secrets=["data-secret"])

    def connect_to(db_settings):
        """Fail like a wrong password."""
        raise RuntimeError(f"ORA-01017: invalid credential {db_settings.password}")

    assert preflight.check_databases(report, _settings(), connect_to) is None
    assert report.count(FAIL) == 2
    assert "data-secret" not in report.results[0].detail


def test_models_answer_and_dimension_matches():
    """The LLM answers and the embedding size equals the size in the index."""
    report = Report(io.StringIO())
    embedder = BagOfWordsEmbedder()
    preflight.check_models(report, _settings(), embedder.dim, ScriptedLLM(default="OK"), embedder)
    assert report.count(FAIL) == 0
    assert _statuses(report)["embedding size vs index"] == PASS


def test_dimension_mismatch_fails():
    """A new embedding model with another size is reported."""
    report = Report(io.StringIO())
    preflight.check_models(
        report, _settings(), 1024, ScriptedLLM(default="OK"), BagOfWordsEmbedder()
    )
    result = report.results[-1]
    assert result.status == FAIL
    assert "index --force" in result.detail


def test_model_error_is_a_failed_line_without_the_key():
    """An API error does not stop the preflight and the key is masked."""
    out = io.StringIO()
    report = Report(out, secrets=["llm-secret"])
    preflight.check_models(report, _settings(), None, FailingLLM(), BagOfWordsEmbedder())
    statuses = _statuses(report)
    assert statuses["LLM my-llm (Responses API)"] == FAIL
    assert statuses["embedding model my-embed (Embeddings API)"] == PASS
    assert "llm-secret" not in out.getvalue()


def test_oci_principal_needs_the_compartment_not_the_key():
    """With an OCI principal the compartment is required and the API key is not used."""
    report = Report(io.StringIO())
    environment = _environment(T2S_API_KEY=None, T2S_OCI_COMPARTMENT_ID=None)
    preflight.check_environment(report, environment, ("oci", "user_principal"))
    statuses = _statuses(report)
    assert statuses["T2S_API_KEY"] == PASS
    assert statuses["T2S_OCI_COMPARTMENT_ID"] == FAIL


def test_provider_checks(tmp_path):
    """Provider, auth, region and OCI profile are checked one by one."""
    oci_config = tmp_path / "config"
    oci_config.write_text("[DEFAULT]\nregion = eu-frankfurt-1\n[FRA]\nregion = x\n")

    report = Report(io.StringIO())
    section = {"name": "oci", "auth": "user_principal", "region": "eu-frankfurt-1"}
    preflight.check_provider(report, section, oci_config)
    preflight.check_provider(report, section | {"profile": "FRA"}, oci_config)
    assert report.count(FAIL) == 0

    report = Report(io.StringIO())
    preflight.check_provider(report, section | {"profile": "MISSING"}, oci_config)
    preflight.check_provider(report, section | {"region": "frankfurt"}, tmp_path / "none")
    preflight.check_provider(report, {"name": "openai", "auth": "user_principal"}, oci_config)
    preflight.check_provider(report, {"name": "azure"}, oci_config)
    failed = [r.name for r in report.results if r.status == FAIL]
    assert failed == [
        "[provider] profile",
        "[provider] region",
        "[provider] profile",
        "[provider] auth",
        "[provider] name",
    ]


def test_principal_auth_mentions_the_policies():
    """Resource and instance principal remind that the OCI policies must allow them."""
    report = Report(io.StringIO())
    preflight.check_provider(
        report, {"name": "oci", "auth": "instance_principal", "region": "eu-frankfurt-1"}
    )
    assert "policies" in report.results[1].detail


def _fake_sdk_client(provider):
    """Return an SDK client stand-in answering the Responses and Embeddings calls."""
    responses = SimpleNamespace(create=lambda **kwargs: SimpleNamespace(output_text="OK"))

    def create_embeddings(model, input):
        """Return one 8-dimensional vector per text."""
        data = [SimpleNamespace(index=i, embedding=[0.1] * 8) for i, _ in enumerate(input)]
        return SimpleNamespace(data=data)

    embeddings = SimpleNamespace(create=create_embeddings)
    return SimpleNamespace(responses=responses, embeddings=embeddings)


def test_models_are_checked_without_a_database(tmp_path, config_file, monkeypatch):
    """With complete model settings and no DB settings, the models are still checked."""
    monkeypatch.setattr(preflight, "create_openai_client", _fake_sdk_client)
    environment = _environment(
        T2S_DATA_DB_USER=None, T2S_DATA_DB_PASSWORD=None, T2S_DATA_DB_DSN=None
    )
    out = io.StringIO()

    code = preflight.run_preflight(config_file, tmp_path / ".env", environment, out)

    text = out.getvalue()
    assert code == 1
    assert "✔ model settings ([provider], [llm], [embeddings])" in text
    assert "✘ all settings (config.toml + .env): Missing settings in .env" in text
    assert "Database\n  skipped: fix the settings first" in text
    assert "✔ LLM my-llm (Responses API): answers: OK" in text
    assert "vectors of size 8" in text


def test_models_are_skipped_when_their_settings_are_incomplete(tmp_path, monkeypatch):
    """Without a model name the models are not called."""
    config = tmp_path / "config.toml"
    config.write_text('[provider]\nname = "openai"\n[llm]\nmodel = "m"\n', encoding="utf-8")
    monkeypatch.setattr(preflight, "create_openai_client", _fake_sdk_client)
    out = io.StringIO()

    preflight.run_preflight(config, tmp_path / ".env", _environment(), out)

    assert "Models\n  skipped: fix the model settings first" in out.getvalue()
