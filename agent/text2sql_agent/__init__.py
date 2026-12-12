"""
Author: L. Saetta
Date last modified: 2026-12-12
License: MIT
Description: SQL agent served over HTTP: generates the SQL with text2sql-core, then runs it.

Built with the Locus SDK (Agent + AgentServer). Start it with scripts/start_agent_ui.sh,
or alone: uv run --group agent uvicorn text2sql_agent.server:app --app-dir agent
"""
