# CampusFlow AI — Update 1.5 Progress Log

## 1. Environment & Baseline

- **Workspace:** `/Users/xmatonoh/campus-flow-ai`
- **Active branch:** `update/1.5-dataset-editor`
- **Base commit (`main` / `update/1.4-simple-ux`):** `b37a1c6`
- **Primary model:** Gemini Neon High
- **Local runtime models (Ollama `http://127.0.0.1:11434`):**
  - Scheduling default: `qwen3.5:4b`
  - PDF extraction: `qwen3.5:9b`
- **Isolation policy:** Existing operator preview server on `:5173` and `.local/app` are left completely untouched. All reproduction, testing, and browser walkthrough servers run on isolated loopback ports (e.g. `18150`/`15250`) with disposable `/private/tmp/campusflow-u15-*` state directories and `CAMPUSFLOW_BYPASS_LOCK=1`.

## 2. Supplied Reference Archives (Verified Read-Only)

All three reference archives under `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/` were verified intact (`unzip -t` CRC OK) and remain untouched and gitignored (`*.zip`):

| Archive | Absolute Path | Bytes | Entries | SHA-256 | Notes |
|---|---|---:|---:|---|---|
| `MENDELU_LARGE_campusflow_v1.zip` | `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/MENDELU_LARGE_campusflow_v1.zip` | 27,469 | 12 JSON | `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d` | `campusflowai/1.0`, `MENDELU:LARGE:SEED42:EXPANDED-LECTURE` rev 1, `hybrid`, fingerprint `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`; 4 buildings, 40 rooms, 36 teachers, 20 groups, 1,000 students, 20 agents, 132 courses/components, 194 sections, 268 events, 5 days × 6 periods |
| `MENDELU_LARGE_supplementary.zip` | `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/MENDELU_LARGE_supplementary.zip` | 15,978 | 12 files | `169c2f309b3315068c3329eac060c62e341c6166a6c51114ca8ba5422e329b82` | Flat root layout with all 12 supplementary files (`dataset_meta.json`, `academic_calendar.json`, `buildings.csv`, `building_travel.csv`, `rooms.csv`, `teachers.csv`, `groups.csv`, `agents.csv`, `students.csv`, `study_plans.csv`, `sections.csv`, `planning_ownership.csv`) |
| `MENDELU_LARGE_syllabi.zip` | `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/MENDELU_LARGE_syllabi.zip` | 4,766,838 | 113 PDFs | `ecc26175702dd64095c90051ce400c43ffc6fa42a1b037a00744c4d9b0b71591` | Nested `syllabi/MOCK-*.pdf` layout, 113 synthetic/mock syllabi |

## 3. Milestone Status

| Milestone | Status | Summary |
|---|---|---|
| M0 — Baseline, archive verification, live bug reproduction | DONE | Branch `update/1.5-dataset-editor` created from `b37a1c6`, all 3 archives verified, live Chrome + HTTP reproduction captured against unmodified `b37a1c6` |
| M1 — WP1: Repair supplementary table uploads & combined PDF workflow | DONE | Fixed ZIP (flat + single enclosing folder) and individual CSV/JSON uploads, atomic merge/replace preserving previously valid tables on error, per-file row/column validation, immediate preview before build, own-table `campusflow_supplementary.zip` + hybrid preservation, 3-mode Czech UI (`Vlastní rozvrhové tabulky` / `Vytvořit automaticky` / `Doplnit chybějící tabulky`). 7/7 WP1 tests + Vite build passed. |
| M2 — WP2: Local dataset editor with immutable revisions & teacher competencies | DONE | Implemented `editor.py` (`decision_maker`-only persistent drafts, `expected_draft_revision`, `request_id` idempotency, atomic batch rollback, revision-bound teacher competency sidecar outside v1 JSON, safe teacher removal with explicit reassignment, H11 lock protection, canonical `importer.validate`/`load` publishing to new immutable snapshot & separate hybrid authorization) + Czech `DatasetEditorScreen.tsx` & `"Upravit dataset"` route. WP2 tests + Vite build passed. |
| M3 — WP3: Truthful constraint statistics in final result & export | DONE | Implemented `statistics.py` (H01–H11 per-rule evaluated denominators & truthful rounding never masking violations as 100%, exact `Teacher.preferred_periods` satisfaction cross-checked with `planning.measure`, original vs retained scope completeness, `constraint-statistics.json` inside export ZIP, backward-compatible `ResultView.constraint_statistics`) + simplified Czech Result UI metrics & expandable drill-down. Full suites passed: 139 passed (backend), 49 passed (Format Prepper), 33 passed (frontend Vitest), Vite build OK. |
| M4 — Automated & live end-to-end verification | IN PROGRESS | Running live Ollama `H68_ACTIVE` runs (SMALL 54/54, edited synthetic revision, LARGE normalized, fresh coherent PDF+tables extraction) |
| M5 — Real Chrome browser walkthrough, screenshots, reports & evidence archives | PENDING | |

