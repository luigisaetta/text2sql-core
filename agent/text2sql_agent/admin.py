"""
Author: L. Saetta
Date last modified: 2026-12-26
License: MIT
Description: The figures of the console pages, computed from the requests of the agent.

Plain functions over the requests as JSON, the same record whether it comes from the
store DB (history.OracleHistory.load) or from the memory of the server
(activity.ActivityLog.requests): which requests to show, their signals and problem
score, the overview by day, the list of requests and the state of each table. The
volume is that of the requests of a few weeks, so the figures are computed in Python,
not in SQL.
"""

from __future__ import annotations

import datetime as dt
from collections import Counter
from dataclasses import asdict
from typing import Any

from .signals import PROBLEM_SCORE, SIGNALS, problem_score, request_signals, tables_in_sql


def started_since(requests: list[dict[str, Any]], days: int, now: dt.datetime) -> list[dict]:
    """Keep the requests started in the last days.

    Args:
        requests: The requests as JSON, with started_at as an ISO time.
        days: How many days back.
        now: The current time, with its time zone.

    Returns:
        The requests started after now minus the days, in the same order.
    """
    start = now - dt.timedelta(days=days)
    return [r for r in requests if dt.datetime.fromisoformat(r["started_at"]) >= start]


def add_recent(saved: list[dict[str, Any]], recent: list[dict[str, Any]]) -> list[dict]:
    """Put before the saved requests the recent ones that are not saved yet.

    A request is saved when it finishes, by a background thread: the ones still running,
    or just finished, are only in memory.

    Args:
        saved: The requests read from the store DB, the newest first.
        recent: The requests in memory, the newest first.

    Returns:
        The recent requests missing from the saved ones, then the saved ones.
    """
    saved_ids = {request["id"] for request in saved}
    return [request for request in recent if request["id"] not in saved_ids] + saved


def annotate(requests: list[dict[str, Any]], low_similarity: float | None) -> None:
    """Add to each request its signals, its problem score and whether it is a problem.

    Args:
        requests: The requests as JSON; changed in place.
        low_similarity: The threshold of a weak search; None = no check.
    """
    for request in requests:
        signals = request_signals(request, low_similarity)
        request["signals"] = [asdict(signal) for signal in signals]
        request["score"] = problem_score(signals)
        request["problem"] = request["score"] >= PROBLEM_SCORE


def total_tokens(request: dict[str, Any]) -> int:
    """Return all the tokens of a request: agent LLM and text2sql-core.

    Args:
        request: An annotated request.

    Returns:
        Input plus output tokens.
    """
    total = 0
    for key in ("agent_tokens", "sql_tokens"):
        tokens = request.get(key) or {}
        total += tokens.get("input_tokens", 0) + tokens.get("output_tokens", 0)
    return total


def share(part: int, whole: int) -> float:
    """Return a part as a percentage of a whole.

    Args:
        part: The part.
        whole: The whole.

    Returns:
        The percentage with one decimal; 0 if the whole is 0.
    """
    return round(100.0 * part / whole, 1) if whole else 0.0


def overview(requests: list[dict[str, Any]]) -> dict[str, Any]:
    """Sum up annotated requests: totals, signals and one row per day.

    Args:
        requests: The annotated requests.

    Returns:
        totals (counts, rates, averages), signals (code, text, count) and by_day (day,
        requests, problems, thumbs_down), the oldest day first.
    """
    count = len(requests)
    problems = sum(1 for request in requests if request["problem"])
    signal_counts = Counter(signal["code"] for request in requests for signal in request["signals"])
    elapsed = [request["elapsed_s"] for request in requests if request.get("elapsed_s")]
    totals = {
        "requests": count,
        "problems": problems,
        "problem_pct": share(problems, count),
        "thumbs_up": sum(1 for request in requests if request.get("feedback") == 1),
        "thumbs_down": signal_counts["thumbs_down"],
        "queries": sum(len(request.get("queries") or []) for request in requests),
        "avg_tokens": round(sum(total_tokens(r) for r in requests) / count) if count else 0,
        "avg_elapsed_s": round(sum(elapsed) / len(elapsed), 1) if elapsed else 0.0,
        "running": sum(1 for request in requests if request.get("status") == "running"),
    }
    signals = [
        {"code": code, "text": text, "weight": weight, "count": signal_counts[code]}
        for code, (weight, text) in SIGNALS.items()
    ]
    return {"totals": totals, "signals": signals, "by_day": by_day(requests)}


