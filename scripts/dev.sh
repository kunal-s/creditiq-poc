#!/usr/bin/env bash
# Development launcher: starts the document-processing service, the engine service (reloading on
# changes), the case assistant service (skipped if services/copilot/.venv is missing) and the
# frontend, all in this terminal. Each log line is prefixed with its service's name, and each
# service's log is also written to workflow/logs/<service>.log (cleared on every start).
# Ctrl+C stops everything; if one service exits, the rest are stopped too.
# Before starting, it publishes the configuration on disk if it differs from the published version,
# and uses "record" model mode for the document service when an OpenAI key is available.
# Runs on the stock macOS bash 3.2. Respects the same environment variables as scripts/start.sh.
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"

export CREDITIQ_DATA_ROOT="${CREDITIQ_DATA_ROOT:-$ROOT_DIR/workflow/data}"
API_PORT="${API_PORT:-8010}"
export VITE_API_BASE_URL="${VITE_API_BASE_URL:-http://localhost:${API_PORT}}"
FRONTEND_PORT="${FRONTEND_PORT:-4173}"
export INGEST_PORT="${INGEST_PORT:-3102}"
export CREDITIQ_INGEST_URL="${CREDITIQ_INGEST_URL:-http://127.0.0.1:${INGEST_PORT}}"
export COPILOT_PORT="${COPILOT_PORT:-8020}"
export COPILOT_HOST_URL="${COPILOT_HOST_URL:-http://localhost:${API_PORT}}"
export VITE_COPILOT_URL="${VITE_COPILOT_URL:-http://localhost:${COPILOT_PORT}}"
export PYTHONUNBUFFERED=1
export FORCE_COLOR=1

LOG_DIR="$ROOT_DIR/workflow/logs"
mkdir -p "$LOG_DIR"
chmod 700 "$LOG_DIR"

# Model calls: see scripts/start.sh. The key comes from the environment, else .env.local, else
# workflow/private/openai.env. With a key, the document service defaults to "record" (calls the model
# once per new document, then replays the stored answer); without one, to "replay" (recordings only).
for KEY_FILE in "$ROOT_DIR/.env.local" "$ROOT_DIR/workflow/private/openai.env"; do
  if [ -z "${OPENAI_API_KEY:-}" ] && [ -f "$KEY_FILE" ]; then
    set -a; . "$KEY_FILE"; set +a
  fi
done
if [ -n "${OPENAI_API_KEY:-}" ]; then
  export INGEST_MODEL_MODE="${INGEST_MODEL_MODE:-record}"
else
  export INGEST_MODEL_MODE="${INGEST_MODEL_MODE:-replay}"
fi
export COPILOT_MODEL_MODE="${COPILOT_MODEL_MODE:-replay}"
case "$INGEST_MODEL_MODE/$COPILOT_MODEL_MODE" in
  record/*|live/*|*/record|*/live)
    if [ -z "${OPENAI_API_KEY:-}" ]; then
      echo "error: INGEST_MODEL_MODE=$INGEST_MODEL_MODE / COPILOT_MODEL_MODE=$COPILOT_MODEL_MODE needs OPENAI_API_KEY (set it, or give it a value in .env.local)." >&2
      exit 1
    fi
    export OPENAI_API_KEY
    ;;
esac

# Node >= 22 is required; fall back to nvm when the node on PATH is missing or older.
node_major() { node -p 'process.versions.node.split(".")[0]' 2>/dev/null || echo 0; }
if [ "$(node_major)" -lt 22 ]; then
  if [ -s "${NVM_DIR:-$HOME/.nvm}/nvm.sh" ]; then
    set +eu; . "${NVM_DIR:-$HOME/.nvm}/nvm.sh"; nvm use 22 >/dev/null; set -eu
  fi
  if [ "$(node_major)" -lt 22 ]; then
    echo "error: Node >= 22 not found (install it with nvm: nvm install 22)." >&2
    exit 1
  fi
fi

for need in .venv node_modules services/ingestion/.venv; do
  if [ ! -d "$need" ]; then
    echo "error: $need not found. See README.md, one-time setup." >&2
    exit 1
  fi
done
WITH_COPILOT=1
if [ ! -d services/copilot/.venv ]; then
  WITH_COPILOT=0
  echo "note: services/copilot/.venv not found; the case assistant will not start (see services/copilot/README.md)." >&2
fi

for port in "$INGEST_PORT" "$API_PORT" "$FRONTEND_PORT" $( [ "$WITH_COPILOT" = 1 ] && echo "$COPILOT_PORT" ); do
  if lsof -iTCP:"$port" -sTCP:LISTEN -t >/dev/null 2>&1; then
    echo "error: port $port is already in use (lsof -iTCP:$port -sTCP:LISTEN shows by what)." >&2
    exit 1
  fi
done

