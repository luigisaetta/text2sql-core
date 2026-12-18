"""
Author: L. Saetta
Date last modified: 2026-12-18
License: MIT
Description: Tests for the Responses API LLM client and the embeddings client (fake SDK).
"""

import sys
import threading
from types import SimpleNamespace

import httpx

from text2sql_core.config import ProviderSettings
from text2sql_core.llm import (
    OCICohereEmbedder,
    OpenAICompatibleEmbedder,
    OpenAIResponsesLLM,
    create_oci_inference_client,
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


def test_timeout_is_sent_per_request_when_set():
    """timeout_s goes to each Responses call; without it the client timeout is kept."""
    responses = FakeResponses()
    llm = OpenAIResponsesLLM("m", SimpleNamespace(responses=responses), timeout_s=120)
    llm.complete(MESSAGES)
    assert responses.kwargs["timeout"] == 120

    OpenAIResponsesLLM("m", SimpleNamespace(responses=responses)).complete(MESSAGES)
    assert "timeout" not in responses.kwargs


def test_embeddings_batched_and_ordered():
    """Texts are sent in batches and results kept in order."""
    embeddings = FakeEmbeddings()
    emb = OpenAICompatibleEmbedder("e", SimpleNamespace(embeddings=embeddings), batch_size=2)
    assert emb.embed(["a", "bb", "ccc"]) == [[1.0], [2.0], [3.0]]
    assert embeddings.calls == [["a", "bb"], ["ccc"]]
    assert emb.embed_query("dd") == [2.0]


class FakeEmbedText:
    """Stand-in for the OCI SDK client: records each embed_text call."""

    def __init__(self):
        """Start with no calls."""
        self.calls = []

    def embed_text(self, details):
        """Answer one vector per input: its length and its position in the call."""
        self.calls.append(details)
        vectors = [[float(len(text)), float(i)] for i, text in enumerate(details.inputs)]
        return SimpleNamespace(data=SimpleNamespace(embeddings=vectors))


def test_cohere_embeddings_batched_with_input_type():
    """Stored texts are SEARCH_DOCUMENT, questions SEARCH_QUERY, in batches of batch_size."""
    client = FakeEmbedText()
    emb = OCICohereEmbedder("cohere.embed-v4.0", client, "cmp", batch_size=2)
    assert emb.embed(["a", "bb", "ccc"]) == [[1.0, 0.0], [2.0, 1.0], [3.0, 0.0]]
    assert emb.embed_query("dddd") == [4.0, 0.0]

    assert [call.inputs for call in client.calls] == [["a", "bb"], ["ccc"], ["dddd"]]
    types = [call.input_type for call in client.calls]
    assert types == ["SEARCH_DOCUMENT", "SEARCH_DOCUMENT", "SEARCH_QUERY"]
    first = client.calls[0]
    assert first.compartment_id == "cmp"
    assert first.serving_mode.model_id == "cohere.embed-v4.0"


def test_cohere_batch_size_is_capped():
    """Cohere on OCI accepts at most 96 texts per call."""
    client = FakeEmbedText()
    emb = OCICohereEmbedder("cohere.embed-v4.0", client, "cmp", batch_size=200)
    emb.embed([f"t{i}" for i in range(100)])
    assert [len(call.inputs) for call in client.calls] == [96, 4]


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


def test_openai_client_on_a_compatible_endpoint():
    """[provider] base_url points the OpenAI client to another endpoint."""
    provider = ProviderSettings(
        "openai", "api_key", api_key="k3", openai_base_url="https://llm.example.com/v1"
    )
    client = create_openai_client(provider)
    assert str(client.base_url).startswith("https://llm.example.com/v1")
    assert client.api_key == "k3"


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


class FakeInferenceClient:
    """Stand-in for GenerativeAiInferenceClient: records its arguments."""

    def __init__(self, config, **kwargs):
        """Record the config and the keyword arguments."""
        self.config = config
        self.kwargs = kwargs


def _fake_oci_sdk(monkeypatch):
    """Replace the OCI SDK with fakes: config file, signers and the inference client."""
    signers = SimpleNamespace(
        get_resource_principals_signer=lambda: "resource-signer",
        InstancePrincipalsSecurityTokenSigner=lambda: "instance-signer",
    )
    oci = SimpleNamespace(
        config=SimpleNamespace(from_file=lambda profile_name: {"profile": profile_name}),
        auth=SimpleNamespace(signers=signers),
    )
    inference = SimpleNamespace(GenerativeAiInferenceClient=FakeInferenceClient)
    monkeypatch.setitem(sys.modules, "oci", oci)
    monkeypatch.setitem(sys.modules, "oci.generative_ai_inference", inference)


def test_oci_inference_client_per_principal(monkeypatch):
    """The OCI SDK client uses the profile or the signer, and the region endpoint."""
    _fake_oci_sdk(monkeypatch)
    endpoint = "https://inference.generativeai.eu-frankfurt-1.oci.oraclecloud.com"
    clients = {}
    for auth in ("user_principal", "resource_principal", "instance_principal"):
        provider = ProviderSettings("oci", auth, region="eu-frankfurt-1", profile="FRA")
        clients[auth] = create_oci_inference_client(provider)
        assert clients[auth].kwargs["service_endpoint"] == endpoint
    assert clients["user_principal"].config == {"profile": "FRA"}
    assert clients["resource_principal"].kwargs["signer"] == "resource-signer"
    assert clients["instance_principal"].kwargs["signer"] == "instance-signer"
