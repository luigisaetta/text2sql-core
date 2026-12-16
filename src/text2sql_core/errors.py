"""
Author: L. Saetta
Date last modified: 2026-12-16
License: MIT
Description: Turn database, model and OCI errors into a short message with a hint for the CLI.

The command line prints this instead of a traceback; the traceback is shown only with -v.
"""

from __future__ import annotations

import openai
import oracledb

from .config import EmbeddingModelError

# Oracle error code -> what to check
ORACLE_HINTS = {
    "ORA-01017": "wrong user or password in .env, or the account is locked: run `t2sql preflight`",
    "ORA-28000": "the account is locked: unlock it (ALTER USER ... ACCOUNT UNLOCK)",
    "ORA-01031": "missing privilege: the store user needs CREATE TABLE and CREATE SEQUENCE "
    "(see sql/setup_users.sql)",
    "ORA-00942": "a table is missing or not visible: run `t2sql init-store` and `t2sql index`, "
    "or check [index] schema_owner and the grants",
    "ORA-01950": "the store user has no quota on its tablespace (QUOTA ... ON data)",
    "ORA-12506": "the database refused the connection: check the DSN and the network ACL",
    "ORA-12514": "unknown service: the DSN must be a service of the wallet's tnsnames.ora",
    "ORA-29024": "certificate validation failed: check the wallet directory and password",
    "DPY-4011": "the connection was closed: check the network and the database status",
    "DPY-6005": "cannot reach the database: check DSN, wallet, network and that the "
    "database is running",
    "DPY-4027": "no tnsnames.ora found: set T2S_*_DB_WALLET_DIR to the unzipped wallet",
    "DPY-4000": "the DSN is not a service of tnsnames.ora: use one of its names (e.g. mydb_low)",
}

# HTTP status of the model endpoint -> what to check
HTTP_HINTS = {
    400: "the request was rejected: check that [llm] / [embeddings] model exist in "
    "[provider] region, and their parameters (e.g. temperature)",
    401: "authentication failed: check the OCI key and [provider] profile, or T2S_API_KEY",
    403: "not authorized: check the OCI policies, T2S_OCI_COMPARTMENT_ID or the API key",
    404: "model not found: check [llm] model, [embeddings] model and [provider] region",
    429: "too many requests: wait and retry, or lower [embeddings] batch_size",
}


def explain_error(error: BaseException) -> str:
    """Describe an error in one line, followed by a hint when one is known.

    Args:
        error: The error raised by a command.

    Returns:
        "Database error: ...", "Model error: ...", "OCI error: ..." or "Error: ...",
        with a "hint:" line when the cause is recognized.
    """
    if isinstance(error, oracledb.Error):
        return _database_error(error)
    if isinstance(error, openai.APIError):
        return _model_error(error)
    if isinstance(error, EmbeddingModelError):
        return _with_hint(
            f"Error: {_first_line(str(error))}",
            "use an openai.* or cohere.* embedding model of OCI Generative AI (e.g. "
            "openai.text-embedding-3-large, cohere.embed-v4.0), then re-index",
        )
    if type(error).__module__.startswith("oci"):
        return _oci_error(error)
    return _with_hint(f"Error: {type(error).__name__}: {_first_line(str(error))}", None)


def _database_error(error: oracledb.Error) -> str:
    """Describe an Oracle or python-oracledb error.

    Args:
        error: The error.

    Returns:
        The message, with a hint for the known error codes.
    """
    detail = error.args[0] if error.args else None
    code = getattr(detail, "full_code", "") or ""
    message = getattr(detail, "message", None) or str(error)
    return _with_hint(f"Database error: {_first_line(message)}", ORACLE_HINTS.get(code))


def _model_error(error: openai.APIError) -> str:
    """Describe an error of the LLM or embedding endpoint.

    Args:
        error: The error.

    Returns:
        The message, with a hint for the known cases.
    """
    if isinstance(error, openai.APITimeoutError):
        hint = "the model endpoint did not answer in time: retry, or check the network"
    elif isinstance(error, openai.APIConnectionError):
        hint = "cannot reach the model endpoint: check the network and [provider] region"
    else:
        hint = HTTP_HINTS.get(getattr(error, "status_code", None))
    return _with_hint(f"Model error: {_first_line(error.message)}", hint)


def _oci_error(error: BaseException) -> str:
    """Describe an error of the OCI SDK (e.g. a Cohere embedding call).

    Args:
        error: The error.

    Returns:
        The message, with the hint of its HTTP status or, without one, about the OCI key.
    """
    # oci.exceptions.ServiceError has the HTTP status and a short message
    status = getattr(error, "status", None)
    message = getattr(error, "message", None) or str(error)
    hint = HTTP_HINTS.get(status) or "check ~/.oci/config and the [provider] profile in config.toml"
    return _with_hint(f"OCI error: {_first_line(message)}", hint)


def _with_hint(message: str, hint: str | None) -> str:
    """Add the hint line to a message.

    Args:
        message: The first line.
        hint: What to check, or None.

    Returns:
        The text to print.
    """
    return f"{message}\n  hint: {hint}" if hint else message


def _first_line(text: str) -> str:
    """Keep the first line of a message (Oracle adds a help link below).

    Args:
        text: The message.

    Returns:
        The first non-empty line.
    """
    for line in text.strip().splitlines():
        if line.strip():
            return line.strip()
    return "(no message)"
