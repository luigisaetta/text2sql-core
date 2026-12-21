#!/usr/bin/env bash
# Compare Select AI with text2sql-core on the same SQL test batteries.
# Run from the repository root (config.toml and .env are read from there), e.g.:
#   scripts/select_ai_eval.sh profile
#   scripts/select_ai_eval.sh ask "Total sales by year"
#   scripts/select_ai_eval.sh eval examples/sql_cases_tpcds_biz.json --report
set -euo pipefail
PYTHONPATH=benchmarks exec uv run python -m select_ai_bench "$@"
