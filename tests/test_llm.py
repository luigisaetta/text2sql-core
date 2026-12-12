"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Tests for the Responses API LLM client and the embeddings client (fake SDK).
"""

import sys
from types import SimpleNamespace

import httpx

from text2sql_core.config import ProviderSettings
from text2sql_core.llm import (
    OpenAICompatibleEmbedder,
    OpenAIResponsesLLM,
    create_openai_client,
    to_responses_input,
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
        return SimpleNamespace(output_text=self.text)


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
