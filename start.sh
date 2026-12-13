#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$root"
backend_port="${CAMPUSFLOW_BACKEND_PORT:-8000}"
frontend_port="${CAMPUSFLOW_FRONTEND_PORT:-5173}"
state="${CAMPUSFLOW_STATE:-$root/.local/app}"
config="${CAMPUSFLOW_CONFIG:-$root/integration/backend/config.example.toml}"
engine="${CAMPUSFLOW_ENGINE_PYTHON:-$root/.venv/bin/python}"
prep_root="$root/components/campusflow-data-prep"
prep_cli="${CAMPUSFLOW_PREP_CLI:-$prep_root/.venv/bin/campusflow-prep}"
export CAMPUSFLOW_BACKEND_PORT="$backend_port"
export PYTHONDONTWRITEBYTECODE=1
export PYTHONPATH="$root/src"

if [[ ! -x "$engine" || ! -x "$prep_cli" || ! -f ui/dist/index.html || ! -f ui/node_modules/vite/bin/vite.js ]]; then
  printf '%s\n' 'Run bash setup.sh first.' >&2
  exit 1
fi
command -v node >/dev/null
node -e 'if (Number(process.versions.node.split(".")[0]) < 22) process.exit(1)'
command -v curl >/dev/null
command -v ollama >/dev/null
"$engine" -P - "$backend_port" "$frontend_port" "$config" <<'PY'
import socket
import sys
import tomllib
from pathlib import Path
assert sys.version_info >= (3,12), "Python 3.12+ is required"
ports = [int(value) for value in sys.argv[1:3]]
assert len(set(ports)) == 2 and all(1024 <= p <= 65535 for p in ports), "Choose two distinct loopback ports."
config = tomllib.loads(Path(sys.argv[3]).read_text())
assert f"http://127.0.0.1:{ports[1]}" in config.get("origins", []), "Allow the frontend loopback origin in the TOML configuration."
for port in ports:
    try:
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", port))
    except OSError:
        raise SystemExit(f"Loopback port {port} is occupied. No processes were stopped.")
PY
ollama_models="$(OLLAMA_HOST=http://127.0.0.1:11434 ollama list)"
if ! printf '%s\n' "$ollama_models" | awk 'NR > 1 {print $1}' | grep -Fxq 'qwen3.5:9b'; then
  printf '%s\n' 'qwen3.5:9b is unavailable. Prepared extraction reuse is available without it.' >&2
fi
"$engine" -P -m campusflow.http_backend init --state "$state"

backend_pid=
frontend_pid=
cleanup() {
  trap - EXIT INT TERM
  if [[ -n "$frontend_pid" ]]; then kill "$frontend_pid" 2>/dev/null || true; fi
  if [[ -n "$backend_pid" ]]; then kill "$backend_pid" 2>/dev/null || true; fi
  if [[ -n "$frontend_pid" ]]; then wait "$frontend_pid" 2>/dev/null || true; fi
  if [[ -n "$backend_pid" ]]; then wait "$backend_pid" 2>/dev/null || true; fi
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
"$engine" -P -m campusflow.http_backend serve --state "$state" --port "$backend_port" --config "$config" \
  --prep-root "$prep_root" --prep-cli "$prep_cli" &
backend_pid=$!
endpoint="http://127.0.0.1:$backend_port/api/v1"
for attempt in {1..100}; do
  if curl --noproxy '*' -fsS --max-time 1 "$endpoint/health" 2>/dev/null | "$engine" -c 'import json,sys; assert json.load(sys.stdin)["status"]=="ok"' 2>/dev/null; then break; fi
  if ! kill -0 "$backend_pid" 2>/dev/null || [[ "$attempt" == 100 ]]; then
    printf '%s\n' 'Backend health did not start.' >&2
    exit 1
  fi
  sleep .2
done
if ! curl --noproxy '*' -fsS --max-time 6 "$endpoint/ready" >/dev/null; then
  printf '%s\n' 'Backend readiness failed. Check Ollama and the configured scheduling model roles.' >&2
  curl --noproxy '*' -sS --max-time 6 "$endpoint/ready" >&2
  exit 1
fi

(cd ui && exec node node_modules/vite/bin/vite.js preview --host 127.0.0.1 --port "$frontend_port" --strictPort) &
frontend_pid=$!
url="http://127.0.0.1:$frontend_port"
for attempt in {1..80}; do
  if curl --noproxy '*' -fsS --max-time 1 "$url/api/v1/health" >/dev/null 2>&1; then break; fi
  if ! kill -0 "$frontend_pid" 2>/dev/null || [[ "$attempt" == 80 ]]; then
    printf '%s\n' 'Frontend health through the local proxy did not start.' >&2
    exit 1
  fi
  sleep .2
done
printf 'CampusFlow: %s\nOpen the local access file %s/decision_maker.token in the browser.\nCtrl-C stops both application processes.\n' "$url/#/settings" "$state"
while kill -0 "$backend_pid" "$frontend_pid" 2>/dev/null; do sleep .5; done
printf '%s\n' 'An application process exited.' >&2
exit 1
