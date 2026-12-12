"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Build the Locus model of the agent from the [provider] and [agent] settings.

Only OCI Generative AI is supported, with the Responses API (OCIResponsesModel): the same
region, profile and compartment as the rest of text2sql-core.
"""

from __future__ import annotations

from locus.models import OCIResponsesModel

from text2sql_core.config import Settings

# text2sql-core auth modes -> Locus OCI auth types (user_principal uses the profile)
OCI_AUTH_TYPES = {
    "resource_principal": "resource_principal",
    "instance_principal": "instance_principal",
}


def agent_model_name(settings: Settings) -> str:
    """Return the LLM of the agent.

    Args:
        settings: The loaded settings.

    Returns:
        [agent] model, or the [llm] model if it is empty.
    """
    return settings.agent.model or settings.llm.model


def build_model(settings: Settings) -> OCIResponsesModel:
    """Create the model of the agent.

    Args:
        settings: The loaded settings.

    Returns:
        The Locus model, on the OCI Generative AI region of [provider].

    Raises:
        ValueError: If the provider is not OCI or the auth mode is not supported.
    """
    provider = settings.provider
    if provider.name != "oci":
        raise ValueError('the agent supports only [provider] name = "oci"')
    common = {
        "region": provider.region,
        "compartment_id": provider.compartment_id,
        "max_output_tokens": settings.llm.max_output_tokens,
        # stateless: the whole conversation is sent at each call. The stateful mode
        # (previous_response_id) fails on models that do not keep the responses (404).
        "store": False,
    }
    model = agent_model_name(settings)
    if provider.auth == "user_principal":
        return OCIResponsesModel(model, profile=provider.profile, **common)
    if provider.auth in OCI_AUTH_TYPES:
        return OCIResponsesModel(model, auth_type=OCI_AUTH_TYPES[provider.auth], **common)
    raise ValueError(f"the agent does not support auth = {provider.auth!r} on OCI")
