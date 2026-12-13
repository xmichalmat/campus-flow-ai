# CampusFlow AI — Troubleshooting Handbook

> **Quick reference:** A compact summary table is included in [README.md](../README.md#20-troubleshooting).

Never disable hard constraint validation (`H01–H11`), local hybrid authorization checks, or external free-tier safeguards to work around an error.

---

## 1. Prerequisites & Installation

### Git, Python 3.12+, or Node.js 22+ missing
- **Symptom:** `command not found`, `Python 3.12+ is required`, or `setup.sh` exits on the `node` version check.
- **Check:**
  ```bash
  git --version
  python3.12 --version
  node --version
  npm --version
  ```
- **Resolution:** Install the missing tool (on macOS: `brew install git python@3.12 node ollama`) and re-run `PYTHON_BIN=python3.12 bash setup.sh`.

### Dependency installation or frontend build fails
- **Symptom:** `pip install`, `npm --prefix ui ci`, or `npm --prefix ui run build` fails.
- **Check:** Inspect stderr for network errors, wrong Node version (`< 22`), or missing `python3.12`.
- **Resolution:** Verify internet access (only required during initial setup), confirm `node --version` is `v22+`, and re-run `PYTHON_BIN=python3.12 bash setup.sh`.

---

## 2. Ollama & Local Models

### Ollama is not running
- **Symptom:** `/api/v1/ready` reports Ollama unreachable or **Nastavení** shows no local models.
- **Check:**
  ```bash
  curl -sS http://127.0.0.1:11434/api/tags
  ```
- **Resolution:** Launch the Ollama application or run `ollama serve` in a separate terminal, then refresh **Nastavení**.

### Required Ollama model missing
- **Symptom:** `qwen3.5:4b` (scheduling) or `qwen3.5:9b` (optional PDF extraction) is missing from **Nastavení** or `/api/v1/ready`.
- **Check:** `ollama list`
- **Resolution:**
  ```bash
  ollama pull qwen3.5:4b
  # Optional, for PDF syllabus extraction only:
  ollama pull qwen3.5:9b
  ```

### Model inference timeout
- **Symptom:** Local scheduling or extraction takes unexpectedly long or logs a timeout/fallback event.
- **Check:** Run `ollama ps` and check host RAM/memory pressure.
- **Resolution:** Close memory-heavy applications, use `qwen3.5:4b` (not larger models) for scheduling, and leave `fallback` enabled so the engine records explicit fallback steps rather than blocking indefinitely.

---

## 3. Startup, Ports & Authentication

### Loopback port already occupied
- **Symptom:** `Loopback port 8000 is occupied. No processes were stopped.` (or port `5173`).
- **Check:**
  ```bash
  lsof -nP -iTCP:8000 -iTCP:5173 -sTCP:LISTEN
  ```
- **Resolution:** Stop the existing CampusFlow terminal with `Ctrl-C`, or start a second isolated instance on custom ports using [docs/INSTALLATION.md](INSTALLATION.md#5-running-on-custom-ports-or-a-second-isolated-instance).

### Backend unavailable in browser
- **Symptom:** Browser shows connection refused or proxy error when accessing `/api/v1/...`.
- **Check:** `curl -sS http://127.0.0.1:8000/api/v1/health`
- **Resolution:** Ensure `bash start.sh` is still running in your terminal and open the exact `http://127.0.0.1:<port>` address printed at startup.

### Cannot locate `decision_maker.token` / HTTP `401` / HTTP `403`
- **Symptom:** Cannot see `.local/` in the file dialog, login fails (`401`), or editing/settings/conflict decisions are disabled or return `403`.
- **Cause & Resolution:**
  - On macOS Finder/file picker, press **`Cmd + Shift + .`** to reveal hidden dot-directories (`.local/`).
  - Always select the exact path printed by `start.sh` (`<CAMPUSFLOW_STATE>/decision_maker.token`).
  - Page reloads clear the in-memory token by design — simply re-select `decision_maker.token`.
  - If logged in with `observer.token` or `operator.token`, sign in again with `decision_maker.token` for dataset editing, hybrid grants, settings changes, and conflict decisions.

---

## 4. Datasets, PDF Preparation & Authorization

### Uploaded PDF syllabi into the main dataset importer
- **Symptom:** **Import hotového datasetu (ZIP)** rejects a ZIP with missing `catalog_manifest.json`.
- **Cause:** The top importer accepts normalized `campusflowai/1.0` JSON ZIPs only.
- **Resolution:** Either import a normalized dataset ZIP (such as `components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip`), or expand **Příprava vlastního datasetu z PDF nebo ukázkových dat** → **Vytvořit vlastní dataset z PDF a tabulek** to upload PDFs and supplementary tables.

### Missing or invalid supplementary tables (`422 INVALID_SUPPLEMENTARY_TABLE`)
- **Symptom:** Table upload reports missing columns, invalid slot syntax (`day:period`), or missing tables out of the 12 required files.
- **Resolution:** Read the exact Czech file/row/column diagnostic, download empty schemas via **Stáhnout šablony**, and re-upload only the corrected CSV/JSON file (Update 1.5 preserves all previously valid tables atomically). Alternatively, choose **Doplnit chybějící tabulky** or **Vytvořit automaticky** for demonstration datasets.

### `LOCAL_SIMULATION_GRANT_REQUIRED`
- **Symptom:** Starting a run on a `hybrid` dataset (such as `MENDELU_LARGE_campusflow_v1.zip` or a newly saved hybrid editor revision) reports `LOCAL_SIMULATION_GRANT_REQUIRED`.
- **Cause:** Hybrid datasets require explicit 24-hour local processing consent bound to that exact dataset fingerprint.
- **Resolution:** Ensure you are authenticated with `decision_maker.token`, open **Datasety**, and click **Povolit lokální zpracování**. (This permits local Ollama processing only — never external cloud providers.)

### `FREE_TIER_UNVERIFIED` or `PAID_ROUTING_BLOCKED`
- **Symptom:** External cloud provider test or routing is blocked.
- **Cause:** CampusFlow refuses to route requests when zero-charge eligibility cannot be cryptographically/programmatically established (e.g., non-`:free` OpenRouter model, or Groq/Gemini APIs that do not expose billing tier in metadata).
- **Resolution:** Switch to local **Ollama** (`local_only: true`, recommended). For optional OpenRouter verification, select a `:free` model, enter your key in **Nastavení**, and run the built-in metadata verification check. Never disable zero-cost guards.

---

## 5. Scheduling Results & Conflicts

### Incomplete schedule, exhausted budgets, or deferred events
- **Symptom:** Run stops in `HUMAN_HANDOFF`, `WALL_LIMIT`, `OPERATION_LIMIT`, or `SCOPED_REVIEW`.
- **Diagnostic:** Open **Konflikt v rozvrhu** (if active) or **Výsledek → Podrobnosti statistik** to inspect unassigned/deferred events and exact rule status.
- **Safe Resolution:**
  1. Apply a verified CP-SAT alternative if presented in **Konflikt v rozvrhu**.
  2. Authorize one bounded new recovery round (**Zkusit znovu**) if diagnostic evidence suggests remaining slack.
  3. Use **Vynechat a pokračovat** for eligible conflicting sections to finish scheduling the remaining active scope honestly (deferred events remain visible in original completeness and `deferred-events.json`).
  4. Or open **Datasety → Upravit dataset**, relax an overly tight teacher/room constraint in a new immutable revision, and re-run.
