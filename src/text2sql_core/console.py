"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: Small helpers for console output: boxes, a bar and optional ANSI colors.
"""

from __future__ import annotations

import os
from typing import TextIO

# width of the boxes, borders included
BOX_WIDTH = 74

GREEN = "32"
RED = "31"
YELLOW = "33"
BOLD = "1"


def use_color(out: TextIO) -> bool:
    """Decide whether to color the output: only on a terminal, unless NO_COLOR is set.

    Args:
        out: The output stream.

    Returns:
        True to use ANSI colors.
    """
    return out.isatty() and not os.environ.get("NO_COLOR")


def paint(text: str, code: str, enabled: bool) -> str:
    """Color a text with an ANSI code.

    Args:
        text: The text.
        code: ANSI code, e.g. GREEN.
        enabled: False returns the text unchanged.

    Returns:
        The (colored) text.
    """
    return f"\033[{code}m{text}\033[0m" if enabled else text


def box(title: str, rows: list[tuple[str, str]], width: int = BOX_WIDTH) -> str:
    """Draw a box with a title and aligned label/value rows.

    Values too long for the box are shortened with "…" on the left (paths keep their end).

    Args:
        title: The title, on the top border.
        rows: (label, value) pairs; an empty label continues the previous row.
        width: Total width, borders included.

    Returns:
        The box, on several lines.
    """
    inner = width - 2
    label_width = max((len(label) for label, _ in rows), default=0)
    lines = ["╭─ " + title + " " + "─" * max(0, inner - len(title) - 3) + "╮"]
    for label, value in rows:
        room = inner - label_width - 6  # one blank before the right border
        if len(value) > room:
            value = "…" + value[-(room - 1) :]
        text = f"  {label:<{label_width}}   {value}"
        lines.append("│" + text.ljust(inner) + "│")
    lines.append("╰" + "─" * inner + "╯")
    return "\n".join(lines)


def bar(fraction: float, width: int = 20) -> str:
    """Draw a horizontal bar, e.g. for a percentage.

    Args:
        fraction: From 0 to 1.
        width: Number of characters.

    Returns:
        Full and empty blocks.
    """
    full = round(max(0.0, min(1.0, fraction)) * width)
    return "█" * full + "░" * (width - full)


def rule(title: str, width: int = BOX_WIDTH) -> str:
    """Draw a horizontal line with a title, to separate sections.

    Args:
        title: The title.
        width: Total width.

    Returns:
        The line.
    """
    return "── " + title + " " + "─" * max(0, width - len(title) - 4)
