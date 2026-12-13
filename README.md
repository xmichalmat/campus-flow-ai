# CampusFlow AI

**CampusFlow AI** is an offline-first, local research and demonstration application for university course timetabling that combines structured multi-agent strategic coordination (guided by local Large Language Models) with exact constraint programming (**Google OR-Tools CP-SAT**) and independent schedule validation.

It integrates three originally separate components into one locally hosted web application:

- **Hybrid Scheduling Engine & Loopback HTTP Backend** (`src/campusflow/`): The `H68_ACTIVE` active hybrid multi-agent runtime, OR-Tools CP-SAT scoped solver, independent `H01–H11` validator, bounded conflict recovery and three-member advisory arbitration, persistent dataset editor, truthful constraint statistics, and FastAPI REST/SSE API.
- **Format Prepper CLI** (`components/campusflow-data-prep/`): A standalone isolated pipeline (`campusflow-prep`) for extracting structured course facts from PDF syllabi with a local LLM, reviewing extractions against source evidence, merging user-supplied or deterministically generated supplementary scheduling tables, and packaging validated `campusflowai/1.0` ZIP datasets.
- **Czech Web Interface** (`ui/`): A React 19 + TypeScript + Vite single-page application communicating exclusively with the local backend over a loopback Vite proxy.

> **Scope and research disclaimer:** CampusFlow AI is a **functional local research and demonstration application**, not certified institutional production software. In local simulation mode, inter-agent ownership consents are simulated under an experimental host policy (`phase65-local-research-simulation`). While active local LLM participation in hybrid timetabling has been experimentally demonstrated, **general superiority of LLM-guided strategies over strong deterministic constraint-programming baselines has not been established**.

