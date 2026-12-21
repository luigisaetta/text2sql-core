"""
Author: L. Saetta
Date last modified: 2026-12-20
License: MIT
Description: The activity of the agent in memory: each user request with its queries and tokens.

A Locus hook fills one record per user message (a Locus run): the question, the tokens of
the agent LLM, the queries generated and executed with the tokens of text2sql-core, the
charts, the answer and the time. GET /activity serves the records to the UI.
The records live in the memory of the server (lost when it stops), the oldest are
dropped beyond [agent] activity_size, and they never hold the rows of the results.
With the admin pages on, every finished request is also passed to on_finish, which saves
it in the store DB (see history.py). The hook sends the id of the request to the stream
(custom event "request"), so the UI can send a feedback for it.
"""

from __future__ import annotations

import datetime as dt
import json
import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any

from locus.core.events import CustomEvent
from locus.hooks.provider import (
    AfterModelCallEvent,
    AfterToolCallEvent,
    HookPriority,
    HookProvider,
)

from .usage import usage_fields

# the answer is kept for the Activity page, cut at this length
ANSWER_CHARS = 2000
# custom event with the id of the request, for the feedback of the UI
REQUEST_EVENT = "request"


def no_tokens() -> dict[str, int]:
    """Return an empty token count.

    Returns:
        calls, input, output and reasoning tokens, all zero.
    """
    return {"calls": 0, "input_tokens": 0, "output_tokens": 0, "reasoning_tokens": 0}


@dataclass
class QueryRecord:
    """One generate_sql call of a request and, if it ran, its execution."""

    question: str  # as the agent wrote it for generate_sql
    valid: bool
    sql: str | None
    tables: list[str]
    attempts: int  # more than 1: the SQL was corrected after an EXPLAIN PLAN error
    error: str | None
    generate_s: float
    tokens: dict[str, int]  # of text2sql-core: retrieval, rerank, generation
    query_id: str | None = None
    executed: bool = False
    row_count: int | None = None
    truncated: bool = False
    execute_s: float | None = None
    execute_error: str | None = None
    search_score: float | None = None  # best search score of the tables of the prompt


@dataclass
class RequestRecord:
    """One message of the user and everything the agent did to answer it."""

    id: str  # the Locus run id
    question: str
    started_at: str  # ISO time, UTC
    thread_id: str | None = None
    status: str = "running"  # running, done or error
    elapsed_s: float | None = None
    answer: str = ""
    agent_tokens: dict[str, int] = field(default_factory=no_tokens)
    queries: list[QueryRecord] = field(default_factory=list)
    charts: int = 0
    described: bool = False  # describe_tables was called
    tool_errors: list[str] = field(default_factory=list)
    feedback: int | None = None  # 1 thumbs up, -1 thumbs down, None not given
    feedback_note: str = ""
    started: float = 0.0  # time.monotonic() at the start, for elapsed_s

    def as_dict(self) -> dict[str, Any]:
        """Return the record as JSON, with the flags the UI shows.

        Returns:
            The fields of the record (without the internal clock) and: requeried (the
            agent generated more than one query), corrected (a query needed more than
            one attempt), no_tools (answered without any tool: from the rows it already had,
            or no data needed) and sql_tokens (the
            sum over the queries).
        """
        data = asdict(self)
        del data["started"]
        sql_tokens = no_tokens()
        for query in self.queries:
            for key in sql_tokens:
                sql_tokens[key] += query.tokens.get(key, 0)
        data["sql_tokens"] = sql_tokens
        data["requeried"] = len(self.queries) > 1
        data["corrected"] = any(query.attempts > 1 for query in self.queries)
        data["no_tools"] = not self.queries and not self.charts and not self.described
        return data


