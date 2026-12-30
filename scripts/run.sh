#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
WEB_DIR="$ROOT_DIR/web"
BACKEND_PID=""
FRONTEND_PID=""

port_in_use() {
  (echo > "/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1
}

cleanup() {
  local exit_code=$?
  trap - INT TERM EXIT
  echo
  echo "Stopping ITC Patrol services..."
  for pid in "$BACKEND_PID" "$FRONTEND_PID"; do
    if [[ -n "$pid" ]] && kill -0 "$pid" 2>/dev/null; then
      pkill -TERM -P "$pid" 2>/dev/null || true
      kill -TERM "$pid" 2>/dev/null || true
    fi
  done
  [[ -z "$BACKEND_PID" ]] || wait "$BACKEND_PID" 2>/dev/null || true
  [[ -z "$FRONTEND_PID" ]] || wait "$FRONTEND_PID" 2>/dev/null || true
  exit "$exit_code"
}

[[ -x "$BACKEND_DIR/.venv/bin/python" ]] || {
  echo "Backend environment not found. Run: bash scripts/setup.sh" >&2
  exit 1
}
[[ -d "$WEB_DIR/node_modules" ]] || {
  echo "Frontend dependencies not found. Run: bash scripts/setup.sh" >&2
  exit 1
}

if [[ ! -f "$BACKEND_DIR/.env" ]]; then
  cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
  echo "Created backend/.env. Add a Gemini key there for AI invoice reading."
fi

for port in 3000 8000; do
  if port_in_use "$port"; then
    echo "ERROR: Port $port is already in use. Stop the existing service before running this app." >&2
    exit 1
  fi
done

trap cleanup INT TERM EXIT

echo "Starting GST Credit Guardian..."
echo "Backend: http://127.0.0.1:8000"
echo "API docs: http://127.0.0.1:8000/docs"
echo "Frontend: http://localhost:3000"
echo "Press Ctrl+C to stop both servers."
echo

(
  cd "$BACKEND_DIR"
  uv run --frozen uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
) &
BACKEND_PID=$!

(
  cd "$WEB_DIR"
  npm run dev -- --hostname 127.0.0.1
) &
FRONTEND_PID=$!

wait -n "$BACKEND_PID" "$FRONTEND_PID"
