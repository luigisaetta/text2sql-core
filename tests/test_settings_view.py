"""
Author: L. Saetta
Date last modified: 2026-12-26
License: MIT
Description: Tests of the read-only settings page of the agent and of the index status.
"""

from __future__ import annotations

import dataclasses
import datetime as dt
import json

from fastapi.testclient import TestClient
from locus.testing import FunctionModel
from text2sql_agent import settings_view
from text2sql_agent.server import API_KEY_VARIABLE, create_app

from text2sql_core import __version__
from text2sql_core.config import (
    AgentConfig,
    DBSettings,
    EmbeddingSettings,
    LLMSettings,
    ProviderSettings,
    Settings,
)
from text2sql_core.store import OracleSchemaStore

from .test_agent import ROWS, FakeText2SQL, scripted_agent

SECRETS = ["data-secret", "store-secret", "db_high", "/private/wallet", "ocid1.compartment", "sk-k"]


def make_settings(**changes):
    """Return settings with a secret in every field of .env."""
    settings = Settings(
        data_db=DBSettings("reader", "data-secret", "db_high", wallet_dir="/private/wallet"),
        store_db=DBSettings("store", "store-secret", "db_high", wallet_dir="/private/wallet"),
        schema_owner="SH",
        provider=ProviderSettings(
            "oci",
            "user_principal",
            region="eu-frankfurt-1",
            compartment_id="ocid1.compartment",
            api_key="sk-k",
        ),
        llm=LLMSettings("openai.sql-model", temperature=None),
        embeddings=EmbeddingSettings("cohere.embed-v4.0"),
    )
    return dataclasses.replace(settings, **changes)


class StatusStore:
    """Store double that reports a fixed index status, or fails."""

    def __init__(self, status=None, error=None):
        """Keep the status to return or the error to raise."""
        self.status = status
        self.error = error

    def index_status(self, owner):
        """Return the status, or raise the error."""
        if self.error:
            raise self.error
        return dict(self.status)


def keys(page, name):
    """Return key -> value of one section of the page."""
    found = [s for s in page["sections"] if s["name"] == name][0]
    return {entry["key"]: entry["value"] for entry in found["items"]}


def test_the_page_shows_the_configuration_and_no_secret(monkeypatch):
    """Every section of config.toml is there, and nothing of .env but the user names."""
    monkeypatch.setenv("OCI_APM_PRIVATE_DATA_KEY", "apm-secret-key")
    page = settings_view.describe(
        make_settings(), StatusStore({"tables": 9, "examples": 3}), False, True
    )
    text = json.dumps(page)
    for secret in [*SECRETS, "apm-secret-key"]:
        assert secret not in text
    assert page["version"] == __version__
    assert [s["name"] for s in page["sections"]] == [
        "provider",
        "llm",
        "embeddings",
        "index",
        "retrieval",
        "generation",
        "pool",
        "agent",
        "agent.admin",
        "agent.voice",
        "agent.telemetry",
    ]
    assert keys(page, "llm")["temperature"] == "not sent"
    assert keys(page, "index")["data DB user"] == "reader"
    assert keys(page, "index")["store DB user"] == "store"
    assert keys(page, "agent")["model"] == "openai.sql-model (the [llm] model)"
    assert page["running"] == {"admin": True, "voice": False, "telemetry": False}
    assert keys(page, "agent.telemetry") == {"enabled": False, "service_name": "text2sql-agent"}


def test_a_setting_says_what_its_change_needs():
    """Changing the embedding model needs a re-index; a retrieval knob only a restart."""
    page = settings_view.describe(
        make_settings(), StatusStore({"tables": 0, "examples": 0}), False, False
    )
    needs = {
        (s["name"], entry["key"]): entry["needs"] for s in page["sections"] for entry in s["items"]
    }
    assert needs[("embeddings", "model")] == settings_view.REINDEX_EXAMPLES
    assert needs[("index", "table_prefix")] == settings_view.INIT_STORE
    assert needs[("retrieval", "k_search")] == ""


