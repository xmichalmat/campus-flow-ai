# CampusFlow Data Preparation — Integration Guide (`1.0.0-demo` / `campusflowai/1.0`)

## 1. Boundary & Release Scope

`campusflow-data-prep` (release `1.0.0-demo`, Python package `1.0.0.dev0`) is an independent supporting utility integrated via a **subprocess CLI boundary** and the versioned **`campusflowai/1.0`** file contract (`docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md`).

- **Zero Python coupling:** Invoke `campusflow-prep` as an external subprocess using argument arrays (`shell=False`); do not import its internal modules inside the main CampusFlow application.
- **Unverified runtime compatibility:** The generated `campusflow_dataset_v1.zip` passes independent G0–G3 contract validation and independent `H01–H11` feasibility verification, but **compatibility with the actual CampusFlow runtime loader/solver has NOT been tested** and must be verified inside the main CampusFlow repository.

---

## 2. CLI Integration Contract

### Output & Exit Code Contract
- **Stdout:** Strictly a single valid JSON object (unambiguous machine-readable output). Human-readable diagnostics and errors go to **stderr** only.
- **Exit codes:**
  - `0` — Success (`ACCEPTED`, `FEASIBLE`, or validation passed)
  - `1` — Expected operational/validation rejection (`REJECTED`, `INFEASIBLE`/`UNKNOWN`, extraction/provider failure, stale correction, checksum mismatch)
  - `2` — Security/isolation violation (`GroundTruthLeakageError`, `PathTraversalError`, `ScenarioIsolationError`) or invalid CLI arguments
- **Atomic output & stale ZIP protection:** `campusflow-prep demo` clears any prior `dataset/` and `campusflow_dataset_v1.zip` in `--output` before running, writes to staging paths, validates the staged ZIP independently, and atomically renames only on `ACCEPTED`. Failed or cancelled runs never publish partial or stale ZIP files.
- **Job isolation:** Pass unique per-job `--input`, `--output`, `--runs-dir`, and `--run-id` paths. Path traversal (`..`), symlinks, and `ground_truth/` paths are rejected programmatically.
- **Secret hygiene:** Credentials are never accepted as CLI arguments or stored in YAML/JSON outputs; set `llm.api_key_env` in a job-specific config YAML and pass the secret via the child process environment only when cloud/paid providers are explicitly enabled.

### Passing CampusFlow UI LLM Configuration to the Parser
A future CampusFlow backend/UI can pass its selected runtime LLM settings safely via CLI flags or a generated per-job YAML config (`--config <job_dir>/config.yaml`):

```bash
campusflow-prep --config <job_dir>/config.yaml --runs-dir <job_dir>/runs demo \
  --input <job_dir>/input \
  --output <job_dir>/output \
  --provider ollama \
  --model qwen3.5:9b \
  --temperature 0.01 \
  --run-id <job_id>
```

For subprocess invocation from Python (safe argument arrays, no shell interpolation), see [`examples/invoke_from_campusflow.py`](../examples/invoke_from_campusflow.py).

### Cancellation & Interruption Behavior
- Sending `SIGINT`/`SIGTERM` terminates the subprocess immediately.
- Because `demo` stages outputs into `.staging_dataset/` / `.staging_campusflow_dataset_v1.zip` and clears prior published artifacts on startup, an interrupted job cannot leave a valid-looking stale `campusflow_dataset_v1.zip` in `--output`.
- Each run writes to its own `runs/<run_id>/` directory and refuses to overwrite prior runs.

---

## 3. Required Input Directory Structure

