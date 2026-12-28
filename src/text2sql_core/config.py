"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Configuration: settings from config.toml, connections and secrets from .env.

- config.toml (committed): models, endpoints and tuning parameters, with ready defaults.
- environment / .env (never committed): DB connections (user, DSN, wallet), the OCI
  compartment and the secrets (passwords, API key).

The models are reached through one provider, OCI Generative AI or OpenAI, with the
OpenAI Python SDK; the same client serves the LLM and the embeddings. The one exception:
the Cohere embedding models of OCI (`cohere.*`) are called with the OCI Python SDK (see
embedding_api).
"""

from __future__ import annotations

import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_CONFIG_FILE = "config.toml"

# the only values read from the environment: DB connections and secrets
ENV_VARIABLES = [
    "T2S_DATA_DB_USER",
    "T2S_DATA_DB_PASSWORD",
    "T2S_DATA_DB_DSN",
    "T2S_DATA_DB_WALLET_DIR",
    "T2S_DATA_DB_WALLET_PASSWORD",
    "T2S_STORE_DB_USER",
    "T2S_STORE_DB_PASSWORD",
    "T2S_STORE_DB_DSN",
    "T2S_STORE_DB_WALLET_DIR",
    "T2S_STORE_DB_WALLET_PASSWORD",
    "T2S_API_KEY",
    "T2S_OCI_COMPARTMENT_ID",
]

# authentication modes allowed for each provider
PROVIDERS = {
    "oci": ("user_principal", "resource_principal", "instance_principal", "api_key"),
    "openai": ("api_key",),
}

OCI_REGION = re.compile(r"^[a-z]+(-[a-z]+)+-[0-9]+$")

_IDENTIFIER = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]{0,127}$")


def safe_identifier(name: str) -> str:
    """Validate an Oracle identifier that must be inlined in SQL (it cannot be bound).

    Args:
        name: The identifier, e.g. a schema owner or a table prefix.

    Returns:
        The identifier in upper case.

    Raises:
        ValueError: If the name is not a simple Oracle identifier.
    """
    if not _IDENTIFIER.match(name):
        raise ValueError(f"Invalid Oracle identifier: {name!r}")
    return name.upper()


def env(name: str, default: str | None = None) -> str | None:
    """Read an environment variable, treating empty values (common in .env files) as unset.

    Args:
        name: The variable name.
        default: Value returned when the variable is unset or empty.

    Returns:
        The stripped value, or the default.
    """
    value = os.environ.get(name, "").strip()
    return value or default


def parse_temperature(value: float | int | str) -> float | None:
    """Parse the temperature setting.

    Args:
        value: A number, or "none" to not send the parameter.

    Returns:
        The temperature, or None.
    """
    if isinstance(value, str) and value.strip().lower() == "none":
        return None
    return float(value)


@dataclass(frozen=True)
class DBSettings:
    """Connection settings for one database user."""

    user: str
    password: str
    dsn: str
    wallet_dir: str | None = None
    wallet_password: str | None = None


@dataclass(frozen=True)
class ProviderSettings:
    """Where the models are and how to authenticate (shared by the LLM and the embeddings)."""

    name: str = "oci"  # "oci" or "openai"
    auth: str = "user_principal"  # one of PROVIDERS[name]
    region: str | None = None  # OCI only
    profile: str = "DEFAULT"  # OCI user_principal: profile in ~/.oci/config
    compartment_id: str | None = None  # OCI principals: compartment billed for the calls
    api_key: str | None = None  # auth = "api_key"
    openai_base_url: str | None = None  # OpenAI only: an OpenAI-compatible endpoint

    @property
    def base_url(self) -> str | None:
        """Return the OpenAI-compatible endpoint.

        Returns:
            The OCI Generative AI endpoint of the region; for OpenAI, [provider] base_url,
            or None for the SDK default (api.openai.com).
        """
        if self.name == "oci":
            return f"{self.oci_endpoint}/openai/v1"
        return self.openai_base_url

    @property
    def oci_endpoint(self) -> str:
        """Return the OCI Generative AI inference endpoint of the region (OCI SDK).

        Returns:
            The endpoint URL, without the OpenAI-compatible path.
        """
        return f"https://inference.generativeai.{self.region}.oci.oraclecloud.com"


@dataclass(frozen=True)
class LLMSettings:
    """LLM called with the Responses API."""

    model: str
    temperature: float | None = 0.0  # None = parameter not sent
    max_output_tokens: int = 2048
    timeout_s: int = 120  # maximum wait for one answer; then the SDK retries the call


@dataclass(frozen=True)
class EmbeddingSettings:
    """Embedding model: Embeddings API, or the OCI SDK for Cohere (see embedding_api)."""

    model: str
    batch_size: int = 64


@dataclass(frozen=True)
class RetrievalConfig:
    """Tuning parameters of the schema retrieval."""

    k_search: int = 15  # hits read from each search
    text_search: bool = False  # optional Oracle Text keyword search, off by default
    candidates: int = 12  # tables passed to the reranker
    # add to the candidates the tables their foreign keys reference (e.g. lookup tables)
    expand_references: bool = True
    max_expanded: int = 6  # at most this many tables added by expand_references
    max_tables: int = 6  # tables chosen by the rerank (or taken from the search ranking)
    rerank: bool = True
    join_paths: bool = True
    max_hops: int = 2  # max bridge length between two selected tables
    max_total_tables: int = 10  # hard cap after join-path completion


@dataclass(frozen=True)
class GenerationConfig:
    """Tuning parameters of the SQL generation."""

    n_examples: int = 3
    max_attempts: int = 3


@dataclass(frozen=True)
class EvaluationConfig:
    """Settings of the SQL test battery (t2sql eval)."""

    cases_file: str = "examples/sql_cases_sh.json"  # relative to the current directory
    max_rows: int = 1000  # a query returning more rows fails
    timeout_s: int = 60  # maximum time of each query
    decimals: int = 2  # numbers are compared after rounding


@dataclass(frozen=True)
class PoolConfig:
    """Size of each DB connection pool (data and store), shared by all the requests."""

    min_size: int = 1  # connections opened at the start
    max_size: int = 4  # more concurrent requests wait for a free connection


@dataclass(frozen=True)
class VoiceConfig:
    """Voice questions in the agent UI, [agent.voice] (experimental, macOS on Apple Silicon)."""

    enabled: bool = False  # needs `uv sync --group voice`
    model: str = "CohereLabs/cohere-transcribe-2.0-nano"  # speech model, from Hugging Face
    language: str = "it"  # language of the questions; "auto" lets the model choose
    max_seconds: int = 30  # longest recording accepted


@dataclass(frozen=True)
class AdminConfig:
    """Admin pages of the agent UI, [agent.admin]: the requests saved in the store DB."""

    enabled: bool = False  # off: nothing is saved and the admin routes do not exist
    retention_days: int = 30  # older requests are deleted
    # a request whose best table has a lower search similarity gets the low_similarity
    # signal (cosine similarity; ignored with [retrieval] text_search)
    low_similarity: float = 0.3


@dataclass(frozen=True)
class TelemetryConfig:
    """Traces and metrics of the agent to OCI APM, [agent.telemetry]."""

    enabled: bool = False  # needs OCI_APM_DATA_UPLOAD_ENDPOINT and OCI_APM_PRIVATE_DATA_KEY
    service_name: str = "text2sql-agent"  # the service of the traces in APM


@dataclass(frozen=True)
class AgentConfig:
    """Settings of the SQL agent in agent/ (the library does not use them)."""

    model: str = ""  # LLM of the agent; empty = the [llm] model
    max_rows: int = 500  # rows fetched for the UI; more are cut
    model_chars: int = 20000  # size of the rows of a result sent to the agent LLM
    timeout_s: int = 60  # maximum time of each query
    max_iterations: int = 8  # model turns of the agent for one question
    activity_size: int = 500  # requests kept in memory for the console; 0 = off
    voice: VoiceConfig = field(default_factory=VoiceConfig)
    admin: AdminConfig = field(default_factory=AdminConfig)
    telemetry: TelemetryConfig = field(default_factory=TelemetryConfig)


# sections and keys accepted in config.toml
KNOWN_KEYS = {
    "provider": {"name", "auth", "region", "profile", "base_url"},
    "llm": {"model", "temperature", "max_output_tokens", "timeout_s"},
    "embeddings": {"model", "batch_size"},
    "index": {
        "schema_owner",
        "table_prefix",
        "views",
        "column_values",
        "max_values",
        "values_exclude",
    },
    "retrieval": set(RetrievalConfig.__dataclass_fields__),
    "generation": set(GenerationConfig.__dataclass_fields__),
    "evaluation": set(EvaluationConfig.__dataclass_fields__),
    "pool": set(PoolConfig.__dataclass_fields__),
    "agent": set(AgentConfig.__dataclass_fields__),
}
# subsections, e.g. [agent.voice]: section -> subsection -> accepted keys
KNOWN_SUBSECTIONS = {
    "agent": {
        "voice": set(VoiceConfig.__dataclass_fields__),
        "admin": set(AdminConfig.__dataclass_fields__),
        "telemetry": set(TelemetryConfig.__dataclass_fields__),
    },
}


@dataclass(frozen=True)
class ModelSettings:
    """The provider and the two models: all that is needed to call the AI models."""

    provider: ProviderSettings
    llm: LLMSettings
    embeddings: EmbeddingSettings


@dataclass(frozen=True)
class Settings:
    """All the settings of the package."""

    # read-only user on the data schema: used for introspection and EXPLAIN PLAN
    data_db: DBSettings
    # user owning the index tables: same as data_db if not configured separately
    store_db: DBSettings
    schema_owner: str
    provider: ProviderSettings
    llm: LLMSettings
    embeddings: EmbeddingSettings
    table_prefix: str = "T2S_"
    # index the views of schema_owner too (t2sql index --views forces it for one run)
    index_views: bool = False
    # list the values of the low-cardinality text columns in the index (t2sql index
    # --values forces it for one run): columns with at most max_values values, except
    # those matching values_exclude (regex on "TABLE.COLUMN")
    column_values: bool = False
    max_values: int = 20
    values_exclude: str | None = None
    retrieval: RetrievalConfig = field(default_factory=RetrievalConfig)
    generation: GenerationConfig = field(default_factory=GenerationConfig)
    evaluation: EvaluationConfig = field(default_factory=EvaluationConfig)
    pool: PoolConfig = field(default_factory=PoolConfig)
    agent: AgentConfig = field(default_factory=AgentConfig)

    @classmethod
    def load(cls, path: str | Path | None = None) -> Settings:
        """Read config.toml, and the DB connections and secrets from the environment.

        Args:
            path: The TOML file; default: $T2S_CONFIG, or config.toml in the
                current directory.

        Returns:
            The settings.

        Raises:
            FileNotFoundError: If the configuration file does not exist.
            ValueError: If a value is missing, unknown or invalid.
        """
        with config_path(path).open("rb") as file:
            data = tomllib.load(file)
        return settings_from_dict(data, read_environment())


def config_path(path: str | Path | None = None) -> Path:
    """Resolve the configuration file to read.

    Args:
        path: An explicit path, or None.

    Returns:
        The path, else $T2S_CONFIG, else config.toml in the current directory.
    """
    return Path(path or env("T2S_CONFIG", DEFAULT_CONFIG_FILE))


def read_environment() -> dict[str, str | None]:
    """Read the DB connections and the secrets from the environment.

    Returns:
        Variable name (see ENV_VARIABLES) -> value, None if not set or empty.
    """
    return {name: env(name) for name in ENV_VARIABLES}


def settings_from_dict(data: dict, environment: dict[str, str | None]) -> Settings:
    """Build the settings from the parsed TOML and the environment values.

    Args:
        data: The parsed config.toml.
        environment: The output of read_environment().

    Returns:
        The settings.

    Raises:
        ValueError: If a value is missing, unknown or invalid.
    """
    check_known_keys(data)

    data_db = _db_settings(environment, "T2S_DATA_DB_")
    # the index can live in the same schema connection if no store user is given
    if environment.get("T2S_STORE_DB_USER") is None:
        store_db = data_db
    else:
        store_db = _db_settings(environment, "T2S_STORE_DB_")

    models = model_settings_from_dict(data, environment)

    index_section = data.get("index", {})
    schema_owner = _text(index_section.get("schema_owner")) or data_db.user
    table_prefix = _text(index_section.get("table_prefix")) or "T2S_"
    index_views = index_section.get("views", False)
    if not isinstance(index_views, bool):
        raise ValueError("[index] views must be true or false")
    column_values, max_values, values_exclude = column_values_settings(index_section)
    return Settings(
        data_db=data_db,
        store_db=store_db,
        schema_owner=safe_identifier(schema_owner),
        provider=models.provider,
        llm=models.llm,
        embeddings=models.embeddings,
        table_prefix=safe_identifier(table_prefix),
        index_views=index_views,
        column_values=column_values,
        max_values=max_values,
        values_exclude=values_exclude,
        retrieval=RetrievalConfig(**data.get("retrieval", {})),
        generation=GenerationConfig(**data.get("generation", {})),
        evaluation=EvaluationConfig(**data.get("evaluation", {})),
        pool=pool_config(data.get("pool", {})),
        agent=agent_config(data.get("agent", {})),
    )


def column_values_settings(section: dict) -> tuple[bool, int, str | None]:
    """Read and check the column values settings of [index].

    Args:
        section: The [index] section of config.toml.

    Returns:
        column_values, max_values and values_exclude (None if empty).

    Raises:
        ValueError: If column_values is not a boolean, max_values is not a positive
            integer or values_exclude is not a valid regex.
    """
    column_values = section.get("column_values", False)
    if not isinstance(column_values, bool):
        raise ValueError("[index] column_values must be true or false")
    max_values = section.get("max_values", 20)
    if not isinstance(max_values, int) or isinstance(max_values, bool) or max_values < 1:
        raise ValueError("[index] max_values must be a positive integer")
    values_exclude = _text(section.get("values_exclude"))
    if values_exclude:
        try:
            re.compile(values_exclude)
        except re.error as e:
            raise ValueError(f"[index] values_exclude is not a valid regex: {e}") from e
    return column_values, max_values, values_exclude


def pool_config(section: dict) -> PoolConfig:
    """Build the [pool] settings and check that the sizes make sense.

    Args:
        section: The [pool] section of config.toml.

    Returns:
        The pool settings.

    Raises:
        ValueError: If max_size is less than 1 or min_size is not between 0 and max_size.
    """
    pool = PoolConfig(**section)
    if pool.max_size < 1:
        raise ValueError("[pool] max_size must be at least 1")
    if not 0 <= pool.min_size <= pool.max_size:
        raise ValueError("[pool] min_size must be between 0 and max_size")
    return pool


def agent_config(section: dict) -> AgentConfig:
    """Build the [agent] settings and its subsections: voice, admin and telemetry.

    Args:
        section: The [agent] table of config.toml.

    Returns:
        The agent settings.

    Raises:
        ValueError: If activity_size is negative, retention_days is less than 1,
            low_similarity is not between 0 and 1, or the admin pages are enabled with
            activity_size = 0, or the telemetry service_name is empty.
    """
    values = dict(section)
    voice = VoiceConfig(**values.pop("voice", {}))
    admin = AdminConfig(**values.pop("admin", {}))
    telemetry = TelemetryConfig(**values.pop("telemetry", {}))
    agent = AgentConfig(**values, voice=voice, admin=admin, telemetry=telemetry)
    if agent.activity_size < 0:
        raise ValueError("[agent] activity_size must be 0 (off) or more")
    if admin.retention_days < 1:
        raise ValueError("[agent.admin] retention_days must be at least 1")
    if not 0.0 <= admin.low_similarity <= 1.0:
        raise ValueError("[agent.admin] low_similarity must be between 0 and 1")
    if admin.enabled and agent.activity_size == 0:
        raise ValueError("[agent.admin] enabled needs [agent] activity_size of 1 or more")
    if not telemetry.service_name.strip():
        raise ValueError("[agent.telemetry] service_name must not be empty")
    return agent


def model_settings_from_dict(data: dict, environment: dict[str, str | None]) -> ModelSettings:
    """Build only the model settings: [provider], [llm], [embeddings] and their secrets.

    They do not depend on the database settings, so the models can be checked alone.

    Args:
        data: The parsed config.toml.
        environment: The output of read_environment().

    Returns:
        The model settings.

    Raises:
        ValueError: If a value is missing or invalid.
    """
    provider = provider_settings(data.get("provider", {}), environment)
    llm_section = data.get("llm", {})
    llm = LLMSettings(
        model=_text(llm_section.get("model")) or "",
        temperature=parse_temperature(llm_section.get("temperature", 0.0)),
        max_output_tokens=int(llm_section.get("max_output_tokens", 2048)),
        timeout_s=int(llm_section.get("timeout_s", 120)),
    )
    embed_section = data.get("embeddings", {})
    embeddings = EmbeddingSettings(
        model=_text(embed_section.get("model")) or "",
        batch_size=int(embed_section.get("batch_size", 64)),
    )
    _check_models(llm, embeddings)
    embedding_api(provider, embeddings.model)  # an unsupported model fails here, early
    return ModelSettings(provider, llm, embeddings)


def provider_choice(section: dict) -> tuple[str, str]:
    """Read the provider and the authentication mode, with their defaults.

    Args:
        section: The [provider] section of config.toml.

    Returns:
        (name, auth) in lower case: default "oci", and the first mode of the provider.
    """
    name = (_text(section.get("name")) or "oci").lower()
    default_auth = PROVIDERS.get(name, ("api_key",))[0]
    auth = (_text(section.get("auth")) or default_auth).lower()
    return name, auth


def provider_settings(section: dict, environment: dict[str, str | None]) -> ProviderSettings:
    """Build and check the provider settings.

    Args:
        section: The [provider] section of config.toml.
        environment: The output of read_environment().

    Returns:
        The provider settings.

    Raises:
        ValueError: If the provider or the authentication mode is unknown, a value they
            need is missing, or base_url is set for OCI or is not an http(s) URL.
    """
    name, auth = provider_choice(section)
    if name not in PROVIDERS:
        raise ValueError(f"[provider] name must be one of {', '.join(PROVIDERS)}: {name!r}")
    if auth not in PROVIDERS[name]:
        allowed = ", ".join(PROVIDERS[name])
        raise ValueError(f"[provider] auth for {name} must be one of {allowed}: {auth!r}")

    region = _text(section.get("region"))
    missing = []
    if name == "oci" and not region:
        missing.append("[provider] region in config.toml")
    if region and not OCI_REGION.match(region):
        raise ValueError(f"[provider] region is not an OCI region: {region!r}")
    base_url = _text(section.get("base_url"))
    if base_url and name != "openai":
        raise ValueError("[provider] base_url is for the openai provider only")
    if base_url and not base_url.startswith(("https://", "http://")):
        raise ValueError(f"[provider] base_url must start with https:// or http://: {base_url!r}")
    if auth == "api_key" and not environment.get("T2S_API_KEY"):
        missing.append("T2S_API_KEY in .env")
    if name == "oci" and auth != "api_key" and not environment.get("T2S_OCI_COMPARTMENT_ID"):
        missing.append("T2S_OCI_COMPARTMENT_ID in .env")
    if missing:
        raise ValueError(f"Missing settings: {', '.join(missing)}")

    return ProviderSettings(
        name=name,
        auth=auth,
        region=region,
        profile=_text(section.get("profile")) or "DEFAULT",
        compartment_id=environment.get("T2S_OCI_COMPARTMENT_ID"),
        api_key=environment.get("T2S_API_KEY"),
        openai_base_url=base_url,
    )


def _db_settings(environment: dict[str, str | None], prefix: str) -> DBSettings:
    """Build the settings of one DB user from <prefix>USER, PASSWORD, DSN, WALLET_*.

    Args:
        environment: The output of read_environment().
        prefix: "T2S_DATA_DB_" or "T2S_STORE_DB_".

    Returns:
        The connection settings.

    Raises:
        ValueError: If user, password or DSN are missing.
    """
    missing = [prefix + n for n in ("USER", "PASSWORD", "DSN") if not environment.get(prefix + n)]
    if missing:
        raise ValueError(f"Missing settings in .env: {', '.join(missing)}")
    return DBSettings(
        user=environment[prefix + "USER"],
        password=environment[prefix + "PASSWORD"],
        dsn=environment[prefix + "DSN"],
        wallet_dir=environment.get(prefix + "WALLET_DIR"),
        wallet_password=environment.get(prefix + "WALLET_PASSWORD"),
    )


def _check_models(llm: LLMSettings, embeddings: EmbeddingSettings) -> None:
    """Check the model settings before any client is created.

    Args:
        llm: The LLM settings.
        embeddings: The embedding settings.

    Raises:
        ValueError: If a model name is missing or the LLM timeout is not positive.
    """
    if llm.timeout_s <= 0:
        raise ValueError("[llm] timeout_s must be a positive number of seconds")
    missing = []
    if not llm.model:
        missing.append("[llm] model in config.toml")
    if not embeddings.model:
        missing.append("[embeddings] model in config.toml")
    if missing:
        raise ValueError(f"Missing settings: {', '.join(missing)}")


class EmbeddingModelError(ValueError):
    """The [embeddings] model cannot be used with the [provider] settings."""


def embedding_api(provider: ProviderSettings, model: str) -> str:
    """Pick the API that serves an embedding model, from the first part of its name.

    On OCI the model name says who made the model: `openai.*` models are served by the
    OpenAI-compatible Embeddings API, `cohere.*` models only by the OCI SDK (embed_text).
    OpenAI model ids have no prefix (e.g. text-embedding-3-large).

    Args:
        provider: The provider settings.
        model: The [embeddings] model.

    Returns:
        "openai" (OpenAI SDK, Embeddings API) or "cohere" (OCI SDK, embed_text).

    Raises:
        EmbeddingModelError: If the model is not supported with this provider.
    """
    if provider.name == "openai":
        if model.startswith("cohere."):
            raise EmbeddingModelError(f'[embeddings] model {model!r} needs [provider] name = "oci"')
        return "openai"
    if model.startswith("openai."):
        return "openai"
    if model.startswith("cohere."):
        if provider.auth == "api_key":
            raise EmbeddingModelError(
                f"[embeddings] model {model!r} needs an OCI principal: [provider] auth "
                "user_principal, resource_principal or instance_principal, not api_key"
            )
        return "cohere"
    raise EmbeddingModelError(
        f"[embeddings] model {model!r} is not supported on OCI: the name must start with "
        "'openai.' or 'cohere.'"
    )


def check_known_keys(data: dict) -> None:
    """Reject unknown sections and keys, so that typos are not silently ignored.

    Args:
        data: The parsed config.toml.

    Raises:
        ValueError: If a section or a key is unknown.
    """
    for section, values in data.items():
        if section not in KNOWN_KEYS:
            raise ValueError(f"Unknown section in config.toml: [{section}]")
        unknown = set(values) - KNOWN_KEYS[section]
        if unknown:
            raise ValueError(f"Unknown keys in [{section}]: {', '.join(sorted(unknown))}")
        for subsection, keys in KNOWN_SUBSECTIONS.get(section, {}).items():
            sub_values = values.get(subsection, {})
            if not isinstance(sub_values, dict):
                raise ValueError(
                    f"[{section}] {subsection} must be a section: [{section}.{subsection}]"
                )
            unknown = set(sub_values) - keys
            if unknown:
                names = ", ".join(sorted(unknown))
                raise ValueError(f"Unknown keys in [{section}.{subsection}]: {names}")


def _text(value: object) -> str | None:
    """Normalize a text value: empty strings become None.

    Args:
        value: A value from config.toml.

    Returns:
        The stripped string, or None.
    """
    if value is None:
        return None
    text = str(value).strip()
    return text or None
