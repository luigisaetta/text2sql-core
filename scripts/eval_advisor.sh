#!/usr/bin/env bash
# Analyse the reports of t2sql eval and suggest the actions to improve them.
# Run from the repository root (config.toml and .env are read from there), e.g.:
#   scripts/eval_advisor.sh eval-reports --last 2 --lang it --hints examples/hints.json
set -euo pipefail
PYTHONPATH=agent exec uv run python -m eval_advisor "$@"
