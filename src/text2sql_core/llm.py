"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Minimal LLM / embedding interfaces and implementations.

Only LLM and embedding models accessible via API are supported. Included, both with the
OpenAI Python SDK on an OpenAI-compatible endpoint (OpenAI, OCI Generative AI, ...):
- LLM: Responses API (client.responses.create);
- embeddings: Embeddings API (client.embeddings.create), not covered by the Responses API.
Other API providers can be plugged in by implementing the two Protocols.
"""

from __future__ import annotations

from typing import Any, Protocol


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
        base_url: str | None = None,
        api_key: str | None = None,
        temperature: float | None = 0.0,
        max_output_tokens: int = 2048,
        store: bool = False,
        client: Any = None,
    ):
        """Create the client.

        Args:
            model: Model id.
            base_url: Endpoint URL (None = OpenAI).
            api_key: API key.
            temperature: Sampling temperature; None does not send it (some models,
                e.g. reasoning ones, reject it).
            max_output_tokens: Maximum length of the answer.
            store: Let the provider keep the responses server-side.
            client: An already configured SDK client (used by the tests).
        """
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=base_url, api_key=api_key)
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
        return response.output_text or ""


class OpenAICompatibleEmbedder:
    """Embeddings from an OpenAI-compatible Embeddings API."""

    def __init__(
        self,
        model: str,
        base_url: str | None = None,
        api_key: str | None = None,
        batch_size: int = 64,
        client: Any = None,
    ):
        """Create the client.

        Args:
            model: Embedding model id.
            base_url: Endpoint URL (None = OpenAI).
            api_key: API key.
            batch_size: Texts sent per request.
            client: An already configured SDK client (used by the tests).
        """
        if client is None:
            from openai import OpenAI

            client = OpenAI(base_url=base_url, api_key=api_key)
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
