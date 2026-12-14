#!/usr/bin/env bash
# Starts the four processes the app needs: the document-processing service
# (services/ingestion), the Python engine service, the case assistant service
# (services/copilot), and the React frontend dev server. See README.md "Running the app" for the environment variables
# this respects. Ctrl+C stops all four.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export CREDITIQ_DATA_ROOT="${CREDITIQ_DATA_ROOT:-$ROOT_DIR/workflow/data}"
# A user-defined document type saved on a screen is also written to config/user_document_types.yaml (F-09.11). A copy
# of the app on another data root (a test copy) writes its own file there instead, never the repository's.
if [ "$CREDITIQ_DATA_ROOT" != "$ROOT_DIR/workflow/data" ]; then
  export CREDITIQ_USER_TYPES_FILE="${CREDITIQ_USER_TYPES_FILE:-$CREDITIQ_DATA_ROOT/user_document_types.yaml}"
fi
API_PORT="${API_PORT:-8010}"
export VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://localhost:${API_PORT}}"
FRONTEND_PORT="${FRONTEND_PORT:-4173}"
export INGEST_PORT="${INGEST_PORT:-3102}"
export CREDITIQ_INGEST_URL="${CREDITIQ_INGEST_URL:-http://127.0.0.1:${INGEST_PORT}}"
export COPILOT_PORT="${COPILOT_PORT:-8020}"
export COPILOT_HOST_URL="${COPILOT_HOST_URL:-http://localhost:${API_PORT}}"
export VITE_COPILOT_URL="${VITE_COPILOT_URL:-http://localhost:${COPILOT_PORT}}"

# Model calls: "replay" (the default) answers only from recordings, so a document nobody has run
# before has none and its model steps fail. "record" calls the model once, stores the answer, and
# replays it from then on; "live" calls without storing. Both need the key each configuration names
# (`api_key_env`: OPENAI_API_KEY for OpenAI, AZURE_OPENAI_API_KEY for Azure), taken from the
# environment, else .env.local, else workflow/private/openai.env or azure.env.
# The case assistant has its own switch, COPILOT_MODEL_MODE, with the same three values; in "replay"
# it can only repeat answers already recorded in its own store, so use "record" to try it by hand.
export INGEST_MODEL_MODE="${INGEST_MODEL_MODE:-record}"
export COPILOT_MODEL_MODE="${COPILOT_MODEL_MODE:-record}"
case "$INGEST_MODEL_MODE/$COPILOT_MODEL_MODE" in
  record/*|live/*|*/record|*/live)
    # The keys the three model configurations name (document processing, memo copilot, case assistant).
    KEY_NAMES="OPENAI_API_KEY"
    if [ -x "$ROOT_DIR/.venv/bin/python" ]; then
      KEY_NAMES="$("$ROOT_DIR/.venv/bin/python" - "$ROOT_DIR" <<'PY'
import sys
from pathlib import Path

import yaml

root = Path(sys.argv[1])
def name(path, *keys):
    data = yaml.safe_load((root / path).read_text(encoding="utf-8")) or {}
    for k in keys:
        data = (data or {}).get(k) or {}
    return data or None
names = {name("config/ingestion/llm.yaml", "api_key_env"), name("config/cam.yaml", "copilot", "api_key_env"),
         name("services/copilot/config/llm.yaml", "api_key_env")}
print(" ".join(sorted(n for n in names if isinstance(n, str))) or "OPENAI_API_KEY")
PY
)" || KEY_NAMES=""
      # Configuration that cannot be read still asks for a key: the one the files have always named.
      if [ -z "$KEY_NAMES" ]; then KEY_NAMES="OPENAI_API_KEY"; fi
    fi
    for KEY_NAME in $KEY_NAMES; do
      for KEY_FILE in "$ROOT_DIR/.env.local" "$ROOT_DIR/workflow/private/openai.env" "$ROOT_DIR/workflow/private/azure.env"; do
        if [ -z "${!KEY_NAME:-}" ] && [ -f "$KEY_FILE" ]; then
          # Only the key wanted is taken from the file; its value is never printed.
          KEY_VALUE="$(set -a; . "$KEY_FILE"; printf '%s' "${!KEY_NAME:-}")"
          if [ -n "$KEY_VALUE" ]; then export "$KEY_NAME=$KEY_VALUE"; fi
          unset KEY_VALUE
        fi
      done
      if [ -z "${!KEY_NAME:-}" ]; then
        echo "error: INGEST_MODEL_MODE=$INGEST_MODEL_MODE / COPILOT_MODEL_MODE=$COPILOT_MODEL_MODE needs $KEY_NAME (set it, or give it a value in .env.local or workflow/private/)." >&2
        exit 1
      fi
      export "$KEY_NAME"
    done
    ;;
esac

for need in .venv node_modules services/ingestion/.venv services/copilot/.venv; do
  if [ ! -d "$need" ]; then
    echo "error: $need not found. See README.md, one-time setup." >&2
    exit 1
  fi
done

# The app runs the published configuration, not the files on disk. Changed
# files not yet published mean new checks or settings silently do not apply.
if ! CONFIG_DIFF="$(.venv/bin/python -m engine.cli config diff --data-root "$CREDITIQ_DATA_ROOT" --check 2>&1)"; then
  {
    echo
    echo "WARNING: the configuration on disk is not the published one. The app will run the published one,"
    echo "so these changes will NOT apply:"
    echo "$CONFIG_DIFF"
    echo "Publish first (then start again):"
    echo "  CREDITIQ_DATA_ROOT=$CREDITIQ_DATA_ROOT .venv/bin/python -m engine.cli config publish --author <your name>"
    echo
  } >&2
fi

PIDS=()
cleanup() {
  for pid in "${PIDS[@]:-}"; do
    if [ -n "$pid" ] && kill -0 "$pid" 2>/dev/null; then
      kill "$pid" 2>/dev/null || true
      wait "$pid" 2>/dev/null || true
    fi
  done
}
trap cleanup EXIT INT TERM

wait_for() {
  local url=$1 name=$2
  for _ in $(seq 1 60); do
    if curl -sS -o /dev/null "$url" 2>/dev/null; then return 0; fi
    sleep 0.5
  done
  echo "error: $name did not become healthy at $url" >&2
  exit 1
}

echo "Starting document-processing service on http://127.0.0.1:${INGEST_PORT}"
# Model mode: see INGEST_MODEL_MODE above.
(cd services/ingestion && PYTHONPATH=. exec .venv/bin/python -m ingestion.cli serve) &
PIDS+=($!)
wait_for "http://127.0.0.1:${INGEST_PORT}/v1/health" "the document-processing service"

echo "Starting engine service on http://localhost:${API_PORT} (CREDITIQ_DATA_ROOT=${CREDITIQ_DATA_ROOT})"
.venv/bin/uvicorn engine.api:app --port "$API_PORT" &
PIDS+=($!)
wait_for "http://localhost:${API_PORT}/api/health" "the engine service"

echo "Starting case assistant service on http://127.0.0.1:${COPILOT_PORT} (model mode: ${COPILOT_MODEL_MODE})"
(cd services/copilot && PYTHONPATH=. exec .venv/bin/python -m copilot.cli serve) &
PIDS+=($!)
wait_for "http://127.0.0.1:${COPILOT_PORT}/health" "the case assistant service"

echo "All services are up."
echo "Starting frontend on http://localhost:${FRONTEND_PORT}"
echo "Sign in with any user from config/roles.yaml and the password in that file's auth.demoPassword."
echo

npm run dev -- --port "$FRONTEND_PORT" --strictPort
