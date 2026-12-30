#!/usr/bin/env bash
set -Eeuo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BACKEND_DIR="$ROOT_DIR/backend"
WEB_DIR="$ROOT_DIR/web"

fail() {
  echo
  echo "ERROR: $1" >&2
  exit 1
}

port_in_use() {
  (echo > "/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1
}

version_ge() {
  [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -n1)" == "$2" ]]
}

echo "============================================="
echo " GST Credit Guardian - development setup"
echo "============================================="

command -v uv >/dev/null 2>&1 || fail "uv is not installed. Install it with: curl -LsSf https://astral.sh/uv/install.sh | sh  (then restart VS Code)."
command -v node >/dev/null 2>&1 || fail "Node.js is not installed. Install Node.js 20.9 or newer, then reopen VS Code."
command -v npm >/dev/null 2>&1 || fail "npm was not found. Install/reinstall Node.js (npm is normally included)."

NODE_VERSION="$(node -p 'process.versions.node')"
if ! version_ge "$NODE_VERSION" "20.9.0"; then
  fail "Node.js $NODE_VERSION detected. This project requires Node.js 20.9 or newer."
fi

for port in 3000 8000; do
  if port_in_use "$port"; then
    fail "Port $port is already in use. Stop the running app with Ctrl+C before reinstalling dependencies."
  fi
done

UV_VERSION="$(uv --version)"
echo "Found $UV_VERSION"
echo "Found Node.js $NODE_VERSION"

if [[ ! -f "$BACKEND_DIR/.env" ]]; then
  cp "$BACKEND_DIR/.env.example" "$BACKEND_DIR/.env"
  echo "Created backend/.env from backend/.env.example"
fi

echo
echo "[1/2] Installing backend Python dependencies..."
(
  cd "$BACKEND_DIR"
  uv sync --frozen
)

echo
echo "[2/2] Installing frontend Node dependencies..."
(
  cd "$WEB_DIR"
  npm ci
)

echo
echo "============================================="
echo " Setup completed successfully!"
echo "============================================="
echo "Next steps:"
echo "  1. Add your Gemini key to backend/.env (optional but recommended)."
echo "  2. Run: bash scripts/run.sh"
echo "  3. Open: http://localhost:3000"
echo
echo "Backend API docs: http://127.0.0.1:8000/docs"
