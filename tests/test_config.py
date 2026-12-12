"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for config.toml + .env loading and identifier validation.
"""

import tomllib
from pathlib import Path

import pytest

from text2sql_core.config import (
    ENV_VARIABLES,
    Settings,
    parse_temperature,
    read_environment,
    safe_identifier,
    settings_from_dict,
)

REPO_CONFIG = Path(__file__).resolve().parent.parent / "config.toml"
ENVIRONMENT = {name: None for name in ENV_VARIABLES} | {
    "T2S_DATA_DB_USER": "reader",
    "T2S_DATA_DB_PASSWORD": "pw",
    "T2S_DATA_DB_DSN": "db_high",
    "T2S_LLM_API_KEY": "key",
}


def _repo_config() -> dict:
    """Return the committed config.toml, parsed, with the two model names filled in."""
    data = tomllib.loads(REPO_CONFIG.read_text(encoding="utf-8"))
    data["llm"]["model"] = "llm-model"
    data["embeddings"]["model"] = "embedding-model"
    return data


def test_committed_config_has_no_secrets_or_connections():
    """config.toml has no secret or connection keys, and its defaults load."""
    keys = [key.lower() for section in _repo_config().values() for key in section]
    for word in ("password", "api_key", "secret", "dsn", "user", "wallet"):
        assert not [key for key in keys if word in key]
    settings = settings_from_dict(_repo_config(), ENVIRONMENT)
    assert settings.retrieval.text_search is False
    assert settings.table_prefix == "T2S_"
    assert settings.llm.model and settings.embeddings.model
    assert settings.generation.max_attempts == 3


def test_connections_and_secrets_come_from_the_environment():
    """DB user, DSN, password and API keys are read from the environment."""
    data = _repo_config()
    data["llm"]["base_url"] = "https://llm.example/v1"
    settings = settings_from_dict(data, ENVIRONMENT | {"T2S_DATA_DB_WALLET_DIR": "/w"})
    assert settings.data_db.user == "reader"
    assert settings.data_db.dsn == "db_high"
    assert settings.data_db.password == "pw"
    assert settings.data_db.wallet_dir == "/w"
    assert settings.llm.api_key == "key"
    # embeddings reuse the LLM endpoint and key when not set
    assert settings.embeddings.api_key == "key"
    assert settings.embeddings.base_url == "https://llm.example/v1"


def test_store_db_falls_back_to_data_db():
    """Without T2S_STORE_DB_USER the data connection is reused."""
    settings = settings_from_dict(_repo_config(), ENVIRONMENT)
    assert settings.store_db == settings.data_db
    assert settings.schema_owner == "READER"


def test_schema_owner_from_config():
    """[index] schema_owner overrides the data DB user."""
    data = _repo_config()
    data["index"]["schema_owner"] = "sales"
    assert settings_from_dict(data, ENVIRONMENT).schema_owner == "SALES"


def test_missing_values_are_reported_clearly():
    """Missing connection values are all named in the error."""
    environment = ENVIRONMENT | {"T2S_DATA_DB_USER": None, "T2S_DATA_DB_DSN": None}
    with pytest.raises(ValueError) as error:
        settings_from_dict(_repo_config(), environment)
    assert "T2S_DATA_DB_USER" in str(error.value)
    assert "T2S_DATA_DB_DSN" in str(error.value)


def test_models_and_api_key_are_required():
    """Empty model names or API key are reported before any client is created."""
    data = _repo_config()
    data["llm"]["model"] = ""
    data["embeddings"]["model"] = ""
    with pytest.raises(ValueError) as error:
        settings_from_dict(data, ENVIRONMENT | {"T2S_LLM_API_KEY": None})
    message = str(error.value)
    assert "[llm] model" in message
    assert "[embeddings] model" in message
    assert "T2S_LLM_API_KEY" in message


def test_separate_store_user_needs_its_password():
    """A store user without password and DSN is rejected."""
    environment = ENVIRONMENT | {"T2S_STORE_DB_USER": "store"}
    with pytest.raises(ValueError, match="T2S_STORE_DB_PASSWORD"):
        settings_from_dict(_repo_config(), environment)


def test_unknown_keys_are_rejected():
    """Typos and keys moved to .env are reported instead of being ignored."""
    data = _repo_config()
    data["retrieval"]["max_tabels"] = 3
    with pytest.raises(ValueError, match="max_tabels"):
        settings_from_dict(data, ENVIRONMENT)
    with pytest.raises(ValueError, match="data_db"):
        settings_from_dict(_repo_config() | {"data_db": {"dsn": "x"}}, ENVIRONMENT)


def test_load_reads_file_and_environment(tmp_path, monkeypatch):
    """Settings.load reads the TOML file and the environment."""
    config = tmp_path / "config.toml"
    config.write_text(
        '[index]\nschema_owner = "sales"\n[llm]\nmodel = "m"\n[embeddings]\nmodel = "e"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("T2S_DATA_DB_USER", "reader")
    monkeypatch.setenv("T2S_DATA_DB_PASSWORD", "from-env")
    monkeypatch.setenv("T2S_DATA_DB_DSN", "db_high")
    monkeypatch.setenv("T2S_LLM_API_KEY", "key")
    monkeypatch.setenv("T2S_EMBED_API_KEY", "")
    settings = Settings.load(config)
    assert settings.data_db.password == "from-env"
    assert settings.schema_owner == "SALES"
    assert settings.embeddings.api_key == "key"
    assert read_environment()["T2S_EMBED_API_KEY"] is None


def test_temperature_parsing():
    """Temperature accepts numbers and "none"."""
    assert parse_temperature(0) == 0.0
    assert parse_temperature("0.2") == 0.2
    assert parse_temperature("None") is None


def test_safe_identifier_rejects_injection():
    """Only simple identifiers can be inlined in SQL."""
    assert safe_identifier("t2s_") == "T2S_"
    with pytest.raises(ValueError):
        safe_identifier("X; DROP TABLE Y")
