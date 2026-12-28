"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: The read-only settings page of the agent: the configuration in use and the index.

Only what config.toml sets is shown, plus the names of the DB users: never the
passwords, the DSNs, the wallets, the compartment, the API key or the APM keys of .env. Each setting
says what a change needs (restart the agent, re-index, init-store), because the
configuration is read once, at the start.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from text2sql_core import __version__
from text2sql_core.config import Settings

from .model import agent_model_name

logger = logging.getLogger(__name__)

# what a change of a setting needs, besides editing config.toml and restarting the agent
REINDEX = "t2sql index --force"
REINDEX_EXAMPLES = "re-index and reload the examples"
INIT_STORE = "t2sql init-store, then index"


def item(key: str, value: Any, needs: str = "") -> dict:
    """Describe one setting.

    Args:
        key: The key in config.toml, e.g. "k_search".
        value: Its value in use.
        needs: What a change needs besides a restart; empty = only the restart.

    Returns:
        {"key", "value", "needs"}.
    """
    return {"key": key, "value": value, "needs": needs}


def section(name: str, title: str, items: list[dict], description: str = "") -> dict:
    """Group the settings of one section of config.toml.

    Args:
        name: The section, e.g. "retrieval".
        title: The title shown in the page.
        items: The settings, see item().
        description: One line on what the section controls.

    Returns:
        {"name", "title", "description", "items"}.
    """
    return {"name": name, "title": title, "description": description, "items": items}


def model_sections(settings: Settings) -> list[dict]:
    """Describe the provider, the LLM and the embedding model.

    Args:
        settings: The settings in use.

    Returns:
        The sections [provider], [llm] and [embeddings].
    """
    provider = settings.provider
    provider_items = [item("name", provider.name), item("auth", provider.auth)]
    if provider.name == "oci":
        provider_items.append(item("region", provider.region))
    else:
        provider_items.append(item("base_url", provider.openai_base_url or "api.openai.com"))
    llm = settings.llm
    temperature = "not sent" if llm.temperature is None else llm.temperature
    embeddings = settings.embeddings
    return [
        section(
            "provider", "Provider", provider_items, "Where the models are, and how to sign in."
        ),
        section(
            "llm",
            "LLM",
            [
                item("model", llm.model, "optional: re-index to rewrite the summaries"),
                item("temperature", temperature),
                item("max_output_tokens", llm.max_output_tokens),
                item("timeout_s", llm.timeout_s),
            ],
            "Summaries, rerank and SQL generation.",
        ),
        section(
            "embeddings",
            "Embeddings",
            [
                item("model", embeddings.model, REINDEX_EXAMPLES),
                item("batch_size", embeddings.batch_size),
            ],
            "The vectors of the summaries, the examples and the questions.",
        ),
    ]


def index_section(settings: Settings) -> dict:
    """Describe the schema, the index tables and the DB users.

    Args:
        settings: The settings in use.

    Returns:
        The section [index] with the users of .env (names only).
    """
    same_user = settings.store_db == settings.data_db
    store_user = "same as the data user" if same_user else settings.store_db.user
    return section(
        "index",
        "Schema and index",
        [
            item("schema_owner", settings.schema_owner, REINDEX),
            item("table_prefix", settings.table_prefix, INIT_STORE),
            item("views", settings.index_views, REINDEX),
            item("column_values", settings.column_values, REINDEX),
            item("max_values", settings.max_values, REINDEX),
            item("values_exclude", settings.values_exclude or "", REINDEX),
            item("data DB user", settings.data_db.user),
            item("store DB user", store_user),
        ],
        "The schema to query, and where its index is.",
    )


