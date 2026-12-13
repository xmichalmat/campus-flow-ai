#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT_DIR"

PYTHON_BIN="${PYTHON_BIN:-}"
if [[ -z "$PYTHON_BIN" ]]; then
  if command -v python3.12 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3.12)"
  elif command -v python3.11 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3.11)"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  else
    echo "Error: Python 3.11+ is required." >&2
    exit 1
  fi
fi

"$PYTHON_BIN" -c 'import sys; assert sys.version_info >= (3, 11), f"Python 3.11+ required, got {sys.version}"'

if [[ ! -d ".venv" ]]; then
  echo "Creating virtual environment in .venv using $PYTHON_BIN"
  "$PYTHON_BIN" -m venv .venv
fi

.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -e ".[dev]"

echo "Setup complete. Activate with: source .venv/bin/activate"
