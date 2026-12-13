# Architecture — `campusflow-data-prep` (`1.0.0-demo`)

## 1. End-to-End Pipeline & Boundaries

```text
Authorized PDF syllabi (untrusted input)
  -> BenchmarkIsolationGuard (canonical paths, no traversal/symlinks, no ground_truth, single scenario)
  -> DocumentExtractor (SHA-256, page text, tables, limits, malformed & needs_ocr detection)
  -> DocumentNormalizer (page markers, table summaries, CZ/SK/EN preservation, multi-course detection)
  -> CourseParser (untrusted-document framing, LLMProvider compact/1.0 -> course_draft/1.0, bounded retries, JSON Schema + Pydantic)
  -> CourseDraft (`course_draft/1.0` with observed/derived/inferred/missing/ambiguous + EvidenceRef)
  -> DraftValidator (independent JSON Schema 2020-12, semantic, unit, grounding, duplicate & conflict checks)
  -> CourseRepository (`data/output/runs/<run_id>/`, immutable frozen predictions + reviewed drafts)
  -> ReviewService (audited manual corrections verified by stable course_code, source_sha256 & activity_type)
  +  SupplementaryImporter (deterministic CSV/JSON -> ExternalSchedulingContext, zero LLM calls)
  -> CampusFlowAdapter (fail-closed `campusflowai/1.0` assembly + exact SHA-256 `catalog_manifest.json`)
  -> Atomic ZIP Packager & Independent Package Validator (G0-G3 + SHA-256 verification)
  -> Optional Independent Feasibility Verifier (`H01-H11` witness, strictly outside input ZIP)
```

Only `CourseParser` invokes an LLM. All file handling, path security, checksum verification, supplementary table import, manual review auditing, dataset assembly, ZIP packaging, contract validation, and feasibility verification are strictly deterministic.

## 2. Module Map

- **`config.py` & `config/default.yaml`**: Strict Pydantic config (`temperature=0.01`, `concurrency=1`, `allow_paid_api=false`, `allow_cloud_processing=false`).
- **`security.py` & `benchmark/isolation.py`**: Canonical path validation, traversal/symlink escape rejection, ground-truth path rejection, scenario isolation, and credential-only secret redaction (preserving numeric token usage telemetry).
- **`extractors/`**: Deterministic `pdfplumber` + `pypdf` extraction, table extraction, `needs_ocr` scan detection, `malformed` handling, and page-preserving normalization.
- **`llm/`**: Provider interface (`MockProvider`, `OllamaProvider`, `OpenAICompatibleProvider`, `factory.py`) with `requested` vs. `effective` vs. `unsupported_parameters` tracking, structured error taxonomy, zero silent fallback, and no auto model pulls.
- **`models/` & `schemas/`**: Versioned `course_draft/1.0` models + formal JSON Schema 2020-12 files + strict `campusflowai/1.0` contract models.
- **`pipeline/`**: Versioned prompt (`prompts/course_extraction_v1.md`), `CourseParser` (supporting both `compact/1.0` and full `course_draft/1.0` payloads), `DraftValidator`, and `ExtractionPipeline`.
- **`storage/` & `review/`**: Unique `run_id` storage separating immutable `predictions/` (`frozen.marker`) from audited `drafts/` (`audit_trail`). `ReviewService` verifies stable `course_code`, `expected_source_sha256`, and `component_activity_type` to reject stale corrections.
- **`importer/supplementary.py`**: Deterministic CSV/JSON loader reconciling calendar, buildings, travel matrix, rooms/equipment, teachers, groups, agents, students, study plan priorities (P/PV/V), sections, and ownership against extracted drafts.
- **`adapter/campusflow_v1.py` & `adapter/packager.py`**: Fail-closed `campusflowai/1.0` exporter, deterministic flat ZIP packager, and independent G0–G3 + SHA-256 package validator.
- **`demo/workflow.py`**: Mode A (`run_live_extraction_demo`, 1–2 PDFs) and Mode B (`run_demo_workflow`, reused-run SHA-256 verification, stable correction enforcement, stale ZIP cleanup, atomic staging -> publish).
- **`feasibility/checker.py` & `feasibility/solver.py`**: Independent deterministic `H01–H11` schedule checker and bounded feasibility verifier (optional OR-Tools CP-SAT when installed, zero-dependency MRV CSP fallback otherwise; distinguishes `FEASIBLE`, `INFEASIBLE`, `UNKNOWN`, `UNSUPPORTED_CONSTRAINT`).
- **`cli.py`**: Machine-readable stdout JSON, stderr diagnostics, and explicit exit codes (`0` = accepted/ok, `1` = rejected/validation/runtime failure, `2` = security/isolation violation or bad arguments).
