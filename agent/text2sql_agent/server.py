"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: The HTTP server of the agent: Locus AgentServer plus two routes for the UI.

Routes of AgentServer used by the UI: POST /stream (SSE of one turn: tool_start,
tool_complete, custom model_usage with the tokens, done with the answer). Added here:
GET /info (model and schema) and GET /queries/{query_id} (all the rows of a query).
With LOCUS_SERVER_API_KEY set, every route but /health needs "Authorization: Bearer <key>".

Run from the repository root (config.toml and .env are read from the current directory):
uv run --group agent uvicorn --factory text2sql_agent.server:create_app --app-dir agent
"""

from __future__ import annotations

import atexit
import os
import secrets
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from locus import Agent
from locus.memory.backends.memory import MemoryCheckpointer
from locus.server import AgentServer

from text2sql_core import Text2SQL
from text2sql_core.prompts import AGENT_SYSTEM

from .model import agent_model_name, build_model
from .results import QueryCache
from .tools import build_tools
from .usage import UsageHook

API_KEY_VARIABLE = "LOCUS_SERVER_API_KEY"
# Every checkpoint holds the whole conversation: keeping them all makes the memory of a
# thread grow with the square of its length. The agent needs only the last one.
CHECKPOINTS_PER_THREAD = 2


def create_app(t2sql: Text2SQL | None = None, model: Any = None) -> FastAPI:
    """Build the agent and its HTTP application.

    Args:
        t2sql: A ready Text2SQL; default: Text2SQL.from_config() (config.toml and .env
            of the current directory), closed when the process exits.
        model: The Locus model; default: the [agent] model on OCI Generative AI.
            Tests pass a model double.

    Returns:
        The FastAPI application, to serve with uvicorn.
    """
    if t2sql is None:
        t2sql = Text2SQL.from_config()
        atexit.register(t2sql.close)
    settings = t2sql.settings
    cache = QueryCache()
    agent = Agent(
        model=model or build_model(settings),
        tools=build_tools(t2sql, cache, settings.agent),
        system_prompt=AGENT_SYSTEM,
        max_iterations=settings.agent.max_iterations,
        # follow-up questions: the conversation of each thread_id stays in memory
        checkpointer=MemoryCheckpointer(max_checkpoints_per_thread=CHECKPOINTS_PER_THREAD),
        # the tokens of each model call, as a model_usage event for the UI
        hooks=[UsageHook()],
        reflexion=False,
        grounding=False,
    )
    api_key = os.environ.get(API_KEY_VARIABLE) or None
    server = AgentServer(
        agent,
        title="text2sql agent",
        description="Answers questions on the data: generates the SQL, then runs it.",
        api_key=api_key,
        allow_unauthenticated=api_key is None,
        # no token streaming: the streamed OCI Responses calls of Locus 6.9 do not report
        # the usage. The steps still stream as events; the answer comes whole in "done".
        stream_tokens=False,
    )
    app = server.app
    check_key = bearer_check(api_key)

    @app.get("/info", dependencies=[Depends(check_key)])
    def info() -> dict:
        """Describe the agent for the UI.

        Returns:
            The agent model, the SQL model and the schema owner.
        """
        return {
            "agent_model": agent_model_name(settings),
            "sql_model": settings.llm.model,
            "schema_owner": settings.schema_owner,
            "max_rows": settings.agent.max_rows,
        }

    @app.get("/queries/{query_id}", dependencies=[Depends(check_key)])
    def query_rows(query_id: str) -> dict:
        """Return a generated query and all the rows fetched for it.

        Args:
            query_id: The id returned by generate_sql.

        Returns:
            Question, SQL, tables, columns, rows and whether the rows were cut.

        Raises:
            HTTPException: 404 if the query is unknown or was not executed.
        """
        stored = cache.get(query_id)
        if stored is None or stored.result is None:
            raise HTTPException(status_code=404, detail="unknown or not executed query")
        return {
            "question": stored.question,
            "sql": stored.sql,
            "tables": stored.tables,
            "columns": stored.result.columns,
            "rows": stored.result.rows,
            "truncated": stored.result.truncated,
            "elapsed_s": stored.result.elapsed_s,
        }

    return app


def bearer_check(api_key: str | None):
    """Return a FastAPI dependency that checks the bearer key of the added routes.

    Args:
        api_key: The expected key; None = no check (local use only).

    Returns:
        The dependency.
    """

    def check(request: Request) -> None:
        """Reject a request without the right key.

        Args:
            request: The incoming request.

        Raises:
            HTTPException: 401 if the key is missing or wrong.
        """
        if api_key is None:
            return
        header = request.headers.get("authorization", "")
        if not secrets.compare_digest(header, f"Bearer {api_key}"):
            raise HTTPException(status_code=401, detail="missing or invalid bearer key")

    return check