def by_day(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Count the requests, the problems and the thumbs down of each day.

    Args:
        requests: The annotated requests.

    Returns:
        One row per day with requests, the oldest first.
    """
    days: dict[str, dict[str, Any]] = {}
    for request in requests:
        day = request["started_at"][:10]
        row = days.setdefault(day, {"day": day, "requests": 0, "problems": 0, "thumbs_down": 0})
        row["requests"] += 1
        row["problems"] += int(request["problem"])
        row["thumbs_down"] += int(request.get("feedback") == -1)
    return [days[day] for day in sorted(days)]


def select_requests(
    requests: list[dict[str, Any]],
    signal: str = "",
    min_score: int = 0,
    text: str = "",
    worst_first: bool = False,
) -> list[dict[str, Any]]:
    """Select the requests to list, the newest or the worst first.

    Args:
        requests: The annotated requests.
        signal: Keep only the requests with this signal; empty = any.
        min_score: Keep only the requests with this score or more; 0 = all,
            PROBLEM_SCORE = the problem requests.
        text: Keep only the requests whose question, or the question of one of their
            queries, contains it (any case); empty = all.
        worst_first: Order by score, then newest first; otherwise only newest first.

    Returns:
        The selected requests.
    """
    selected = []
    for request in requests:
        if request["score"] < min_score:
            continue
        if signal and signal not in {item["code"] for item in request["signals"]}:
            continue
        if text and not mentions(request, text):
            continue
        selected.append(request)
    selected.sort(key=lambda request: request["started_at"], reverse=True)
    if worst_first:
        selected.sort(key=lambda request: request["score"], reverse=True)
    return selected


def mentions(request: dict[str, Any], text: str) -> bool:
    """Tell whether the questions of a request contain a text.

    Args:
        request: A request as JSON.
        text: The text to look for, in any case.

    Returns:
        True if the question of the user, or the question of one of its queries,
        contains the text.
    """
    questions = [request.get("question", "")]
    questions += [query.get("question", "") for query in request.get("queries") or []]
    return any(text.lower() in question.lower() for question in questions)


def table_stats(requests: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Count, for each table, how it was found and used and how often it was in problems.

    Args:
        requests: The annotated requests.

    Returns:
        One row per table: in_prompt (queries with the table in the prompt), used (queries
        whose SQL names it), in_problems and thumbs_down (requests), problem_pct; the
        tables most often in problems first.
    """
    rows: dict[str, dict[str, Any]] = {}
    for request in requests:
        tables_of_request = set()
        for query in request.get("queries") or []:
            tables = query.get("tables") or []
            used = set(tables_in_sql(query.get("sql"), tables))
            for name in tables:
                row = rows.setdefault(name, new_table_row(name))
                row["in_prompt"] += 1
                row["used"] += int(name in used)
                tables_of_request.add(name)
        for name in tables_of_request:
            rows[name]["requests"] += 1
            rows[name]["in_problems"] += int(request["problem"])
            rows[name]["thumbs_down"] += int(request.get("feedback") == -1)
    for row in rows.values():
        row["problem_pct"] = share(row["in_problems"], row["requests"])
        row["used_pct"] = share(row["used"], row["in_prompt"])
    return sorted(
        rows.values(), key=lambda row: (-row["in_problems"], -row["requests"], row["name"])
    )


def new_table_row(name: str) -> dict[str, Any]:
    """Return the empty counters of a table.

    Args:
        name: The table name.

    Returns:
        The row with all the counters at zero.
    """
    return {
        "name": name,
        "requests": 0,
        "in_prompt": 0,
        "used": 0,
        "in_problems": 0,
        "thumbs_down": 0,
    }
