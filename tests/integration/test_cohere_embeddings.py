"""
Author: L. Saetta
Date last modified: 2026-12-16
License: MIT
Description: A real call to a Cohere embedding model of OCI Generative AI (no database).

Deselected by default (marker "integration"): run with `uv run pytest -m integration`
from the directory with config.toml and .env. It uses the [provider] of config.toml, which
must be OCI with a principal (not api_key), and the model cohere.embed-v4.0, whatever the
[embeddings] model is.
"""

import math
import tomllib
from pathlib import Path

import pytest
from dotenv import load_dotenv

from text2sql_core.config import model_settings_from_dict, read_environment
from text2sql_core.llm import OCICohereEmbedder, create_oci_inference_client

pytestmark = pytest.mark.integration

MODEL = "cohere.embed-v4.0"


@pytest.fixture(scope="module")
def embedder():
    """Build the Cohere embedder from config.toml and .env; skip if they are not usable."""
    load_dotenv(Path.cwd() / ".env")
    config = Path("config.toml")
    if not config.exists():
        pytest.skip("no config.toml in the current directory")
    try:
        models = model_settings_from_dict(tomllib.loads(config.read_text()), read_environment())
    except ValueError as e:
        pytest.skip(f"configuration not usable: {e}")
    provider = models.provider
    if provider.name != "oci" or provider.auth == "api_key":
        pytest.skip("Cohere embeddings need [provider] name = oci with an OCI principal")
    client = create_oci_inference_client(provider)
    return OCICohereEmbedder(MODEL, client, provider.compartment_id, batch_size=2)


def _cosine(a, b):
    """Return the cosine similarity of two vectors."""
    dot = sum(x * y for x, y in zip(a, b, strict=True))
    return dot / (math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b)))


def test_cohere_question_finds_the_right_table(embedder):
    """The question embedding is closest to the summary of the table it is about."""
    summaries = [
        "CUSTOMERS: one row per customer, with name, city and country.",
        "SALES: one row per sale, with product, date, quantity and amount sold.",
        "PROMOTIONS: the marketing promotions, with their cost and dates.",
    ]
    vectors = embedder.embed(summaries)  # two calls: batch_size = 2
    question = embedder.embed_query("total amount sold in 2001")

    assert len(vectors) == 3
    assert len({len(v) for v in vectors + [question]}) == 1
    scores = [_cosine(question, vector) for vector in vectors]
    assert scores.index(max(scores)) == 1