def test_the_store_user_can_be_the_data_user():
    """With one DB user, the page says so instead of repeating the name."""
    settings = make_settings()
    settings = dataclasses.replace(settings, store_db=settings.data_db)
    page = settings_view.describe(settings, StatusStore({"tables": 1, "examples": 0}), False, False)
    assert keys(page, "index")["store DB user"] == "same as the data user"


def test_the_openai_provider_shows_its_endpoint():
    """For OpenAI the endpoint is shown instead of the region."""
    settings = make_settings(provider=ProviderSettings("openai", "api_key", api_key="sk-k"))
    page = settings_view.describe(settings, StatusStore({"tables": 1, "examples": 0}), False, False)
    assert keys(page, "provider") == {
        "name": "openai",
        "auth": "api_key",
        "base_url": "api.openai.com",
    }


def test_index_status_formats_the_time_and_survives_errors():
    """The last update becomes an ISO time; a DB error becomes a message, not a failure."""
    when = dt.datetime(2026, 12, 22, 9, 30, 5, 123)
    status = settings_view.index_status(
        StatusStore({"tables": 24, "examples": 0, "last_indexed": when}), "SH"
    )
    assert status == {"tables": 24, "examples": 0, "last_indexed": "2026-12-22T09:30:05"}
    failed = settings_view.index_status(
        StatusStore(error=RuntimeError("DPY-6005: cannot connect\nmore")), "SH"
    )
    assert failed == {"error": "DPY-6005: cannot connect"}
    assert "error" in settings_view.index_status(object(), "SH")


class CountingCursor:
    """Cursor that returns one row per statement and records the statements."""

    def __init__(self, rows):
        """Keep the rows, one per statement."""
        self.rows = list(rows)
        self.statements = []

    def execute(self, sql, **binds):
        """Record the statement and its binds."""
        self.statements.append((" ".join(sql.split()), binds))

    def fetchone(self):
        """Return the row of the last statement."""
        return self.rows.pop(0)

    def __enter__(self):
        """Enter the block."""
        return self

    def __exit__(self, *args):
        """Leave the block."""


class CountingPool:
    """Pool with one connection and one cursor."""

    def __init__(self, rows):
        """Create the cursor."""
        self.cursor_ = CountingCursor(rows)

    def acquire(self):
        """Return the connection (the pool itself)."""
        return self

    def cursor(self):
        """Return the cursor."""
        return self.cursor_

    def __enter__(self):
        """Enter the block."""
        return self

    def __exit__(self, *args):
        """Leave the block."""


def test_store_index_status_counts_tables_and_examples():
    """The store counts the indexed tables and examples of the schema, with a bound owner."""
    when = dt.datetime(2026, 12, 22, 9, 30)
    pool = CountingPool([(24, when), (5,)])
    status = OracleSchemaStore(pool, "T2S_TPCDS_").index_status("TPCDS")
    assert status == {"tables": 24, "examples": 5, "last_indexed": when}
    statements = pool.cursor_.statements
    assert "FROM T2S_TPCDS_SCHEMA_INDEX WHERE schema_owner = :o" in statements[0][0]
    assert "FROM T2S_TPCDS_EXAMPLES WHERE schema_owner = :o" in statements[1][0]
    assert statements[0][1] == {"o": "TPCDS"}


def test_settings_route_is_always_there(monkeypatch):
    """GET /admin/settings answers even with the admin pages off."""
    monkeypatch.delenv(API_KEY_VARIABLE, raising=False)
    t2sql = FakeText2SQL(ROWS)
    t2sql.settings = make_settings(agent=AgentConfig(model_chars=30))
    t2sql.store = StatusStore({"tables": 9, "examples": 2})
    with TestClient(create_app(t2sql, FunctionModel(scripted_agent))) as client:
        response = client.get("/admin/settings")
    assert response.status_code == 200
    body = response.json()
    assert body["index"] == {"tables": 9, "examples": 2}
    assert body["running"]["admin"] is False
    for secret in SECRETS:
        assert secret not in response.text