> **Quick navigation:** [Quick Start](#4-quick-start) · [Demonstration Dataset](#5-download-demonstration-dataset) · [Detailed Installation](#6-detailed-installation) · [First Scheduling Run](#7-first-scheduling-run) · [Troubleshooting](#20-troubleshooting) · [Comprehensive Research History (Czech, `final_final.md`)](docs/integration/final/final_final.md) · [Illustrated Walkthrough (Update 1.5)](docs/integration/update-1.5/WALKTHROUGH.md)

![CampusFlow AI result screen showing independent H01–H11 hard constraint validation, soft preference satisfaction, and 268/268 completeness on an authorized MENDELU LARGE run](docs/assets/readme/09-result-statistics.png)

---

## Table of Contents

1. [About CampusFlow AI](#1-about-campusflow-ai)
2. [Key Features](#2-key-features)
3. [Application Preview](#3-application-preview)
4. [Quick Start](#4-quick-start)
5. [Download Demonstration Dataset](#5-download-demonstration-dataset)
6. [Detailed Installation](#6-detailed-installation)
7. [First Scheduling Run](#7-first-scheduling-run)
8. [Data Preparation](#8-data-preparation)
9. [Dataset Editing](#9-dataset-editing)
10. [LLM Configuration](#10-llm-configuration)
11. [System Architecture](#11-system-architecture)
12. [Multi-Agent Scheduling and Conflict Resolution](#12-multi-agent-scheduling-and-conflict-resolution)
13. [Dataset Format](#13-dataset-format)
14. [Constraint Validation and Statistics](#14-constraint-validation-and-statistics)
15. [HTTP API](#15-http-api)
16. [Repository Structure](#16-repository-structure)
17. [Testing](#17-testing)
18. [Research and Experimental History](#18-research-and-experimental-history)
19. [Security and Deployment Boundaries](#19-security-and-deployment-boundaries)
20. [Troubleshooting](#20-troubleshooting)
21. [Known Limitations](#21-known-limitations)
22. [License and Authorship](#22-license-and-authorship)

---

## 1. About CampusFlow AI

University course timetabling is an NP-hard combinatorial optimization problem: a university must assign teaching events (lectures, exercises, seminars, laboratories) to weekly time slots and rooms while simultaneously respecting room eligibility, seating capacities, specialized laboratory equipment, zero collisions for rooms, teachers, and individual students, explicit participant unavailability, multi-session day-separation rules, directed inter-building travel times, and immutable pre-existing reservations.

Academic organizations also exhibit **decentralized ownership and competing priorities**. Different study programs, departments, or student cohorts own subsets of courses, hold distinct preferences, and resist arbitrary unilateral changes to already-agreed teaching slots. CampusFlow AI investigates a **hybrid multi-agent architecture** that cleanly separates strategic reasoning, exact constraint solving, and governance:

- **Logical owner agents** represent study-group stakeholders and govern only the courses they own, enforcing explicit scope consent and unanimous approval gates before any shared board revision commits.
- **Large Language Models (LLMs)** operate exclusively in bounded, schema-validated **strategic and advisory roles** (selecting scheduling heuristics, negotiating peer counter-proposals, guiding quality-improvement scopes, extracting structured syllabus drafts, or casting evidence-grounded advisory votes). LLMs **never directly write raw room/slot placements** or bypass hard constraints.
- **Google OR-Tools CP-SAT** executes exact finite-domain mathematical subproblems inside the authorized scope and objective terms.
- **An independent validator (`H01–H11`)** with zero CP-SAT code reuse verifies every committed board state and exported timetable.

The application demonstrates the complete local lifecycle from unstructured PDF syllabi and supplementary CSV/JSON tables through strict `campusflowai/1.0` validation, local dataset editing with immutable revisions, active hybrid multi-agent scheduling, automatic and human-in-the-loop conflict recovery, truthful constraint satisfaction statistics, and checksum-verified ZIP exports.

---

## 2. Key Features

All capabilities below were verified directly against the current repository (`main`, through Update 1.5):

| Area | Implemented Capabilities |
|---|---|
| **Active Hybrid Scheduling (`H68_ACTIVE`)** | Owner-level multi-agent scheduling (`fresh`, `replan`, `validate_existing`), bounded CP-SAT execution, revision-bound atomic board commits, explicit deterministic fallback attribution, and post-feasibility quality optimization (`lex`/`pareto` potential). |
| **Hard & Soft Constraints** | Independent public validator enforcing all 11 hard rules (`H01–H11`) with zero solver reuse; explicit soft preference handling for `Teacher.preferred_periods` and reversible `EARLY` slot narrowing; objective tracking of student/teacher idle minutes, travel minutes, and unused booked seats. |
| **Conflict Recovery & Advisory Arbitration** | Bounded coalition repair, two-phase automatic `LAST_CHANCE_SEARCH` (`FREE_SLOT` + `CONFLICT_CLOSURE`) outside soft preferences before human handoff, human-authorized bounded recovery rounds, three-member advisory arbitration panel (`ACADEMIC`, `IMPACT`, `FAIRNESS`), click-only human decisions without mandatory typed confirmation phrases, and event deferral (`EXCLUDE_FOR_MANUAL_WORK`) with genuine continuation on the remaining active scope. |
| **Data Preparation (Format Prepper)** | Optional bulk PDF syllabus upload (individual PDFs or ZIP up to 16 MiB / 256 documents), local Ollama LLM extraction (`qwen3.5:9b`) with pause/resume/cancel/retry, source-grounded draft review and structured corrections, supplementary scheduling table upload (flat or single-folder ZIP and/or 1–12 individual CSV/JSON files with atomic merge and immediate preview), three table modes (*Vlastní rozvrhové tabulky*, *Vytvořit automaticky*, *Doplnit chybějící tabulky*), prepared synthetic demo mode, and canonical `campusflowai/1.0` ZIP packaging. |
| **Local Dataset Editor** | Role-gated (`decision_maker`) server-side persistent drafts (`expected_draft_revision`, `request_id` idempotency, atomic batch rollback), teacher creation and safe dependency-checked removal, strict separation of actual assignments (*Vyučuje* / `Teacher.course_ids`) from candidate competencies (*Může vyučovat* in a separate local revision sidecar outside strict v1 JSON), visual Day × Period hard unavailability grids, soft preferred-period toggles, course/section/room/group editing, `H11` lock protection, and immutable dataset revision publishing. |
| **LLM Providers & Zero-Spend Protection** | First-class local Ollama discovery and role-based model selection (`default`, `QUALITY_STRATEGY`, `PEER`, `PREFERENCE`, `PDF_EXTRACTION`, plus per-owner overrides) alongside optional integrated external adapters (`openrouter`, `cloudflare`, `gemini`, `groq`), write-only secret storage, strict `local_only` default, zero-charge metadata/probe verification, and separate authorization boundaries for hybrid datasets and external inference. |
| **Monitoring, Statistics & Export** | Live Czech planning monitor over Server-Sent Events (SSE) with paginated HTTP catch-up, interactive weekly timetable views and filters, backend-computed constraint statistics (`Tvrdé podmínky`, `Měkké preference`, `Úplnost rozvrhu`) with `H01–H11` breakdown and violated-preference drill-down, truthful separation of original vs. retained scope completeness, and checksum-verified (`X-Content-SHA256`) export ZIP containing `constraint-statistics.json`. |

---

## 3. Application Preview

All images below are real screenshots captured in headless Google Chrome against the built local application (Update 1.5 and Update 1.4 walkthroughs; zero fabricated screenshots, zero exposed credentials).

| Step / Screen | Preview |
|---|---|
| **Authentication** (*Přihlášení do CampusFlow*) | ![Local access file authentication](docs/assets/readme/00-login.png) |
| **Dataset Import & Local Hybrid Authorization** (*Datasety*) | ![Imported and locally authorized MENDELU LARGE dataset](docs/assets/readme/01b-large-authorized.png) |
| **Active Dataset Overview** (*Datasety*) | ![Active dataset summary and actions](docs/assets/readme/01-datasets-import.png) |
| **Optional PDF Upload** (*Vytvořit vlastní dataset z PDF a tabulek*) | ![Bulk PDF syllabus upload and 12-table checklist](docs/assets/readme/02a-pdf-upload.png) |
| **Supplementary Tables** (*Rozvrhové tabulky*) | ![12/12 verified supplementary scheduling tables](docs/assets/readme/02-data-preparation-tables.png) |
| **Fresh Local PDF Extraction Review** (`ollama · qwen3.5:9b`) | ![Source-grounded PDF extraction review](docs/assets/readme/03-pdf-extraction-review.png) |
| **Local Ollama Model Settings** (*Nastavení*) | ![Ollama model discovery and saved configuration](docs/assets/readme/04-model-settings.png) |
| **Dataset Editor — Teachers, Competencies & Availability** (*Editor datasetu*) | ![Dataset editor teachers, competencies, hard availability, soft preferences](docs/assets/readme/05-dataset-editor-teachers.png) |
| **Dataset Editor — Course Reassignment & Section Rooms** | ![Dataset editor course reassignment and allowed rooms](docs/assets/readme/06-dataset-editor-courses.png) |
| **Live Multi-Agent Planning Monitor** (*Plánování*) | ![Live multi-agent planning monitor](docs/assets/readme/07-planning-monitor.png) |
| **Click-Only Conflict Resolution & Deferral** (*Konflikt v rozvrhu*) | ![Click-only human conflict deferral dialog](docs/assets/readme/08-conflict-resolution.png) |
| **Constraint Statistics Drill-Down** (*Výsledek*) | ![Expanded H01-H11 breakdown and violated soft preferences](docs/assets/readme/09b-result-statistics-drilldown.png) |
| **Final Weekly Timetable** (*Rozvrh*) | ![Final weekly timetable grid with filters](docs/assets/readme/10-final-timetable.png) |

---

## 4. Quick Start

This is the shortest verified path from a repository checkout to a live, independently validated university timetable using **100% local Ollama inference** — no paid API keys, no external cloud providers, no fresh PDF extraction, no manual table creation, and no manual branch merging.

### Prerequisites (One-Time Check)

Verify that Git, Python **3.12+**, Node.js **22+**, `npm`, and **Ollama** are installed:

```bash
git --version
python3.12 --version
node --version
npm --version
ollama --version
```

### Step-by-Step Quick Start

```bash
# 1. Clone the repository (one-time)
git clone git@github.com:xmichalmat/campus-flow-ai.git
cd campus-flow-ai

# 2. Download the required local scheduling model in Ollama (one-time, ~2.7–3.4 GB)
ollama pull qwen3.5:4b
ollama list

# 3. Install Python environments (.venv + Format Prepper .venv) and build the UI (one-time, or after git pull)
PYTHON_BIN=python3.12 bash setup.sh

# 4. Start CampusFlow AI (run every time you want to use the application)
bash start.sh
```

> **Publication status note:** As of 2026-12-13, the completed Update 1.5 implementation is committed on local `main` (`24938ef`), which is currently ahead of `origin/main` pending operator review and push. Once pushed to `origin/main`, a fresh clone checks out the completed application directly on `main` without merging any historical component branches (`engine`, `ui`, `format-prepper`).

### Using the Running Application

1. **Open the browser:** Go to the URL printed by `start.sh` — by default **`http://127.0.0.1:5173`** (or `http://127.0.0.1:5173/#/settings`).
2. **Authenticate:** In *Přihlášení do CampusFlow*, click **Vybrat soubor** and select the access file path printed in the terminal (by default `.local/app/decision_maker.token`). On macOS Finder, press **`Cmd + Shift + .`** to reveal the hidden `.local` directory. Click **Přihlásit se**.
3. **Import the included demonstration dataset (*Datasety*):** Click **Vybrat ZIP** and select the normalized dataset ZIP directly (**do not unzip it**):
   - **Primary demonstration dataset (repository root, 268 events):** [`MENDELU_LARGE_campusflow_v1.zip`](MENDELU_LARGE_campusflow_v1.zip) — after import, click **Povolit lokální zpracování** to authorize 24-hour local-only processing (required for `hybrid` datasets; never sends data to external cloud providers).
   - **Compact synthetic alternative (54 events, ~8 s):** [`components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip`](components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip) — runs immediately without the hybrid local-processing prompt.
4. **Select and save the local model (*Nastavení*):** Confirm `qwen3.5:4b` appears in the detected Ollama list, select it under **Hlavní model pro plánování**, and click **Uložit nastavení**.
5. **Run live scheduling (*Plánování*):** Confirm the green **Připraveno ke spuštění** status and click **Spustit plánování**.
6. **Inspect results (*Výsledek* & *Rozvrh*):** Review **Tvrdé podmínky** (`H01–H11`), **Měkké preference**, **Úplnost rozvrhu**, open **Rozvrh** for the weekly grid, and click **Stáhnout export (ZIP)** to save the verified archive.
7. **Stop the application:** Press **`Ctrl-C`** in the terminal where `start.sh` is running. Both backend and frontend stop cleanly while your datasets, settings, and past runs stay persisted in `.local/app`.

**One-time vs. recurring steps:**
- **One-time (or after updating code):** `git clone`, `ollama pull qwen3.5:4b`, `PYTHON_BIN=python3.12 bash setup.sh`.
- **Every launch:** Make sure Ollama is running, run `bash start.sh`, open `http://127.0.0.1:5173`, and select `decision_maker.token`.

---

## 5. Download Demonstration Dataset

CampusFlow AI imports normalized **`campusflowai/1.0`** dataset ZIP archives **directly without manual extraction**.

### Primary Demonstration Dataset (Repository Root — Ready to Import)

- **Download / Repository path:** [**`MENDELU_LARGE_campusflow_v1.zip`**](MENDELU_LARGE_campusflow_v1.zip) *(import directly in **Datasety → Vybrat ZIP** without unzipping)*
- **Dataset ID / Revision:** `MENDELU:LARGE:SEED42:EXPANDED-LECTURE` (rev. `1`, academic period `2026/2027-ZS`)
- **Format / Data kind:** `campusflowai/1.0` · `hybrid`
- **Size / SHA-256:** `27,469` bytes · `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d`
- **Dataset Fingerprint:** `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`
- **ZIP Integrity & Inventory:** Clean CRC (`testzip() == None`), 12 canonical JSON files (`catalog_manifest.json`, `calendar.json`, `buildings.json`, `rooms.json`, `teachers.json`, `groups.json`, `students.json`, `agents.json`, `courses.json`, `sections.json`, `events.json`, `provenance.json`). Contains **no** `existing_schedule.json`, **no** reference schedules, **no** evaluation witnesses, **no** ground truth, **no** credentials/API keys, and **no** personal names or emails (built from public course/building metadata combined with pseudonymized teacher IDs `T-0001..T-0036` and synthetic student IDs `SYNTHETIC:STUDENT:000001..001000`).
- **Importer Compatibility:** Verified `ACCEPTED` with zero issues (`campusflow.phase6_4.importer`).
- **Local Processing Authorization:** Because `data_kind` is `hybrid`, scheduling requires a signed 24-hour **local processing authorization** by a `decision_maker` (**Povolit lokální zpracování** on the **Datasety** screen). **Local processing authorization permits local Ollama inference only — it never authorizes transmitting dataset contents to external cloud LLM providers.**

### Compact Synthetic Alternative (Fast 54-Event Demo)

- **Download / Repository path:** [**`components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip`**](components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip)
- **Dataset ID / Revision:** `DEMO:SEED42:MATCHED` (rev. `2`, academic period `2026/2027-ZS`)
- **Format / Data kind:** `campusflowai/1.0` · `synthetic` (runs immediately without hybrid authorization)
- **Size / SHA-256:** `6,562` bytes · `8bcf655f380b78f475562d1f174ed57849453933b704ecabe45ff07e577f6431`
- **Dataset Fingerprint:** `5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10`
- **Importer Compatibility:** Verified `ACCEPTED` with zero issues (`campusflow.phase6_4.importer`).

### Verified Entity Counts Comparison

| Entity | `MENDELU_LARGE_campusflow_v1.zip` (Primary Root Demo) | `campusflow_dataset_v1.zip` (Compact Synthetic) |
|---|---:|---:|
| Format version | `campusflowai/1.0` | `campusflowai/1.0` |
| Data kind | `hybrid` | `synthetic` |
| Buildings | 4 (`MENDELU:BRNO:Q`, `LEDNICE:A/C/D`) | 2 (`B:MAIN`, `B:LAB`) |
| Rooms | 40 | 13 |
| Teachers | 36 (`T-0001`–`T-0036`) | 7 |
| Students | 1,000 (`SYNTHETIC:STUDENT:*`) | 50 |
| Study groups | 20 (`SYNTHETIC:GROUP:*`) | 5 |
| Logical planning agents (eligible owners) | 20 (19) | 5 (5) |
| Courses (schedulable components) | 132 | 29 |
| Sections | 194 | 29 |
| Required weekly events | **268** | **54** |
| Pre-existing hard locks (`H11`) | 0 | 0 |
| Events with `Teacher.preferred_periods` | 268 / 268 | 54 / 54 |

---

## 6. Detailed Installation

For extended platform notes, custom multi-instance setups, and developer details, see [docs/INSTALLATION.md](docs/INSTALLATION.md).

### System Requirements

| Category | Requirement / Verified Environment |
|---|---|
| **Primary Verified Platform** | **macOS on Apple Silicon** (developed and end-to-end verified on macOS ARM64 with Python 3.12.16, Node.js v24.14.0, npm, and local Ollama). |
| **Untested Platforms** | **Linux** (POSIX Bash scripts and Python/Node dependencies are expected to work, but end-to-end Linux browser/runtime verification was not executed in this campaign). **Windows** is untested and `setup.sh`/`start.sh` require a POSIX Bash environment (e.g., WSL2). |
| **Mandatory Software** | Git, **Python 3.12+** (enforced by `setup.sh` and `start.sh`), **Node.js 22+** (enforced by `setup.sh` and `start.sh`), `npm`, `curl`, and **Ollama** running locally on `http://127.0.0.1:11434`. |
| **Recommended Hardware** | 16 GB+ unified memory / RAM (8 GB minimum for `qwen3.5:4b` alone; 16 GB+ strongly recommended if also running `qwen3.5:9b` for PDF extraction). |
| **Disk Space** | ~1.5 GB for Python virtual environments, `ui/node_modules`, and build artifacts, plus ~3.5 GB for `qwen3.5:4b` (and ~6–7 GB additional if installing optional `qwen3.5:9b`). |
| **Network Connectivity** | Internet access is required **only during initial setup** (installing Python packages from PyPI, npm packages from npmjs, and pulling Ollama model weights). Once installed, CampusFlow AI operates **100% offline on loopback**. |

### Installing Prerequisites (macOS Example)

Using [Homebrew](https://brew.sh/) on macOS:

```bash
# Install missing prerequisites
brew install git python@3.12 node ollama

# Verify versions
git --version
python3.12 --version    # Must be 3.12 or newer
node --version          # Must be v22.0.0 or newer
npm --version
ollama --version
```

Official installers are also available at [python.org](https://www.python.org/downloads/), [nodejs.org](https://nodejs.org/), and [ollama.com](https://ollama.com/download).

### Obtaining the Repository

```bash
git clone git@github.com:xmichalmat/campus-flow-ai.git
cd campus-flow-ai
git status
```

All integrated components (`engine`, `ui`, `format-prepper`) and Updates 1.1–1.5 are consolidated on the **`main`** branch. Users do **not** need to merge component branches manually. *(Note: if `origin/main` has not yet been pushed after operator review, local `main` at commit `24938ef`+ contains the completed Update 1.5 release.)*

### Local LLM Models (Ollama)

Start Ollama (either via the macOS Ollama menu-bar app or `ollama serve` in a separate terminal), then pull the required model:

```bash
# Required for live hybrid scheduling (H68_ACTIVE) and conflict arbitration:
ollama pull qwen3.5:4b

# Optional — required ONLY if you plan to run fresh PDF syllabus extraction:
ollama pull qwen3.5:9b

# Verify installed local models and test Ollama API responsiveness:
ollama list
curl -sS http://127.0.0.1:11434/api/tags
```

Optional quick smoke check of local inference:

```bash
ollama run qwen3.5:4b "Reply with OK only."
```

> **Note:** You do **not** need to download `qwen3.5:9b` if you only want to import a ready-made demonstration dataset ZIP and run scheduling.

### Application Installation (`setup.sh`)

Run the repository setup script from the repository root:

```bash
PYTHON_BIN=python3.12 bash setup.sh
```

What [setup.sh](setup.sh) executes step by step:
1. Verifies Python `>= 3.12`, Node.js `>= 22`, and `npm`.
2. Creates the main virtual environment `.venv/` and installs pinned dependencies from [requirements-lock.txt](requirements-lock.txt) (`ortools==9.15.6755`, `pydantic==2.12.5`, `httpx==0.28.1`, `pytest==9.0.2`) and [integration/backend/requirements.txt](integration/backend/requirements.txt) (`fastapi==0.168.0`, `uvicorn==0.56.0`, `python-multipart`), installs the local `campusflow` package (`--no-deps .`), and runs `pip check`.
3. Runs `components/campusflow-data-prep/setup.sh` to create the isolated Format Prepper environment (`components/campusflow-data-prep/.venv/bin/campusflow-prep`).
4. Runs `npm --prefix ui ci` (locked dependencies from `ui/package-lock.json`) and `npm --prefix ui run build` (TypeScript check + Vite 8 production bundle in `ui/dist/`).

**When to re-run `setup.sh`:** Re-run `PYTHON_BIN=python3.12 bash setup.sh` after pulling code updates that change Python/npm dependencies or frontend files (or run `npm --prefix ui run build` if only `ui/src/` changed).

### Application Startup (`start.sh`)

```bash
bash start.sh
```

What [start.sh](start.sh) executes:
1. Verifies `.venv`, `campusflow-prep`, `ui/dist/index.html`, Node 22+, `curl`, distinct unoccupied loopback ports (`1024..65535`), and that the frontend origin is allowed in `CAMPUSFLOW_CONFIG`.
2. Initializes the private `0700` state directory (`CAMPUSFLOW_STATE`, default `.local/app`) via `campusflow.http_backend init`, creating `decision_maker.token`, `operator.token`, `observer.token`, and `checkpoint.key` (`0600` permissions) if absent.
3. Launches the FastAPI/Uvicorn backend on `127.0.0.1:8000` and polls `/api/v1/health` and `/api/v1/ready`.
4. Launches Vite preview serving `ui/dist/` on `127.0.0.1:5173` (proxying `/api/v1/*` to the backend) and verifies `/api/v1/health` through the proxy.

**Expected successful startup output:**

```text
API is running. Planning and extraction readiness:
{"status":"ready","local_ollama_reachable":true,...}
CampusFlow: http://127.0.0.1:5173/#/settings
Open the local access file <repo>/.local/app/decision_maker.token in the browser.
Ctrl-C stops both application processes.
```

### Supported Environment Variables (`setup.sh` & `start.sh`)

| Variable | Script | Default | Purpose |
|---|---|---|---|
| `PYTHON_BIN` | `setup.sh` | `python3.12` | Python 3.12+ binary used to create both `.venv` environments. |
| `CAMPUSFLOW_BACKEND_PORT` | `start.sh` | `8000` | Loopback port for FastAPI/Uvicorn (`1024..65535`). |
| `CAMPUSFLOW_FRONTEND_PORT` | `start.sh` | `5173` | Loopback port for Vite preview (`1024..65535`; exact `http://127.0.0.1:<port>` origin must be listed in `origins` inside `CAMPUSFLOW_CONFIG`). |
| `CAMPUSFLOW_STATE` | `start.sh` | `.local/app` | Private `0700` state directory (SQLite journal, tokens, checkpoints, datasets, drafts, settings). |
| `CAMPUSFLOW_CONFIG` | `start.sh` | `integration/backend/config.example.toml` | Host TOML declaring allowed loopback `origins` and default `[models]`. |
| `CAMPUSFLOW_ENGINE_PYTHON` | `start.sh` | `.venv/bin/python` | Override path to backend Python interpreter. |
| `CAMPUSFLOW_PREP_CLI` | `start.sh` | `components/campusflow-data-prep/.venv/bin/campusflow-prep` | Override path to Format Prepper CLI binary. |
| `CAMPUSFLOW_UI_ROOT` / `CAMPUSFLOW_UI_DIST` | `start.sh` | `ui` / `ui/dist` | Override UI working directory and built bundle directory. |
| `CAMPUSFLOW_BYPASS_LOCK` | `start.sh` | `0` | Set to `1` when running a second isolated instance on distinct ports/state (Vite 8 `--bypass-lock`). |

### Local Authentication

CampusFlow AI uses local role-based Bearer token files instead of passwords or browser cookies so no secrets ever enter browser storage, URLs, or Git:

- **Token files:** Created inside `CAMPUSFLOW_STATE` (default `.local/app/`). Always check the exact path printed by `start.sh` if you customized `CAMPUSFLOW_STATE`.
- **Roles:**
  - `decision_maker.token` — **Required** for dataset editing, hybrid local simulation authorization, model/provider settings changes, and conflict decisions. Use this file for normal local demonstrations.
  - `operator.token` — Can import datasets and start/manage scheduling runs, but cannot edit datasets, authorize hybrid datasets, change model settings, or submit human conflict decisions.
  - `observer.token` — Read-only inspection of datasets, runs, timetables, and results.
- **Selecting the hidden file on macOS:** When the browser file dialog opens, navigate to the repository folder and press **`Cmd + Shift + .`** (Command + Shift + Period) to reveal `.local/`, then open `.local/app/decision_maker.token`.
- **Reload behaviour:** The token is stored in browser memory only. Reloading or reopening the tab clears the token, so you simply re-select `decision_maker.token` to re-authenticate.

### Shutdown and Subsequent Launches

- **Stop safely:** Press **`Ctrl-C`** in the terminal running `start.sh`. Its `trap` handler shuts down both Vite and Uvicorn cleanly.
- **What persists in `CAMPUSFLOW_STATE` (`.local/app`):** Imported datasets, immutable edited dataset revisions, teacher competency sidecars, saved model/provider settings, completed and paused scheduling runs, and exportable results all persist across restarts.
- **Next launch (no need to re-run `setup.sh`):**

```bash
cd campus-flow-ai
bash start.sh
```

---

## 7. First Scheduling Run

Follow these steps to complete your first end-to-end live scheduling run. Czech labels match the current Update 1.5 UI verbatim.

1. **Download or locate the normalized dataset ZIP:** Use the primary demonstration dataset [`MENDELU_LARGE_campusflow_v1.zip`](MENDELU_LARGE_campusflow_v1.zip) in the repository root (268 events) — or the compact synthetic [`components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip`](components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip) (54 events). **Do not extract the ZIP.**
2. **Start CampusFlow:** Run `bash start.sh` and confirm both backend and frontend report ready.
3. **Open the web app:** Open `http://127.0.0.1:5173` in Chrome, Safari, or Firefox.
4. **Authenticate (*Přihlášení do CampusFlow*):** Click **Vybrat soubor**, select `.local/app/decision_maker.token` (use `Cmd + Shift + .` on macOS to view `.local`), and click **Přihlásit se**.
   - *Expected result:* The top navigation bar appears (`Datasety`, `Nastavení`, `Plánování`, `Rozvrh`, `Výsledek`, `Historie`, `Přehled`) and the **Datasety** screen opens.
5. **Open the dataset screen (*Datasety*):** Locate the **Import hotového datasetu (ZIP)** box at the top of the page.
6. **Import the dataset ZIP:** Click **Vybrat ZIP** (or drag and drop the `.zip` archive onto the box).
7. **Review import diagnostics:** Wait a moment for strict schema, SHA-256 manifest, and referential integrity gates (`G0–G4`) to complete.
   - *Expected result:* A green banner **Přijato. Dataset je aktivní.** appears (with an optional **Diagnostický report** download and expandable **Podrobnosti kontroly datasetu**).
8. **Authorize local processing (hybrid datasets only):** If you imported a `hybrid` dataset such as `MENDELU_LARGE_campusflow_v1.zip`, an authorization prompt appears because hybrid data requires explicit `decision_maker` consent before scheduling. Click **Povolit lokální zpracování**.
   - *Expected result:* A green banner **Lokální oprávnění platí do …** confirms 24-hour local-only authorization bound to that exact dataset fingerprint. *(Synthetic datasets skip this step automatically.)*
9. **Verify the active dataset (*Aktivní dataset*):** Confirm the dataset name, academic period, and entity counts (e.g., `54 Výukové události` for SMALL or `268 Výukové události · 36 Učitelé · 40 Místnosti` for LARGE).
10. **Open model settings (*Nastavení*):** Click **Nastavení modelů** (or **Nastavení** in the top navigation bar).
11. **Inspect available Ollama models:** Verify your installed local Ollama models are listed (e.g., `qwen3.5:4b`).
12. **Select the scheduling model:** Choose `qwen3.5:4b` under **Hlavní model pro plánování** (optional per-role overrides are inside **Podrobné přiřazení rolí**).
13. **Save configuration:** Click **Uložit nastavení** and verify the confirmation banner showing the saved configuration revision.
14. **Start scheduling (*Plánování*):** Click **Plánování** in the top bar (or **Pokračovat k plánování →** from *Datasety*), verify the green **Připraveno ke spuštění** badge, and click **Spustit plánování**.
15. **Monitor live multi-agent activity:** Watch live committed timetable blocks appear on the board alongside active owner progress, real LLM call counts, and solver operation counters. (SMALL finishes in ~10–15 seconds; LARGE takes roughly 40–90 seconds depending on hardware.)
16. **Observe automatic conflict recovery:** On tighter datasets (such as LARGE), if standard owner/coalition rounds leave events unplaced, the engine automatically runs `LAST_CHANCE_SEARCH` outside soft preferences while preserving all hard constraints `H01–H11`.
17. **Resolve remaining conflicts (only if escalated to *Konflikt v rozvrhu*):** If any conflict still requires human governance, the monitor switches to **Konflikt v rozvrhu**. Review the affected courses, verified alternatives, or three-member advisory votes, and click one of the action buttons — **Použít doporučené řešení**, **Vynechat a pokračovat**, or **Zkusit znovu** (no typed confirmation phrases are required).
    - *Important:* If you choose **Vynechat a pokračovat**, CampusFlow creates a linked child run that continues scheduling the remaining active events. **Deferred events are never counted as successfully scheduled**: the result clearly distinguishes retained-scope validity (`retained_scope_valid: true`) from incomplete original scope (`original_complete: false`).
18. **Open the final timetable (*Rozvrh*):** Once scheduling completes, click **Otevřít v samostatném Rozvrhu** (or **Rozvrh** in the top bar) to inspect the weekly grid filtered by building, room, teacher, group, or owner agent.
19. **Inspect hard constraint compliance (*Výsledek*):** On the **Výsledek** screen, check **Tvrdé podmínky** — a valid schedule shows `100,0 %` (`0 porušení`) verified independently across `H01–H11`. Expand **Podrobnosti statistik** for the per-rule table.
20. **Inspect soft preference satisfaction (*Výsledek*):** Check **Měkké preference** (percentage of scheduled events placed inside `Teacher.preferred_periods`) and expand **Podrobnosti statistik** to inspect individual violated teacher preferences and objective quality metrics (student/teacher idle minutes, travel minutes, unused seats).
21. **Inspect original schedule completeness (*Výsledek*):** Check **Úplnost rozvrhu** (e.g., `54/54 (100,0 %)` or `268/268 (100,0 %)`).
22. **Inspect deferred events (if any):** When events were deferred, review the dedicated deferred-events section showing both **Původní rozsah** (original catalog denominator) and **Upravený rozsah** (retained active scope).
23. **Export the result:** Click **Stáhnout export (ZIP)** to download the checksum-verified (`X-Content-SHA256`) archive containing the schedule, independent validation report, `constraint-statistics.json`, audit trail, and summary.

For an illustrated Czech walkthrough covering all Update 1.5 features end-to-end, see [docs/integration/update-1.5/WALKTHROUGH.md](docs/integration/update-1.5/WALKTHROUGH.md).

---

## 8. Data Preparation

> **Optional workflow:** Importing a ready-made `campusflowai/1.0` ZIP (Section 7) requires no data preparation. Use **Format Prepper** (`components/campusflow-data-prep/`) only when creating a new dataset from raw PDF course syllabi and supplementary scheduling tables.

### Update 1.5 PDF & Supplementary Table Workflow

1. **Open data preparation:** On **Datasety**, expand **Příprava vlastního datasetu z PDF nebo ukázkových dat** → **Vytvořit vlastní dataset z PDF a tabulek**.
2. **Upload PDF syllabi:** Upload individual `.pdf` files or a single `.zip` archive (up to 16 MiB, up to 256 documents). The backend checks `%PDF-` magic headers, path traversal, symlinks, expansion ratios, and SHA-256 duplicates.
3. **Select extraction model:** Confirm `qwen3.5:9b` (or another installed local Ollama model) is configured for `PDF_EXTRACTION` in **Nastavení**.
4. **Choose supplementary table mode and upload tables:**
   - **Vlastní rozvrhové tabulky:** Upload a flat or single-folder `.zip`, or 1–12 individual `.csv`/`.json` files. Valid uploads merge atomically by filename; invalid uploads fail with Czech file/row/column diagnostics (`422 INVALID_SUPPLEMENTARY_TABLE`) while **preserving previously valid tables**. Each table offers immediate **Náhled** (preview) and **Odebrat** (remove) before extraction or build.
   - **Vytvořit automaticky:** Deterministically generate all 12 tables from a chosen simulation profile (requires explicit synthetic confirmation).
   - **Doplnit chybějící tabulky:** Keep uploaded user tables as authoritative and deterministically generate only the missing files.
5. **Execute live LLM extraction:** Click **Spustit živou extrakci**. Format Prepper parses documents sequentially in an isolated non-shell subprocess (`campusflow-prep`, `temperature=0.01`, concurrency 1) with **Pause after document**, **Resume**, **Cancel**, and bounded **Retry** (max 2 attempts/doc).
6. **Review extracted drafts & resolve ambiguities:** Open **Zobrazit extrakci** for each document to inspect `course_draft/1.0` fields against source page quotes and save structured corrections or approvals.
7. **Build, validate & activate:** Click **Vytvořit a ověřit dataset** to build `campusflow_dataset_v1.zip`, verify feasibility (`check_feasibility`), and import it via the canonical importer; then click **Použít pro plánování**.

### The 12 Supplementary Scheduling Tables

Empty templates can be downloaded directly via **Stáhnout šablony** (`GET /api/v1/preparation/bulk/templates`):

| File | Purpose |
|---|---|
| `dataset_meta.json` | Dataset identity (`dataset_id`, `revision`, `name`, `academic_period`, `data_kind`, `provenance_notes`). |
| `academic_calendar.json` | Active week `days` and equal-length daily `periods` (`start_minute`, `end_minute`). |
| `buildings.csv` | Campus building IDs and `dominant_type`. |
| `building_travel.csv` | Complete directed inter-building `travel_minutes` matrix. |
| `rooms.csv` | Room capacities, types, equipment (`pc_count`, `chemistry_count`, `electro_count`, `isolated_circuit`, `board`), and optional `unavailable_slots`. |
| `teachers.csv` | Teacher IDs, optional hard `unavailable_slots` (`day:period;...`), and soft `preferred_periods` (`p;...`). |
| `groups.csv` | Administrative study cohorts (`group_id`, `name`). |
| `agents.csv` | Logical owner agents (`agent_id`, `group_id`, `home_building_id`, `theme`). |
| `students.csv` | Student records (`student_id`, `group_id`, `enrolled_section_ids`, optional `unavailable_slots`). |
| `study_plans.csv` | Group course memberships and priorities (`P`, `PV`, `V`). |
| `sections.csv` | Parallel sections (`course_code`, `activity_type`, `section_index`, `group_ids`, `allowed_room_ids`). |
| `planning_ownership.csv` | Course component ownership and teacher assignment (`course_code`, `activity_type`, `owner_agent_id`, `teacher_id`, optional `course_id`, `explicit_blocks_per_section`, `explicit_distinct_days`). |

### Provenance, Demo Mode & Limitations

- **Extracted vs. supplied vs. derived vs. synthetic:** Syllabus extraction supplies course metadata backed by source quotes; uploaded tables are marked `supplied`; bindings derived from syllabi + profile are marked `derived`; auto-generated rooms/students/buildings are explicitly marked `generated` (synthetic supplementation **never represents real institutional records**).
- **Prepared demonstration mode (`Připravit syntetické demo`) vs. fresh live extraction:** The prepared demo replays 25 frozen PDF predictions + 3 audited corrections to build `DEMO:SEED42:MATCHED` quickly without running `qwen3.5:9b`. It is clearly labeled and never presented as fresh extraction.
- **OCR, layout compatibility & inference duration:** Format Prepper reads embedded PDF text layers (`pypdf`/`pdfplumber`) and does **not** perform OCR (image-only scans are flagged `NEEDS_OCR`). Syllabus compatibility is not universal across arbitrary institutional layouts and requires human review. In Update 1.5 verification, fresh local extraction with `qwen3.5:9b` took **87 s for 2 PDFs** (~43.5 s/document); extracting 100+ PDFs sequentially takes ~70–90 minutes.

---

## 9. Dataset Editing

Update 1.5 adds a persistent local **Dataset Editor** (`src/campusflow/http_backend/editor.py`, route `#/datasets/edit/<snapshot_id>`) restricted to the **`decision_maker`** role.

### Opening the Editor

From **Datasety**, locate **Aktivní dataset** and click **Upravit dataset**.

### Editing Capabilities & Read-Only Boundaries

| Tab | Supported Editing Operations | Guardrails & Read-Only Fields |
|---|---|---|
| **Vyučující** | View teachers, **add a teacher**, **safely remove a teacher**, add/remove **candidate competencies** (*Kompetence / Může vyučovat*), toggle **hard availability** (Day × Period grid), toggle **soft preferred periods** (`preferred_periods`). | **Actual teaching assignments** (*Vyučuje* / `Teacher.course_ids`) are strictly read-only here and reflect `Course.teacher_id`. Adding a competency **does not** assign any course to that teacher. Removing a teacher with assigned courses is blocked (`422 TEACHER_HAS_ASSIGNED_COURSES`) until every course is reassigned; the last teacher cannot be removed. |
| **Předměty a sekce** | Reassign actual course teacher (`teacher_id`), edit course `name`, toggle `distinct_days` (`H09`), edit `blocks_per_section` (deterministically adding/removing unlocked event ordinals), edit section `allowed_room_ids` (filtered by `room_type`). | Reassigning to another teacher enforces competency verification (`422 TEACHER_COMPETENCY_REQUIRED`) unless competent or explicitly confirmed (`declare_competency: true`). Locked events (`H11`) cannot lose their locked room or shrink below the locked ordinal (`422 LOCKED_EVENT_PROTECTED`). |
| **Učebny** | Edit room `capacity`, `room_type` (if compatible with referencing sections), `equipment` (`pc_count`, `chemistry_count`, `electro_count`, `isolated_circuit`, `board`), and hard `unavailable_slots` grid. | Cannot mark a room unavailable at a locked event slot (`422 LOCKED_EVENT_PROTECTED`) or change `room_type` when incompatible sections reference it (`422 INCOMPATIBLE_ROOM_TYPE`). |
| **Studenti a skupiny** | Batch-edit group `unavailable_slots` across all students in the cohort; backend also supports individual student updates (`update_student`). | UI displays the first 250 students as a read/inspect sample alongside cohort-level editing. **Read-only structural fields:** `format_version`, `dataset_id`, `data_kind`, calendar time grid, buildings & travel matrix, and agent ownership. |

### Saving Immutable Dataset Revisions

- **Separate competency sidecar:** Candidate competencies are saved in `state/competencies/<fingerprint>.json` (exportable via **Stáhnout kompetence (JSON)**) and are never injected as unknown keys into strict `campusflowai/1.0` `teachers.json`.
- **Server-side drafts & atomic batches:** Drafts persist across restarts, enforce optimistic concurrency (`expected_draft_revision`) and `request_id` idempotency, and roll back an entire batch if any mutation fails.
- **Publishing (`Uložit novou revizi`):** Rebuilds `Teacher.course_ids`, reconciles `provenance.json`, recomputes all SHA-256 digests in `catalog_manifest.json`, validates the new ZIP through canonical `importer.validate` and `importer.load`, and registers a brand-new immutable snapshot (`revision = base + 1`, new fingerprint).
- **Immutability & re-authorization:** The original dataset and all historical schedules retain their original fingerprints untouched. Any new revision of a `hybrid` dataset requires a **separate local processing authorization** before scheduling. Activate the saved revision via **Použít novou revizi pro plánování** to run scheduling against it.

---

## 10. LLM Configuration

Open **Nastavení** (`#/settings`, write access requires `decision_maker`) to manage local and optional external LLM providers (`src/campusflow/http_backend/settings.py`, `src/llm_http_templates/resources/config/providers.json`).

### Primary Workflow: Local Ollama

- **Automatic model discovery:** `GET /api/v1/settings/models` queries `http://127.0.0.1:11434/api/tags` (filtering remote `:cloud` tags) and populates the dropdown automatically.
- **Selecting models & saving:** Choose the primary scheduling model (default `qwen3.5:4b`) and optionally expand **Podrobné přiřazení rolí** to assign specific local models to `QUALITY_STRATEGY`, `PEER`, `PREFERENCE`, `PDF_EXTRACTION` (default `qwen3.5:9b`), or per-owner overrides (`O1..On`, bound to dataset fingerprint). Click **Uložit nastavení** (increments `settings.revision`).
- **Runtime binding & temperature:** Live calls request `temperature = 0.01`. Running/paused jobs stay pinned to their captured `settings_revision` and model digests so editing settings never mutates an active run mid-flight.

### Optional External Cloud Providers & Zero-Spend Safeguards

CampusFlow includes optional provider adapters with write-only secret storage (`state/provider-secrets/<ref>`, never returned in API responses) and strict zero-spending protection:

| Provider ID | Default Model in Registry | Auth / Endpoint | Current Runtime Status & Safeguards |
|---|---|---|---|
| **`ollama`** | `qwen3.5:4b` (scheduling), `qwen3.5:9b` (`PDF_EXTRACTION`) | Loopback `http://127.0.0.1:11434` (no key) | **Primary verified runtime** for all live scheduling, arbitration, and PDF extraction. |
| **`openrouter`** | `nvidia/nemotron-3.5-lightning:free` | `OPENROUTER_API_KEY` → `openrouter.ai` | Optional; requires `:free` suffix (`PAID_ROUTING_BLOCKED` otherwise) and zero-price metadata check. Metadata + fixed synthetic probe verified (`0 USD`). Real/hybrid data blocked without separate external authorization. |
| **`cloudflare`** | `@cf/meta/llama-3.3-70b-instruct-fp8-fast` | `CLOUDFLARE_API_KEY` + 32-hex `account_id` | Optional; requires verified `workers_free` account confirmation. Not live-verified in Update 1.2–1.5 without credentials. |
| **`gemini`** | `gemini-3.8-flash` | `GEMINI_API_KEY` → Google AI Studio | Optional; metadata check supported; live inference blocked by `GEMINI_PROJECT_BILLING_UNVERIFIED` because project billing tier cannot be proven from model metadata alone. |
| **`groq`** | `openai/gpt-oss-120b` | `GROQ_API_KEY` → `api.groq.com` | Optional; metadata inventory supported; live inference blocked by `GROQ_ORGANIZATION_TIER_UNVERIFIED` because organization tier cannot be proven from metadata alone. |

> **Zero-spending caveat & resolving `FREE_TIER_UNVERIFIED`:** Free-tier availability and model IDs for external providers change frequently and are **not guaranteed**. Never bypass `FREE_TIER_UNVERIFIED` or disable zero-cost guards. To resolve `FREE_TIER_UNVERIFIED` safely:
> 1. **Recommended:** Switch back to local **Ollama** (`local_only: true`, e.g., `qwen3.5:4b`), which has zero billing risk and works offline.
> 2. **If testing an optional free cloud provider (e.g., OpenRouter):** Ensure the selected model ends in `:free`, save your key in **Nastavení**, run the **Ověřit připojení** metadata check (`POST /api/v1/settings/providers/{provider}/test`), and — only if you explicitly want a zero-charge check on a fixed synthetic prompt — opt into the separately attested single synthetic probe. Note that `gemini` and `groq` intentionally remain blocked for live inference until verifiable zero-billing proof is exposed by those APIs, and `hybrid`/`real` datasets are always blocked from external transmission (`EXTERNAL_DATA_AUTHORIZATION_REQUIRED`).

---

## 11. System Architecture

CampusFlow AI runs entirely on loopback (`127.0.0.1`). Logical scheduling agents execute **in-process** within the backend's single-workload worker thread — they are logical domain ownership units, not separate OS processes or separate model weights.

```mermaid
flowchart TB
    subgraph Browser["Browser (Czech React 19 SPA)"]
        UI["Screens: Datasety, Nastavení, Plánování, Rozvrh, Výsledek, Historie, Přehled, Editor datasetu"]
    end

    subgraph Proxy["Vite Preview / Dev Server (127.0.0.1:5173)"]
        VProxy["Static ui/dist + /api/v1 Reverse Proxy"]
    end

    subgraph Backend["FastAPI Loopback HTTP Backend (127.0.0.1:8000)"]
        Boundary["LocalBoundary Middleware\n(Host/Origin, Bearer Role Auth, Bounded Bodies)"]
        Manager["Manager & Single Worker Pool\n(One Active Workload)"]
        Importer["Canonical Importer\n(phase6_4.importer validate + load)"]
        Editor["DatasetEditor\n(Persistent Drafts + Competency Sidecar)"]
        BulkSvc["Bulk & Preparation Orchestrator"]
        Settings["Provider Settings & Verification\n(5 Providers, Write-Only Secrets)"]
        Stats["Constraint Statistics Calculator\n(H01-H11 + Soft Preferences + Export)"]
    end

    subgraph Engine["Active Hybrid Engine (src/campusflow/phase6_8)"]
        Facade["HybridBackend Facade\n(H68_ACTIVE)"]
        Runtime["Runtime & Logical Owner Agents\n(In-Process, Revision-Bound Board)"]
        Recovery["Coalition Recovery +\nLAST_CHANCE_SEARCH + CaseWork"]
        Panel["3-Member Advisory Panel\n(ACADEMIC, IMPACT, FAIRNESS)"]
        CPSAT["OR-Tools CP-SAT Scoped Solver\n(phase6_4.solver)"]
        Checker["Independent H01-H11 Validator\n(phase6_4.checker)"]
    end

    subgraph Subprocess["Isolated Subprocess (No Shell)"]
        PrepCLI["campusflow-prep CLI\n(components/campusflow-data-prep/.venv)"]
    end

    subgraph Persistence["Private Local State (0700)"]
        Store["SQLite Journal + Signed HMAC Checkpoints +\nImmutable Dataset Snapshots + Drafts + Competencies"]
    end

    subgraph Providers["LLM Inference & Metadata"]
        Ollama["Local Ollama\n(http://127.0.0.1:11434)"]
        External["Optional External Free-Tier APIs\n(OpenRouter, Cloudflare, Gemini, Groq)\nMetadata / Fixed Synthetic Probe Only by Default"]
    end

    UI -- "Same-Origin\nREST + SSE" --> VProxy
    VProxy -- "Loopback Proxy\nREST + SSE" --> Boundary
    Boundary --> Manager
    Boundary --> Editor
    Boundary --> BulkSvc
    Boundary --> Settings

    Manager --> Importer
    Manager --> Facade
    Manager --> Stats
    Editor --> Importer
    BulkSvc -- "subprocess exec\n(explicit args, timeout)" --> PrepCLI

    Facade --> Runtime
    Runtime --> Recovery
    Recovery --> Panel
    Runtime --> CPSAT
    Recovery --> CPSAT
    Runtime --> Checker
    Stats --> Checker

    Manager --> Store
    Editor --> Store
    BulkSvc --> Store
    Settings --> Store

    Runtime -- "Phase66Router\n(temperature 0.01)" --> Ollama
    Panel -- "3 independent prompts" --> Ollama
    PrepCLI -- "PDF extraction\n(temperature 0.01)" --> Ollama
    Settings -- "Local inventory" --> Ollama
    Settings -- "Opt-in metadata /\nsynthetic probe" --> External
```

| Component | Module / Path | Responsibility |
|---|---|---|
| **Web Frontend** | `ui/src/` | Czech SPA, in-memory Bearer login, dataset import/preparation/editing UI, live SSE monitor, conflict decisions, constraint statistics, weekly timetable views, ZIP download. |
| **Loopback Boundary & API** | `src/campusflow/http_backend/api.py` | Enforces `Host`/`Origin`, Bearer role tokens (`observer`, `operator`, `decision_maker`), bounded bodies, and exposes 54 `/api/v1/*` REST & SSE routes. |
| **Workload Manager** | `src/campusflow/http_backend/manager.py` | Immutable dataset store, SQLite operation journal, HMAC checkpoints, single-worker pool, hybrid 24h grants, and result export packaging. |
| **Canonical Importer & Checker** | `src/campusflow/phase6_4/{importer,domain,checker}.py` | Strict `campusflowai/1.0` validation (`extra="forbid", strict=True`), immutable `Problem` model, and independent `H01–H11` verification. |
| **Active Hybrid Engine** | `src/campusflow/phase6_8/{service,engine,quality,casework,panel,interactive}.py` | Coordinates logical owner agents, LLM strategies, CP-SAT scoped solves, `LAST_CHANCE_SEARCH`, advisory panel, and checkpointed atomic board commits. |
| **Dataset Editor** | `src/campusflow/http_backend/editor.py` | Persistent `decision_maker` drafts, separate teacher competency sidecars, dependency/lock validation, and immutable revision publishing. |
| **Format Prepper Integration** | `src/campusflow/http_backend/{bulk,bulk_archive,preparation}.py`, `components/campusflow-data-prep/` | Safe PDF/table intake, isolated per-document `campusflow-prep` subprocess execution, draft review, and validated v1 ZIP packaging. |
| **Provider Registry & Settings** | `src/campusflow/http_backend/{settings,provider_verification}.py`, `src/llm_http_templates/` | Revisioned provider settings, write-only secrets, Ollama discovery, and zero-charge external verification. |

---

## 12. Multi-Agent Scheduling and Conflict Resolution

### Architectural Roles

| Concept | Role in CampusFlow AI |
|---|---|
| **Logical Scheduling Agent (Owner)** | Entity in `agents.json` representing one study group (`group_id`), owning disjoint courses (`Course.owner_agent_id`), holding `P`/`PV`/`V` priorities, and enforcing scope consent and commit approval. |
| **LLM Model** | Concrete language model (e.g., `qwen3.5:4b`) queried with compact observations and closed JSON schemas at requested temperature `0.01`. |
| **Model Provider** | Inference transport (`ollama` locally; optional external APIs gated by `local_only` and zero-spend checks). |
| **Mathematical Solver (CP-SAT)** | Exact finite-domain solver computing valid `(day, period, room)` placements within the authorized scope. |
| **Application Coordinator (`Runtime`/`Board`)** | Deterministic host enforcing locks (`H11`), protected reservations, revision-bound offers, unanimous affected-party approvals, budgets, and independent `H01–H11` verification. |

### Active Hybrid Scheduling Workflow (`H68_ACTIVE`)

```mermaid
flowchart TD
    Start(["Start Run: fresh or replan"]) --> Init["Load Immutable Problem & Initial Board\n(problem.locks / existing_schedule)"]
    Init --> Queue["Order Owner Work Lines\n(constraint_first, batches <= 6 events)"]
    Queue --> NextLine{"Unassigned Active\nEvents Remaining?"}

    NextLine -- "Yes" --> Strategy["Owner LLM Strategy Selection\n(EARLY / SPREAD / COMPACT / PREFER_TEACHER / ...)"]
    Strategy --> LocalSolve["Scoped CP-SAT Solve\n(Owner Scope + Strategy Terms)"]
    LocalSolve --> LocalOK{"Valid Offer &\nExact Approvals?"}

    LocalOK -- "Yes" --> Commit1["Atomic Board Commit\n(Revision + 1, Checkpoint)"]
    Commit1 --> NextLine

    LocalOK -- "No" --> Coalition["Coalition Formation & Negotiation\n(Blocking Owners, Max 3 Owners / 12 Events)"]
    Coalition --> PeerCheck{"Host Peer\nPreference?"}
    PeerCheck -- "Yes" --> PeerNeg["Semantic Coalition Negotiation\n(COUNTER_PREFERRED / ACCEPT)"]
    PeerCheck -- "No" --> CoalSolve["Coalition CP-SAT Solve +\nUnanimous Affected-Party Consent"]
    PeerNeg --> CoalSolve

    CoalSolve --> CoalOK{"Committed?"}
    CoalOK -- "Yes" --> Commit2["Atomic Coalition Commit"]
    Commit2 --> NextLine

    CoalOK -- "No" --> Fallback{"Retry / Deterministic\nFallback Available?\n(< 5 failures)"}
    Fallback -- "Yes" --> NextLine
    Fallback -- "No" --> LastChance{"Automatic LAST_CHANCE_SEARCH\nEnabled & Budget Reserved?"}

    LastChance -- "Yes" --> LC1["Phase 1: FREE_SLOT\n(Ignore EARLY & Soft Preferences,\nPreserve All H01-H11 & Locks)"]
    LC1 --> LC2["Phase 2: CONFLICT_CLOSURE\n(Bounded 1-to-3 Owner Relocations,\nMIN_DISRUPTION)"]
    LC2 --> LCOK{"All Active Events\nAssigned?"}
    LCOK -- "Yes" --> Quality
    LCOK -- "No" --> Handoff["Escalate to HUMAN_HANDOFF\n(Signed Case Packet)"]

    LastChance -- "No" --> Handoff

    NextLine -- "No (All Active Assigned)" --> Quality["Post-Feasibility Quality Optimization\n(LLM QUALITY_STRATEGY + Scoped CP-SAT\nLexicographic / Fairness Quality Gate)"]
    Quality --> Validate["Independent H01-H11 Replay &\nConstraint Statistics Calculation"]
    Validate --> Done(["DONE / SCOPED_REVIEW\nExportable ZIP"])
```

### Conflict Resolution Lifecycle

1. **Local & Coalition Repair:** Each owner attempts local placement under its LLM-chosen strategy, then escalates to bounded coalitions with blocking owners (up to 3 owners / 12 events) requiring unanimous consent and approval.
2. **Automatic `LAST_CHANCE_SEARCH` (Update 1.4):** After 5 failed attempts on a conflict lineage, before involving a human, the engine executes bounded deterministic recovery inside the global budget:
   - `FREE_SLOT`: Searches the full hard-legal domain ignoring reversible `EARLY` narrowing and `Teacher.preferred_periods` while strictly preserving `H01–H11`, locks, vetoes, and consents.
   - `CONFLICT_CLOSURE`: Tests bounded relocations (`MIN_DISRUPTION`) of movable blocking events.
   - Last-chance commits are recorded transparently as `source="DETERMINISTIC"` — never as LLM decisions or silent fallbacks.
3. **Human Handoff & Diagnostic Probes (`DIAGNOSE`):** Remaining conflicts pause in `HUMAN_HANDOFF`. Bounded read-only CP-SAT probes (up to 8 probes / 32 s) compute verified alternatives (`CaseCandidate`) and eligible deferral previews (`CaseProposal`).
4. **Three-Member Advisory Arbitration Panel (`ADVISE`):** Independent local LLM prompts evaluate the sealed evidence packet from **`ACADEMIC`**, **`IMPACT`**, and **`FAIRNESS`** perspectives. Votes must cite host-verified fact IDs; majority requires ≥2 matching valid votes (`UNANIMOUS` 3/3 or `MAJORITY` 2/3). **Advisory votes are strictly non-binding and never override hard constraints, locks, or ownership consents.**
5. **Click-Only Human Decision (`decision_maker`):** Without mandatory typed confirmation phrases, the user may apply a verified alternative (`APPLY_CANDIDATE`), authorize a bounded new recovery round (`START_NEW_ROUND`, up to 5 extra probes; legacy exhausted `RESUME` is blocked with `RECOVERY_ROUND_AUTHORIZATION_REQUIRED`), defer an eligible section and continue (`EXCLUDE_FOR_MANUAL_WORK` — *Vynechat a pokračovat*, creating a linked child run that continues scheduling remaining events under the cumulative budget while keeping original completeness truthful), pause (`DEFER`), or abort (`ABORT`).

---

## 13. Dataset Format

CampusFlow AI enforces the strict canonical contract **`campusflowai/1.0`** (`src/campusflow/phase6_4/domain.py` & `importer.py`). Full normative specifications live in [docs/CampusFlowAI_DATASET_FORMAT_v1.0.md](docs/CampusFlowAI_DATASET_FORMAT_v1.0.md) and machine-readable schemas in [experimental/phase6.4/schemas/](experimental/phase6.4/schemas/).

### Normalized ZIP Files (Flat Root, Max 16 MiB, UTF-8 JSON)

| File | Required | Role |
|---|---|---|
| `catalog_manifest.json` | Yes | `format_version` (`campusflowai/1.0`), `dataset_id`, `revision`, `name`, `academic_period`, `data_kind` (`real`\|`hybrid`\|`synthetic`), and SHA-256 digests of all other files. Its own SHA-256 is the immutable **dataset fingerprint**. |
| `calendar.json` | Yes | Active week `days` (`0..6`) and equal-length non-overlapping `periods` (`period`, `start_minute`, `end_minute`). |
| `buildings.json` | Yes | Buildings and complete directed `travel_minutes` matrix (`0` diagonal). |
| `rooms.json` | Yes | Room capacities, `room_type`, equipment counts/board, and hard `unavailable_slots`. |
| `teachers.json` | Yes | Teachers, reverse index `course_ids`, hard `unavailable_slots`, and soft `preferred_periods`. |
| `groups.json` | Yes | Administrative student groups (`group_id`, `name`). |
| `students.json` | Yes | Individual students, group membership, `enrolled_section_ids`, and hard `unavailable_slots`. |
| `agents.json` | Yes | Logical planning agents (1:1 `group_id`), `home_building_id`, `theme`, and `P`/`PV`/`V` course memberships. |
| `courses.json` | Yes | Schedulable course components (`owner_agent_id`, `teacher_id`, `room_type`, `blocks_per_section`, `distinct_days`). |
| `sections.json` | Yes | Parallel sections (`group_ids`, `allowed_room_ids`). |
| `events.json` | Yes | Atomic required weekly blocks (`event_id`, `section_id`, `ordinal`). |
| `existing_schedule.json` | Optional | Pre-existing assignments and `locked: true` reservations (`H11`, required for `replan`/`validate_existing`). |
| `provenance.json` | Optional | Structured `sources` and JSON-Pointer `assumptions`. |

```mermaid
erDiagram
    BUILDING ||--o{ ROOM : contains
    BUILDING ||--o{ AGENT : home_building
    GROUP ||--|| AGENT : represented_by
    GROUP ||--o{ STUDENT : contains
    AGENT ||--o{ COURSE : owns
    TEACHER ||--o{ COURSE : teaches
    COURSE ||--o{ SECTION : splits_into
    SECTION ||--o{ EVENT : requires_blocks
    SECTION }o--o{ ROOM : allowed_rooms
    STUDENT }o--o{ SECTION : enrolled_in
    EVENT ||--o| EXISTING_ASSIGNMENT : optional_lock
```

---

## 14. Constraint Validation and Statistics

### Independent Hard Constraint Rules (`H01–H11`)

Verified independently by `src/campusflow/phase6_4/checker.py` (zero CP-SAT imports):

| Rule | Czech Label | Definition | Statistics Denominator |
|---|---|---|---|
| **H01** | Úplnost a platnost přiřazení | Every active-scope event assigned exactly once to a known event, valid slot, and known room. | Active-scope events + invalid/duplicate entries |
| **H02** | Způsobilost učebny a typ učebny | `room_id in Section.allowed_room_ids` and `Room.room_type == Course.room_type`. | Scheduled events |
| **H03** | Kapacita učebny | `Room.capacity >= len(section_students)`. | Scheduled events |
| **H04** | Vybavení učebny | `COMPUTER`/`CHEMISTRY`/`ELECTRO` equipment counts cover demand (+ `isolated_circuit` for `ELECTRO`). | Scheduled events |
| **H05** | Kolize učebny ve stejném čase | At most one event per `(room_id, day, period)`. | Occupied room-slot buckets |
| **H06** | Kolize vyučujícího ve stejném čase | At most one event per `(teacher_id, day, period)`. | Occupied teacher-slot buckets |
| **H07** | Kolize studenta ve stejném čase | At most one event per `(student_id, day, period)`. | Occupied student-slot buckets |
| **H08** | Časová nedostupnost | Assigned `(day, period)` not in `unavailable_slots` of room, teacher, or enrolled students. | Scheduled events |
| **H09** | Výuka paralelky v různé dny | For `distinct_days == true`, no two events of the same section on the same day. | Occupied `(section_id, day)` buckets (`N/A` if 0) |
| **H10** | Čas přesunu mezi budovami | Consecutive same-day participant events satisfy `next.start_minute - prev.end_minute >= travel_minutes[prev.b][next.b]`. | Consecutive same-day participant pairs (`N/A` if 0) |
| **H11** | Neměnné zamčené rezervace | Every `locked: true` entry remains at its exact `(day, period, room_id)`. | `len(problem.locks)` (`N/A` if 0) |

### Update 1.5 Constraint Statistics & Export Contents

Computed deterministically by `src/campusflow/http_backend/statistics.py` and exported in `constraint-statistics.json`:

- **Hard constraint compliance:** Any single violation marks the schedule invalid regardless of aggregate percentage. A **truthful rounding guard** (`truthful_percentage`) caps any non-zero violation rule/aggregate at `99.9%` so violations can never round up to `100.0%`.
- **Soft preference satisfaction (`Teacher.preferred_periods`):**
  - Evaluates only scheduled events whose teacher declares non-empty `preferred_periods`.
  - Formula: `100 * satisfied / (satisfied + violated)` (`null` / `N/A` when denominator is 0).
  - Events with empty `preferred_periods` are reported separately as `not_applicable_events`; unscheduled/deferred events are reported as `not_evaluated_missing` (never counted as satisfied). Cross-checked against `planning.measure(problem, schedule)["potential"][3]`.
  - Unsupported preference types (e.g., student time preferences or day-specific preferences) are not fabricated.
- **Completeness separation:**
  - `original_completeness = 100 * original_assigned / original_total` (always uses the original catalog denominator).
  - `retained_completeness = 100 * retained_assigned / retained_total` (shown separately when events were deferred; a valid reduced scope `SCOPED_REVIEW` is never presented as a complete solution of the original dataset).
- **Objective quality metrics (in natural units, not percentages):** `student_idle_minutes` (`min`), `teacher_idle_minutes` (`min`), `total_travel_minutes` (`min`), `teacher_preference_violations` (`events`), and `unused_booked_seats` (`seats`).
- **Result export ZIP (`GET /api/v1/runs/{run_id}/export`, verified with `X-Content-SHA256`):** Includes `result_manifest.json`, `schedule.json`, `validation-report.json`, `quality-report.json`, `constraint-statistics.json`, and `deferred-events.json` when events were deferred.

---

## 15. HTTP API

The loopback FastAPI backend serves **54 routes** under **`/api/v1`** (`Cache-Control: no-store`, strict Pydantic DTOs).

- **Live authoritative OpenAPI schema:** `GET http://127.0.0.1:8000/api/v1/openapi.json`
- **Detailed backend docs:** [docs/backend/API.md](docs/backend/API.md), [docs/backend/ROUTE-MAP.md](docs/backend/ROUTE-MAP.md), and historical static snapshot [docs/backend/openapi.json](docs/backend/openapi.json) *(older than live Update 1.4–1.5 routes)*.
- **Authentication:** All routes except `/api/v1/health`, `/api/v1/ready`, and `/api/v1/openapi.json` require `Authorization: Bearer <role-token>` plus a trusted loopback `Host`/`Origin`.

| Group | Key Routes (`/api/v1/...`) | Minimum Role |
|---|---|---|
| **Health & Capabilities** | `GET /health`, `GET /ready`, `GET /capabilities` | Open / authenticated |
| **Dataset Import & Grants** | `POST /datasets/import`, `GET /imports/{import_id}`, `POST /imports/{import_id}/local-simulation-grant[/revoke]`, `GET /datasets[/{snapshot_id}[/export]]`, `POST /datasets/{snapshot_id}/check-run` | `operator`+ (grants: `decision_maker`) |
| **Dataset Editor (1.5)** | `POST /datasets/{snapshot_id}/drafts`, `GET /datasets/drafts[/{draft_id}]`, `POST /datasets/drafts/{draft_id}/{mutate,save,discard}`, `GET /datasets/{snapshot_id}/competencies` | `decision_maker` |
| **Scheduling & Streaming** | `POST/GET /runs`, `GET /runs/{run_id}`, `GET /jobs/{job_id}`, `GET /runs/{run_id}/{events,events/stream,schedule}`, `POST /runs/{run_id}/commands` | Read: any / Write: `operator`+ |
| **Conflicts & Feedback** | `GET /runs/{run_id}/cases/{case_id}`, `POST /runs/{run_id}/cases/{case_id}/{decision,work}`, `POST /runs/{run_id}/feedback/{preview,approve}` | `decision_maker` |
| **Results & Export** | `GET /runs/{run_id}/result`, `GET /runs/{run_id}/export` | Read: any / Export: `operator`+ |
| **Provider Settings** | `GET /settings/{providers,models,config}`, `POST /settings/config`, `POST /settings/providers/{provider}/test` | Read: any / Write: `decision_maker` |
| **Data Preparation (Bulk)** | `POST/GET /preparation/jobs[/{job_id}[/cancel]]`, `POST/GET /preparation/bulk`, `GET /preparation/bulk/templates`, `GET /preparation/bulk/{job_id}`, `POST .../control`, `.../tables[/remove]`, `.../review`, `.../build`, `.../use`, `.../delete`, `GET .../documents/{number}`, `.../supplementary[/{name}]`, `.../dataset` | `operator`+ |

```bash
# Example: load token privately and check backend readiness + import synthetic demo
read -rs CAMPUSFLOW_TOKEN < .local/app/decision_maker.token
curl -sS http://127.0.0.1:8000/api/v1/ready
curl -sS -X POST http://127.0.0.1:8000/api/v1/datasets/import \
  -H "Authorization: Bearer $CAMPUSFLOW_TOKEN" \
  -F "file=@components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip"
```

---

## 16. Repository Structure

```text
campus-flow-ai/
├── README.md                             # Canonical project documentation (this file)
├── MENDELU_LARGE_campusflow_v1.zip       # Primary normalized demonstration dataset (268 events, campusflowai/1.0)
├── setup.sh                              # One-command installer (.venv, Format Prepper .venv, ui/dist)
├── start.sh                              # Local loopback launcher (FastAPI backend + Vite preview)
├── pyproject.toml                        # Core Python package declaration (campusflow + llm_http_templates)
├── requirements-lock.txt                 # Pinned Python dependencies (ortools, pydantic, httpx, pytest, ...)
├── integration/
│   └── backend/
│       ├── config.example.toml           # Default loopback origins and Ollama model configuration
│       └── requirements.txt              # FastAPI / Uvicorn / python-multipart pins
├── src/
│   ├── campusflow/
│   │   ├── domain/ agents/ coordination/ solver/ validation/   # Early phase foundations (Phases 1–3)
│   │   ├── phase4/ phase5/ phase6/ phase6_1/ phase6_2/ phase6_3/
│   │   ├── phase6_4/                     # Canonical campusflowai/1.0 domain, importer, CP-SAT solver, H01-H11 checker, Board
│   │   ├── phase6_5/                     # Local simulation HostPolicy, hybrid MENDELU intake, owner recovery limits
│   │   ├── phase6_6/                     # Transport router, campaign ledger, strategic action decoding
│   │   ├── phase6_7/                     # Conflict evidence graph, Quality Opportunity Index, LNS hotspot probes
│   │   ├── phase6_8/                     # Active hybrid runtime H68_ACTIVE, LAST_CHANCE_SEARCH, casework, 3-member panel
│   │   ├── providers/                    # Ollama & optional free-tier external provider adapters
│   │   └── http_backend/                 # FastAPI app, Manager, Bulk/Preparation, DatasetEditor, Settings, Statistics
│   └── llm_http_templates/               # Verified provider HTTP templates & strict request renderer
├── components/
│   └── campusflow-data-prep/             # Standalone Format Prepper CLI (campusflow-prep), demo ZIP, and tests
│       └── data/demo/output/campusflow_dataset_v1.zip  # Git-tracked synthetic demonstration dataset (54 events)
├── ui/
│   ├── package.json                      # React 19, TypeScript, Vite 8, Vitest 5
│   ├── vite.config.ts                    # Loopback /api/v1 reverse proxy
│   └── src/                              # Czech SPA (screens, components, HTTP/SSE adapter, test-only mock adapter)
├── experimental/
│   └── phase6.4/                         # Canonical JSON Schemas and tiny 3-event fixture
├── tests/                                # Engine, Phase 6.4–6.8, HTTP backend, and Update 1.1–1.5 pytest suites
├── tools/                                # Smoke tests and verification helpers
└── docs/
    ├── INSTALLATION.md                   # Extended installation & multi-instance setup guide
    ├── TROUBLESHOOTING.md                # Extended diagnostics and recovery handbook
    ├── CampusFlowAI_DATASET_FORMAT_v1.0.md
    ├── assets/readme/                    # 14 verified screenshots referenced by this README
    ├── backend/                          # Backend API notes, route map, historical OpenAPI snapshot
    └── integration/
        ├── QUICKSTART.md                 # Concise Czech quickstart aligned with Update 1.5
        ├── INTEGRATION-REPORT.md         # Initial full-application integration report
        ├── update-1.1/ .. update-1.5/    # Update reports, test logs, and illustrated walkthroughs
        └── final/
            ├── final_final.md            # Comprehensive Czech research & project history (Phases 1–6.8 + Updates 1.1–1.5)
            ├── PROGRESS.md               # Final documentation & reproducibility log
            └── DOCUMENTATION-REPORT.md   # Final Czech documentation & reproducibility verification report
```

---

## 17. Testing

Automated test suites (deterministic unit/integration tests + test-only mock doubles) are kept strictly separate from live Ollama/browser runs and independent schedule validation.

### Verification Commands

```bash
# 1. Engine, Phase 6.4–6.8, HTTP backend, and Update 1.1–1.5 pytest suite
.venv/bin/pytest -q tests/

# 2. Format Prepper CLI & supplementary table tests
(cd components/campusflow-data-prep && .venv/bin/pytest -q tests/)

# 3. Frontend unit & adapter Vitest suite
npm --prefix ui test -- --run

# 4. Frontend TypeScript check & production build
npm --prefix ui run build
```

### Verified Test Suite & Reproducibility Results

Each suite is reported individually without summing overlapping scopes (Update 1.5 baseline in [docs/integration/update-1.5/TEST-RESULTS.md](docs/integration/update-1.5/TEST-RESULTS.md); fresh isolated reproducibility check recorded in [docs/integration/final/DOCUMENTATION-REPORT.md](docs/integration/final/DOCUMENTATION-REPORT.md)):

| Verification Suite | Verified Result | Notes |
|---|---|---|
| Engine & HTTP Backend (`tests/`) | **139 passed, 8 skipped, 0 failed** (Update 1.5, `24938ef`) | 8 skipped tests are environment-gated optional tests requiring host-local Phase 6.5 authorization files or external fixtures outside Git. |
| Format Prepper (`components/campusflow-data-prep/tests/`) | **49 passed, 0 failed** (Update 1.5, `24938ef`) | Covers schemas, PDF text normalization, supplementary CSV/JSON upload/merge, automatic generation, and feasibility checks. |
| Frontend Vitest (`ui/src/**/*.test.ts`) | **8 test files / 33 passed, 0 failed** (Update 1.5, `24938ef`) | Covers schedule grid, SSE reducer, store persistence/reconnection, CSV/diff export, and Czech UI logic. |
| Frontend Production Build (`npm --prefix ui run build`) | **PASS** (`0` errors) | `tsc --noEmit` + Vite 8 production bundle. |
| Update 1.5 Live Browser Walkthrough (Chrome + Ollama) | **PASS** (23 screenshots, `0` console errors) | Verified 113-PDF + 12-table intake, fresh 2-PDF `qwen3.5:9b` extraction (`87 s`), dataset editor rev 2 → 3 (`54/54`), and `MENDELU LARGE` (`268/268`, `100.0%` hard, `51.5%` soft). |
| Isolated Reproducibility Verification (Final Documentation, 2026-12-13) | **PASS** (disposable state & ports `18260`/`15260`, live Ollama `qwen3.5:4b`) | Fresh `start.sh` ready in `1.68 s`; `MENDELU_LARGE_campusflow_v1.zip` enforced HTTP `403 LOCAL_SIMULATION_GRANT_REQUIRED`, then after grant completed **`268/268`** (`DONE`, `40.31 s`, `0/21,267` hard violations, `51.5%` soft, `20/20` LLM, `5` last-chance, `0` fallbacks, export SHA-256 matched); tracked `campusflow_dataset_v1.zip` completed **`54/54`** (`DONE`, `7.62 s`, `0/1,288` hard violations, `37.0%` soft, `5/5` LLM, `0` fallbacks, export SHA-256 matched); clean `Ctrl-C` (`SIGINT`) shutdown. |

---

## 18. Research and Experimental History

> **Comprehensive Czech project history:** For the full experimental narrative, detailed Phase 1–6.8 measurements, negative results, and source registry `[E01]–[E24]`, read [**`docs/integration/final/final_final.md`**](docs/integration/final/final_final.md) (preserved intact without altering historical figures). Note that individual early-phase historical evidence ZIPs referenced as `[E01]–[E17]` in `final_final.md` are archived outside this Git repository; current repository code and `docs/integration/` reports are authoritative for Update 1.0–1.5 behavior.

### Project Evolution Summary (Phases 1–6.8 & Updates 1.0–1.5)

| Stage | Core Research / Engineering Focus | Key Verified Findings & Why the Architecture Evolved |
|---|---|---|
| **Phases 1–2.2** | Decentralized local CP-SAT prototype (`campus-v2`, 52 events), shared versioned `Board`, independent validator, portable 5-provider HTTP template library. | Proved host-enforced transactional safety and live multi-provider HTTP calls; small monotonic local repairs stagnated (`15 → 7` conflicts) while central CP-SAT reached `0`, motivating coalition scopes. |
| **Phases 3–5B** | Dependency-driven bounded coalitions, larger synthetic `campus-v4` (132 events, 30 scenarios), owner utility/fairness/veto/counter-offer protocols, local (`qwen3.5:4b/9b`, `deepseek-r1:8b`) and cloud pilots. | Proved bounded coalitions resolve multi-owner deadlocks (`2–5` owners) and small Qwen models emit valid strategic actions (`qwen3.5:4b` `2/2`, `9b` `7/8`, while `deepseek-r1:8b` timed out `0/6`). Did **not** prove general LLM superiority over equally constrained deterministic baselines. |
| **Phases 6–6.3** | Active typed tool intents with self-repair, 5-attempt escalation limit, protected-reservation release study, evidence-grounded advisory arbitration, and post-feasibility quality optimization. | Showed closed typed protocols + repair raised Qwen first/repaired validity to `8/8` on holdout; separated feasibility from post-feasibility quality optimization (`240 → 30 min` student idle reduction on a 2-owner case). |
| **Phases 6.4–6.5** | Public `campusflowai/1.0` contract, strict importer, `H01–H11` checker with directed inter-building travel, and local-simulation migration of hybrid MENDELU catalogs (`C04` 38, `C02` 133, `C01` 268 events). | Decoupled engine from fixed synthetic campus; validated `C04`/`C02`/`C01` feasibility locally (`A65`: `0.25 s`, `3.09 s`, `8.12 s`) under fingerprint-bound `HostPolicy`. |
| **Phases 6.6–6.7** | **Key negative result:** Strict LLM autonomy (`R66`) vs. strong deterministic `D66` (`constraint_first`) on MENDELU; redesigned compact closed-schema protocol `R67` + conflict evidence graph + portfolio. | All 9 strict `R66` runs on MENDELU remained incomplete (`0–42` events; Qwen 9B on `C01` reached `42/268` in `286.3 s`), while `D66` solved `C01` in `~3.4 s`. Compact `R67` raised holdout first-try validity from `1/8 → 8/8` (`4B`) and `5/8 → 8/8` (`9B`), yet causal replays showed `0` gains over equally informed `D67-portfolio`. |
| **Phase 6.8 + Backend** | Active hybrid policy `H68_ACTIVE` (every eligible owner invokes local LLM strategy before CP-SAT batch execution), signed checkpoints, and FastAPI/Uvicorn loopback HTTP API. | Completed `C04` (`38/38`, `9.95 s`), `C02` (`133/133`, `14.80 s`), and `C01` (`268/268`, `30.86 s`, 1 deterministic repair commit) with `63` live `qwen3.5:4b` calls; achieved `LOCAL_UI_INTEGRATION_GO`. |
| **Integration 1.0 & Updates 1.1–1.2** | Merged `engine`, `ui`, and `format-prepper`; added bulk PDF jobs, 5-provider settings UI, 24h in-app `decision_maker` hybrid grants, and automatic table generation. | Completed `DEMO:SEED42:MATCHED` (`54/54`); first authorized in-app `MENDELU LARGE` run reached **`262/268`** (`HUMAN_HANDOFF`, `0` hard violations on partial board) — driving Updates 1.3–1.4. |
| **Update 1.3** | Human-authorized recovery rounds, bounded diagnostic CP-SAT probes, 3-member advisory panel (`ACADEMIC`/`IMPACT`/`FAIRNESS`), and audited section deferral. | Verified 3/3 valid live advisory votes (`qwen3.5:4b`) on synthetic conflict; `MENDELU LARGE` still halted at `262/268` within 6–7 event local probes. |
| **Update 1.4** | Automatic two-phase `LAST_CHANCE_SEARCH` outside soft preferences, click-only conflict decisions, genuine continuation after deferral, and simplified Czech UI. | **LARGE breakthrough:** `MENDELU LARGE` progressed from `262/268` to **`268/268` valid complete (`DONE`)** in `46 s` via 5 `LAST_CHANCE_SEARCH` commits, `20` LLM decisions, and `0` fallbacks. |
| **Update 1.5** | Fixed supplementary table uploads (individual CSV/JSON, single-folder ZIP, immediate preview, atomic merge), local Dataset Editor with separate competency sidecar & immutable revisions, and truthful backend constraint statistics (`constraint-statistics.json`). | Verified 113-PDF + 12-table intake, fresh 2-PDF extraction (`qwen3.5:9b`, `87 s`), edited SMALL rev 3 (`54/54`, `29.6%` soft), and authorized LARGE (`268/268`, `100.0%` hard, `51.5%` soft) end-to-end in Chrome. |

### Representative Verified Experimental Results (Updates 1.2–1.5)

| Dataset (ID / Rev / Kind) | Update & Policy | Local Model (`T=0.01`) | Completeness | Hard Validation (`H01–H11`) | Soft Preferences (`Teacher.preferred_periods`) | LLM & Recovery |
|---|---|---|---|---|---|---|
| `DEMO:SEED42:MATCHED` rev 2 (`synthetic`, 54 events) | Update 1.5, `H68_ACTIVE` | `qwen3.5:4b` | `DONE` **54/54** (`100.0%`) | `100.0%` (`0` violations) | `37.0%` (`20/54` satisfied, `34` violated) | `5` LLM (`5/5` owners), `0` fallbacks |
| `DEMO:SEED42:MATCHED` rev 3 edited (`synthetic`, 54 events, 8 teachers) | Update 1.5, `H68_ACTIVE` | `qwen3.5:4b` | `DONE` **54/54** (`100.0%`) | `100.0%` (`0` violations) | `29.6%` (`16/54` satisfied, `38` violated) | `5` LLM (`5/5` owners), `0` fallbacks |
| `MENDELU:LARGE:SEED42:EXPANDED-LECTURE` rev 1 (`hybrid`, 268 events) | Update 1.2–1.3 *(pre-last-chance)* | `qwen3.5:4b` | `HUMAN_HANDOFF` **262/268** (`97.8%`) | `0` violations on partial board; `H01` incomplete | *(not reported as % in 1.2/1.3)* | `19` LLM (`19/19` owners); 8 diagnostic probes `INFEASIBLE` |
| `MENDELU:LARGE:SEED42:EXPANDED-LECTURE` rev 1 (`hybrid`, 268 events) | Update 1.4 *(with `LAST_CHANCE_SEARCH`)* | `qwen3.5:4b` | `DONE` **268/268** (`100.0%`) | `100.0%` (`0` violations) | 2 last-chance placements outside `preferred_periods` | `20` LLM, `5` last-chance commits, `24` quality probes (`46 s`) |
| `MENDELU:LARGE:SEED42:EXPANDED-LECTURE` rev 1 (`hybrid`, 268 events) | Update 1.5 *(with WP3 statistics)* | `qwen3.5:4b` | `DONE` **268/268** (`100.0%`) | `100.0%` (`0` violations) | **`51.5%`** (`138/268` satisfied, `130` violated) | `20` LLM (`19/19` owners), `5` last-chance, `24` quality probes, `0` fallbacks |
| `SYN:UPDATE14:CONFLICT-DEMO` (`synthetic`, 5 events) | Update 1.4, deferral | `qwen3.5:4b` | Child **`4/4` retained** (`4/5` original, `1` deferred) | `retained_scope_valid: true`, `original_complete: false` | — | Verified click-only deferral + `deferred-events.json` |

### Key Negative Findings & Research Conclusion

- **No general LLM superiority over deterministic CP-SAT:** Active local LLM participation (`100%` eligible owner coverage, zero fallbacks) is repeatedly demonstrated, yet strong deterministic policies (`D66`, `D67-portfolio`, `LAST_CHANCE_SEARCH`) are faster and were necessary to close the final 6 events (`262/268 → 268/268`) on `MENDELU LARGE`.
- **Moderate soft preference satisfaction (`29.6%–51.5%`):** Hard feasibility always comes first, and the lexicographic quality potential prioritizes student idle time, teacher idle time, and inter-building travel ahead of `Teacher.preferred_periods`.
- **Principal contribution:** CampusFlow AI demonstrates a safe, auditable hybrid architecture in which LLMs serve as bounded strategic and advisory participants while exact constraint satisfaction, ownership governance, and independent `H01–H11` verification remain strictly enforced outside the LLM.

---

## 19. Security and Deployment Boundaries

CampusFlow AI is a **single-host local research and demonstration application**, not a multi-tenant or certified institutional deployment:

- **Loopback-only binding & Origin/Host boundary:** Backend binds exclusively to `127.0.0.1`. `LocalBoundary` rejects untrusted `Host`/`Origin` headers (`403`), duplicate sensitive headers (`400`), and oversized bodies (`413`).
- **Role Bearer tokens:** `init` creates three 256-bit tokens (`observer.token`, `operator.token`, `decision_maker.token`) with `0600` permissions in a `0700` state directory. Tokens stay in browser memory only.
- **Fingerprint-bound hybrid grants:** `hybrid` datasets require explicit `decision_maker` 24-hour local authorization bound to that exact SHA-256 fingerprint; edited hybrid revisions require fresh authorization.
- **External data isolation & zero-spend protection:** `local_only: true` by default; `hybrid`/`real` datasets are blocked from external providers; external API keys are write-only under `state/provider-secrets/`.
- **Archive safety & subprocess isolation:** Strict 16 MiB ZIP limits, expansion-ratio checks, NFC collision checks, symlink/encryption/path-traversal rejection, and non-shell `campusflow-prep` invocation.
- **Signed audit trail:** HMAC-signed checkpoints (`checkpoint.key`), verified offer hashes/consents, and immutable dataset/run history.

---

## 20. Troubleshooting

For extended diagnostic commands and recovery steps, see [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md). Never disable hard constraints, authorization checks, or provider free-tier guards as a workaround.

| Problem / Symptom | Likely Cause | Diagnostic Check | Safe Resolution |
|---|---|---|---|
| `git: command not found` | Git is not installed (or macOS Command Line Tools missing). | `git --version` | On macOS run `xcode-select --install` or `brew install git`. |
| `python3.12: command not found` or `Python 3.12+ is required` | Python 3.12+ is missing or `PYTHON_BIN` points to an older Python. | `python3.12 --version` or `which python3` | Install Python 3.12 (`brew install python@3.12`) and run `PYTHON_BIN=python3.12 bash setup.sh`. |
| `setup.sh` / `start.sh` exits immediately on `node` check | Node.js is missing or older than v22. | `node --version` | Install Node.js 22+ (`brew install node`) and re-run `setup.sh`. |
| `pip install` or `npm ci` fails during `setup.sh` | Offline network, transient registry error, or stale environment. | Inspect exact pip/npm stderr output | Ensure internet access during initial setup, verify Python 3.12 + Node 22+, and re-run `PYTHON_BIN=python3.12 bash setup.sh`. |
| `npm --prefix ui run build` fails | Corrupted `ui/node_modules` or unsupported Node version. | `node --version && npm --prefix ui run build` | Confirm Node 22+, re-run `npm --prefix ui ci && npm --prefix ui run build`. |
| `/api/v1/ready` shows Ollama unreachable or no models in *Nastavení* | Ollama daemon is not running on `127.0.0.1:11434`. | `curl -sS http://127.0.0.1:11434/api/tags` | Launch the Ollama app or run `ollama serve` in a separate terminal, then refresh *Nastavení*. |
| Required model missing (`qwen3.5:4b` or `qwen3.5:9b`) | Model weights not pulled into local Ollama yet. | `ollama list` | Run `ollama pull qwen3.5:4b` (and `ollama pull qwen3.5:9b` only if using PDF extraction). |
| `Loopback port 8000 is occupied` or `port 5173 is occupied` | Another CampusFlow instance or service is already bound to that port. | `lsof -nP -iTCP:8000 -iTCP:5173 -sTCP:LISTEN` | Stop the other instance with `Ctrl-C`, or launch on custom ports with a TOML copy listing the new frontend origin (`CAMPUSFLOW_BACKEND_PORT`, `CAMPUSFLOW_FRONTEND_PORT`, `CAMPUSFLOW_CONFIG`, `CAMPUSFLOW_STATE`, `CAMPUSFLOW_BYPASS_LOCK=1`). |
| Browser shows backend unavailable / network error | `start.sh` stopped or was never started, or wrong URL opened. | `curl -sS http://127.0.0.1:8000/api/v1/health` | Run `bash start.sh` and open the exact `http://127.0.0.1:<port>` URL it prints. |
| Cannot find `.local/app/decision_maker.token` in macOS file picker | `.local` is a hidden dot-directory, or `CAMPUSFLOW_STATE` is customized. | Check the terminal line `Open the local access file ...` | Press **`Cmd + Shift + .`** in Finder/file picker to reveal hidden folders, or navigate to the exact path printed by `start.sh`. |
| HTTP `401` / authentication fails | Wrong file selected (not a `.token` file), token belongs to a different `CAMPUSFLOW_STATE`, or page was reloaded. | Verify the selected file path matches `start.sh` output | Re-select `decision_maker.token` from the active `CAMPUSFLOW_STATE` directory. |
| Dataset editor / settings / conflict decision blocked (`403`) | Signed in with `observer.token` or `operator.token`. | Check active role shown in the UI | Log in with `decision_maker.token`. |
| Dataset import rejected (`422` / invalid ZIP) | Corrupted ZIP, nested folder instead of flat root JSONs, or non-`campusflowai/1.0` archive. | Click **Diagnostický report** | Import a valid `campusflowai/1.0` ZIP (such as `campusflow_dataset_v1.zip`) without re-zipping it inside a subfolder. |
| Uploaded PDF syllabi ZIP into **Import hotového datasetu** | Main importer accepts normalized `campusflowai/1.0` JSON ZIPs only, not raw PDFs. | Inspect import error listing missing `catalog_manifest.json` | Expand **Příprava vlastního datasetu z PDF nebo ukázkových dat** → **Vytvořit vlastní dataset z PDF a tabulek** and upload PDFs there. |
| Missing supplementary tables or `422 INVALID_SUPPLEMENTARY_TABLE` | One or more of the 12 CSV/JSON tables are missing, have wrong columns, or contain invalid slot/ID values. | Read the Czech file/row/column diagnostic; click **Stáhnout šablony** | Fix and re-upload only the invalid CSV/JSON file (previously valid tables are preserved automatically), or select **Doplnit chybějící tabulky** / **Vytvořit automaticky**. |
| `LOCAL_SIMULATION_GRANT_REQUIRED` | Imported dataset has `data_kind: "hybrid"` (or is a newly edited hybrid revision) without a 24h local grant. | Check banner on **Datasety** | Sign in as `decision_maker` and click **Povolit lokální zpracování** on **Datasety**. |
| `FREE_TIER_UNVERIFIED` / `PAID_ROUTING_BLOCKED` | External cloud provider billing/free-tier cannot be verified or model lacks `:free` suffix. | Inspect provider status in **Nastavení** | Use local **Ollama** (`qwen3.5:4b`) for all scheduling/extraction; for optional OpenRouter tests use a `:free` model and run the built-in metadata/synthetic check. Never bypass security checks. |
| Model inference timeout | Slow CPU/RAM swap, overloaded host, or overly large local model. | Check `ollama ps` and Activity Monitor / memory pressure | Close heavy apps, use `qwen3.5:4b` for scheduling, and keep `fallback` enabled so the run records explicit fallback rather than hanging. |
| Incomplete schedule, exhausted budgets, or deferred events | Problem is over-constrained or hit the run's operation/call/time budget (`WALL_LIMIT`, `OPERATION_LIMIT`, `HUMAN_HANDOFF`). | Inspect **Výsledek** → **Podrobnosti statistik** and **Konflikt v rozvrhu** | Review blockers in **Konflikt v rozvrhu**, authorize a bounded recovery round, use **Vynechat a pokračovat** for eligible conflicting sections (original completeness stays honest), or adjust constraints in **Upravit dataset** and run a new revision. |

---

## 21. Known Limitations

- **Research/demo status only:** Local single-host prototype with simulated inter-agent consent (`phase65-local-research-simulation`); no institutional SSO, multi-user concurrency, or production certification.
- **Single-workload concurrency:** One active scheduling run or live PDF extraction job at a time (`409 WORKER_BUSY`).
- **PDF extraction & OCR:** Embedded text layers only (no OCR; scans are flagged `NEEDS_OCR`); non-standard syllabus layouts require human review; sequential local extraction with `qwen3.5:9b` takes ~43.5 s/PDF (~70–90 min for 100+ PDFs).
- **Dataset format scope (`campusflowai/1.0`):** Repeating typical week with equal-length single-block events and one teacher per course component; odd/even weeks, multi-slot contiguous labs, co-teaching, and student soft time preferences are out of scope.
- **Soft preference optimization:** `Teacher.preferred_periods` is the lowest-priority term in the lexicographic quality potential, so satisfaction can remain moderate (`30%–52%`) under tight feasibility and idle-time goals.
- **Dataset editor scope:** Calendar grid, building travel matrix, agent ownership, and `data_kind` are read-only; student UI list shows a 250-student sample alongside full cohort-level group availability editing.
- **External providers & temperature reporting:** Live scheduling/extraction run locally on Ollama; Groq/Gemini live inference remains blocked for zero-cost safety (`*_UNVERIFIED`); Ollama responses do not echo the applied effective temperature even though `temperature: 0.01` is requested.

---

## 22. License and Authorship

- **Repository license:** No root-level `LICENSE` file or license field is declared in [pyproject.toml](pyproject.toml). The standalone Format Prepper subcomponent ([components/campusflow-data-prep/pyproject.toml](components/campusflow-data-prep/pyproject.toml)) declares `license = { text = "MIT" }`. No additional license terms have been assumed or added.
- **Authorship and attribution:** Developed as an academic research and software integration project in `xmichalmat/campus-flow-ai`. Full Czech research history and evidence index (`[E01]–[E24]`) are preserved in [docs/integration/final/final_final.md](docs/integration/final/final_final.md).
