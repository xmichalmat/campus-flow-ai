# CampusFlow AI — Update 1.5 Progress Log

## 1. Environment & Baseline

- **Workspace:** `/Users/xmatonoh/campus-flow-ai`
- **Active branch:** `update/1.5-dataset-editor`
- **Base commit (`main` / `update/1.4-simple-ux`):** `b37a1c6`
- **Primary model:** Gemini Neon High
- **Local runtime models (Ollama `http://127.0.0.1:11434`):**
  - Scheduling default: `qwen3.5:4b` (digest `d8b0f5e9760c...`, 3.3 GB)
  - PDF extraction: `qwen3.5:9b` (digest `56671c2ab938...`, 6.6 GB)
  - Additional detected local models: `deepseek-r1:8b`, `qwen3:4b`, `sem3-qwen3:4b`, `qwen3-embedding:8b`
- **Isolation policy:** Existing operator preview server on `:5173` and `.local/app` were left completely untouched throughout implementation and verification. All reproduction, testing, and browser walkthrough servers ran on isolated loopback ports (`18150`/`15250` and `18151`/`15251`) with disposable temporary state directories and `CAMPUSFLOW_BYPASS_LOCK=1`.

## 2. Supplied Reference Archives (Verified Read-Only)

All three supplied reference archives under `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/` were verified intact (`unzip -t` CRC OK), remain unmodified, and are gitignored (`*.zip`):

| Archive | Absolute Path | Bytes | Entries | SHA-256 | Verified Contents |
|---|---|---:|---:|---|---|
| `MENDELU_LARGE_campusflow_v1.zip` | `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/MENDELU_LARGE_campusflow_v1.zip` | 27,469 | 12 JSON | `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d` | `campusflowai/1.0`, `MENDELU:LARGE:SEED42:EXPANDED-LECTURE` rev 1, `hybrid`, fingerprint `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`; 4 buildings, 40 rooms, 36 teachers, 20 groups, 1,000 students, 20 agents, 132 courses, 194 sections, 268 events, 5 days × 6 periods |
| `MENDELU_LARGE_supplementary.zip` | `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/MENDELU_LARGE_supplementary.zip` | 15,978 | 12 files | `169c2f309b3315068c3329eac060c62e341c6166a6c51114ca8ba5422e329b82` | Flat root layout with all 12 supplementary files (`dataset_meta.json`, `academic_calendar.json`, `buildings.csv`, `building_travel.csv`, `rooms.csv`, `teachers.csv`, `groups.csv`, `agents.csv`, `students.csv`, `study_plans.csv`, `sections.csv`, `planning_ownership.csv`) |
| `MENDELU_LARGE_syllabi.zip` | `/Users/xmatonoh/campus-flow-ai/docs/integration/update-1.5/MENDELU_LARGE_syllabi.zip` | 4,766,838 | 113 PDFs | `ecc26175702dd64095c90051ce400c43ffc6fa42a1b037a00744c4d9b0b71591` | Nested `syllabi/MOCK-*.pdf` layout, 113 mock/synthetic syllabi |

## 3. Milestone Status

| Milestone | Status | Commit | Summary |
|---|---|---|---|
| M0 — Baseline, archive verification, live bug reproduction | DONE | `fa85b06` | Branch `update/1.5-dataset-editor` created from `b37a1c6`; all 3 archives verified; live Chrome + HTTP failure trace captured against unmodified `b37a1c6` |
| M1 — WP1: Repair supplementary table uploads & combined PDF workflow | DONE | `fa85b06` | Fixed ZIP (flat + single enclosing folder) and individual CSV/JSON uploads, atomic merge/replace preserving previously valid tables on failure, per-file row/column validation, immediate preview before build, own-table `campusflow_supplementary.zip` & hybrid preservation, 3-mode Czech UI |
| M2 — WP2: Local dataset editor with immutable revisions & teacher competencies | DONE | `060a91c` | Implemented `editor.py` (`decision_maker`-only persistent drafts, `expected_draft_revision`, `request_id` idempotency, atomic rollback, separate competency sidecar outside v1 JSON, safe teacher removal with explicit reassignment, H11 lock protection, immutable snapshot publishing & separate hybrid authorization) + Czech `DatasetEditorScreen.tsx` |
| M3 — WP3: Truthful constraint statistics in final result & export | DONE | `11e8913` | Implemented `statistics.py` (H01–H11 per-rule denominators + truthful rounding never masking violations as 100%, exact `Teacher.preferred_periods` satisfaction cross-checked with `planning.measure`, original vs retained scope completeness, `constraint-statistics.json` inside export ZIP) + simplified Czech Result UI metrics & drill-down |
| M4 — Automated & live end-to-end verification | DONE | — | Full suites passed (139 backend/engine, 49 Format Prepper, 33 Vitest, Vite build); live Ollama `qwen3.5:9b` fresh 2-PDF extraction + own tables build; live SMALL `54/54` (`DONE`); live edited SMALL rev 3 `54/54` (`DONE`); live authorized LARGE `268/268` (`DONE`, 100.0% hard / 51.5% soft); restart persistence verified |
| M5 — Chrome browser walkthrough, reports & evidence archives | DONE | — | 23 real Chrome screenshots captured and visually inspected, zero console errors, zero horizontal overflow at `1024px`, Czech `WALKTHROUGH.md` / `REPORT.md` / `TEST-RESULTS.md` / `QUICKSTART.md` generated, evidence & walkthrough ZIPs + manifest built & CRC/SHA-256 verified |

