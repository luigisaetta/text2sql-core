"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Check the chart the agent asks for against the rows of an executed query.

The agent LLM never sends data for a chart: it names an executed query and its columns.
The UI draws the chart from all the rows of that query (GET /queries/{query_id}), so
the figures on the chart are the figures of the database. A wrong request is a
ValueError that the LLM reads and can fix.
"""

from __future__ import annotations

from typing import Any

from .results import QueryCache, QueryRows

CHART_TYPES = ("bar", "stacked_bar", "line", "area", "scatter", "donut")
# More series than this cannot be told apart by color (8 categorical hues; 3 for points).
MAX_SERIES = 8
MAX_SCATTER_SERIES = 3
# Above this number of bars the chart is unreadable: aggregate or keep the top ones.
MAX_BARS = 50
# A donut is read only with a few slices: above this, bars compare the parts better.
MAX_SLICES = 6


def find_column(columns: list[str], name: str) -> str:
    """Return the column with a name, ignoring case and spaces.

    Args:
        columns: The columns of the result.
        name: The name given by the LLM.

    Returns:
        The column as it is in the result.

    Raises:
        ValueError: If there is no such column (the message lists the columns).
    """
    wanted = name.strip().upper()
    for column in columns:
        if column.upper() == wanted:
            return column
    raise ValueError(f"no column {name!r}; the columns are: {', '.join(columns)}")


def is_numeric(result: QueryRows, column: str) -> bool:
    """Tell whether a column has numbers only (empty values allowed) and at least one.

    Args:
        result: The rows of the query.
        column: A column of the result.

    Returns:
        True if every value that is not null is an int or a float.
    """
    index = result.columns.index(column)
    values = [row[index] for row in result.rows if row[index] is not None]
    numbers = [v for v in values if isinstance(v, int | float) and not isinstance(v, bool)]
    return bool(values) and len(numbers) == len(values)


def check_unique_points(result: QueryRows, x: str, series: str | None) -> None:
    """Check that each x (or each x and series pair) appears in one row only.

    Args:
        result: The rows of the query.
        x: The column of the horizontal axis.
        series: The column of the series, if any.

    Raises:
        ValueError: If a point repeats: the rows have a dimension the chart ignores.
    """
    x_index = result.columns.index(x)
    s_index = result.columns.index(series) if series else None
    seen = set()
    for row in result.rows:
        key = (row[x_index], row[s_index] if s_index is not None else None)
        if key in seen:
            hint = "aggregate the rows" if series else "add a series column or aggregate the rows"
            raise ValueError(f"the value {key[0]!r} of {x} appears in more than one row: {hint}")
        seen.add(key)


def series_count(result: QueryRows, y: list[str], series: str | None) -> int:
    """Count the series of the chart.

    Args:
        result: The rows of the query.
        y: The numeric columns.
        series: The column whose values are the series, if any.

    Returns:
        The number of distinct values of series, or the number of y columns.
    """
    if series is None:
        return len(y)
    index = result.columns.index(series)
    return len({row[index] for row in result.rows})


def chart_payload(
    cache: QueryCache,
    query_id: str,
    chart: str,
    x: str,
    y: str,
    series: str = "",
    title: str = "",
) -> dict[str, Any]:
    """Check a chart request against the rows of an executed query.

    Args:
        cache: The stored queries with their rows.
        query_id: A query already run with execute_sql.
        chart: One of CHART_TYPES.
        x: The column of the horizontal axis.
        y: Comma-separated numeric columns to plot.
        series: A column whose values become the series; then y has one column.
        title: The title of the chart.

    Returns:
        The chart for the UI: query_id, chart, x, y (a list), series, title, the number
        of points and whether the rows were cut at the row limit.

    Raises:
        ValueError: If the query was not executed or the chart does not fit its rows.
    """
    stored = cache.get(query_id)
    if stored is None or stored.result is None:
        raise ValueError(f"unknown or not executed query_id {query_id!r}: call execute_sql first")
    result = stored.result
    chart = chart.strip().lower()
    if chart not in CHART_TYPES:
        raise ValueError(f"chart must be one of: {', '.join(CHART_TYPES)}")
    if not result.rows:
        raise ValueError("the query returned no rows: there is nothing to draw")

    x_column = find_column(result.columns, x)
    y_columns = [find_column(result.columns, name) for name in y.split(",") if name.strip()]
    series_column = find_column(result.columns, series) if series.strip() else None
    check_columns(result, chart, x_column, y_columns, series_column)

    return {
        "query_id": query_id,
        "chart": chart,
        "x": x_column,
        "y": y_columns,
        "series": series_column,
        "title": title.strip(),
        "points": len(result.rows),
        "truncated": result.truncated,
    }


def check_columns(result: QueryRows, chart: str, x: str, y: list[str], series: str | None) -> None:
    """Check that the columns make a readable chart of this type.

    Args:
        result: The rows of the query.
        chart: The chart type.
        x: The column of the horizontal axis.
        y: The numeric columns.
        series: The column of the series, if any.

    Raises:
        ValueError: With what to change, for the LLM.
    """
    if not y:
        raise ValueError("y needs at least one numeric column")
    for column in y:
        if not is_numeric(result, column):
            raise ValueError(f"{column} is not numeric: y takes numeric columns only")
    if series and len(y) > 1:
        raise ValueError("with a series column, y takes one column")
    if chart == "scatter" and not is_numeric(result, x):
        raise ValueError("a scatter chart needs a numeric x column")

    limit = MAX_SCATTER_SERIES if chart == "scatter" else MAX_SERIES
    count = series_count(result, y, series)
    if count > limit:
        raise ValueError(f"{count} series: at most {limit}; filter the rows or plot fewer columns")
    if chart != "scatter":
        check_unique_points(result, x, series)
    if chart in ("bar", "stacked_bar"):
        bars = len({row[result.columns.index(x)] for row in result.rows})
        if bars > MAX_BARS:
            raise ValueError(f"{bars} bars: at most {MAX_BARS}; aggregate or keep the top ones")
    if chart == "donut":
        check_donut(result, y, series)


def check_donut(result: QueryRows, y: list[str], series: str | None) -> None:
    """Check that the rows are the parts of one whole: few, positive, one measure.

    Args:
        result: The rows of the query (one row per slice; x names the slice).
        y: The numeric columns: exactly one.
        series: Must be None.

    Raises:
        ValueError: With the chart to use instead.
    """
    if series or len(y) > 1:
        raise ValueError("a donut has one measure and no series: use bar or stacked_bar")
    if len(result.rows) > MAX_SLICES:
        raise ValueError(
            f"{len(result.rows)} slices: a donut has at most {MAX_SLICES}; use bar instead"
        )
    index = result.columns.index(y[0])
    if any(row[index] is None or row[index] <= 0 for row in result.rows):
        raise ValueError(
            f"a donut needs positive values of {y[0]} (parts of a whole): use bar instead"
        )
