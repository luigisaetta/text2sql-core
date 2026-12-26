"""
Author: L. Saetta
Date last modified: 2026-12-26
License: MIT
Description: The HTTP server of the agent: Locus AgentServer plus the routes of the UI.

Routes of AgentServer used by the UI: POST /stream (SSE of one turn: tool_start,
tool_complete, custom model_usage with the tokens, done with the answer). Added here:
GET /info (model and schema), GET /queries/{query_id} (all the rows of a query),
GET /activity (the last requests, in memory), POST /feedback (thumbs up or down on a
request), POST /transcribe (a voice question as text; experimental, macOS only,
[agent.voice]), and the routes of the console: GET /admin/overview, /admin/requests and
/admin/tables (the requests saved in the store DB with [agent.admin] enabled, otherwise
the ones in memory, see history.py and admin.py) and GET /admin/settings (the
configuration in use, read-only, see settings_view.py). With [agent.telemetry] enabled,
each request is also a trace in OCI APM, without its content (see telemetry.py).
With LOCUS_SERVER_API_KEY set, every route but /health needs "Authorization: Bearer <key>".

Run from the repository root (config.toml and .env are read from the current directory):
uv run --group agent uvicorn --factory text2sql_agent.server:create_app --app-dir agent
"""

from __future__ import annotations

import atexit
import datetime as dt
import logging
import os
import secrets
import threading
from typing import Any, Literal

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.concurrency import run_in_threadpool
from locus import Agent
from locus.memory.backends.memory import MemoryCheckpointer
from locus.server import AgentServer
from pydantic import BaseModel, Field

from text2sql_core import Text2SQL
from text2sql_core.config import VoiceConfig
from text2sql_core.prompts import AGENT_SYSTEM

from . import admin, settings_view
from .activity import ActivityHook, ActivityLog
from .history import OracleHistory
from .model import agent_model_name, build_model
from .results import QueryCache
from .telemetry import start_telemetry
from .tools import build_tools
from .usage import UsageHook
from .voice import Transcriber, check_wav, voice_unavailable

logger = logging.getLogger(__name__)

API_KEY_VARIABLE = "LOCUS_SERVER_API_KEY"
# Every checkpoint holds the whole conversation: keeping them all makes the memory of a
# thread grow with the square of its length. The agent needs only the last one.
CHECKPOINTS_PER_THREAD = 2


class Feedback(BaseModel):
    """The feedback of the user on the answer to a request."""

    request_id: str = Field(min_length=1, max_length=64)
    rating: int = Field(description="1 thumbs up, -1 thumbs down")
    note: str = Field(default="", max_length=2000)