def result_as_dict(result: Any) -> dict[str, Any]:
    """Read a tool result as a dict, whether Locus passes the dict or its JSON text.

    Args:
        result: The result of a tool call, as given to the hook.

    Returns:
        The result as a dict; empty if it is not a JSON object.
    """
    if isinstance(result, dict):
        return result
    text = getattr(result, "content", result)
    if not isinstance(text, str):
        return {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


class ActivityLog:
    """The last requests of the agent, in memory, safe to use from several threads."""

    def __init__(
        self,
        max_requests: int = 500,
        on_finish: Callable[[dict[str, Any]], None] | None = None,
    ):
        """Create an empty log.

        Args:
            max_requests: Requests kept; the oldest is dropped when the log is full.
            on_finish: Called with each finished request (as JSON), e.g. to save it.
        """
        self.max_requests = max_requests
        self.on_finish = on_finish
        self._requests: OrderedDict[str, RequestRecord] = OrderedDict()
        self._lock = threading.Lock()

    def start(self, run_id: str, question: str) -> None:
        """Open the record of a new request.

        Args:
            run_id: The id of the Locus run.
            question: The message of the user.
        """
        now = dt.datetime.now(dt.UTC).isoformat(timespec="seconds")
        record = RequestRecord(run_id, question, now, started=time.monotonic())
        with self._lock:
            self._requests[run_id] = record
            while len(self._requests) > self.max_requests:
                self._requests.popitem(last=False)

    def add_model_call(self, run_id: str, thread_id: str | None, usage: Any) -> None:
        """Add the tokens of one call of the agent LLM.

        Args:
            run_id: The id of the Locus run.
            thread_id: The conversation of the run.
            usage: The usage of the model response.
        """
        tokens = usage_fields(usage)
        with self._lock:
            record = self._requests.get(run_id)
            if record is None:
                return
            record.thread_id = record.thread_id or thread_id
            record.agent_tokens["calls"] += 1
            for key, value in tokens.items():
                record.agent_tokens[key] += value

    def add_tool_call(
        self, run_id: str, tool: str, arguments: dict, result: Any, error: str | None
    ) -> None:
        """Add what a tool call did to its request.

        Args:
            run_id: The id of the Locus run.
            tool: The name of the tool.
            arguments: The arguments of the call (generate_sql: the question).
            result: The tool result (dict or JSON text).
            error: The error of the call, if it failed.
        """
        data = result_as_dict(result)
        with self._lock:
            record = self._requests.get(run_id)
            if record is None:
                return
            if error:
                record.tool_errors.append(f"{tool}: {error}")
            if tool == "generate_sql" and data:
                record.queries.append(query_record(str(arguments.get("question", "")), data))
            elif tool == "execute_sql":
                add_execution(record, data, error)
            elif tool == "make_chart" and data and not error and "error" not in data:
                record.charts += 1
            elif tool == "describe_tables":
                record.described = True

    def finish(self, run_id: str, success: bool, answer: str) -> None:
        """Close the record of a request.

        Args:
            run_id: The id of the Locus run.
            success: Whether the run ended without errors.
            answer: The last answer of the agent.
        """
        with self._lock:
            record = self._requests.get(run_id)
            if record is None:
                return
            record.status = "done" if success else "error"
            record.elapsed_s = round(time.monotonic() - record.started, 2)
            record.answer = answer[:ANSWER_CHARS]
            data = record.as_dict()
        if self.on_finish is not None:
            self.on_finish(data)

    def set_feedback(self, run_id: str, rating: int, note: str) -> bool:
        """Record the feedback of the user on a request.

        Args:
            run_id: The id of the request.
            rating: 1 (thumbs up) or -1 (thumbs down).
            note: An optional comment.

        Returns:
            False if the request is not in the log (unknown or already dropped).
        """
        with self._lock:
            record = self._requests.get(run_id)
            if record is None:
                return False
            record.feedback = rating
            record.feedback_note = note
            return True

    def requests(self) -> list[dict[str, Any]]:
        """Return all the requests kept, the newest first.

        Returns:
            One dict per request (see RequestRecord.as_dict).
        """
        with self._lock:
            return [record.as_dict() for record in reversed(self._requests.values())]


def query_record(question: str, data: dict[str, Any]) -> QueryRecord:
    """Build the record of a generate_sql call from its result.

    Args:
        question: The question the agent passed to generate_sql.
        data: The result of generate_sql (see tools.generation_payload).

    Returns:
        The query record, not executed yet.
    """
    tokens = no_tokens()
    tokens.update({key: int(value) for key, value in (data.get("usage") or {}).items()})
    return QueryRecord(
        question=question,
        valid=bool(data.get("valid")),
        sql=data.get("sql"),
        tables=list(data.get("tables") or []),
        attempts=int(data.get("attempts") or 0),
        error=data.get("error"),
        generate_s=float(data.get("elapsed_s") or 0.0),
        tokens=tokens,
        query_id=data.get("query_id"),
        search_score=data.get("search_score"),
    )


def add_execution(record: RequestRecord, data: dict[str, Any], error: str | None) -> None:
    """Attach the outcome of an execute_sql call to the query it ran.

    Args:
        record: The request.
        data: The result of execute_sql (see tools.execute_payload); empty on error.
        error: The error of the call, if it failed.
    """
    query_id = data.get("query_id")
    # without a query_id (the call failed) the execution goes to the last query
    matches = [query for query in record.queries if query.query_id == query_id]
    query = matches[-1] if matches else (record.queries[-1] if record.queries else None)
    if query is None:
        return
    query.executed = not error
    query.execute_error = error
    if data:
        query.row_count = data.get("row_count")
        query.truncated = bool(data.get("truncated"))
        query.execute_s = data.get("elapsed_s")


def last_answer(state: Any) -> str:
    """Return the text of the last assistant message of a run.

    Args:
        state: The final Locus AgentState.

    Returns:
        The answer, or an empty string.
    """
    for message in reversed(getattr(state, "messages", ())):
        if getattr(message, "role", None) == "assistant" and getattr(message, "content", None):
            return str(message.content)
    return ""


class ActivityHook(HookProvider):
    """Fill the activity log from the events of every run of the agent."""

    def __init__(self, log: ActivityLog):
        """Bind the hook to a log.

        Args:
            log: Where the requests are recorded.
        """
        self.log = log

    @property
    def priority(self) -> int:
        """Run with the observability hooks.

        Returns:
            The Locus priority of observability hooks.
        """
        return HookPriority.OBSERVABILITY_DEFAULT

    async def on_before_invocation(self, prompt: str, state: Any) -> Any:
        """Open the record of the request.

        Args:
            prompt: The message of the user.
            state: The Locus state of the run.

        Returns:
            The state, unchanged.
        """
        self.log.start(state.run_id, prompt)
        return state

    async def on_after_model_call(self, event: AfterModelCallEvent) -> None:
        """Add the tokens of a call of the agent LLM and send the id of the request.

        Args:
            event: The hook event, with the model response.
        """
        if event.run is not None:
            usage = getattr(event.response, "usage", None)
            self.log.add_model_call(event.run.run_id, event.run.thread_id, usage)
            event.emit(CustomEvent(name=REQUEST_EVENT, data={"id": event.run.run_id}))

    async def on_after_tool_call(self, event: AfterToolCallEvent) -> None:
        """Add what a tool call did.

        Args:
            event: The hook event, with the tool name, result and error.
        """
        if event.run is not None:
            run_id = event.run.run_id
            self.log.add_tool_call(
                run_id, event.tool_name, event.arguments, event.result, event.error
            )

    async def on_after_invocation(self, state: Any, success: bool) -> None:
        """Close the record of the request.

        Args:
            state: The final Locus state of the run.
            success: Whether the run ended without errors.
        """
        self.log.finish(state.run_id, success, last_answer(state))
