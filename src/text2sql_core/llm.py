"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Minimal LLM / embedding interfaces and implementations.

Only LLM and embedding models accessible via API are supported. Included, both with the
OpenAI Python SDK on OCI Generative AI or OpenAI:
- LLM: Responses API (client.responses.create);
- embeddings: Embeddings API (client.embeddings.create), not covered by the Responses API.
One SDK client, built by create_openai_client, serves both. Other API providers can be
plugged in by implementing the two Protocols.

Token usage: inside `with track_usage() as usage:` every Responses call adds its tokens to
`usage`. The meter lives in a context variable, so concurrent requests (threads, asyncio
tasks) sharing the same LLM object are counted apart.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Protocol

from .config import ProviderSettings
from .models import TokenUsage

# the meter of the current request, if any (see track_usage)
_CURRENT_USAGE: ContextVar[TokenUsage | None] = ContextVar("t2s_usage", default=None)


@contextmanager
def track_usage() -> Iterator[TokenUsage]:
    """Count the LLM tokens used inside the block.

    Meters can be nested: the tokens counted by an inner meter are added to the outer one
    when the inner block ends.

    Yields:
        The usage, updated by every Responses call made in the block.
    """
    usage = TokenUsage()
    outer = _CURRENT_USAGE.get()
    token = _CURRENT_USAGE.set(usage)
    try:
        yield usage
    finally:
        _CURRENT_USAGE.reset(token)
        if outer is not None:
            outer.add(usage)


def record_usage(response_usage: Any) -> None:
    """Add the usage of one Responses call to the current meter (if there is one).

    Args:
        response_usage: The `usage` of a Responses API response; None is ignored.
    """
    meter = _CURRENT_USAGE.get()
    if meter is None:
        return
    meter.calls += 1
    if response_usage is None:
        return
    details = getattr(response_usage, "output_tokens_details", None)
    meter.input_tokens += getattr(response_usage, "input_tokens", 0) or 0
    meter.output_tokens += getattr(response_usage, "output_tokens", 0) or 0
    meter.reasoning_tokens += getattr(details, "reasoning_tokens", 0) or 0


class LLMClient(Protocol):
    """Anything that can answer a list of chat messages."""

    def complete(self, messages: list[dict[str, str]]) -> str:
        """Return the model answer to the messages.

        Args:
            messages: [{"role": "system" | "user" | "assistant", "content": "..."}].

        Returns:
            The answer text.
        """
        ...


class Embedder(Protocol):
    """Anything that can turn texts into embeddings."""

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding per text, in the same order.

        Args:
            texts: The texts.

        Returns:
            The embeddings.
        """
        ...


def create_openai_client(provider: ProviderSettings) -> Any:
    """Create the OpenAI SDK client for the provider and the authentication mode.

    Args:
        provider: The provider settings.

    Returns:
        An openai.OpenAI client, used for both the Responses and the Embeddings API.
    """
    import httpx
    from openai import OpenAI

    if provider.auth == "api_key":
        return OpenAI(base_url=provider.base_url, api_key=provider.api_key)
    # OCI principals: every request is signed by an httpx.Auth; the API key is not used.
    # Timeouts as the SDK defaults: reasoning models can take minutes to answer.
    http_client = httpx.Client(
        auth=oci_request_signer(provider), timeout=httpx.Timeout(600.0, connect=5.0)
    )
    return OpenAI(
        base_url=provider.base_url,
        api_key="not-used",
        http_client=http_client,
        default_headers={"opc-compartment-id": provider.compartment_id},
    )


def oci_request_signer(provider: ProviderSettings) -> Any:
    """Create the httpx authentication that signs requests with an OCI principal.

    Args:
        provider: The provider settings (auth: user, resource or instance principal).

    Returns:
        The httpx.Auth object.
    """
    # imported only when used: the OCI SDK is slow to import
    import oci_genai_auth

    if provider.auth == "user_principal":
        return oci_genai_auth.OciUserPrincipalAuth(profile_name=provider.profile)
    if provider.auth == "resource_principal":
        return oci_genai_auth.OciResourcePrincipalAuth()
    return oci_genai_auth.OciInstancePrincipalAuth()


def to_responses_input(messages: list[dict[str, str]]) -> tuple[str | None, list[dict]]:
    """Split chat-style messages into the Responses API `instructions` and `input`.

    Args:
        messages: Chat-style messages.

    Returns:
        (instructions, input): the system messages joined (None if there are none) and
        the other messages in order.
    """
    system_parts = []
    turns = []
    for message in messages:
        if message["role"] == "system":
            system_parts.append(message["content"])
        else:
            turns.append({"role": message["role"], "content": message["content"]})
    instructions = "\n\n".join(system_parts) or None
    return instructions, turns


class OpenAIResponsesLLM:
    """LLM called with the OpenAI Responses API."""

    def __init__(
        self,
        model: str,
        client: Any,
        temperature: float | None = 0.0,
        max_output_tokens: int = 2048,
        store: bool = False,
    ):
        """Create the LLM.

        Args:
            model: Model id.
            client: The SDK client (see create_openai_client).
            temperature: Sampling temperature; None does not send it (some models,
                e.g. reasoning ones, reject it).
            max_output_tokens: Maximum length of the answer, reasoning tokens included.
            store: Let the provider keep the responses server-side.
        """
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        self.store = store

    def complete(self, messages: list[dict[str, str]]) -> str:
        """Return the model answer to the messages.

        Args:
            messages: Chat-style messages; system messages become `instructions`.

        Returns:
            The answer text.
        """
        instructions, turns = to_responses_input(messages)
        params: dict[str, Any] = {
            "model": self.model,
            "input": turns,
            "max_output_tokens": self.max_output_tokens,
            "store": self.store,
        }
        if instructions:
            params["instructions"] = instructions
        if self.temperature is not None:
            params["temperature"] = self.temperature
        response = self.client.responses.create(**params)
        record_usage(getattr(response, "usage", None))
        return response.output_text or ""


class OpenAICompatibleEmbedder:
    """Embeddings from an OpenAI-compatible Embeddings API."""

    def __init__(
        self,
        model: str,
        client: Any,
        batch_size: int = 64,
    ):
        """Create the embedder.

        Args:
            model: Embedding model id.
            client: The SDK client (see create_openai_client).
            batch_size: Texts sent per request.
        """
        self.client = client
        self.model = model
        self.batch_size = batch_size

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding per text, in the same order.

        Args:
            texts: The texts.

        Returns:
            The embeddings.
        """
        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            batch = texts[start : start + self.batch_size]
            response = self.client.embeddings.create(model=self.model, input=batch)
            # the API returns an index per item: don't rely on the order of the list
            for item in sorted(response.data, key=lambda d: d.index):
                vectors.append(item.embedding)
        return vectors