# The app runs the published configuration, not the files on disk, so publish the files whenever they
# differ (a new immutable version; publishing also re-runs every case's checks). Set
# PUBLISH_CONFIG=0 to skip this and run the version already published.
CONFIG_STATUS=0
CONFIG_DIFF="$(.venv/bin/python -m engine.cli config diff --data-root "$CREDITIQ_DATA_ROOT" --check 2>&1)" || CONFIG_STATUS=$?
if [ "$CONFIG_STATUS" = 3 ] && [ "${PUBLISH_CONFIG:-1}" = 1 ]; then
  AUTHOR="$(git config user.name 2>/dev/null || true)"
  AUTHOR="${AUTHOR:-$USER}"
  echo "Publishing the configuration on disk as $AUTHOR; it differs from the published version:"
  echo "$CONFIG_DIFF"
  if ! PUBLISH_OUT="$(.venv/bin/python -m engine.cli config publish --author "$AUTHOR" 2>&1)"; then
    echo "$PUBLISH_OUT" >&2
    echo "error: publishing the configuration failed (above). Fix it, or start with PUBLISH_CONFIG=0." >&2
    exit 1
  fi
  echo "Published version $(.venv/bin/python -m engine.cli config version 2>/dev/null | sed -n 's/.*"version": *"\([0-9a-f]\{12\}\).*/\1/p' | head -1); $(echo "$PUBLISH_OUT" | tail -1)"
  echo
elif [ "$CONFIG_STATUS" = 3 ]; then
  echo "WARNING: the configuration on disk is not the published one, and PUBLISH_CONFIG=0, so these changes will NOT apply:" >&2
  echo "$CONFIG_DIFF" >&2
elif [ "$CONFIG_STATUS" != 0 ]; then
  echo "$CONFIG_DIFF" >&2
  echo "error: could not compare the configuration on disk with the published one (above)." >&2
  exit 1
fi

# log <name> <ansi colour>: prefix each line for the terminal and copy it, uncoloured, to the log file.
log() {
  local file="$LOG_DIR/$1.log"
  : > "$file"
  awk -v p="$(printf '\033[%sm%-9s|\033[0m ' "$2" "$1")" -v f="$file" '
    BEGIN { esc = sprintf("%c", 27) }
    { print p $0; fflush(); line = $0; gsub(esc "\\[[0-9;]*[A-Za-z]", "", line); print line >> f; fflush(f) }'
}

PIDS=()
NAMES=()
cleanup() {
  trap - EXIT INT TERM
  set +u
  echo
  echo "Stopping services..."
  local i
  for i in "${!PIDS[@]}"; do
    pkill -TERM -P "${PIDS[$i]}" 2>/dev/null || true
    kill -TERM "${PIDS[$i]}" 2>/dev/null || true
  done
  for i in "${!PIDS[@]}"; do
    wait "${PIDS[$i]}" 2>/dev/null || true
  done
  echo "Stopped."
}
trap cleanup EXIT
trap 'exit 130' INT TERM

start() {
  local name=$1 colour=$2; shift 2
  ( "$@" ) > >(log "$name" "$colour") 2>&1 &
  PIDS+=($!)
  NAMES+=("$name")
}

wait_for() {
  local url=$1 name=$2
  for _ in $(seq 1 120); do
    if curl -sS -o /dev/null "$url" 2>/dev/null; then return 0; fi
    sleep 0.5
  done
  echo "error: $name did not become healthy at $url (see $LOG_DIR/$name.log)" >&2
  exit 1
}

run_ingest()   { cd services/ingestion && PYTHONPATH=. exec .venv/bin/python -m ingestion.cli serve; }
run_engine()   { exec .venv/bin/uvicorn engine.api:app --reload --reload-dir engine --reload-dir config --port "$API_PORT" --use-colors; }
run_copilot()  { cd services/copilot && PYTHONPATH=. exec .venv/bin/python -m copilot.cli serve; }
run_frontend() { exec node_modules/.bin/vite dev --port "$FRONTEND_PORT" --strictPort; }

start ingest 36 run_ingest
wait_for "http://127.0.0.1:${INGEST_PORT}/v1/health" ingest

start engine 35 run_engine
wait_for "http://localhost:${API_PORT}/api/health" engine

if [ "$WITH_COPILOT" = 1 ]; then
  start copilot 33 run_copilot
  wait_for "http://127.0.0.1:${COPILOT_PORT}/health" copilot
fi

start frontend 32 run_frontend
wait_for "http://localhost:${FRONTEND_PORT}" frontend

cat <<EOF

  All services are up (model mode: ingestion=$INGEST_MODEL_MODE, assistant=$COPILOT_MODEL_MODE).
    App               http://localhost:${FRONTEND_PORT}
    Engine            http://localhost:${API_PORT}/api/health
    Documents         http://127.0.0.1:${INGEST_PORT}/v1/health
$( [ "$WITH_COPILOT" = 1 ] && echo "    Assistant         http://127.0.0.1:${COPILOT_PORT}/health" || echo "    Assistant         not started" )
    Logs              $LOG_DIR/<service>.log
  Sign in with any user from config/roles.yaml and the password in its auth.demoPassword.
  Ctrl+C stops everything.

EOF

# Stop everything as soon as any one service exits.
while :; do
  for i in "${!PIDS[@]}"; do
    if ! kill -0 "${PIDS[$i]}" 2>/dev/null; then
      echo "error: ${NAMES[$i]} exited (see $LOG_DIR/${NAMES[$i]}.log)." >&2
      exit 1
    fi
  done
  sleep 1
done
