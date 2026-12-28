"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Tests for config.toml + .env loading and identifier validation.
"""

import tomllib
from pathlib import Path

import pytest

from text2sql_core.config import (
    ENV_VARIABLES,
    EmbeddingModelError,
    ProviderSettings,
    Settings,
    embedding_api,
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
    "T2S_OCI_COMPARTMENT_ID": "test-compartment",
}


def _repo_config() -> dict:
    """Return the committed config.toml, parsed, with the two model names filled in."""
    data = tomllib.loads(REPO_CONFIG.read_text(encoding="utf-8"))
    data["llm"]["model"] = "llm-model"
    data["embeddings"]["model"] = "openai.embedding-model"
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
    """DB user, DSN, password and the OCI compartment are read from the environment."""
    settings = settings_from_dict(_repo_config(), ENVIRONMENT | {"T2S_DATA_DB_WALLET_DIR": "/w"})
    assert settings.data_db.user == "reader"
    assert settings.data_db.dsn == "db_high"
    assert settings.data_db.password == "pw"
    assert settings.data_db.wallet_dir == "/w"
    assert settings.provider.compartment_id == "test-compartment"


def test_default_provider_is_oci_with_the_local_key():
    """The committed defaults use OCI in Frankfurt with user_principal."""
    provider = settings_from_dict(_repo_config(), ENVIRONMENT).provider
    assert (provider.name, provider.auth, provider.profile) == ("oci", "user_principal", "DEFAULT")
    assert provider.base_url == (
        "https://inference.generativeai.eu-frankfurt-1.oci.oraclecloud.com/openai/v1"
    )


def test_openai_provider_accepts_only_the_api_key():
    """OpenAI needs T2S_API_KEY, uses its default endpoint and rejects the OCI principals."""
    data = _repo_config()
    data["provider"] = {"name": "openai", "auth": "api_key"}
    with pytest.raises(ValueError, match="T2S_API_KEY"):
        settings_from_dict(data, ENVIRONMENT)
    provider = settings_from_dict(data, ENVIRONMENT | {"T2S_API_KEY": "key"}).provider
    assert provider.api_key == "key"
    assert provider.base_url is None

    data["provider"]["auth"] = "user_principal"
    with pytest.raises(ValueError, match="openai must be one of api_key"):
        settings_from_dict(data, ENVIRONMENT | {"T2S_API_KEY": "key"})


def test_openai_base_url_from_config():
    """[provider] base_url sets an OpenAI-compatible endpoint, for openai only."""
    data = _repo_config()
    data["provider"] = {"name": "openai", "base_url": "https://llm.example.com/v1"}
    provider = settings_from_dict(data, ENVIRONMENT | {"T2S_API_KEY": "key"}).provider
    assert provider.base_url == "https://llm.example.com/v1"

    data["provider"]["base_url"] = "llm.example.com"
    with pytest.raises(ValueError, match="https://"):
        settings_from_dict(data, ENVIRONMENT | {"T2S_API_KEY": "key"})

    data = _repo_config()
    data["provider"]["base_url"] = "https://llm.example.com/v1"
    with pytest.raises(ValueError, match="openai provider only"):
        settings_from_dict(data, ENVIRONMENT)


def test_oci_api_key_does_not_need_the_compartment():
    """With an OCI API key the compartment is not required."""
    data = _repo_config()
    data["provider"]["auth"] = "api_key"
    environment = ENVIRONMENT | {"T2S_OCI_COMPARTMENT_ID": None, "T2S_API_KEY": "key"}
    assert settings_from_dict(data, environment).provider.auth == "api_key"


@pytest.mark.parametrize("auth", ["user_principal", "resource_principal", "instance_principal"])
def test_oci_principals_need_the_compartment(auth):
    """The OCI principals need T2S_OCI_COMPARTMENT_ID."""
    data = _repo_config()
    data["provider"]["auth"] = auth
    with pytest.raises(ValueError, match="T2S_OCI_COMPARTMENT_ID"):
        settings_from_dict(data, ENVIRONMENT | {"T2S_OCI_COMPARTMENT_ID": None})


def test_invalid_provider_values_are_rejected():
    """Unknown provider, unknown auth and a malformed region are reported."""
    for provider, message in (
        ({"name": "azure"}, "name must be one of"),
        ({"name": "oci", "auth": "password"}, "oci must be one of"),
        ({"name": "oci", "region": "frankfurt"}, "not an OCI region"),
        ({"name": "oci", "region": ""}, r"\[provider\] region"),
    ):
        data = _repo_config()
        data["provider"] = provider
        with pytest.raises(ValueError, match=message):
            settings_from_dict(data, ENVIRONMENT)


def test_store_db_falls_back_to_data_db():
    """Without T2S_STORE_DB_USER the data connection is reused, and so is the owner."""
    data = _repo_config()
    data["index"]["schema_owner"] = ""
    settings = settings_from_dict(data, ENVIRONMENT)
    assert settings.store_db == settings.data_db
    assert settings.schema_owner == "READER"


def test_schema_owner_from_config():
    """[index] schema_owner overrides the data DB user."""
    data = _repo_config()
    data["index"]["schema_owner"] = "sales"
    assert settings_from_dict(data, ENVIRONMENT).schema_owner == "SALES"


def test_index_views_from_config():
    """[index] views defaults to false and must be a boolean."""
    data = _repo_config()
    data["index"].pop("views", None)
    assert settings_from_dict(data, ENVIRONMENT).index_views is False
    data["index"]["views"] = True
    assert settings_from_dict(data, ENVIRONMENT).index_views is True
    data["index"]["views"] = "yes"
    with pytest.raises(ValueError, match="views"):
        settings_from_dict(data, ENVIRONMENT)


def test_column_values_from_config():
    """[index] column_values is off by default, with 20 values and no exclusion."""
    data = _repo_config()
    for key in ("column_values", "max_values", "values_exclude"):
        data["index"].pop(key, None)
    settings = settings_from_dict(data, ENVIRONMENT)
    assert (settings.column_values, settings.max_values, settings.values_exclude) == (
        False,
        20,
        None,
    )
    data["index"].update(column_values=True, max_values=8, values_exclude="^HR_.*NAME$")
    settings = settings_from_dict(data, ENVIRONMENT)
    assert (settings.column_values, settings.max_values, settings.values_exclude) == (
        True,
        8,
        "^HR_.*NAME$",
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [("column_values", "yes"), ("max_values", 0), ("max_values", True), ("values_exclude", "(")],
)
def test_column_values_settings_are_checked(key, value):
    """Wrong column values settings are rejected with the name of the key."""
    data = _repo_config()
    data["index"][key] = value
    with pytest.raises(ValueError, match=key):
        settings_from_dict(data, ENVIRONMENT)


def test_llm_timeout_from_config():
    """[llm] timeout_s defaults to 120 seconds and must be positive."""
    data = _repo_config()
    data["llm"].pop("timeout_s", None)
    assert settings_from_dict(data, ENVIRONMENT).llm.timeout_s == 120
    data["llm"]["timeout_s"] = 300
    assert settings_from_dict(data, ENVIRONMENT).llm.timeout_s == 300
    data["llm"]["timeout_s"] = 0
    with pytest.raises(ValueError, match="timeout_s"):
        settings_from_dict(data, ENVIRONMENT)


def test_missing_values_are_reported_clearly():
    """Missing connection values are all named in the error."""
    environment = ENVIRONMENT | {"T2S_DATA_DB_USER": None, "T2S_DATA_DB_DSN": None}
    with pytest.raises(ValueError) as error:
        settings_from_dict(_repo_config(), environment)
    assert "T2S_DATA_DB_USER" in str(error.value)
    assert "T2S_DATA_DB_DSN" in str(error.value)


def test_models_are_required():
    """Empty model names are reported before any client is created."""
    data = _repo_config()
    data["llm"]["model"] = ""
    data["embeddings"]["model"] = ""
    with pytest.raises(ValueError) as error:
        settings_from_dict(data, ENVIRONMENT)
    message = str(error.value)
    assert "[llm] model" in message
    assert "[embeddings] model" in message


def test_pool_sizes_from_config():
    """[pool] sets the sizes of the connection pools; the committed defaults are 1 and 4."""
    assert settings_from_dict(_repo_config(), ENVIRONMENT).pool.max_size == 4
    data = _repo_config()
    data["pool"] = {"min_size": 2, "max_size": 10}
    pool = settings_from_dict(data, ENVIRONMENT).pool
    assert (pool.min_size, pool.max_size) == (2, 10)


@pytest.mark.parametrize(
    "sizes, message",
    [
        ({"min_size": 0, "max_size": 0}, "max_size"),
        ({"min_size": 5, "max_size": 4}, "min_size"),
        ({"min_size": -1, "max_size": 4}, "min_size"),
    ],
)
def test_invalid_pool_sizes_are_rejected(sizes, message):
    """Pool sizes that oracledb would reject are reported when the config is loaded."""
    data = _repo_config()
    data["pool"] = sizes
    with pytest.raises(ValueError, match=message):
        settings_from_dict(data, ENVIRONMENT)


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
        '[provider]\nregion = "eu-frankfurt-1"\n[index]\nschema_owner = "sales"\n'
        '[llm]\nmodel = "m"\n[embeddings]\nmodel = "openai.e"\n',
        encoding="utf-8",
    )
    monkeypatch.setenv("T2S_DATA_DB_USER", "reader")
    monkeypatch.setenv("T2S_DATA_DB_PASSWORD", "from-env")
    monkeypatch.setenv("T2S_DATA_DB_DSN", "db_high")
    monkeypatch.setenv("T2S_OCI_COMPARTMENT_ID", "test-compartment")
    monkeypatch.setenv("T2S_API_KEY", "")
    settings = Settings.load(config)
    assert settings.data_db.password == "from-env"
    assert settings.schema_owner == "SALES"
    assert settings.provider.auth == "user_principal"
    assert read_environment()["T2S_API_KEY"] is None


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


def test_embedding_api_from_the_model_name():
    """On OCI the prefix picks the API; OpenAI ids have no prefix."""
    oci = ProviderSettings("oci", "user_principal", region="eu-frankfurt-1")
    assert embedding_api(oci, "openai.text-embedding-3-large") == "openai"
    assert embedding_api(oci, "cohere.embed-v4.0") == "cohere"
    openai = ProviderSettings("openai", "api_key", api_key="k")
    assert embedding_api(openai, "text-embedding-3-large") == "openai"


@pytest.mark.parametrize(
    ("name", "auth", "model", "message"),
    [
        ("oci", "user_principal", "meta.embed-x", "must start with"),
        ("oci", "api_key", "cohere.embed-v4.0", "needs an OCI principal"),
        ("openai", "api_key", "cohere.embed-v4.0", 'name = "oci"'),
    ],
)
def test_unsupported_embedding_model_is_rejected(name, auth, model, message):
    """An unknown prefix, or Cohere without an OCI principal, is a clear error."""
    provider = ProviderSettings(name, auth, region="eu-frankfurt-1", api_key="k")
    with pytest.raises(EmbeddingModelError, match=message):
        embedding_api(provider, model)


def test_config_with_an_unknown_embedding_prefix_fails_early():
    """settings_from_dict rejects the model before any client is created."""
    data = _repo_config()
    data["provider"] = {"name": "oci", "auth": "user_principal", "region": "eu-frankfurt-1"}
    data["embeddings"]["model"] = "text-embedding-3-large"
    with pytest.raises(EmbeddingModelError):
        settings_from_dict(data, ENVIRONMENT)
