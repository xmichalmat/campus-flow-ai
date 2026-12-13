# CampusFlow AI — Final Documentation & Reproducibility Progress

- **Stage:** Complete — final documentation written, isolated reproducibility verified, all link/Mermaid/route/secret/git checks running
- **Branch / HEAD:** `main` at `24938ef` (`origin/main` is 11 commits behind — publication dependency recorded)
- **Date:** 2026-12-13

## Inspected Repository Areas

- Repository root (`README.md`, `.gitignore`, `setup.sh`, `start.sh`, `pyproject.toml`, `requirements-lock.txt`, `integration/backend/config.example.toml`, `integration/backend/requirements.txt`, `PACKAGING.md`)
- Local final inputs in `docs/integration/final/`:
  - `final_final.md` (821 lines, read completely)
  - `campusflow-update-1.5-walkthrough.zip` (23 PNGs + `WALKTHROUGH.md`, CRC verified clean; matches `docs/integration/update-1.5/WALKTHROUGH.md` + `screenshots/`)
  - `MENDELU_LARGE_campusflow_v1.zip` (27,469 B, CRC verified clean)
- Engine, HTTP backend (`54` live FastAPI routes in `src/campusflow/http_backend/api.py`), Format Prepper (`components/campusflow-data-prep/`), Czech frontend (`ui/`)
- Existing component & integration docs (`docs/integration/QUICKSTART.md`, `ui/README.md`, `components/campusflow-data-prep/README.md`, `docs/integration/update-1.5/QUICKSTART.md`)

## Verified Demonstration Datasets

1. **Primary demonstration dataset (repository root):** `MENDELU_LARGE_campusflow_v1.zip` (copied untouched from `docs/integration/final/MENDELU_LARGE_campusflow_v1.zip` per operator authorization; narrowly scoped `!/MENDELU_LARGE_campusflow_v1.zip` added to `.gitignore`)
   - Size: `27,469` bytes · SHA-256: `06e165ad558f0ff760a413e36bb1d1b3f43a3879c4c5263fa01a9a9376536f3d`
   - Format: `campusflowai/1.0`, `dataset_id`: `MENDELU:LARGE:SEED42:EXPANDED-LECTURE`, revision `1`, `data_kind`: `hybrid`, fingerprint: `ed857063442536a9462b8812d210e9b771f9e17851d9bed1376743931ecfc59b`
   - Importer check: `ACCEPTED` (`issues=()`), `importer.load()` OK
   - Counts: 4 buildings, 40 rooms, 36 teachers (`T-0001..T-0036`), 1,000 students (`SYNTHETIC:STUDENT:000001..001000`), 20 groups, 20 agents (`19` eligible owners), 132 courses, 194 sections, 268 events, 0 locks
   - Privacy/redistribution check: 0 emails, 0 real names, 0 credentials/API keys, 0 reference schedules/ground truth/witnesses; public course/building metadata with synthetic students & pseudonymized teachers; explicitly authorized by operator for root repository distribution.
2. **Git-tracked synthetic demonstration dataset:** `components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip`
   - Size: `6,562` bytes · SHA-256: `8bcf655f380b78f475562d1f174ed57849453933b704ecabe45ff07e577f6431`
   - Format: `campusflowai/1.0`, `dataset_id`: `DEMO:SEED42:MATCHED`, revision `2`, `data_kind`: `synthetic`, fingerprint: `5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10`
   - Counts: 2 buildings, 13 rooms, 7 teachers, 50 students, 5 groups, 5 agents (`5` eligible owners), 29 courses, 29 sections, 54 events, 0 locks
   - Git status: tracked in Git; zero redistribution blockers.

## Documentation Decisions & Files Updated

- Reorganized root `README.md` into the 22 user-first sections with Quick Start, Demonstration Dataset, Detailed Installation, First Scheduling Run, Data Preparation, Dataset Editing, LLM Configuration, Architecture, Multi-Agent & Conflict Resolution, Dataset Format, Validation & Statistics, HTTP API, Repository Structure, Testing, Research History (linked to `docs/integration/final/final_final.md`), Security, Troubleshooting, Known Limitations, and License.
- Curated 14 verified screenshots in `docs/assets/readme/` (no credentials, no PII).
- Created `docs/INSTALLATION.md` and `docs/TROUBLESHOOTING.md`.
- Aligned `docs/integration/QUICKSTART.md`, `ui/README.md`, and `components/campusflow-data-prep/README.md` with the integrated Update 1.5 application.

## Isolated Reproducibility Verification Results (2026-12-13)

- Prerequisites verified: `git 2.54.0`, `Python 3.12.16`, `Node v24.14.0`, `npm 11.9.0`, `ollama 0.40.16` (live `qwen3.5:4b` + `qwen3.5:9b`).
- Dependencies & build verified: `.venv/bin/python -m pip check` (`No broken requirements found`), `campusflow-prep doctor` (`all true`), `npm --prefix ui run build` (`✓ built in 364ms`, `0` errors). *(Caught and fixed a `[models]` TOML table syntax error in our draft `docs/INSTALLATION.md` during custom-port startup!)*
- Isolated `start.sh` launch on disposable ports `18260`/`15260` and temporary state dir: ready in `1.68 s` (`planning_ready: true`, `extraction_ready: true`).
- Live `MENDELU_LARGE_campusflow_v1.zip` (`run_id: 180fe9c214f242c2a1cafc8ddc39141d`, Ollama `qwen3.5:4b`):
  - Pre-grant blocked as expected: HTTP `403 LOCAL_SIMULATION_GRANT_REQUIRED`
  - Post-grant result: `FINISHED` / `DONE` in `40.31 s`, **`268/268`** (`100.0%`), independent checker `valid=True` (`0/21,267` hard violations, `100.0%`), soft preferences `138/268` = **`51.5%`** (exact match with `measure_potential=130`), `PRODUCT_HYBRID_COMPLETE` (`20/20` LLM consumed, `19/19` owners, `5/12` last-chance commits, `24` quality probes, `0` fallbacks), export ZIP `11,140 B` (`X-Content-SHA256` matched, `constraint-statistics.json` parity verified).
- Live tracked `campusflow_dataset_v1.zip` (`run_id: 22ba3697a5bb482c93304b061dea64f5`, Ollama `qwen3.5:4b`):
  - Result: `FINISHED` / `DONE` in `7.62 s`, **`54/54`** (`100.0%`), independent checker `valid=True` (`0/1,288` hard violations, `100.0%`), soft preferences `20/54` = **`37.0%`** (exact match with `measure_potential=34`), `PRODUCT_HYBRID_COMPLETE` (`5/5` LLM consumed, `5/5` owners, `0` fallbacks), export ZIP `4,167 B` (`X-Content-SHA256` matched, `constraint-statistics.json` parity verified).
- Shutdown: `SIGINT` (`Ctrl-C`) exited `start.sh` cleanly (`code 130`), temporary state removed, operator's `.local/app` untouched.

## Completed Checklist

- [x] Audit repository, local inputs, `final_final.md`, and walkthrough archive
- [x] Verify `MENDELU_LARGE_campusflow_v1.zip` and `campusflow_dataset_v1.zip`
- [x] Reorganize and expand root `README.md` (22 user-first sections)
- [x] Consolidate supporting docs (`docs/INSTALLATION.md`, `docs/TROUBLESHOOTING.md`) & align component docs
- [x] Execute isolated live reproducibility verification (both LARGE and SMALL)
- [x] Write `docs/integration/final/DOCUMENTATION-REPORT.md` and run final link/Mermaid/route/secret/git verification
