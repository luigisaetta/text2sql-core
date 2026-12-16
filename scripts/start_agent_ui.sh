#!/usr/bin/env bash
# Start the SQL agent (Locus AgentServer, agent/) and the web UI (Next.js, ui/) together.
#
#   scripts/start_agent_ui.sh          development mode (UI reloads on changes)
#   scripts/start_agent_ui.sh prod     production build of the UI
#
# Reads config.toml and .env from the repository root, like the t2sql command.
# Ports: AGENT_PORT (default 8000) and UI_PORT (default 3000), both on 127.0.0.1 only.
# A new bearer key is created at every start and shared only by the two processes,
# unless LOCUS_SERVER_API_KEY is already set. Ctrl+C stops both.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

MODE="${1:-dev}"
AGENT_PORT="${AGENT_PORT:-8000}"
UI_PORT="${UI_PORT:-3000}"

fail() {
  echo "error: $1" >&2
  exit 1
}

[[ "$MODE" == "dev" || "$MODE" == "prod" ]] || fail "unknown mode '$MODE' (use dev or prod)"
command -v uv >/dev/null || fail "uv not found: see docs/setup.md"
command -v npm >/dev/null || fail "npm not found: install Node.js 20 or later"
[[ -f config.toml ]] || fail "config.toml not found in $ROOT"
[[ -f .env ]] || fail ".env not found in $ROOT: copy .env.example and fill it in (see docs/setup.md)"

echo "› Python environment (uv sync)"
# --inexact: keep the optional groups installed by hand (e.g. uv sync --group voice)
uv sync --quiet --inexact
if [[ ! -d ui/node_modules ]]; then
  echo "› UI dependencies (npm ci)"
  npm --prefix ui ci --no-audit --no-fund
fi

if [[ -z "${LOCUS_SERVER_API_KEY:-}" ]]; then
  LOCUS_SERVER_API_KEY="$(openssl rand -hex 24)"
fi
export LOCUS_SERVER_API_KEY
export AGENT_URL="http://127.0.0.1:$AGENT_PORT"

PIDS=()
stop() {
  trap - EXIT INT TERM
  echo
  echo "› Stopping"
  # ${PIDS[@]+...}: an empty array is "unbound" for set -u in the bash 3.2 of macOS
  for pid in ${PIDS[@]+"${PIDS[@]}"}; do
    kill "$pid" 2>/dev/null || true
  done
  wait 2>/dev/null || true
}
trap stop EXIT INT TERM

echo "› Agent server on $AGENT_URL"
uv run uvicorn --factory text2sql_agent.server:create_app --app-dir agent \
  --host 127.0.0.1 --port "$AGENT_PORT" --log-level warning &
PIDS+=($!)

# the index, the pools and the models are loaded at start: wait for /health
for _ in $(seq 1 90); do
  if curl -fs "$AGENT_URL/health" >/dev/null 2>&1; then
    break
  fi
  kill -0 "${PIDS[0]}" 2>/dev/null || fail "the agent server stopped: see the error above"
  sleep 1
done
curl -fs "$AGENT_URL/health" >/dev/null 2>&1 || fail "the agent server did not start in 90 s"

echo "› Web UI on http://127.0.0.1:$UI_PORT"
if [[ "$MODE" == "prod" ]]; then
  npm --prefix ui run build
  npm --prefix ui run start -- --hostname 127.0.0.1 --port "$UI_PORT" &
else
  npm --prefix ui run dev -- --hostname 127.0.0.1 --port "$UI_PORT" &
fi
PIDS+=($!)

# until Ctrl+C or until one of the two stops (no "wait -n" in the bash 3.2 of macOS)
while kill -0 "${PIDS[0]}" 2>/dev/null && kill -0 "${PIDS[1]}" 2>/dev/null; do
  sleep 1
done
