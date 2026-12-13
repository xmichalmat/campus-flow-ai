# CampusFlow AI — Detailed Installation Guide

> **Canonical entry point:** For the shortest Quick Start, demonstration datasets, and first scheduling walkthrough, start at the root [README.md](../README.md#4-quick-start).

This guide provides extended setup, custom-port multi-instance launch, local state inspection, and upgrade instructions verified against [setup.sh](../setup.sh) and [start.sh](../start.sh).

---

## 1. Platform Support & Verified Environment

- **Primary verified platform:** macOS on Apple Silicon (ARM64), verified with Python `3.12.16`, Node.js `v24.14.0`, `npm`, and local Ollama (`http://127.0.0.1:11434`).
- **Mandatory software versions (enforced at runtime by `setup.sh` and `start.sh`):**
  - Git
  - Python **3.12+**
  - Node.js **22+** and `npm`
  - `curl`
  - Local **Ollama** daemon
- **Untested platforms:** Linux (POSIX Bash + Python/Node/Ollama expected to work, not end-to-end verified in this campaign) and Windows (requires a POSIX Bash environment such as WSL2; untested).

---

## 2. Installing Prerequisites on macOS

```bash
# Install with Homebrew (https://brew.sh)
brew install git python@3.12 node ollama

# Confirm all required binaries and versions
git --version
python3.12 --version
node --version
npm --version
ollama --version
```

Start Ollama (either via the Ollama macOS app or `ollama serve` in a dedicated terminal), then pull the required local model:

```bash
# Required for scheduling & conflict arbitration:
ollama pull qwen3.5:4b

# Optional — only needed for fresh PDF syllabus extraction:
ollama pull qwen3.5:9b

# Verify local inventory and HTTP reachability:
ollama list
curl -sS http://127.0.0.1:11434/api/tags
```

---

## 3. Installing CampusFlow AI (`setup.sh`)

```bash
git clone git@github.com:xmichalmat/campus-flow-ai.git
cd campus-flow-ai
PYTHON_BIN=python3.12 bash setup.sh
```

`setup.sh` performs four deterministic steps:
1. Checks Python `>= 3.12`, Node `>= 22`, and `npm`.
2. Creates `.venv/` in the repository root, installs pinned engine/backend requirements from [requirements-lock.txt](../requirements-lock.txt) and [integration/backend/requirements.txt](../integration/backend/requirements.txt), installs the repository package (`--no-deps .`), and verifies dependency consistency via `pip check`.
3. Invokes `components/campusflow-data-prep/setup.sh` to create the isolated Format Prepper virtual environment at `components/campusflow-data-prep/.venv/`.
4. Installs locked frontend dependencies (`npm --prefix ui ci`) and builds the production static bundle (`npm --prefix ui run build` → `ui/dist/`).

### Updating After Pulling Changes

- If Python dependencies, Format Prepper, or `ui/package-lock.json` changed: re-run `PYTHON_BIN=python3.12 bash setup.sh`.
- If only `ui/src/` changed: run `npm --prefix ui run build`.

---

## 4. Launching & Stopping (`start.sh`)

```bash
bash start.sh
```

Default loopback endpoints:
- **Web UI (Vite preview + `/api/v1` proxy):** `http://127.0.0.1:5173`
- **HTTP Backend (FastAPI / Uvicorn):** `http://127.0.0.1:8000/api/v1`
- **Local Ollama:** `http://127.0.0.1:11434`

Default private runtime state (`CAMPUSFLOW_STATE`): `.local/app/` (`0700` permissions). On first launch, `campusflow.http_backend init` creates:
- `decision_maker.token` (`0600`) — full local permissions (editing, hybrid grants, settings, conflict decisions)
- `operator.token` (`0600`) — dataset import & scheduling runs
- `observer.token` (`0600`) — read-only inspection
- `checkpoint.key` (`0600`) — HMAC key for signed checkpoints and consents
- SQLite journal, immutable dataset snapshots, editor drafts, competencies sidecars, and provider settings

Press **`Ctrl-C`** in the terminal running `start.sh` to stop both Vite and Uvicorn cleanly. All persisted state in `.local/app` remains intact for subsequent runs (`bash start.sh` only; do not re-run `setup.sh`).

---

## 5. Running on Custom Ports or a Second Isolated Instance

`start.sh` checks that both ports are unoccupied and that the frontend loopback origin (`http://127.0.0.1:<frontend_port>`) is explicitly allowed in `CAMPUSFLOW_CONFIG`:

```bash
# 1. Create a private TOML config allowing your custom frontend port
mkdir -p .local
cat > .local/custom-config.toml <<'EOF'
origins = ["http://127.0.0.1:15173", "http://localhost:15173"]

[models]
default = "qwen3.5:4b"
QUALITY_STRATEGY = "qwen3.5:4b"
PREFERENCE = "qwen3.5:4b"
PEER = "qwen3.5:4b"
EOF

# 2. Launch with dedicated ports, isolated state, and Vite 8 bypass-lock if another preview runs
CAMPUSFLOW_BACKEND_PORT=18000 \
CAMPUSFLOW_FRONTEND_PORT=15173 \
CAMPUSFLOW_STATE=.local/app-alt \
CAMPUSFLOW_CONFIG=.local/custom-config.toml \
CAMPUSFLOW_BYPASS_LOCK=1 \
bash start.sh
```

Always open the exact URL and select the exact `<CAMPUSFLOW_STATE>/decision_maker.token` path printed by `start.sh`.
