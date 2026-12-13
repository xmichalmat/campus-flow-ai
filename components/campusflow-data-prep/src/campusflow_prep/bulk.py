"""Build from explicitly selected one-document runs using the existing adapter and review service."""
import json
from pathlib import Path

from campusflow_prep.adapter.campusflow_v1 import CampusFlowAdapter
from campusflow_prep.adapter.packager import package_dataset_zip, validate_campusflow_package
from campusflow_prep.feasibility.solver import check_feasibility
from campusflow_prep.importer.automatic import SupplementApproval, SupplementProblem, generate_tables, package_tables
from campusflow_prep.importer.supplementary import load_supplementary_context
from campusflow_prep.pipeline.validator import DraftValidator
from campusflow_prep.review.service import ReviewService
from campusflow_prep.storage.repository import CourseRepository


def document_review(runs_dir, run_id, infile):
    body = json.loads(infile.read_text())
    repo = CourseRepository(runs_dir, run_id)
    draft, report = ReviewService(repo).apply_correction(
        body["draft_id"], reviewer="local-reviewer", reason=body["reason"], edits=body["edits"],
        decision=body["decision"], expected_source_sha256=body["expected_source_sha256"],
    )
    return {"draft_id": draft.draft_id, "review_status": draft.review_status.value,
            "validation": report.model_dump(mode="json")}


def build_package(runs_dir, records, tables, output, auto_profile=None):
    drafts, normalized = [], {}
    for item in json.loads(records.read_text()):
        repo = CourseRepository(runs_dir, item["run_id"])
        rows = repo.list_drafts()
        if not rows or any(row.source_sha256 != item["sha256"] for row in rows):
            return {"status": "REJECTED", "issues": [{"code": "STALE_EXTRACTION_RECORD"}]}
        for draft in rows:
            document = repo.load_normalized_document(draft.source_document_id)
            if document is None:
                return {"status": "REJECTED", "issues": [{"code": "MISSING_SOURCE_EVIDENCE"}]}
            normalized[draft.source_document_id] = document
        drafts.extend(rows)
    if len({draft.draft_id for draft in drafts}) != len(drafts):
        return {"status": "REJECTED", "issues": [{"code": "DUPLICATE_DRAFT"}]}
    reports = DraftValidator().validate_batch(drafts, docs_by_id=normalized)
    issues = []
    for draft in drafts:
        report = reports[draft.draft_id]
        blocked = draft.review_status.value == "rejected" or report.validation_status.value == "invalid"
        if blocked or (report.requires_manual_review and draft.review_status.value not in {"approved", "manually_corrected"}):
            issues.append({"code": "DRAFT_REVIEW_REQUIRED", "draft_id": draft.draft_id})
        draft.validation_status = report.validation_status
        draft.readiness_status = report.readiness_status
    if issues:
        return {"status": "REJECTED", "issues": issues}
    generated = None
    if auto_profile is not None:
        output.mkdir()
        selected_tables = output / "tables"
        try:
            approval = SupplementApproval.model_validate_json(auto_profile.read_bytes())
            generated = generate_tables(drafts, approval, tables, selected_tables)
        except SupplementProblem as error:
            return {"status": "REJECTED", "issues": [error.issue]}
        except (ValueError, KeyError, TypeError, OSError):
            return {"status": "REJECTED", "issues": [{"code": "INVALID_SUPPLEMENT_PROFILE_OR_TABLES"}]}
        tables = selected_tables
    if tables is None:
        return {"status": "REJECTED", "issues": [{"code": "MISSING_SUPPLEMENTARY_TABLES"}]}
    supplement = load_supplementary_context(tables, drafts=drafts)
    if not supplement.ok or supplement.context is None:
        return {"status": "REJECTED", "issues": [
            {"code": issue.code, "file": issue.file, "row": issue.row} for issue in supplement.issues
        ][:100]}
    output.mkdir(exist_ok=True)
    content = output / "dataset"
    result = CampusFlowAdapter().export(drafts, supplement.context, content)
    if result.status != "ACCEPTED":
        return {"status": "REJECTED", "issues": [{"code": issue.code, "path": getattr(issue, "pointer", None)}
                                                 for issue in result.issues][:100]}
    archive = output / "campusflow_dataset_v1.zip"
    _, digest = package_dataset_zip(content, archive)
    report = validate_campusflow_package(archive)
    reply = {"status": report.status, "sha256": digest, "issues": [
        {"code": issue.code, "path": getattr(issue, "pointer", None)} for issue in report.issues
    ][:100]}
    if report.status == "ACCEPTED":
        tables_zip = output / "campusflow_supplementary.zip"
        package_tables(tables, tables_zip)
        feasibility_result = check_feasibility(archive, timeout_seconds=8)
        if generated is None:
            ctx = supplement.context
            from campusflow_prep.importer.automatic import TABLES as SUPP_TABLES
            courses_json = json.loads((content / "courses.json").read_text(encoding="utf-8"))
            sections_json = json.loads((content / "sections.json").read_text(encoding="utf-8"))
            events_json = json.loads((content / "events.json").read_text(encoding="utf-8"))
            parent_courses = {c.get("parent_course_id") or c["course_id"] for c in courses_json}
            generated = {
                "kind": ctx.data_kind.value,
                "profile": None,
                "assumptions": [],
                "optional_columns_assumed": {},
                "tables": {name: "supplied" for name in SUPP_TABLES},
                "courses": len(parent_courses),
                "components": len(courses_json),
                "sections": len(sections_json),
                "events": len(events_json),
            }
        reply.update(supplement=generated, table_sha256=compute_file_hash(tables_zip),
                     feasibility={"status": feasibility_result.status.value, "solver": feasibility_result.solver_backend,
                                  "events": feasibility_result.events_count,
                                  "independent_checker": feasibility_result.schedule_verified_by_independent_checker})
    return reply


def compute_file_hash(path):
    from hashlib import sha256
    return sha256(path.read_bytes()).hexdigest()
