"""
Author: L. Saetta
Date last modified: 2026-12-20
License: MIT
Description: The signals of a problem in a request of the agent, and its problem score.

A request has no expected SQL, so nothing says for sure that its answer is wrong: the
signals are clues (the feedback of the user, errors, corrections, empty results, a weak
search). Each has a weight; the problem score is their sum. The admin pages sort the
requests by score and show the signals as the reasons.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

# code -> (weight, text shown in the admin pages)
SIGNALS = {
    "thumbs_down": (5, "the user gave a thumbs down"),
    "run_error": (5, "the agent run ended with an error"),
    "invalid_sql": (4, "no valid SQL after all the attempts"),
    "execute_error": (4, "a query failed or timed out in execution"),
    "tool_error": (3, "a tool call failed"),
    "no_rows": (2, "a query returned no rows"),
    "requeried": (2, "the agent generated more than one query"),
    "low_similarity": (2, "weak search: the best table has a low similarity"),
    "corrected": (1, "the SQL was corrected after an EXPLAIN PLAN error"),
    "unused_tables": (1, "tables in the prompt not used by the SQL"),
}
# a request with this score or more counts as a problem
PROBLEM_SCORE = 2
# tools whose errors already have their own signal
TOOLS_WITH_SIGNAL = ("generate_sql", "execute_sql")


@dataclass(frozen=True)
class Signal:
    """One clue of a problem in a request."""

    code: str
    weight: int
    text: str


def make_signal(code: str) -> Signal:
    """Build a signal from its code.

    Args:
        code: A key of SIGNALS.

    Returns:
        The signal with its weight and text.
    """
    weight, text = SIGNALS[code]
    return Signal(code, weight, text)


def tables_in_sql(sql: str | None, tables: list[str]) -> list[str]:
    """Return the tables of a list whose name appears in a query.

    Args:
        sql: The query.
        tables: Table names (the tables of the prompt).

    Returns:
        The names found as whole words, in the order of the list.
    """
    if not sql:
        return []
    return [name for name in tables if re.search(rf"\b{re.escape(name)}\b", sql, re.IGNORECASE)]


def request_signals(request: dict[str, Any], low_similarity: float | None) -> list[Signal]:
    """Find the signals of a problem in a request.

    Args:
        request: The request as JSON (see activity.RequestRecord.as_dict), with feedback.
        low_similarity: Below this best score a query has a weak search; None = no check
            (the scores are not similarities, e.g. with text_search).

    Returns:
        The signals found, heaviest first.
    """
    queries = request.get("queries") or []
    codes = []
    if request.get("feedback") == -1:
        codes.append("thumbs_down")
    if request.get("status") == "error":
        codes.append("run_error")
    if any(not query.get("valid") for query in queries):
        codes.append("invalid_sql")
    if any(query.get("execute_error") for query in queries):
        codes.append("execute_error")
    tool_errors = request.get("tool_errors") or []
    if any(not error.startswith(TOOLS_WITH_SIGNAL) for error in tool_errors):
        codes.append("tool_error")
    if any(query.get("executed") and query.get("row_count") == 0 for query in queries):
        codes.append("no_rows")
    if len(queries) > 1:
        codes.append("requeried")
    if low_similarity is not None and any(
        is_weak_search(query, low_similarity) for query in queries
    ):
        codes.append("low_similarity")
    if any(query.get("valid") and query.get("attempts", 0) > 1 for query in queries):
        codes.append("corrected")
    if any(has_unused_tables(query) for query in queries):
        codes.append("unused_tables")
    signals = [make_signal(code) for code in codes]
    return sorted(signals, key=lambda signal: -signal.weight)


def is_weak_search(query: dict[str, Any], low_similarity: float) -> bool:
    """Tell whether the best table found for a query has a low search score.

    Args:
        query: A query of a request (see activity.QueryRecord).
        low_similarity: The threshold.

    Returns:
        True if the query has a search score below the threshold.
    """
    score = query.get("search_score")
    return score is not None and score < low_similarity


def has_unused_tables(query: dict[str, Any]) -> bool:
    """Tell whether a valid query leaves out some tables of its prompt.

    Args:
        query: A query of a request.

    Returns:
        True if the SQL does not name at least one table of the prompt.
    """
    tables = query.get("tables") or []
    if not query.get("valid") or not tables:
        return False
    return len(tables_in_sql(query.get("sql"), tables)) < len(tables)


def problem_score(signals: list[Signal]) -> int:
    """Return the problem score of a request.

    Args:
        signals: The signals of the request.

    Returns:
        The sum of their weights.
    """
    return sum(signal.weight for signal in signals)
