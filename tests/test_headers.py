"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Every Python file must start with the standard header (see AGENTS.md).
"""

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
FILES = sorted(
    p
    for folder in ("src", "tests", "examples", "agent", "benchmarks", "mcp_server")
    for p in (ROOT / folder).rglob("*.py")
)
HEADER = re.compile(
    r'^"""\n'
    r"Author: L\. Saetta\n"
    r"Date last modified: \d{4}-\d{2}-\d{2}\n"
    r"License: MIT\n"
    r"Description: \S.*\n"
)


@pytest.mark.parametrize("path", FILES, ids=lambda p: str(p.relative_to(ROOT)))
def test_module_header(path):
    """The file starts with the standard header."""
    assert HEADER.match(path.read_text(encoding="utf-8")), f"Missing/invalid header: {path}"
