"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for the Responses API LLM client and the embeddings client (fake SDK).
"""

import sys
import threading
from types import SimpleNamespace

import httpx

from text2sql_core.config import ProviderSettings
from text2sql_core.llm import (
    OpenAICompatibleEmbedder,
    OpenAIResponsesLLM,
    create_openai_client,
    record_usage,
    to_responses_input,
    track_usage,
)


class FakeResponses:
    """Stand-in for client.responses that records the call."""

    def __init__(self, text="ok"):
        """Answer every call with `text`."""
        self.text = text
        self.kwargs = None

    def create(self, **kwargs):
        """Record the parameters and return a response-like object."""
        self.kwargs = kwargs
        usage = SimpleNamespace(
            input_tokens=30,
            output_tokens=12,
            output_tokens_details=SimpleNamespace(reasoning_tokens=4),
        )
        return SimpleNamespace(output_text=self.text, usage=usage)


class FakeEmbeddings:
    """Stand-in for client.embeddings that records the batches."""

    def __init__(self):
        """Start with no recorded calls."""
        self.calls = []

    def create(self, model, input):
        """Return one embedding per text, deliberately out of order."""
        self.calls.append(list(input))
        # returned out of order on purpose: the client must sort by index
        data = [SimpleNamespace(index=i, embedding=[float(len(t))]) for i, t in enumerate(input)]
        return SimpleNamespace(data=list(reversed(data)))


MESSAGES = [
    {"role": "system", "content": "You write SQL."},
    {"role": "user", "content": "count customers"},
    {"role": "assistant", "content": "```sql\nSELECT bad\n```"},
    {"role": "user", "content": "fix it"},
]


def test_system_messages_become_instructions():
    """System messages are moved to instructions."""
    instructions, turns = to_responses_input(MESSAGES)
    assert instructions == "You write SQL."
    assert [t["role"] for t in turns] == ["user", "assistant", "user"]


def test_responses_call_parameters():
    """The Responses API receives the expected parameters."""
    responses = FakeResponses("```sql\nSELECT 1 FROM dual\n```")
    llm = OpenAIResponsesLLM("my-model", SimpleNamespace(responses=responses))
    assert llm.complete(MESSAGES).startswith("```sql")
    kw = responses.kwargs
    assert kw["model"] == "my-model"
    assert kw["instructions"] == "You write SQL."
    assert len(kw["input"]) == 3
    assert kw["temperature"] == 0.0
    assert kw["max_output_tokens"] == 2048
    assert kw["store"] is False


def test_temperature_none_is_not_sent():
    """temperature=None omits the parameter."""
    responses = FakeResponses()
    llm = OpenAIResponsesLLM("m", SimpleNamespace(responses=responses), temperature=None)
    llm.complete([{"role": "user", "content": "hi"}])
    assert "temperature" not in responses.kwargs
    assert "instructions" not in responses.kwargs


def test_embeddings_batched_and_ordered():
    """Texts are sent in batches and results kept in order."""
    embeddings = FakeEmbeddings()
    emb = OpenAICompatibleEmbedder("e", SimpleNamespace(embeddings=embeddings), batch_size=2)
    assert emb.embed(["a", "bb", "ccc"]) == [[1.0], [2.0], [3.0]]
    assert embeddings.calls == [["a", "bb"], ["ccc"]]


class FakeSigner(httpx.Auth):
    """Stand-in for the OCI signers: records which one was created."""

    created = []

    def __init__(self, **kwargs):
        """Record the class name and the arguments."""
        FakeSigner.created.append((type(self).__name__, kwargs))


class OciUserPrincipalAuth(FakeSigner):
    """Fake user principal signer."""


class OciResourcePrincipalAuth(FakeSigner):
    """Fake resource principal signer."""


class OciInstancePrincipalAuth(FakeSigner):
    """Fake instance principal signer."""


def _fake_oci_module(monkeypatch):
    """Replace oci_genai_auth with the fake signers."""
    FakeSigner.created = []
    module = SimpleNamespace(
        OciUserPrincipalAuth=OciUserPrincipalAuth,
        OciResourcePrincipalAuth=OciResourcePrincipalAuth,
        OciInstancePrincipalAuth=OciInstancePrincipalAuth,
    )
    monkeypatch.setitem(sys.modules, "oci_genai_auth", module)


def test_api_key_client_on_openai_and_oci():
    """With an API key the client uses the provider endpoint and the key."""
    openai_client = create_openai_client(ProviderSettings("openai", "api_key", api_key="k1"))
    assert openai_client.api_key == "k1"
    assert "api.openai.com" in str(openai_client.base_url)

    oci = ProviderSettings("oci", "api_key", region="eu-frankfurt-1", api_key="k2")
    oci_client = create_openai_client(oci)
    assert oci_client.api_key == "k2"
    assert "generativeai.eu-frankfurt-1" in str(oci_client.base_url)


def test_oci_principals_sign_the_requests(monkeypatch):
    """Each OCI principal creates its signer and the compartment header."""
    _fake_oci_module(monkeypatch)
    for auth in ("user_principal", "resource_principal", "instance_principal"):
        provider = ProviderSettings(
            "oci", auth, region="eu-frankfurt-1", profile="FRA", compartment_id="cmp"
        )
        client = create_openai_client(provider)
        assert client.default_headers["opc-compartment-id"] == "cmp"
    assert FakeSigner.created == [
        ("OciUserPrincipalAuth", {"profile_name": "FRA"}),
        ("OciResourcePrincipalAuth", {}),
        ("OciInstancePrincipalAuth", {}),
    ]


def test_responses_usage_is_counted_inside_track_usage():
    """Each call adds its tokens to the meter of the block; outside a block nothing breaks."""
    llm = OpenAIResponsesLLM("m", SimpleNamespace(responses=FakeResponses()))
    llm.complete(MESSAGES)  # no meter: just ignored
    with track_usage() as usage:
        llm.complete(MESSAGES)
        llm.complete(MESSAGES)
    assert (usage.calls, usage.input_tokens, usage.output_tokens) == (2, 60, 24)
    assert usage.reasoning_tokens == 8 and usage.total_tokens == 84
    assert str(usage) == "2 LLM calls, 60 in + 24 out (8 reasoning) = 84 tokens"


def test_nested_meters_add_up_and_missing_usage_counts_the_call():
    """An inner meter adds to the outer one; a response without usage counts only the call."""
    with track_usage() as outer:
        record_usage(SimpleNamespace(input_tokens=10, output_tokens=1))
        with track_usage() as inner:
            record_usage(None)
    assert inner.calls == 1 and inner.total_tokens == 0
    assert outer.calls == 2 and outer.total_tokens == 11


def test_meters_of_concurrent_threads_are_separate():
    """Two threads counting at the same time do not mix their tokens."""
    results = {}

    def work(name, calls):
        """Count `calls` fake responses in this thread."""
        with track_usage() as usage:
            for _ in range(calls):
                record_usage(SimpleNamespace(input_tokens=1, output_tokens=0))
        results[name] = usage.calls

    threads = [threading.Thread(target=work, args=(n, c)) for n, c in (("a", 3), ("b", 5))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert results == {"a": 3, "b": 5}