## 4. Defect Reproduction & Root-Cause Log (WP1)

Reproduced live against unmodified `b37a1c6` on isolated `http://127.0.0.1:15250` (backend `18150`) using headless Google Chrome CDP + authenticated HTTP probes:

1. `POST /api/v1/preparation/bulk/<job_id>/tables` with single `teachers.csv` → **`422 {"code":"INVALID_ARCHIVE"}`** (and UI `accept=".zip,application/zip"` blocked CSV/JSON selection).
2. `POST /api/v1/preparation/bulk/<job_id>/tables` with multiple CSV files (`teachers.csv`, `buildings.csv`) → **`422 {"code":"MALFORMED_MULTIPART"}`** (`receive_zip` restricted `max_files=1`).
3. `POST /api/v1/preparation/bulk/<job_id>/tables` with folder-wrapped supplementary ZIP (`MENDELU_LARGE_supplementary/...`) → **`422 {"code":"UNEXPECTED_ARCHIVE_ENTRY"}`** (`bulk_archive.inventory(tables=True)` rejected all directories and single enclosing folders).
4. `GET /api/v1/preparation/bulk/<job_id>/supplementary/teachers.csv` after uploading `MENDELU_LARGE_supplementary.zip` → **`409 {"code":"CURRENT_DATASET_UNAVAILABLE"}`** (preview only read post-build `campusflow_supplementary.zip`, which `campusflow_prep/bulk.py` only created in `automatic` mode!).
5. Uploading `MENDELU_LARGE_supplementary.zip` in `BulkPanel.tsx` reset the file input immediately and hid the missing-tables line with zero confirmation, zero table inventory, zero preview, zero removal, zero per-file validation, and destructive overwrite on partial uploads.

All 5 root causes were fixed in WP1 (`fa85b06`) and covered by automated regressions in `tests/test_update15_tables.py`.

## 5. Verification Gates (`U15-01` – `U15-12`)

| Gate | Requirement | Status | Evidence |
|---|---|---|---|
| `U15-01` | Reproduce & fix supplementary table upload failure; `MENDELU_LARGE_supplementary.zip` + individual CSV/JSON + folder-wrapped ZIP work & persist | PASS | Live repro logged above; `tests/test_update15_tables.py` (4/4); Chrome shots `03`–`06` & restart persistence check |
| `U15-02` | Automatic & fill-missing table generation preserved; hybrid never misclassified as synthetic | PASS | 3-mode Czech UI (`BulkPanel.tsx`); `test_own_tables_bulk_build_preserves_hybrid_kind_and_enables_supplement_download` |
| `U15-03` | Local dataset editor supports teachers, competencies, actual assignments, hard/soft slots, rooms, course/section & group constraints | PASS | `editor.py`, `DatasetEditorScreen.tsx`, `tests/test_update15_editor.py`, Chrome shots `11`–`14` |
| `U15-04` | Strict separation of actual assignments (`Teacher.course_ids`) vs candidate competencies (sidecar outside v1 JSON); safe teacher removal | PASS | `test_editor_full_lifecycle_competencies_safe_removal_and_immutable_hybrid_revision`, `test_editor_atomic_reassign_and_remove_teacher_plus_locked_event_protection`, shot `13` |
| `U15-05` | Immutable revision publishing through canonical `importer.validate` + `load`; original snapshot & hybrid grant never mutated or inherited | PASS | `tests/test_update15_editor.py` (`local_simulation_allowed == False` on hybrid rev 2), shot `14` & `22` |
| `U15-06` | Backend constraint statistics derived truthfully from immutable input + final schedule + independent H01–H11 checker + `planning.measure` | PASS | `statistics.py`, `tests/test_update15_statistics.py` (4/4), exact `2/3 = 66.7%`, N/A, H05/H08, `99.9%` rounding guard |
| `U15-07` | Original vs retained scope completeness separated; `constraint-statistics.json` included in export ZIP | PASS | `test_exact_soft_preference_2_of_3_plus_not_applicable_and_deferred`, verified in edited rev 3 & LARGE export ZIPs |
| `U15-08` | Simplified Czech Result UI shows `Tvrdé podmínky`, `Měkké preference`, `Úplnost rozvrhu` + expandable drill-down | PASS | Shots `10`, `17`, `18`, `21`; zero overflow at `1024px` |
| `U15-09` | All automated test suites & production frontend build pass without regression | PASS | 139 passed (backend/engine), 49 passed (Format Prepper), 33 passed (Vitest), `npm --prefix ui run build` OK |
| `U15-10` | Live fresh PDF+tables extraction (`qwen3.5:9b`) + live SMALL (`54/54`), edited rev 3 (`54/54`), and LARGE (`268/268`) `H68_ACTIVE` runs (`qwen3.5:4b`) | PASS | Fresh 2-PDF job `f5609d3d...` (87s, 2/2 ACCEPTED → `FEASIBLE`); runs `174972ce...` (54/54), `88190d9d...` (54/54), `90002d9d...` (268/268) |
| `U15-11` | Real Chrome browser walkthrough (23 screenshots), zero console errors, historical run immutability verified | PASS | `WALKTHROUGH.md`, `screenshots/*.png`, `console_errors == []`, `historical_immutability.unchanged == true` |
| `U15-12` | Clean reports, walkthrough ZIP, evidence ZIP, delivery manifest, zero secrets/tokens/private inputs committed, no `git push` | PASS | Verified via CRC, SHA-256, secret scan, and `git status` |
