"""Reproducible end-to-end demonstration workflows:
- Mode A (live-demo): Short 1-2 PDF live extraction returning structured diagnostics.
- Mode B (demo): Full prepared or live workflow producing a validated CampusFlow v1.0 ZIP
  with checksum verification, stable correction identity checks, and atomic ZIP publishing.
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from campusflow_prep.adapter.campusflow_v1 import CampusFlowAdapter
from campusflow_prep.adapter.packager import (
    PackageValidationReport,
    package_dataset_zip,
    validate_campusflow_package,
)
from campusflow_prep.config import AppConfig
from campusflow_prep.extractors.pdf_extractor import DocumentExtractor
from campusflow_prep.importer.supplementary import (
    SupplementaryImportIssue,
    load_supplementary_context,
)
from campusflow_prep.llm.base import LLMProvider
from campusflow_prep.models.campusflow import ExportIssue
from campusflow_prep.models.course_draft import FieldClassification, ValidationStatus
from campusflow_prep.pipeline.runner import ExtractionPipeline, RunSummary
from campusflow_prep.pipeline.validator import DraftValidator
from campusflow_prep.review.service import ReviewService
from campusflow_prep.security import compute_sha256
from campusflow_prep.storage.repository import CourseRepository


class DemoResult(BaseModel):
    """Complete structured outcome of an end-to-end demo execution."""

    model_config = ConfigDict(extra="forbid")

    status: str  # "ACCEPTED" | "REJECTED"
    execution_mode: str  # "prepared_reused_predictions" | "live_llm_extraction"
    input_dir: str
    output_dir: str
    run_id: str
    reused_existing_run: bool = False
    reused_checksums_verified: bool | None = None
    syllabi_inspected: int = 0
    extraction_summary: RunSummary | None = None
    supplementary_files_loaded: list[str] = Field(default_factory=list)
    supplementary_provenance_notes: list[str] = Field(default_factory=list)
    manual_corrections_applied: list[dict[str, Any]] = Field(default_factory=list)
    dataset_dir: str | None = None
    zip_path: str | None = None
    zip_sha256: str | None = None
    manifest_sha256: str | None = None
    package_validation: PackageValidationReport | None = None
    supplementary_issues: list[SupplementaryImportIssue] = Field(default_factory=list)
    export_issues: list[ExportIssue] = Field(default_factory=list)
    validation_issues: list[dict[str, Any]] = Field(default_factory=list)


def _clear_stale_outputs(out_root: Path) -> None:
    """Remove any prior dataset/ or ZIP artifacts so a failed run never leaves stale outputs."""
    for target in (
        out_root / "campusflow_dataset_v1.zip",
        out_root / ".staging_campusflow_dataset_v1.zip",
    ):
        if target.exists():
            target.unlink()
    for target_dir in (out_root / "dataset", out_root / ".staging_dataset"):
        if target_dir.exists():
            shutil.rmtree(target_dir)


def _verify_reused_run_checksums(
    repo: CourseRepository,
    pdf_paths: list[Path],
) -> tuple[bool, list[SupplementaryImportIssue]]:
    """Verify reused frozen predictions match current syllabi filenames and SHA-256 hashes 1:1."""
    issues: list[SupplementaryImportIssue] = []
    if not repo.is_frozen:
        issues.append(
            SupplementaryImportIssue(
                severity="ERROR",
                code="REUSED_RUN_NOT_FROZEN",
                file="frozen.marker",
                message=f"Reused run '{repo.run_id}' does not have frozen predictions.",
            )
        )
        return False, issues

    meta = repo.load_metadata()
    recorded = {
        entry["filename"]: entry["sha256"]
        for entry in (meta.get("input_files") or [])
        if isinstance(entry, dict) and "filename" in entry and "sha256" in entry
    }
    current = {p.name: compute_sha256(p) for p in pdf_paths}

    if set(recorded.keys()) != set(current.keys()):
        missing = sorted(set(current.keys()) - set(recorded.keys()))
        extra = sorted(set(recorded.keys()) - set(current.keys()))
        issues.append(
            SupplementaryImportIssue(
                severity="ERROR",
                code="REUSED_RUN_CHECKSUM_MISMATCH",
                file="syllabi/",
                message=(
                    f"Reused run '{repo.run_id}' file list does not match input syllabi "
                    f"(missing_from_run={missing}, extra_in_run={extra})."
                ),
            )
        )
        return False, issues

    for fname, cur_sha in sorted(current.items()):
        if recorded.get(fname) != cur_sha:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="REUSED_RUN_CHECKSUM_MISMATCH",
                    file=fname,
                    message=(
                        f"SHA-256 mismatch for '{fname}': input={cur_sha}, "
                        f"reused_run={recorded.get(fname)}."
                    ),
                )
            )
    return len(issues) == 0, issues


def run_live_extraction_demo(
    pdf_paths: list[Path],
    *,
    config: AppConfig,
    provider: LLMProvider,
    run_id: str | None = None,
    runs_dir: Path | None = None,
) -> dict[str, Any]:
    """Mode A: Short live extraction over 1-2 representative PDFs returning clear diagnostics."""
    if not pdf_paths or len(pdf_paths) > 2:
        raise ValueError("Mode A live-demo accepts 1 or 2 representative PDF files.")

    target_runs_dir = runs_dir or Path(config.storage.runs_dir)
    pipeline = ExtractionPipeline(config=config, provider=provider)
    summary, drafts, reports = pipeline.run(
        pdf_paths,
        run_id=run_id,
        runs_dir=target_runs_dir,
        scenario_name="live_demo",
        freeze=True,
    )
    repo = CourseRepository(target_runs_dir, summary.run_id)
    pred_by_doc = {
        p["bundle"]["source_document_id"]: p["telemetry"]
        for p in repo.load_frozen_predictions()
        if isinstance(p.get("bundle"), dict)
    }

    doc_summaries: list[dict[str, Any]] = []
    for d in drafts:
        rep = reports[d.draft_id]
        tel = pred_by_doc.get(d.source_document_id, {})
        missing_fields: list[str] = []
        for fname in ("course_code", "course_name", "credits", "academic_context"):
            if getattr(d, fname).classification == FieldClassification.MISSING:
                missing_fields.append(fname)
        comp_views: list[dict[str, Any]] = []
        for idx, c in enumerate(d.components):
            c_missing: list[str] = []
            for cfname in (
                "activity_type",
                "teacher_refs",
                "room_type",
                "room_equipment_requirements",
                "frequency",
                "duration",
                "section_count",
                "student_count",
                "distinct_days",
                "weekly_contact_minutes",
            ):
                if getattr(c, cfname).classification == FieldClassification.MISSING:
                    c_missing.append(cfname)
            comp_views.append(
                {
                    "component_id": c.component_id,
                    "activity_type": c.activity_type.value,
                    "teacher_refs": c.teacher_refs.value,
                    "room_type": c.room_type.value,
                    "frequency": {"value": c.frequency.value, "unit": c.frequency.unit},
                    "duration": {"value": c.duration.value, "unit": c.duration.unit},
                    "section_count": c.section_count.value,
                    "distinct_days": c.distinct_days.value,
                    "missing_fields": c_missing,
                    "evidence_count": sum(
                        len(getattr(c, cf).evidence)
                        for cf in (
                            "activity_type",
                            "teacher_refs",
                            "room_type",
                            "frequency",
                            "duration",
                            "section_count",
                            "distinct_days",
                        )
                    ),
                }
            )
            for mf in c_missing:
                missing_fields.append(f"components[{idx}].{mf}")

        doc_summaries.append(
            {
                "draft_id": d.draft_id,
                "source_filename": d.source_filename,
                "source_sha256": d.source_sha256,
                "extraction_status": d.extraction_status.value,
                "course_identity": {
                    "course_code": d.course_code.value,
                    "course_name": d.course_name.value,
                    "credits": d.credits.value,
                },
                "teaching_components": comp_views,
                "source_evidence": [
                    ev.model_dump(mode="json")
                    for ev in (
                        d.course_code.evidence + d.course_name.evidence + d.credits.evidence
                    )
                ],
                "missing_fields": missing_fields,
                "validation_result": rep.model_dump(mode="json"),
                "latency_ms": tel.get("latency_ms"),
                "parameters": tel.get("parameters"),
                "usage": tel.get("usage"),
            }
        )

    return {
        "mode": "live_extraction",
        "partial_extraction_only": True,
        "note": (
            "Short live extraction demo (Mode A). Does not generate a complete CampusFlow "
            "scheduling dataset because supplementary institutional tables are not supplied."
        ),
        "run_id": summary.run_id,
        "run_dir": summary.run_dir,
        "provider": summary.provider_name,
        "model": summary.model_id,
        "requested_temperature": summary.requested_temperature,
        "documents_total": summary.documents_total,
        "documents_succeeded": summary.documents_succeeded,
        "documents_failed": summary.documents_failed,
        "failures": summary.failures,
        "courses": doc_summaries,
    }


def run_demo_workflow(
    input_dir: Path,
    output_dir: Path,
    *,
    config: AppConfig,
    provider: LLMProvider | None = None,
    run_id: str | None = None,
    reuse_run_id: str | None = None,
    runs_dir: Path | None = None,
    corrections_path: Path | None = None,
) -> DemoResult:
    """Execute the complete fail-closed CampusFlow demonstration workflow (Mode B / full)."""
    in_root = Path(input_dir)
    out_root = Path(output_dir)
    out_root.mkdir(parents=True, exist_ok=True)
    # Fail-closed stale artifact protection: clear any prior ZIP/dataset before running
    _clear_stale_outputs(out_root)

    syllabi_dir = in_root / "syllabi"
    target_runs_dir = runs_dir or Path(config.storage.runs_dir)
    execution_mode = "prepared_reused_predictions" if reuse_run_id else "live_llm_extraction"

    if not syllabi_dir.exists() or not syllabi_dir.is_dir():
        res = DemoResult(
            status="REJECTED",
            execution_mode=execution_mode,
            input_dir=str(in_root),
            output_dir=str(out_root),
            run_id=reuse_run_id or run_id or "none",
            reused_existing_run=bool(reuse_run_id),
            supplementary_issues=[
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="MISSING_SYLLABI_DIR",
                    file="syllabi/",
                    message=f"Expected syllabi directory at {syllabi_dir}.",
                )
            ],
        )
        (out_root / "demo_summary.json").write_text(
            res.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        return res

    # 1. Inspect input syllabi deterministically
    extractor = DocumentExtractor(limits=config.limits)
    pdf_paths = sorted(p for p in syllabi_dir.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")
    inspected_count = 0
    for pdf in pdf_paths:
        extractor.extract(pdf, allowed_root=syllabi_dir)
        inspected_count += 1

    # 2. Extract courses via LLM (or reuse explicitly verified frozen run)
    extraction_summary: RunSummary | None = None
    reused = False
    checksums_verified: bool | None = None
    if reuse_run_id:
        effective_run_id = reuse_run_id
        reused = True
        repo = CourseRepository(target_runs_dir, effective_run_id)
        if not repo.run_dir.exists():
            raise FileNotFoundError(f"Run '{reuse_run_id}' does not exist in {target_runs_dir}.")
        checksums_verified, cs_issues = _verify_reused_run_checksums(repo, pdf_paths)
        if not checksums_verified:
            res = DemoResult(
                status="REJECTED",
                execution_mode=execution_mode,
                input_dir=str(in_root),
                output_dir=str(out_root),
                run_id=effective_run_id,
                reused_existing_run=True,
                reused_checksums_verified=False,
                syllabi_inspected=inspected_count,
                supplementary_issues=cs_issues,
            )
            (out_root / "demo_summary.json").write_text(
                res.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
            return res
        drafts = repo.list_drafts()
    else:
        if provider is None:
            raise ValueError("LLMProvider is required when reuse_run_id is not specified.")
        pipeline = ExtractionPipeline(
            config=config,
            provider=provider,
            allowed_input_root=syllabi_dir,
        )
        extraction_summary, drafts, _ = pipeline.run(
            [syllabi_dir],
            run_id=run_id,
            runs_dir=target_runs_dir,
            scenario_name="demo",
            freeze=True,
        )
        effective_run_id = extraction_summary.run_id
        repo = CourseRepository(target_runs_dir, effective_run_id)

    # 3. Apply explicit audited manual corrections with stable identity & checksum checks
    corrections_applied: list[dict[str, Any]] = []
    if corrections_path is not None:
        raw_corr = json.loads(Path(corrections_path).read_text(encoding="utf-8"))
        entries = raw_corr if isinstance(raw_corr, list) else raw_corr.get("corrections", [])
        review_service = ReviewService(repo)
        draft_by_code = {
            str(d.course_code.value).strip(): d.draft_id
            for d in drafts
            if isinstance(d.course_code.value, str) and d.course_code.value.strip()
        }
        stale_issues: list[SupplementaryImportIssue] = []
        for idx, item in enumerate(entries):
            target_draft_id = item.get("draft_id")
            exp_code = item.get("course_code")
            exp_sha = item.get("expected_source_sha256")
            if not target_draft_id and exp_code:
                target_draft_id = draft_by_code.get(str(exp_code).strip())
            if not target_draft_id:
                stale_issues.append(
                    SupplementaryImportIssue(
                        severity="ERROR",
                        code="STALE_CORRECTION",
                        file=Path(corrections_path).name,
                        row=idx + 1,
                        entity_id=str(exp_code or "unknown"),
                        message=f"Could not resolve target draft for correction #{idx + 1}.",
                    )
                )
                continue
            try:
                updated_draft, _ = review_service.apply_correction(
                    str(target_draft_id),
                    reviewer=str(item.get("reviewer", "demo-reviewer")),
                    reason=str(item.get("reason", "Explicit manual review correction")),
                    edits=item.get("edits") or [],
                    decision=item.get("decision"),
                    expected_course_code=str(exp_code) if exp_code else None,
                    expected_source_sha256=str(exp_sha) if exp_sha else None,
                )
                corrections_applied.append(
                    {
                        "draft_id": updated_draft.draft_id,
                        "course_code": updated_draft.course_code.value,
                        "source_sha256": updated_draft.source_sha256,
                        "reviewer": item.get("reviewer", "demo-reviewer"),
                        "reason": item.get("reason", "Explicit manual review correction"),
                        "edits_count": len(item.get("edits") or []),
                        "decision": item.get("decision"),
                        "review_status": updated_draft.review_status.value,
                    }
                )
            except (ValueError, KeyError, FileNotFoundError, IndexError) as exc:
                stale_issues.append(
                    SupplementaryImportIssue(
                        severity="ERROR",
                        code="STALE_CORRECTION",
                        file=Path(corrections_path).name,
                        row=idx + 1,
                        entity_id=str(exp_code or target_draft_id),
                        message=str(exc),
                    )
                )

        if stale_issues:
            res = DemoResult(
                status="REJECTED",
                execution_mode=execution_mode,
                input_dir=str(in_root),
                output_dir=str(out_root),
                run_id=effective_run_id,
                reused_existing_run=reused,
                reused_checksums_verified=checksums_verified,
                syllabi_inspected=inspected_count,
                extraction_summary=extraction_summary,
                manual_corrections_applied=corrections_applied,
                supplementary_issues=stale_issues,
            )
            (out_root / "demo_summary.json").write_text(
                res.model_dump_json(indent=2) + "\n", encoding="utf-8"
            )
            return res
        drafts = repo.list_drafts()

    # 4. Deterministic draft validation
    docs_by_id = {}
    for d in drafts:
        nd = repo.load_normalized_document(d.source_document_id)
        if nd is not None:
            docs_by_id[d.source_document_id] = nd
    val_reports = DraftValidator().validate_batch(drafts, docs_by_id=docs_by_id)
    validation_issues: list[dict[str, Any]] = []
    for d in drafts:
        rep = val_reports[d.draft_id]
        d.validation_status = rep.validation_status
        d.readiness_status = rep.readiness_status
        repo.save_draft(d)
        repo.save_validation(rep)
        if rep.validation_status == ValidationStatus.INVALID or rep.issues:
            for iss in rep.issues:
                validation_issues.append(iss.model_dump(mode="json"))

    # 5. Deterministic import of supplementary structured tables
    supp_result = load_supplementary_context(in_root, drafts=drafts)
    if not supp_result.ok or supp_result.context is None:
        result = DemoResult(
            status="REJECTED",
            execution_mode=execution_mode,
            input_dir=str(in_root),
            output_dir=str(out_root),
            run_id=effective_run_id,
            reused_existing_run=reused,
            reused_checksums_verified=checksums_verified,
            syllabi_inspected=inspected_count,
            extraction_summary=extraction_summary,
            supplementary_files_loaded=supp_result.files_loaded,
            supplementary_provenance_notes=supp_result.provenance_notes,
            manual_corrections_applied=corrections_applied,
            supplementary_issues=supp_result.issues,
            validation_issues=validation_issues,
        )
        (out_root / "demo_summary.json").write_text(
            result.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        return result

    # 6. Export CampusFlow v1.0 dataset into staging directory (atomic publish on success only)
    staging_dir = out_root / ".staging_dataset"
    staging_zip = out_root / ".staging_campusflow_dataset_v1.zip"
    export_report = CampusFlowAdapter().export(drafts, supp_result.context, staging_dir)
    if export_report.status != "ACCEPTED":
        _clear_stale_outputs(out_root)
        result = DemoResult(
            status="REJECTED",
            execution_mode=execution_mode,
            input_dir=str(in_root),
            output_dir=str(out_root),
            run_id=effective_run_id,
            reused_existing_run=reused,
            reused_checksums_verified=checksums_verified,
            syllabi_inspected=inspected_count,
            extraction_summary=extraction_summary,
            supplementary_files_loaded=supp_result.files_loaded,
            supplementary_provenance_notes=supp_result.provenance_notes,
            manual_corrections_applied=corrections_applied,
            export_issues=export_report.issues,
            validation_issues=validation_issues,
        )
        (out_root / "demo_summary.json").write_text(
            result.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        return result

    # 7. Package validated dataset into staged flat ZIP & independently validate BEFORE publishing
    _, zip_sha = package_dataset_zip(staging_dir, staging_zip)
    pkg_validation = validate_campusflow_package(staging_zip)
    if pkg_validation.status != "ACCEPTED":
        _clear_stale_outputs(out_root)
        result = DemoResult(
            status="REJECTED",
            execution_mode=execution_mode,
            input_dir=str(in_root),
            output_dir=str(out_root),
            run_id=effective_run_id,
            reused_existing_run=reused,
            reused_checksums_verified=checksums_verified,
            syllabi_inspected=inspected_count,
            extraction_summary=extraction_summary,
            supplementary_files_loaded=supp_result.files_loaded,
            supplementary_provenance_notes=supp_result.provenance_notes,
            manual_corrections_applied=corrections_applied,
            package_validation=pkg_validation,
            validation_issues=validation_issues,
        )
        (out_root / "demo_summary.json").write_text(
            result.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        return result

    # Atomic publish of verified dataset directory and ZIP archive
    final_dataset_dir = out_root / "dataset"
    final_zip_path = out_root / "campusflow_dataset_v1.zip"
    staging_dir.rename(final_dataset_dir)
    staging_zip.rename(final_zip_path)
    pkg_validation.target = str(final_zip_path)

    result = DemoResult(
        status="ACCEPTED",
        execution_mode=execution_mode,
        input_dir=str(in_root),
        output_dir=str(out_root),
        run_id=effective_run_id,
        reused_existing_run=reused,
        reused_checksums_verified=checksums_verified,
        syllabi_inspected=inspected_count,
        extraction_summary=extraction_summary,
        supplementary_files_loaded=supp_result.files_loaded,
        supplementary_provenance_notes=supp_result.provenance_notes,
        manual_corrections_applied=corrections_applied,
        dataset_dir=str(final_dataset_dir),
        zip_path=str(final_zip_path),
        zip_sha256=zip_sha,
        manifest_sha256=export_report.manifest_sha256,
        package_validation=pkg_validation,
        supplementary_issues=supp_result.issues,
        export_issues=export_report.issues,
        validation_issues=validation_issues,
    )
    (out_root / "demo_summary.json").write_text(
        result.model_dump_json(indent=2) + "\n", encoding="utf-8"
    )
    return result
