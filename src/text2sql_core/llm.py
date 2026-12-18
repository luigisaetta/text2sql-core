"""
Author: L. Saetta
Date last modified: 2026-12-18
License: MIT
Description: Minimal LLM / embedding interfaces and implementations.

Only LLM and embedding models accessible via API are supported. Included, both with the
OpenAI Python SDK on OCI Generative AI or OpenAI:
- LLM: Responses API (client.responses.create);
- embeddings: Embeddings API (client.embeddings.create), not covered by the Responses API.
One SDK client, built by create_openai_client, serves both. The exception: the Cohere
embedding models of OCI (cohere.*) are not served by the OpenAI-compatible endpoint, so
they are called with the OCI Python SDK (GenerativeAiInferenceClient.embed_text). Other
API providers can be plugged in by implementing the two Protocols.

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
    """Anything that can turn texts into embeddings.

    Two methods because some models (e.g. Cohere) embed differently what is stored and
    searched (table summaries, few-shot examples) and what searches (the question).
    """

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding per text to store and search, in the same order.

        Args:
            texts: The texts (table summaries, few-shot example questions).

        Returns:
            The embeddings.
        """
        ...

    def embed_query(self, text: str) -> list[float]:
        """Return the embedding of a question, to search the stored texts with.

        Args:
            text: The user question.

        Returns:
            The embedding.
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


def create_oci_inference_client(provider: ProviderSettings) -> Any:
    """Create the OCI SDK client of Generative AI inference, for the Cohere embeddings.

    Args:
        provider: The OCI provider settings (auth: user, resource or instance principal).

    Returns:
        An oci.generative_ai_inference.GenerativeAiInferenceClient.
    """
    # imported only when used: the OCI SDK is slow to import
    import oci
    from oci.generative_ai_inference import GenerativeAiInferenceClient

    endpoint = provider.oci_endpoint
    if provider.auth == "user_principal":
        config = oci.config.from_file(profile_name=provider.profile)
        return GenerativeAiInferenceClient(config, service_endpoint=endpoint)
    if provider.auth == "resource_principal":
        signer = oci.auth.signers.get_resource_principals_signer()
    else:
        signer = oci.auth.signers.InstancePrincipalsSecurityTokenSigner()
    return GenerativeAiInferenceClient({}, signer=signer, service_endpoint=endpoint)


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
        timeout_s: float | None = None,
    ):
        """Create the LLM.

        Args:
            model: Model id.
            client: The SDK client (see create_openai_client).
            temperature: Sampling temperature; None does not send it (some models,
                e.g. reasoning ones, reject it).
            max_output_tokens: Maximum length of the answer, reasoning tokens included.
            store: Let the provider keep the responses server-side.
            timeout_s: Maximum wait for one answer, in seconds; None keeps the timeout
                of the client. A call that times out is retried by the SDK.
        """
        self.client = client
        self.model = model
        self.temperature = temperature
        self.max_output_tokens = max_output_tokens
        self.store = store
        self.timeout_s = timeout_s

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
        if self.timeout_s is not None:
            # per request: a stalled answer must not block a run for the 10 minutes of
            # the client default (times the SDK retries)
            params["timeout"] = self.timeout_s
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

    def embed_query(self, text: str) -> list[float]:
        """Return the embedding of a question (the same as for the stored texts).

        Args:
            text: The user question.

        Returns:
            The embedding.
        """
        return self.embed([text])[0]


# Cohere on OCI accepts at most 96 texts per embed_text call
COHERE_MAX_BATCH = 96


class OCICohereEmbedder:
    """Embeddings from a Cohere model of OCI Generative AI, with the OCI SDK (embed_text)."""

    def __init__(
        self,
        model: str,
        client: Any,
        compartment_id: str,
        batch_size: int = COHERE_MAX_BATCH,
    ):
        """Create the embedder.

        Args:
            model: Embedding model id, e.g. cohere.embed-v4.0.
            client: The OCI SDK client (see create_oci_inference_client).
            compartment_id: The OCI compartment billed for the calls.
            batch_size: Texts sent per request; at most COHERE_MAX_BATCH are sent.
        """
        self.client = client
        self.model = model
        self.compartment_id = compartment_id
        self.batch_size = min(batch_size, COHERE_MAX_BATCH)

    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one embedding per text to store and search, in the same order.

        Args:
            texts: The texts (table summaries, few-shot example questions).

        Returns:
            The embeddings (Cohere input type SEARCH_DOCUMENT).
        """
        return self._embed(texts, "SEARCH_DOCUMENT")

    def embed_query(self, text: str) -> list[float]:
        """Return the embedding of a question, to search the stored texts with.

        Args:
            text: The user question.

        Returns:
            The embedding (Cohere input type SEARCH_QUERY).
        """
        return self._embed([text], "SEARCH_QUERY")[0]

    def _embed(self, texts: list[str], input_type: str) -> list[list[float]]:
        """Call embed_text in batches.

        Args:
            texts: The texts.
            input_type: SEARCH_DOCUMENT or SEARCH_QUERY.

        Returns:
            The embeddings, in the order of the texts.
        """
        from oci.generative_ai_inference.models import EmbedTextDetails, OnDemandServingMode

        vectors: list[list[float]] = []
        for start in range(0, len(texts), self.batch_size):
            details = EmbedTextDetails(
                inputs=texts[start : start + self.batch_size],
                serving_mode=OnDemandServingMode(model_id=self.model),
                compartment_id=self.compartment_id,
                input_type=input_type,
                # a text longer than the model limit is cut, not rejected
                truncate="END",
            )
            response = self.client.embed_text(details)
            # the embeddings come back in the order of the inputs
            vectors.extend(response.data.embeddings)
        return vectors
