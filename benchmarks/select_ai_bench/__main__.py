"""
Author: L. Saetta
Date last modified: 2026-12-21
License: MIT
Description: Entry point: python -m select_ai_bench (see scripts/select_ai_eval.sh).
"""

from __future__ import annotations

import sys

from .cli import main

sys.exit(main())
