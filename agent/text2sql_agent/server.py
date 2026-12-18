"""
Author: L. Saetta
Date last modified: 2026-12-18
License: MIT
Description: The HTTP server of the agent: Locus AgentServer plus the routes of the UI.

Routes of AgentServer used by the UI: POST /stream (SSE of one turn: tool_start,
tool_complete, custom model_usage with the tokens, done with the answer). Added here:
GET /info (model and schema), GET /queries/{query_id} (all the rows of a query),
GET /activity (the last requests, in memory) and POST /transcribe (a voice question as
text; experimental, macOS only, [agent.voice]).
With LOCUS_SERVER_API_KEY set, every route but /health needs "Authorization: Bearer <key>".

Run from the repository root (config.toml and .env are read from the current directory):
uv run --group agent uvicorn --factory text2sql_agent.server:create_app --app-dir agent
"""

from __future__ import annotations

import atexit
import logging
import os
import secrets
import threading
from typing import Any

from fastapi import Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from locus import Agent
from locus.memory.backends.memory import MemoryCheckpointer
from locus.server import AgentServer

from text2sql_core import Text2SQL
from text2sql_core.config import VoiceConfig
from text2sql_core.prompts import AGENT_SYSTEM

from .activity import ActivityHook, ActivityLog
from .model import agent_model_name, build_model
from .results import QueryCache
from .tools import build_tools
from .usage import UsageHook
from .voice import Transcriber, check_wav, voice_unavailable

logger = logging.getLogger(__name__)

API_KEY_VARIABLE = "LOCUS_SERVER_API_KEY"
# Every checkpoint holds the whole conversation: keeping them all makes the memory of a
# thread grow with the square of its length. The agent needs only the last one.
CHECKPOINTS_PER_THREAD = 2


def create_app(
    t2sql: Text2SQL | None = None, model: Any = None, transcriber: Transcriber | None = None
) -> FastAPI:
    """Build the agent and its HTTP application.

    Args:
        t2sql: A ready Text2SQL; default: Text2SQL.from_config() (config.toml and .env
            of the current directory), closed when the process exits.
        model: The Locus model; default: the [agent] model on OCI Generative AI.
            Tests pass a model double.
        transcriber: The speech model of voice questions; default: the [agent.voice]
            model when voice questions are enabled and available. Tests pass a double.

    Returns:
        The FastAPI application, to serve with uvicorn.
    """
    if t2sql is None:
        t2sql = Text2SQL.from_config()
        atexit.register(t2sql.close)
    settings = t2sql.settings
    cache = QueryCache()
    # the last requests, in memory, for the Activity page (off with activity_size = 0)
    activity = ActivityLog(settings.agent.activity_size) if settings.agent.activity_size else None
    hooks: list = [UsageHook()]
    if activity is not None:
        hooks.append(ActivityHook(activity))
    agent = Agent(
        model=model or build_model(settings),
        tools=build_tools(t2sql, cache, settings.agent),
        system_prompt=AGENT_SYSTEM,
        max_iterations=settings.agent.max_iterations,
        # follow-up questions: the conversation of each thread_id stays in memory
        checkpointer=MemoryCheckpointer(max_checkpoints_per_thread=CHECKPOINTS_PER_THREAD),
        # the tokens of each model call, as a model_usage event for the UI; the activity
        hooks=hooks,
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
    voice = settings.agent.voice
    if transcriber is None:
        transcriber, voice_off = start_transcriber(voice)
    else:
        voice_off = None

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
            "voice": transcriber is not None,
            "voice_max_seconds": voice.max_seconds,
            "activity": activity is not None,
        }

    @app.post("/transcribe", dependencies=[Depends(check_key)])
    async def transcribe(request: Request) -> dict:
        """Transcribe a voice question recorded by the UI (experimental, macOS only).

        Args:
            request: Its body is the recording, a mono 16-bit WAV at 16 kHz.

        Returns:
            The text, the length of the recording and the time of the transcription.

        Raises:
            HTTPException: 503 if voice questions are off, 413 if the recording is too
                large, 400 if it is not a valid WAV.
        """
        if transcriber is None:
            raise HTTPException(status_code=503, detail=f"voice questions are off: {voice_off}")
        data = await request.body()
        if len(data) > max_wav_bytes(voice.max_seconds):
            raise HTTPException(status_code=413, detail="the recording is too large")
        try:
            seconds = check_wav(data, voice.max_seconds)
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        # the model runs outside the event loop, so the other requests are not blocked
        transcript = await run_in_threadpool(transcriber.transcribe, data)
        return {"text": transcript.text, "seconds": seconds, "elapsed_s": transcript.elapsed_s}

    @app.get("/activity", dependencies=[Depends(check_key)])
    def activity_requests() -> dict:
        """Return the last requests of the agent, for the Activity page.

        Returns:
            Whether the activity is recorded, and the requests, the newest first.
        """
        if activity is None:
            return {"enabled": False, "requests": []}
        return {"enabled": True, "requests": activity.requests()}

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


def start_transcriber(voice: VoiceConfig) -> tuple[Transcriber | None, str | None]:
    """Create the transcriber when voice questions are enabled and available.

    The model is loaded in the background, so the server starts at once and the first
    question does not wait for the download.

    Args:
        voice: The [agent.voice] settings.

    Returns:
        The transcriber, or None and the reason why voice questions are off.
    """
    reason = voice_unavailable(voice)
    if reason:
        if voice.enabled:
            logger.warning("voice questions are off: %s", reason)
        return None, reason
    transcriber = Transcriber(voice)
    threading.Thread(target=transcriber.load, name="voice-model", daemon=True).start()
    return transcriber, None


def max_wav_bytes(max_seconds: int) -> int:
    """Largest body accepted by /transcribe: 16-bit mono samples at 16 kHz, plus margin.

    Args:
        max_seconds: The longest recording accepted.

    Returns:
        The size in bytes.
    """
    return (max_seconds + 1) * 16_000 * 2 + 1024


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