def create_app(
    t2sql: Text2SQL | None = None,
    model: Any = None,
    transcriber: Transcriber | None = None,
    history: Any = None,
    telemetry: Any = None,
) -> FastAPI:
    """Build the agent and its HTTP application.

    Args:
        t2sql: A ready Text2SQL; default: Text2SQL.from_config() (config.toml and .env
            of the current directory), closed when the process exits.
        model: The Locus model; default: the [agent] model on OCI Generative AI.
            Tests pass a model double.
        transcriber: The speech model of voice questions; default: the [agent.voice]
            model when voice questions are enabled and available. Tests pass a double.
        history: Where the requests are saved for the console; default: an
            OracleHistory in the store DB when [agent.admin] is enabled. Tests pass a double.
        telemetry: The hook that turns each request into a trace; default: the
            TelemetryHook exporting to OCI APM when [agent.telemetry] is enabled and
            configured. Tests pass a hook bound to an in-memory exporter.

    Returns:
        The FastAPI application, to serve with uvicorn.
    """
    if t2sql is None:
        t2sql = Text2SQL.from_config()
        atexit.register(t2sql.close)
    settings = t2sql.settings
    started_at = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
    cache = QueryCache()
    admin_config = settings.agent.admin
    if history is None and admin_config.enabled:
        history = start_history(t2sql)
    # the last requests, in memory, for the console (off with activity_size = 0); with
    # [agent.admin] enabled, each finished request is also saved in the store DB
    on_finish = history.save if history is not None else None
    activity = (
        ActivityLog(settings.agent.activity_size, on_finish)
        if settings.agent.activity_size
        else None
    )
    # the search scores are cosine similarities only without the keyword search
    low_similarity = None if settings.retrieval.text_search else admin_config.low_similarity
    hooks: list = [UsageHook()]
    if activity is not None:
        hooks.append(ActivityHook(activity))
    if telemetry is None:
        telemetry, _telemetry_off = start_telemetry(settings.agent.telemetry)
    if telemetry is not None:
        hooks.append(telemetry)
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
            "admin": history is not None,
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

    @app.post("/feedback", dependencies=[Depends(check_key)])
    def feedback(body: Feedback) -> dict:
        """Record a thumbs up or down, with an optional note, on a request.

        Args:
            body: The id of the request, the rating and the note.

        Returns:
            {"saved": true}.

        Raises:
            HTTPException: 400 for a rating other than 1 or -1, 404 if the request is
                unknown (or no longer in memory), 503 if the activity is off.
        """
        if activity is None:
            raise HTTPException(status_code=503, detail="the activity is off")
        if body.rating not in (1, -1):
            raise HTTPException(status_code=400, detail="rating must be 1 or -1")
        note = body.note.strip()
        if not activity.set_feedback(body.request_id, body.rating, note):
            raise HTTPException(status_code=404, detail="unknown request")
        if history is not None:
            history.set_feedback(body.request_id, body.rating, note)
        return {"saved": True}

    def console_requests(days: int) -> tuple[list[dict], dict]:
        """Read the requests of the last days for the console, from one source.

        With [agent.admin] enabled they come from the store DB, plus the requests in
        memory not saved yet (running or just finished); otherwise from the memory of the
        server only, lost when it restarts.

        Args:
            days: How many days back.

        Returns:
            The annotated requests, the newest first, and where they come from: kind
            ("db" or "memory"), days, since (the start of the server, for the memory)
            and limit (the requests kept in memory).

        Raises:
            HTTPException: 503 if the requests are neither saved nor kept in memory.
        """
        recent = activity.requests() if activity is not None else []
        if history is not None:
            days = min(days, admin_config.retention_days)
            requests = admin.add_recent(history.load(days), recent)
            source = {"kind": "db", "days": days, "since": None, "limit": None}
        elif activity is not None:
            requests = admin.started_since(recent, days, dt.datetime.now(dt.UTC))
            limit = settings.agent.activity_size
            source = {"kind": "memory", "days": days, "since": started_at, "limit": limit}
        else:
            raise HTTPException(
                status_code=503,
                detail="the requests are not recorded: set [agent] activity_size above 0",
            )
        admin.annotate(requests, low_similarity)
        return requests, source

    @app.get("/admin/overview", dependencies=[Depends(check_key)])
    def admin_overview(days: int = Query(7, ge=1)) -> dict:
        """Sum up the requests of the last days.

        Args:
            days: How many days back.

        Returns:
            The source, totals, counts of the signals and one row per day.
        """
        requests, source = console_requests(days)
        return {"days": days, "source": source, **admin.overview(requests)}

    @app.get("/admin/requests", dependencies=[Depends(check_key)])
    def admin_requests(
        days: int = Query(7, ge=1),
        signal: str = "",
        min_score: int = Query(0, ge=0),
        q: str = "",
        order: Literal["time", "score"] = "time",
    ) -> dict:
        """Return the requests of the last days, with their signals and score.

        Args:
            days: How many days back.
            signal: Only the requests with this signal; empty = any.
            min_score: Only the requests with this problem score or more; 0 = all.
            q: Only the requests whose questions contain this text.
            order: "time" = the newest first, "score" = the worst first.

        Returns:
            The source and the requests with their signals, score, queries and feedback.
        """
        requests, source = console_requests(days)
        selected = admin.select_requests(requests, signal, min_score, q, order == "score")
        return {"days": days, "source": source, "requests": selected}

    @app.get("/admin/tables", dependencies=[Depends(check_key)])
    def admin_tables(days: int = Query(7, ge=1)) -> dict:
        """Return how each table was found, used and involved in problems.

        Args:
            days: How many days back.

        Returns:
            The source and one row per table, the tables most often in problems first.
        """
        requests, source = console_requests(days)
        return {"days": days, "source": source, "tables": admin.table_stats(requests)}

    @app.get("/admin/settings", dependencies=[Depends(check_key)])
    def admin_settings() -> dict:
        """Describe the configuration in use and the index, read-only.

        Returns:
            The version, the models, the index status and the sections of config.toml,
            without the passwords, DSNs, wallets, compartment and API key of .env.
        """
        return settings_view.describe(
            settings,
            t2sql.store,
            voice_on=transcriber is not None,
            history_on=history is not None,
            telemetry_on=telemetry is not None,
        )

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


def start_history(t2sql: Text2SQL) -> OracleHistory:
    """Open the history of the requests in the store DB, creating its table if needed.

    Args:
        t2sql: The Text2SQL with the store pool and the settings.

    Returns:
        The history, closed (its writes finished) when the process exits.
    """
    settings = t2sql.settings
    history = OracleHistory(
        t2sql.store_pool,
        settings.table_prefix,
        settings.schema_owner,
        settings.agent.admin.retention_days,
    )
    history.init_table()
    atexit.register(history.close)
    logger.info("admin pages on: requests saved in %s", history.table)
    return history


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