def tuning_sections(settings: Settings) -> list[dict]:
    """Describe the retrieval, the generation and the connection pools.

    Args:
        settings: The settings in use.

    Returns:
        The sections [retrieval], [generation] and [pool].
    """
    r = settings.retrieval
    retrieval = [
        item("k_search", r.k_search),
        item("text_search", r.text_search, INIT_STORE),
        item("candidates", r.candidates),
        item("expand_references", r.expand_references),
        item("max_expanded", r.max_expanded),
        item("max_tables", r.max_tables),
        item("rerank", r.rerank),
        item("join_paths", r.join_paths),
        item("max_hops", r.max_hops),
        item("max_total_tables", r.max_total_tables),
    ]
    generation = [
        item("n_examples", settings.generation.n_examples),
        item("max_attempts", settings.generation.max_attempts),
    ]
    pool = [item("min_size", settings.pool.min_size), item("max_size", settings.pool.max_size)]
    return [
        section("retrieval", "Retrieval", retrieval, "How the tables of a question are chosen."),
        section("generation", "Generation", generation, "Few-shot examples and retries."),
        section("pool", "Connection pools", pool, "Connections to the data and store DB."),
    ]


def agent_sections(settings: Settings) -> list[dict]:
    """Describe the agent, the console, the voice questions and the telemetry.

    Args:
        settings: The settings in use.

    Returns:
        The sections [agent], [agent.admin], [agent.voice] and [agent.telemetry].
    """
    agent = settings.agent
    model = agent.model or f"{agent_model_name(settings)} (the [llm] model)"
    admin = agent.admin
    voice = agent.voice
    telemetry = agent.telemetry
    return [
        section(
            "agent",
            "Agent",
            [
                item("model", model),
                item("max_rows", agent.max_rows),
                item("model_chars", agent.model_chars),
                item("timeout_s", agent.timeout_s),
                item("max_iterations", agent.max_iterations),
                item("activity_size", agent.activity_size),
            ],
            "The conversational agent and the rows it reads.",
        ),
        section(
            "agent.admin",
            "Saved requests",
            [
                item("enabled", admin.enabled),
                item("retention_days", admin.retention_days),
                item("low_similarity", admin.low_similarity),
            ],
            "The requests of the console, saved in the store DB.",
        ),
        section(
            "agent.voice",
            "Voice questions (experimental)",
            [
                item("enabled", voice.enabled),
                item("model", voice.model),
                item("language", voice.language),
                item("max_seconds", voice.max_seconds),
            ],
            "Speech to text on the Mac, with mlx-audio.",
        ),
        section(
            "agent.telemetry",
            "Telemetry",
            [
                item("enabled", telemetry.enabled),
                item("service_name", telemetry.service_name),
            ],
            "Traces to OCI APM: tool names, times and tokens, no content. "
            "The APM keys are in .env.",
        ),
    ]


def index_status(store: Any, owner: str) -> dict:
    """Read how many tables and examples are indexed.

    Args:
        store: The schema store; one without index_status (a test double) gives no status.
        owner: The schema owner.

    Returns:
        {"tables", "examples", "last_indexed"} (an ISO time or None), or {"error": text}
        if the store cannot be read.
    """
    read = getattr(store, "index_status", None)
    if read is None:
        return {"error": "the store does not report its status"}
    try:
        status = read(owner)
    except Exception as error:  # a settings page must load even if the DB is down
        logger.warning("index status not read: %s", error)
        return {"error": str(error).splitlines()[0]}
    last = status.get("last_indexed")
    if isinstance(last, dt.datetime):
        status["last_indexed"] = last.isoformat(timespec="seconds")
    return status


def describe(
    settings: Settings,
    store: Any,
    voice_on: bool,
    history_on: bool,
    telemetry_on: bool = False,
) -> dict:
    """Describe the configuration in use, for the settings page.

    Args:
        settings: The settings in use.
        store: The schema store, to count what is indexed.
        voice_on: Whether voice questions are running (enabled and available).
        history_on: Whether the requests are saved in the store DB.
        telemetry_on: Whether the traces are exported to OCI APM.

    Returns:
        The version, the schema, the index status, what is running and the sections.
    """
    sections = model_sections(settings)
    sections.append(index_section(settings))
    sections.extend(tuning_sections(settings))
    sections.extend(agent_sections(settings))
    return {
        "version": __version__,
        "schema_owner": settings.schema_owner,
        "sql_model": settings.llm.model,
        "agent_model": agent_model_name(settings),
        "embedding_model": settings.embeddings.model,
        "index": index_status(store, settings.schema_owner),
        "running": {"admin": history_on, "voice": voice_on, "telemetry": telemetry_on},
        "sections": sections,
    }
