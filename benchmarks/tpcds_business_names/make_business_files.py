"""
Author: L. Saetta
Date last modified: 2026-12-27
License: MIT
Description: Write the TPC-DS batteries and hints with the business names, from the TPC-DS ones.

The tables are renamed with rename_tables; the columns with column_names.json. The TPC-DS
column names are unique in the whole schema (each has the prefix of its table), so one
global mapping rewrites any query. The business files are the reference: what is already
in them (cases, questions and hints edited by hand) is kept, only new TPC-DS cases and
hints are added.

    PYTHONPATH=benchmarks uv run python -m tpcds_business_names.make_business_files
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from .rename_tables import BUSINESS_NAMES

HERE = Path(__file__).resolve().parent
EXAMPLES = HERE.parent.parent / "examples"
COLUMN_FILE = HERE / "column_names.json"
NOTE = " Same cases with the tables and the columns renamed to business names."


def load_columns() -> dict[str, str]:
    """Return the mapping TPC-DS column -> business column (empty if not renamed).

    Returns:
        One dict for all the tables: the TPC-DS column names do not collide.

    Raises:
        ValueError: If a TPC-DS column name appears in two tables.
    """
    names: dict[str, str] = {}
    if COLUMN_FILE.exists():
        for columns in json.loads(COLUMN_FILE.read_text()).values():
            for old, new in columns.items():
                if old in names:
                    raise ValueError(f"{old} is not unique")
                names[old] = new
    return names


COLUMNS = load_columns()
# Tables only when qualified (TPCDS.STORE), so that words like "store" in hints stay.
TABLE_PATTERN = re.compile(r"\bTPCDS\.(" + "|".join(BUSINESS_NAMES) + r")\b", re.I)
COLUMN_PATTERN = re.compile(
    r"\b(" + "|".join(sorted(COLUMNS, key=len, reverse=True)) + r")\b", re.I
)


def rename_text(text: str) -> str:
    """Replace every TPC-DS table or column name in a text with the business name.

    Args:
        text: A query or a hint.

    Returns:
        The text with the new names; *_SK patterns in hints become *_KEY.
    """
    renamed = TABLE_PATTERN.sub(lambda m: "TPCDS." + BUSINESS_NAMES[m.group(1).upper()], text)
    if COLUMNS:
        renamed = COLUMN_PATTERN.sub(lambda m: COLUMNS[m.group(1).upper()], renamed)
    return re.sub(r"\*_(DATE|TIME)_SK\b", r"*_\1_KEY", renamed)


def write(path: Path, data: dict) -> None:
    """Write a JSON file in the format of the examples.

    Args:
        path: The target file.
        data: The battery or the hints.
    """
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    print("wrote", path.name)


def business_battery(source: dict, current: dict | None) -> dict:
    """Merge a TPC-DS battery into its business version.

    The business battery is the reference: its cases and its description, edited by hand
    for the business names, are kept. Only the TPC-DS cases it does not have are added,
    with the SQL rewritten.

    Args:
        source: The TPC-DS battery.
        current: The business battery, or None if it does not exist yet.

    Returns:
        The business battery.
    """
    if current is None:
        current = {**source, "description": source["description"] + NOTE, "cases": []}
    ids = {case["id"] for case in current["cases"]}
    added = [
        {**case, "sql": rename_text(case["sql"])}
        for case in source["cases"]
        if case["id"] not in ids
    ]
    return {**current, "cases": current["cases"] + added}


def read_json(path: Path) -> dict | None:
    """Read a JSON file.

    Args:
        path: The file.

    Returns:
        Its content, or None if the file does not exist.
    """
    return json.loads(path.read_text()) if path.exists() else None


def main() -> None:
    """Add the new TPC-DS cases and hints to the business batteries and hints."""
    for name in ["sql_cases_tpcds.json", "sql_cases_tpcds_ita.json"]:
        target = EXAMPLES / name.replace("tpcds", "tpcds_biz")
        write(target, business_battery(read_json(EXAMPLES / name), read_json(target)))
    hints = read_json(EXAMPLES / "hints_tpcds.json")
    renamed = {
        BUSINESS_NAMES[table]: {"description": rename_text(hint["description"])}
        for table, hint in hints.items()
    }
    target = EXAMPLES / "hints_tpcds_biz.json"
    # The business hints edited by hand are kept (CALENDAR names the time periods).
    write(target, renamed | (read_json(target) or {}))


if __name__ == "__main__":
    main()
