# CampusFlow Data Preparation — Integration Handoff

**Release:** `1.0.0-demo` (Python package `1.0.0.dev0`)  
**Status:** `READY_WITH_LIMITATIONS` — independent demo verified; main CampusFlow runtime integration remains pending.  
**Scope:** supporting demonstration utility, not the main research contribution.

## 1. Mission and boundaries

Integrate the existing CampusFlow Data Preparation CLI and its versioned dataset output into the main CampusFlow application. Demonstrate PDF syllabus extraction plus deterministic import of supplementary tables, review, dataset validation, and timetable generation. Do not redesign the parser, repeat the full extraction benchmark, expand OCR or provider support, or change the research architecture of CampusFlow simply for this demo.

The main CampusFlow repository is authoritative for runtime interfaces. The supplied `campusflowai/1.0` specification is the intended transport contract, not evidence that the main runtime already supports it. Inspect the actual importer, solver, validator, UI/backend, and shared LLM settings before implementation. Preserve existing experiments, datasets, and pending user changes. Implement a narrow, versioned adapter if the runtime uses a different format; never silently drop constraints or modify the original demo ZIP to achieve compatibility.

## 2. Required delivery artifact

Use `cf-data-prep-integration-handoff.zip`, the original verified release archive, not the evaluation archive.

- SHA-256: `a264f4b1c536c7f3df049c48568fd66d1242ace2f44cb2f5818607d56a02004c`
- Size: 1,384,057 bytes; 256 file entries.
- Contains package sources, setup and dependency declarations, runtime prompts and configuration, schemas, reference specification, automated tests, 25 illustrative PDFs, synthetic supplementary CSV/JSON tables, audited corrections, frozen extraction results, scripts, subprocess example, internal integration guide, and validated planning dataset ZIP.
- Internal integration guide: `reports/campusflow-integration-guide.md`.
- Internal contract: `docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md`.
- Internal subprocess example: `examples/invoke_from_campusflow.py`.

The separate `cf-data-prep-final-evidence.zip` is for human/QA verification only. It contains an evaluation-only feasibility witness. Do not place that archive or its extracted contents in the planning agents' accessible inputs, prompts, tools, or workspace. Neither ground truth nor any precomputed schedule may enter the planning input. The supplied raw demo extraction records are for Data Preparation's prepared mode only, not for planning agents.

## 3. Known-good dataset

| Property | Value |
| --- | --- |
| File inside handoff | `data/demo/output/campusflow_dataset_v1.zip` |
| Format | `campusflowai/1.0` |
| Dataset ID | `DEMO:SEED42:MATCHED` |
| Revision | `2` |
| Data kind | `synthetic` |
| ZIP SHA-256 | `8bcf655f380b78f475562d1f174ed57849453933b704ecabe45ff07e577f6431` |
| `catalog_manifest.json` SHA-256 | `5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10` |
| Counts | 25 academic courses / 29 components; 29 sections; 54 events; 13 rooms; 7 teachers; 50 students; 5 groups; 5 agents; 2 buildings; 5 days × 6 periods |

The flat dataset archive contains exactly 12 files (manifest plus 11 data JSON files). Revision 2 fixes synthetic cohort assignments for four multi-component academic courses. It is not the original MENDELU scenario; supplementary scheduling data is synthetic, and identical scale does not imply identical scheduling semantics.

Reported independent feasibility status: `FEASIBLE`, built-in MRV CSP solver, 54/54 assigned events, H01–H11 hard violations = 0. No witness is included in the planning dataset.

## 4. Verification evidence and limitations

The release reports establish 46 passing offline tests on macOS/Python 3.12.16; the short live demo succeeded with local Ollama `qwen3.5:9b` in 48.1 seconds. On the full synthetic set, 25/25 PDFs and 29/29 components were processed; 287/290 evaluated field comparisons matched before manual review. Three missing `distinct_days` values were corrected explicitly against the source pages. A prepared run reuses frozen predictions and must be presented as prepared, not live inference.

An additional independent review of the supplied release archive verified its SHA-256, CRC integrity, 256 unique safe archive paths, the nested dataset SHA-256, manifest SHA-256, all 11 data-file hashes, and the final evidence report hashes. Source-based offline execution on Python 3.13 reproduced all 46 tests, dataset validation (`ACCEPTED`), feasibility (`FEASIBLE`, 54 assignments, zero hard violations) and the prepared export with the same manifest hash. The independent review used already-installed dependencies and a temporary CLI entry-point shim; a fresh editable installation was not verified there because setuptools was absent in the review environment. The original macOS clean-room installation is reported by the producer. No new live inference or main CampusFlow runtime test was performed during independent review.

Known limitations: no OCR; supported illustrative input layouts only; synthetic supplementary tables; sequential local inference around 40–48 seconds/PDF; human review may be needed. Dependency ranges are declared but no exact lockfile is shipped. Do not treat demo accuracy as universal accuracy. Requested runtime temperature is `0.01`; actual applied temperature is unconfirmed by Ollama. Do not use paid or cloud document processing without explicit authorization.

## 5. Suggested integration order

### Gate A — Import the known-good ZIP first (no LLM)

