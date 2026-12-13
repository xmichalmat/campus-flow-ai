# CampusFlow Data Preparation (`campusflow-data-prep`) — Release `1.0.0-demo`

> **Integrated application notice (Update 1.5):** This component is integrated into the full **CampusFlow AI** application as an isolated non-shell subprocess managed by the local HTTP backend (supporting bulk PDF uploads, 12-table supplementary CSV/JSON/ZIP upload and atomic merge, automatic/mixed table generation, and canonical `campusflowai/1.0` packaging). Runtime compatibility with the CampusFlow scheduling engine has been verified end-to-end through Update 1.5. For full application setup (`setup.sh` / `start.sh`), see the canonical root [README.md](../../README.md) and [docs/INSTALLATION.md](../../docs/INSTALLATION.md). The instructions below document running `campusflow-prep` as a standalone CLI utility.

Independent supporting utility (Python package version `1.0.0.dev0`, release label `1.0.0-demo`) that converts illustrative university documents (PDF syllabi + deterministic supplementary scheduling tables) into evidence-backed `CourseDraft` records and a validated `campusflowai/1.0` dataset ZIP package.

> **Release scope & disclaimers:**
> - `campusflow-data-prep` is a supporting utility for demonstrating the end-to-end CampusFlow input workflow, not a universal production university parser or large-scale LLM benchmarking suite.
> - This repository is independent of the main CampusFlow application and does not import or modify it.
> - **Unverified CampusFlow runtime compatibility:** Exporting and validating `campusflow_dataset_v1.zip` verifies compliance against `docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md` and proves schedule feasibility (`H01–H11`) independently, but compatibility with the separate CampusFlow runtime loader/solver must be verified in the main CampusFlow repository.
> - **Synthetic supplementary tables:** Original `mendelu-v0.3` supplementary tables (`campusflow/*.json`) are not included in this repository; demo supplementary tables in `data/demo/input/` are explicitly labelled `data_kind: "synthetic"`.

## Setup (Python 3.12)

```bash
./setup.sh
source .venv/bin/activate
```

Optional OR-Tools CP-SAT extra for feasibility checking (built-in zero-dependency CSP solver works offline without it):

```bash
.venv/bin/python -m pip install -e ".[dev,feasibility]"
```

## Two Supported Demonstration Modes

### Mode A — Short Live Extraction (1–2 PDFs, Local Ollama)

Processes 1–2 representative PDFs through local Ollama (`qwen3.5:9b`, `temperature=0.01`, `concurrency=1`) and returns structured JSON diagnostics (course identity, components, evidence, missing fields, validation, latency). Does not produce a full scheduling dataset:

```bash
./scripts/run_demo_live.sh
# or directly:
.venv/bin/campusflow-prep live-demo \
  data/demo/input/syllabi/MOCK-122105.pdf \
  --provider ollama --model qwen3.5:9b --temperature 0.01
```

### Mode B — Prepared Full Demonstration (25 Courses / 29 Components -> `campusflowai/1.0` ZIP)

Reuses the verified frozen 25-PDF extraction run (`demo_seed42_matched_25pdf_v1`), verifies all 25 input PDF SHA-256 checksums 1:1, imports deterministic supplementary CSV/JSON tables, applies 3 identity- and checksum-verified manual corrections (`data/demo/input/manual_corrections.json`), validates all contract invariants, and atomically publishes `data/demo/output/campusflow_dataset_v1.zip`:

```bash
./scripts/run_demo_prepared.sh
```

Verify package integrity and independent `H01–H11` schedule feasibility:

```bash
.venv/bin/campusflow-prep validate-package data/demo/output/campusflow_dataset_v1.zip
.venv/bin/campusflow-prep check-feasibility data/demo/output/campusflow_dataset_v1.zip \
  --witness-out reports/demo-feasibility-witness.json
```

> **Note:** `reports/demo-feasibility-witness.json` is an evaluation artifact only and is never included inside `campusflow_dataset_v1.zip`.

## CLI Summary

| Command | Purpose |
| --- | --- |
| `campusflow-prep doctor` | Verify Python 3.11+, package/release version, default `temperature=0.01`, prompt, schemas, and reference docs. |
| `campusflow-prep inspect <pdf>` | Deterministic PDF inspection (SHA-256, pages, tables, `needs_ocr`/`malformed` status). |
| `campusflow-prep parse <pdf>` | Extract, normalize, parse, validate, and store a single PDF. |
| `campusflow-prep batch <paths...>` | Batch extraction with canonical path, ground-truth, and scenario isolation (`concurrency=1`). |
| `campusflow-prep live-demo <pdf1> [pdf2]` | **Mode A:** Short live extraction returning course identity, components, evidence, missing fields, validation, and latency. |
| `campusflow-prep demo ...` | **Mode B / Full:** End-to-end syllabi + supplementary CSV/JSON tables + optional verified manual corrections -> atomic `campusflowai/1.0` ZIP. |
| `campusflow-prep list [--run-id ID]` | List runs or drafts within a run. |
| `campusflow-prep review --run-id ID` | List drafts requiring human review. |
| `campusflow-prep apply-review ...` | Apply audited manual corrections without mutating frozen predictions. |
| `campusflow-prep validate --run-id ID` | Re-run deterministic schema, semantic, evidence grounding, and duplicate checks. |
| `campusflow-prep export ...` | Fail-closed export to `campusflowai/1.0` given validated drafts + external context JSON. |
| `campusflow-prep validate-package <path>` | Independent G0–G3 + SHA-256 validation of a `campusflowai/1.0` directory or ZIP. |
| `campusflow-prep check-feasibility <path>` | Independent bounded `H01–H11` feasibility check (`FEASIBLE` / `INFEASIBLE` / `UNKNOWN`). |
| `campusflow-prep benchmark extract/evaluate` | Isolated two-phase extraction + freeze -> post-freeze deterministic evaluation. |

## External Subprocess Integration

See [`examples/invoke_from_campusflow.py`](examples/invoke_from_campusflow.py) and [`reports/campusflow-integration-guide.md`](reports/campusflow-integration-guide.md) for the stable subprocess contract (`shell=False`, unambiguous stdout JSON, stderr diagnostics, exit codes `0`/`1`/`2`, isolated job directories, stale ZIP cleanup).

## Offline Regression Tests

```bash
.venv/bin/pytest -v
```
