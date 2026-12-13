#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"
python_bin="${PYTHON_BIN:-python3.12}"
"$python_bin" -c 'import sys; assert sys.version_info >= (3, 12), "Python 3.12+ is required"'
node -e 'if (Number(process.versions.node.split(".")[0]) < 22) process.exit(1)'
command -v npm >/dev/null

if [[ ! -x .venv/bin/python ]]; then
  "$python_bin" -m venv .venv
fi
.venv/bin/python -m pip install -r requirements-lock.txt -r integration/backend/requirements.txt
.venv/bin/python -m pip install --no-deps .
.venv/bin/python -m pip check

prep="$root/components/campusflow-data-prep"
PYTHON_BIN="$python_bin" bash "$prep/setup.sh"
npm --prefix ui ci
npm --prefix ui run build
