"""
Author: L. Saetta
Date last modified: 2026-12-20
License: MIT
Description: The figures of the admin pages, computed from the saved requests.

Plain functions over the requests as JSON (see history.OracleHistory.load): the signals
and the problem score of each request, the overview by day, the problem requests and
the state of each table. The volume is that of the requests of a few weeks, so the
figures are computed in Python, not in SQL.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict
from typing import Any

from .signals import PROBLEM_SCORE, SIGNALS, problem_score, request_signals, tables_in_sql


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


def problem_requests(
    requests: list[dict[str, Any]], signal: str = "", min_score: int = PROBLEM_SCORE, text: str = ""
) -> list[dict[str, Any]]:
    """Select the problem requests, the worst first.

    Args:
        requests: The annotated requests.
        signal: Keep only the requests with this signal; empty = any.
        min_score: Keep only the requests with this score or more.
        text: Keep only the requests whose question contains it (any case); empty = all.

    Returns:
        The requests, by score then newest first.
    """
    selected = []
    for request in requests:
        if request["score"] < min_score:
            continue
        if signal and signal not in {item["code"] for item in request["signals"]}:
            continue
        if text and text.lower() not in request.get("question", "").lower():
            continue
        selected.append(request)
    selected.sort(key=lambda request: request["started_at"], reverse=True)
    selected.sort(key=lambda request: request["score"], reverse=True)
    return selected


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
