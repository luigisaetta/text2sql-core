"""
Author: L. Saetta
Date last modified: 2026-12-19
License: MIT
Description: An agent that reads the reports of t2sql eval and suggests what to improve.

It reads the JSON reports of a directory, the schema index (summaries, relations and the
vector search, never the data) and an optional hints file, then gives the actions in order
of priority: a short summary on screen and a detailed Markdown report.
"""