```text
<job_input>/
├── syllabi/
│   └── *.pdf                 # Unstructured/semi-structured course syllabi (LLM-parsed)
├── dataset_meta.json         # dataset_id, revision, name, academic_period, data_kind, provenance_notes
├── academic_calendar.json    # days (0..6) & uniform non-overlapping periods
├── buildings.csv             # building_id,dominant_type
├── building_travel.csv       # from_building_id,to_building_id,travel_minutes
├── rooms.csv                 # room_id,building_id,room_type,capacity,pc_count,chemistry_count,electro_count,isolated_circuit,board,unavailable_slots
├── teachers.csv              # teacher_id,unavailable_slots,preferred_periods
├── groups.csv                # group_id,name
├── agents.csv                # agent_id,group_id,home_building_id,theme (1:1 with groups)
├── students.csv              # student_id,group_id,enrolled_section_ids,unavailable_slots
├── study_plans.csv           # course_code,activity_type,group_id,priority (P|PV|V)
├── sections.csv              # course_code,activity_type,section_index,group_ids,allowed_room_ids
├── planning_ownership.csv    # course_code,activity_type,owner_agent_id,teacher_id,explicit_blocks_per_section,explicit_distinct_days
└── manual_corrections.json   # Optional explicit audited human corrections
```

---

## 4. Demonstration Execution Modes

### Mode A — Short Live Extraction (1–2 PDFs, ~35–90s)
```bash
./scripts/run_demo_live.sh
```
Returns `"mode": "live_extraction"` and `"partial_extraction_only": true` with extracted courses, components, source evidence, missing fields, validation issues, and latency.

### Mode B — Prepared Full Demo (25 PDFs Reused, < 2s)
```bash
./scripts/run_demo_prepared.sh
```
Returns `"execution_mode": "prepared_reused_predictions"` and `"reused_checksums_verified": true`, verifying all 25 syllabus SHA-256 hashes against frozen run `demo_seed42_matched_25pdf_v1`, applying 3 checksum- and identity-verified manual corrections, and producing `data/demo/output/campusflow_dataset_v1.zip`.

---

## 5. Manual Review & Correction Workflow

Corrections target stable course and component identities (`course_code`, `expected_source_sha256`, `component_activity_type`, `field_path`) rather than brittle array indices alone:

```json
{
  "corrections": [
    {
      "draft_id": "doc_81353f547296:MOCK-122107",
      "course_code": "MOCK-122107",
      "expected_source_sha256": "81353f547296e6435fe366a25ca63761e1380203c10dc0a2fde44065582801e8",
      "reviewer": "reviewer-id",
      "reason": "Verified against page 1 source text",
      "edits": [
        {
          "component_activity_type": "exercise",
          "field_path": "distinct_days",
          "value": false,
          "classification": "observed",
          "evidence_page": 1,
          "evidence_excerpt": "No separate-day requirement."
        }
      ],
      "decision": "approve"
    }
  ]
}
```

If the source document SHA-256, `course_code`, or `component_activity_type` does not match, the workflow fails closed with `STALE_CORRECTION` and removes any stale ZIP.

---

## 6. Expected Output Structure

```text
<job_output>/
├── demo_summary.json            # Full audit record (mode, checksums, provenance, corrections, validation)
├── dataset/                     # Unpacked validated campusflowai/1.0 JSON files + catalog_manifest.json
└── campusflow_dataset_v1.zip    # Flat transport ZIP ready for CampusFlow importer (no witness inside)
```

---

## 7. Known Limitations & Unverified Runtime Compatibility

1. **Unverified CampusFlow runtime compatibility:** The main CampusFlow importer/solver has not yet been tested against `campusflow_dataset_v1.zip`.
2. **No OCR:** Raster/scanned PDFs return explicit `needs_ocr` status.
3. **Synthetic demo supplementary tables:** `data/demo/input/` supplementary CSV/JSON tables are explicitly `data_kind: "synthetic"` because original `mendelu-v0.3 campusflow/*.json` files were not supplied.
4. **Local LLM latency & review:** `qwen3.5:9b` averages ~39.6s/PDF sequentially on Apple Silicon; human review remains essential for ambiguous or omitted phrasing (such as `distinct_days=false` on 3/29 demo components).
5. **Feasibility witness isolation:** `reports/demo-feasibility-witness.json` is strictly an evaluation artifact and must never be bundled into `campusflow_dataset_v1.zip` or exposed to planning agents.
