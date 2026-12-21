"""
Author: L. Saetta
Date last modified: 2026-12-21
License: MIT
Description: The settings of the Select AI profile (select_ai.toml) and its attributes.
"""

from __future__ import annotations

import json
import tomllib
from dataclasses import asdict, dataclass, fields
from pathlib import Path

DEFAULT_CONFIG = Path(__file__).with_name("select_ai.toml")
OBJECT_LIST_MODES = ("automated", "all")


@dataclass(frozen=True)
class SelectAIConfig:
    """The Select AI profile and the run settings, from select_ai.toml."""

    name: str = "T2S_SELECT_AI"
    credential: str = "OCI$RESOURCE_PRINCIPAL"
    region: str = "eu-frankfurt-1"
    model: str = "openai.gpt-oss-120b"
    embedding_model: str = "cohere.embed-v4.0"
    object_list_mode: str = "automated"
    constraints: bool = True
    comments: bool = True
    enforce_object_list: bool = True
    max_tokens: int = 8192
    timeout_s: int = 180

    def as_dict(self) -> dict:
        """Describe the settings for the report.

        Returns:
            All the fields: there are no secrets among them.
        """
        return asdict(self)


def load_config(path: str | Path | None = None) -> SelectAIConfig:
    """Read select_ai.toml.

    Args:
        path: The file; None for the one next to this module.

    Returns:
        The settings; missing keys keep their default.

    Raises:
        ValueError: If a key is unknown or a value is not allowed.
    """
    with open(path or DEFAULT_CONFIG, "rb") as f:
        data = tomllib.load(f)
    values = {**data.get("profile", {}), **data.get("run", {})}
    known = {field.name for field in fields(SelectAIConfig)}
    unknown = sorted(set(values) - known)
    if unknown:
        raise ValueError(f"Unknown keys in select_ai.toml: {', '.join(unknown)}")
    config = SelectAIConfig(**values)
    if config.object_list_mode not in OBJECT_LIST_MODES:
        raise ValueError(f"object_list_mode must be one of {', '.join(OBJECT_LIST_MODES)}")
    if config.max_tokens < 1 or config.timeout_s < 1:
        raise ValueError("max_tokens and timeout_s must be positive")
    return config


def profile_attributes(config: SelectAIConfig, owner: str, compartment_id: str | None) -> str:
    """Build the attributes of DBMS_CLOUD_AI.CREATE_PROFILE.

    Args:
        config: The profile settings.
        owner: The schema whose tables Select AI may use (the whole schema).
        compartment_id: OCI compartment of Generative AI; None for the one of the database.

    Returns:
        The attributes as a JSON string.
    """
    attributes = {
        "provider": "oci",
        "credential_name": config.credential,
        "region": config.region,
        "model": config.model,
        "embedding_model": config.embedding_model,
        # only "owner": every table of the schema, never the index tables of the user
        "object_list": [{"owner": owner}],
        "object_list_mode": config.object_list_mode,
        "enforce_object_list": _flag(config.enforce_object_list),
        "constraints": _flag(config.constraints),
        "comments": _flag(config.comments),
        "max_tokens": config.max_tokens,
        "conversation": "false",
    }
    if compartment_id:
        attributes["oci_compartment_id"] = compartment_id
    return json.dumps(attributes)


def _flag(value: bool) -> str:
    """Write a boolean as Select AI expects it.

    Args:
        value: The boolean.

    Returns:
        "true" or "false".
    """
    return "true" if value else "false"
