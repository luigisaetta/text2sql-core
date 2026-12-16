"""
Author: L. Saetta
Date last modified: 2026-12-16
License: MIT
Description: Tests of the error messages of the command line (no DB, no network).
"""

from types import SimpleNamespace

import httpx
import openai
import oracledb

from text2sql_core.config import EmbeddingModelError
from text2sql_core.errors import explain_error

REQUEST = httpx.Request("POST", "https://example.invalid/v1/responses")


def _oracle_error(code, message):
    """Build an oracledb error as the driver raises it."""
    return oracledb.DatabaseError(SimpleNamespace(full_code=code, message=message))


def test_known_oracle_error_has_a_hint():
    """A known code gives the first line of the message and what to check."""
    error = _oracle_error(
        "ORA-01031", "ORA-01031: insufficient privileges\nHelp: https://docs.oracle.com/x"
    )
    text = explain_error(error)
    assert text.splitlines()[0] == "Database error: ORA-01031: insufficient privileges"
    assert "CREATE SEQUENCE" in text and "Help:" not in text


def test_unknown_oracle_error_has_no_hint():
    """An unknown code gives only the message."""
    text = explain_error(_oracle_error("ORA-99999", "ORA-99999: something"))
    assert text == "Database error: ORA-99999: something"


def test_model_errors_by_status_and_connection():
    """Authentication, unknown model and network errors get their own hint."""
    auth = openai.AuthenticationError(
        "bad key", response=httpx.Response(401, request=REQUEST), body=None
    )
    assert explain_error(auth).startswith("Model error: bad key")
    assert "T2S_API_KEY" in explain_error(auth)

    missing = openai.NotFoundError(
        "no such model", response=httpx.Response(404, request=REQUEST), body=None
    )
    assert "[llm] model" in explain_error(missing)

    network = openai.APIConnectionError(request=REQUEST)
    assert "cannot reach the model endpoint" in explain_error(network)


def test_other_errors_keep_their_type():
    """Any other error shows its type and message."""
    assert explain_error(RuntimeError("boom")) == "Error: RuntimeError: boom"


def test_unsupported_embedding_model_has_a_hint():
    """An unsupported [embeddings] model says which models can be used."""
    text = explain_error(EmbeddingModelError("[embeddings] model 'x' is not supported"))
    assert text.startswith("Error: [embeddings] model 'x'")
    assert "cohere.embed-v4.0" in text


def test_oci_service_error_uses_the_http_hint():
    """An OCI SDK error (e.g. a Cohere call) gets the hint of its HTTP status."""
    from oci.exceptions import ServiceError

    error = ServiceError(404, "404", {}, "Entity with key cohere.x not found")
    text = explain_error(error)
    assert text.startswith("OCI error: Entity with key cohere.x not found")
    assert "[embeddings] model" in text