## 4. Defect Reproduction & Root-Cause Log (WP1)

Reproduced live against unmodified `b37a1c6` on isolated `http://127.0.0.1:15250` (backend `18150`, state `/private/tmp/campusflow-u15-repro`) using headless Google Chrome CDP + authenticated HTTP probes:

### Redacted Failing Trace (Unmodified `b37a1c6`)
1. Uploaded `MENDELU_LARGE_syllabi.zip` (113 PDFs) → `POST /api/v1/preparation/bulk?request_id=<redacted>` → `201 Created`, `job_id=2dac3053a987e6cb07c8713a3caff0d4`, `missing_tables` = 12 files.
2. Uploaded `MENDELU_LARGE_supplementary.zip` via UI file input → `POST /api/v1/preparation/bulk/<job_id>/tables` → `200 OK` (`missing_tables: []`, `supplement: null`, `table_sha256: null`), **but UI cleared file input with zero feedback, zero uploaded table list, zero preview, and zero validation**.
3. `GET /api/v1/preparation/bulk/<job_id>/supplementary/teachers.csv` → **`409 {"code":"CURRENT_DATASET_UNAVAILABLE"}`** (preview completely broken before build, AND even after build when own tables are used because `campusflow_prep/bulk.py` only emits `supplement`/`table_sha256` in `automatic` mode).
4. `POST /api/v1/preparation/bulk/<job_id>/tables` with single `teachers.csv` → **`422 {"code":"INVALID_ARCHIVE"}`** (and UI `accept=".zip,application/zip"` prevents selecting CSV/JSON files).
5. `POST /api/v1/preparation/bulk/<job_id>/tables` with multiple CSV files (`teachers.csv`, `buildings.csv`) → **`422 {"code":"MALFORMED_MULTIPART"}`** (`receive_zip` enforces `max_files=1`).
6. `POST /api/v1/preparation/bulk/<job_id>/tables` with folder-wrapped supplementary ZIP (`MENDELU_LARGE_supplementary/...`) → **`422 {"code":"UNEXPECTED_ARCHIVE_ENTRY"}`** (`bulk_archive.inventory(tables=True)` rejects all directories and any single enclosing folder).
7. Partial supplementary ZIP upload overwrote `table_generation` destructively instead of merging incrementally; failed/invalid table contents were never validated at upload time.

## 5. Verification Gates (`U15-01` – `U15-12`)

| Gate | Status | Evidence |
|---|---|---|
| `U15-01` | PENDING | |
| `U15-02` | PENDING | |
| `U15-03` | PENDING | |
| `U15-04` | PENDING | |
| `U15-05` | PENDING | |
| `U15-06` | PENDING | |
| `U15-07` | PENDING | |
| `U15-08` | PENDING | |
| `U15-09` | PENDING | |
| `U15-10` | PENDING | |
| `U15-11` | PENDING | |
| `U15-12` | PENDING | |
