#!/usr/bin/env bash
# Starts the processes the app needs: the document-processing service (services/ingestion), the Python engine
# service, the case assistant (services/assistant, an API only) and the React frontend dev server. See README.md
# "Running the app" for the environment variables this respects. Ctrl+C stops them all.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export CREDITIQ_DATA_ROOT="${CREDITIQ_DATA_ROOT:-$ROOT_DIR/workflow/data}"
API_PORT="${API_PORT:-8010}"
export VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://localhost:${API_PORT}}"
FRONTEND_PORT="${FRONTEND_PORT:-4173}"
export INGEST_PORT="${INGEST_PORT:-3102}"
export CREDITIQ_INGEST_URL="${CREDITIQ_INGEST_URL:-http://127.0.0.1:${INGEST_PORT}}"
export ASSISTANT_PORT="${ASSISTANT_PORT:-8020}"
export CREDITIQ_ASSISTANT_URL="${CREDITIQ_ASSISTANT_URL:-http://127.0.0.1:${ASSISTANT_PORT}}"
export ASSISTANT_ENGINE_URL="${ASSISTANT_ENGINE_URL:-http://127.0.0.1:${API_PORT}}"
# The screens call the case assistant from the browser (the Copilot panel): its address for the screens, and the
# screens' own address for the assistant to accept (both host spellings: a browser treats them as different).
export VITE_ASSISTANT_URL="${VITE_ASSISTANT_URL:-http://localhost:${ASSISTANT_PORT}}"
export ASSISTANT_CORS_ORIGINS="${ASSISTANT_CORS_ORIGINS:-http://localhost:${FRONTEND_PORT},http://127.0.0.1:${FRONTEND_PORT},http://localhost:5173,http://127.0.0.1:5173}"
# The case assistant's model calls, as for document reading: "record" (the default here) answers a question asked
# before from its recording and asks the model about a new one, keeping the answer; "live" always asks and keeps
# nothing; "replay" only repeats recorded answers, so every new question fails. "record" and "live" call the model
# named in services/assistant/config/llm.yaml and need the key it names.
export ASSISTANT_MODEL_MODE="${ASSISTANT_MODEL_MODE:-record}"

# Model calls: "replay" (the default) answers only from recordings, so a document nobody has run
# before has none and its model steps fail. "record" calls the model once, stores the answer, and
# replays it from then on; "live" calls without storing. Both need the key each configuration names
# (`api_key_env`: OPENAI_API_KEY for OpenAI, AZURE_OPENAI_API_KEY for Azure), taken from the
# environment, else .env.local, else workflow/private/openai.env or azure.env.
export INGEST_MODEL_MODE="${INGEST_MODEL_MODE:-record}"
case "$INGEST_MODEL_MODE" in
  record|live)
    # The keys the model configurations name (document processing, memo copilot).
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
names = {name("config/ingestion/llm.yaml", "api_key_env"), name("config/cam.yaml", "copilot", "api_key_env")}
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
        echo "error: INGEST_MODEL_MODE=$INGEST_MODEL_MODE needs $KEY_NAME (set it, or give it a value in .env.local or workflow/private/)." >&2
        exit 1
      fi
      export "$KEY_NAME"
    done
    ;;
esac

for need in .venv node_modules services/ingestion/.venv; do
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

ASSISTANT_OK=1
if [ ! -d services/assistant/.venv ]; then
  echo "warning: services/assistant/.venv not found, so the case assistant is not started (README.md, one-time setup)." >&2
  ASSISTANT_OK=0
fi
case "$ASSISTANT_MODEL_MODE" in
  record|live)
    if [ "$ASSISTANT_OK" = 1 ]; then
      ASSISTANT_KEY="$(sed -n 's/^api_key_env:[[:space:]]*\([A-Z0-9_]*\).*/\1/p' services/assistant/config/llm.yaml | head -n 1)"
      ASSISTANT_KEY="${ASSISTANT_KEY:-AZURE_OPENAI_API_KEY}"
      for KEY_FILE in "$ROOT_DIR/.env.local" "$ROOT_DIR/workflow/private/azure.env" "$ROOT_DIR/workflow/private/openai.env"; do
        if [ -z "${!ASSISTANT_KEY:-}" ] && [ -f "$KEY_FILE" ]; then
          # Only the key wanted is taken from the file; its value is never printed.
          KEY_VALUE="$(set -a; . "$KEY_FILE"; printf '%s' "${!ASSISTANT_KEY:-}")"
          if [ -n "$KEY_VALUE" ]; then export "$ASSISTANT_KEY=$KEY_VALUE"; fi
          unset KEY_VALUE
        fi
      done
      if [ -z "${!ASSISTANT_KEY:-}" ]; then
        echo "warning: ASSISTANT_MODEL_MODE=$ASSISTANT_MODEL_MODE needs $ASSISTANT_KEY; the case assistant will answer only recorded questions." >&2
      else
        export "$ASSISTANT_KEY"
      fi
    fi
    ;;
esac
if [ "$ASSISTANT_OK" = 1 ]; then
  echo "Starting the case assistant on ${CREDITIQ_ASSISTANT_URL} (model calls: ${ASSISTANT_MODEL_MODE})"
  if [ "$ASSISTANT_MODEL_MODE" = replay ]; then
    echo "note: ASSISTANT_MODEL_MODE=replay answers only questions recorded before; a new question fails. Leave it unset to answer new ones." >&2
  fi
  (cd services/assistant && PYTHONPATH=. exec .venv/bin/python -m assistant.cli serve) &
  PIDS+=($!)
  wait_for "${CREDITIQ_ASSISTANT_URL}/health" "the case assistant"
fi

echo "All services are up."
echo "Starting frontend on http://localhost:${FRONTEND_PORT}"
echo "Sign in with any user from config/roles.yaml and the password in that file's auth.demoPassword."
echo

npm run dev -- --port "$FRONTEND_PORT" --strictPort
