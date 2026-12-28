"""
Author: L. Saetta
Date last modified: 2026-12-28
License: MIT
Description: Entry point: python -m text2sql_mcp runs the MCP server over stdio.
"""

import sys

from .server import main

sys.exit(main())