1. Verify the archive hash before extraction; reject unsafe paths, symlinks, duplicate entries and unexpected file types. Extract into a dedicated staging directory, not over the main repository root. Read its `AGENTS.md` as component-specific guidance only.
2. Discover the main runtime's actual import contracts, supported versions and constraints. Test the existing ZIP with the real importer. Compare entity counts, stable IDs, event/section relationships, group memberships, priorities, room domains, time slots, availability, travel and ownership. If conversion is required, implement a deterministic, auditable adapter and reject unsupported semantics explicitly. Do not quietly assume `campus-v2.0` and `campusflowai/1.0` are interchangeable.
3. Run the main project's normal planning pipeline using only the normalized dataset. First run the deterministic baseline if available, then the intended agent-based mode using already authorized configuration and bounded budgets. Validate the produced schedule independently using all applicable hard constraints. Require 54/54 events, zero missing/duplicate assignments and zero hard violations for the demonstration. Do not seed any solver with the evaluation witness. A timeout is not proof of infeasibility.
4. Preserve regression tests for existing data formats and planning modes. Report actual importer and solver results, not just independent parser feasibility. This gate establishes whether runtime compatibility has really been achieved.

### Gate B — Run the Data Preparation component

Keep the component in a dedicated directory (for example `components/campusflow-data-prep/` if consistent with the main repository); retain its own Python environment. The release relies on relative resource paths. **Set subprocess `cwd` explicitly to the extracted parser root**, and supply absolute paths for external job inputs, outputs, configuration and runs directories. Do not flatten its `src/`, `docs/`, `config/`, `prompts/` or `schemas/` into the main repository. Use editable installation from the component root; do not assume a standalone wheel contains all resource files.

From the extracted parser root, verify on the target machine:

```bash
PYTHON_BIN=python3.12 bash setup.sh
.venv/bin/python -m pytest -q
.venv/bin/campusflow-prep doctor
.venv/bin/campusflow-prep validate-package data/demo/output/campusflow_dataset_v1.zip
```

`setup.sh` installs dependencies (may require package-index access). No model download is needed for prepared mode. Use the existing documented configuration and installed Ollama model for live mode; do not silently change model or provider.

Prepared demo, using a job-specific output and a **copy** of the reusable run directory to avoid mutating the reference run:

```bash
.venv/bin/campusflow-prep --runs-dir "$JOB_RUNS" demo \
  --input "$JOB_INPUT" --output "$JOB_OUTPUT" \
  --reuse-run-id demo_seed42_matched_25pdf_v1 \
  --corrections "$JOB_INPUT/manual_corrections.json"
.venv/bin/campusflow-prep validate-package "$JOB_OUTPUT/campusflow_dataset_v1.zip"
```

`JOB_INPUT` is a copy of `data/demo/input/`; `JOB_RUNS` contains a copy of `data/output/runs/demo_seed42_matched_25pdf_v1/`. Choose new per-job directories. Expected mode: `prepared_reused_predictions`; checksums verified; expected manifest hash above. A rebuilt ZIP need not have identical binary archive bytes if transport metadata differs, but its manifest and data content must match.

Short live mode (one PDF, only if local inference authorized):

```bash
.venv/bin/campusflow-prep --runs-dir "$JOB_RUNS" live-demo \
  data/demo/input/syllabi/MOCK-122105.pdf \
  --provider ollama --model qwen3.5:9b --temperature 0.01 \
  --run-id "$JOB_ID"
```

This produces extraction results only, not a complete timetable dataset. Do not rerun all 25 PDFs for a routine presentation. The full fresh extraction previously took about 16m30s.

### Gate C — Wire the backend/UI without replacing CampusFlow architecture

Use an external CLI subprocess with `shell=False`, safe argument arrays, explicit `cwd`, unique job directories, timeouts, cancellation and scoped environment. Do not import parser internals into CampusFlow. Reuse CampusFlow's shared LLM settings through a validated per-job configuration or supported flags; no credentials on command lines, in logs, or in shared data. Keep local-only defaults and reject unsupported providers/settings rather than silently switching them.

Expose existing functionality in the main UI at a suitable data preparation/import entry point, if the UI supports it. Prefer the existing layout and backend conventions. Make the two demo modes distinct:

- **Live extraction:** 1–2 PDF documents, visible extracted facts, source evidence, validation and missing fields.
- **Prepared full demo:** verified stored predictions plus supplementary tables and three audited corrections; generate and validate a complete dataset; import it into CampusFlow and start a new planning run.

Support clear job states (running, review required, rejected/failed, cancelled, completed), without claiming streaming progress is available if the existing CLI only emits final JSON. The CLI's stdout is a single JSON object, stderr diagnostics; exit `0` success, `1` operational/validation rejection, `2` security/usage error. Check both exit status and semantic result, verify current output artifact before use, and never publish stale or incomplete outputs. Handle timeout, malformed JSON, process cancellation, missing Ollama, invalid package and unresolved review with clear diagnostics. Full fresh inference should not use the example's generic 300-second timeout unchanged.

## 6. Acceptance gates and delivery

- Main runtime imports revision 2 without silently weakening any applicable constraints.
- Main runtime produces and independently validates a complete schedule for all 54 events; document actual status for each tested planning mode, including any blocked or unverified mode.
- Prepared demo rebuilds the same manifest without live inference and can be invoked from the main backend; short live demo is distinct and never masquerades as full dataset creation.
- Existing CampusFlow experiments and regression tests remain intact. Added tests cover invalid packages, subprocess failures, and import semantics.
- No evaluation witness, ground truth, credentials, private source documents or model weights reach the planning context.
- Record integration approach, changed files, actual commands, test results, entity counts, solver result, hard violations, limitations and reproducible demo instructions in the main repository's reports/docs. Do not claim completion for any unexecuted gate.

**Development configuration:** requested temperature `0.01` where supported; otherwise report unknown. Preserve runtime `temperature=0.01`, concurrency `1` and local-only defaults. Use existing agent/model infrastructure only within authorized limits. Final integration status should be one of `READY`, `READY_WITH_LIMITATIONS`, `BLOCKED`, with evidence for each gate.
