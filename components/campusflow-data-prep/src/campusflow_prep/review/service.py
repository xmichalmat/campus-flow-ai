"""Manual review and auditable correction workflow."""

from __future__ import annotations

import re
from typing import Any

from campusflow_prep.models.course_draft import (
    CourseDraft,
    EvidenceRef,
    FieldClassification,
    FieldValue,
    ReviewAuditEntry,
    ReviewStatus,
)
from campusflow_prep.models.validation import ValidationReport
from campusflow_prep.pipeline.validator import DraftValidator
from campusflow_prep.storage.repository import CourseRepository

_COMP_PATH_RE = re.compile(r"^components\[(\d+)\]\.([A-Za-z0-9_]+)$")
_TOP_FIELDS = frozenset({"course_code", "course_name", "credits", "academic_context"})
_COMP_FIELDS = frozenset(
    {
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
    }
)


def _resolve_field(
    draft: CourseDraft,
    field_path: str,
    *,
    component_activity_type: str | None = None,
) -> FieldValue:
    if field_path in _TOP_FIELDS:
        return getattr(draft, field_path)
    if component_activity_type is not None and field_path in _COMP_FIELDS:
        matches = [
            c
            for c in draft.components
            if str(c.activity_type.value or "").lower() == component_activity_type.lower()
        ]
        if len(matches) != 1:
            raise ValueError(
                f"Expected exactly 1 component with activity_type='{component_activity_type}' "
                f"in draft '{draft.draft_id}', found {len(matches)}."
            )
        return getattr(matches[0], field_path)
    m = _COMP_PATH_RE.match(field_path)
    if m:
        idx = int(m.group(1))
        attr = m.group(2)
        if attr not in _COMP_FIELDS:
            raise ValueError(f"Unknown component field '{attr}' in path '{field_path}'")
        if idx < 0 or idx >= len(draft.components):
            raise IndexError(f"Component index {idx} out of range (count={len(draft.components)})")
        target_comp = draft.components[idx]
        if component_activity_type is not None and (
            str(target_comp.activity_type.value or "").lower() != component_activity_type.lower()
        ):
            raise ValueError(
                f"Component identity mismatch at {field_path}: expected activity_type="
                f"'{component_activity_type}', found '{target_comp.activity_type.value}'."
            )
        return getattr(target_comp, attr)
    raise ValueError(
        f"Unsupported field_path '{field_path}'. Use top-level field ({sorted(_TOP_FIELDS)}), "
        "component field with activity_type, or 'components[<idx>].<field>'."
    )


class ReviewService:
    """Applies audited manual corrections and review decisions without mutating frozen predictions."""

    def __init__(self, repository: CourseRepository) -> None:
        self.repository = repository
        self.validator = DraftValidator()

    def list_pending_reviews(self) -> list[dict[str, Any]]:
        """Return summary records for drafts requiring human review."""
        pending: list[dict[str, Any]] = []
        for draft in self.repository.list_drafts():
            val = self.repository.load_validation(draft.draft_id)
            needs = (
                draft.review_status in (ReviewStatus.UNREVIEWED, ReviewStatus.NEEDS_REVIEW)
                or (val is not None and val.requires_manual_review)
            )
            if needs:
                pending.append(
                    {
                        "draft_id": draft.draft_id,
                        "source_filename": draft.source_filename,
                        "course_code": draft.course_code.value,
                        "course_name": draft.course_name.value,
                        "review_status": draft.review_status.value,
                        "validation_status": draft.validation_status.value,
                        "issue_count": len(val.issues) if val else 0,
                    }
                )
        return pending

    def apply_correction(
        self,
        draft_id: str,
        *,
        reviewer: str,
        reason: str,
        edits: list[dict[str, Any]] | None = None,
        decision: str | None = None,
        expected_course_code: str | None = None,
        expected_source_sha256: str | None = None,
    ) -> tuple[CourseDraft, ValidationReport]:
        """Apply field edits and/or approval/rejection decision with full audit trail.

        Verifies stable course_code, source_sha256, and component activity_type when provided
        so stale corrections can never be silently applied to a different document or component.
        """
        draft = self.repository.load_draft(draft_id)

        if expected_course_code is not None:
            actual_code = str(draft.course_code.value or "").strip()
            if actual_code != expected_course_code.strip():
                raise ValueError(
                    f"Stale correction rejected for '{draft_id}': expected course_code="
                    f"'{expected_course_code}', actual='{actual_code}'."
                )
        if expected_source_sha256 is not None:
            if draft.source_sha256 != expected_source_sha256.strip():
                raise ValueError(
                    f"Stale correction rejected for '{draft_id}': expected source_sha256="
                    f"'{expected_source_sha256}', actual='{draft.source_sha256}'."
                )

        for edit in edits or []:
            field_path = str(edit["field_path"])
            comp_act = edit.get("component_activity_type")
            target = _resolve_field(
                draft,
                field_path,
                component_activity_type=str(comp_act) if comp_act else None,
            )
            old_val = target.value
            old_cls = target.classification.value

            new_val = edit.get("value")
            new_cls_raw = edit.get("classification")
            new_cls = (
                FieldClassification(new_cls_raw)
                if new_cls_raw is not None
                else (
                    FieldClassification.MISSING
                    if new_val is None
                    else FieldClassification.OBSERVED
                )
            )

            target.value = new_val
            target.classification = new_cls
            if "unit" in edit:
                target.unit = edit["unit"]
            if "transformation_rule" in edit:
                target.transformation_rule = edit["transformation_rule"]
            if edit.get("evidence_excerpt"):
                target.evidence = [
                    EvidenceRef(
                        document_id=draft.source_document_id,
                        filename=draft.source_filename,
                        sha256=draft.source_sha256,
                        page=int(edit.get("evidence_page") or 1),
                        excerpt=str(edit["evidence_excerpt"]),
                    )
                ]
            target.review_status = ReviewStatus.MANUALLY_CORRECTED
            if target.classification == FieldClassification.OBSERVED and not target.evidence:
                # Manual correction recorded explicitly; note provenance in notes
                target.notes = f"Manually corrected by {reviewer}: {reason}"

            draft.audit_trail.append(
                ReviewAuditEntry(
                    reviewer=reviewer,
                    action="edit",
                    field_path=field_path,
                    old_value=old_val,
                    new_value=new_val,
                    old_classification=old_cls,
                    new_classification=new_cls.value,
                    reason=reason,
                )
            )
            draft.review_status = ReviewStatus.MANUALLY_CORRECTED

        if decision is not None:
            dec_lower = decision.lower()
            if dec_lower == "approve":
                draft.review_status = ReviewStatus.APPROVED
                action = "approve"
            elif dec_lower == "reject":
                draft.review_status = ReviewStatus.REJECTED
                action = "reject"
            elif dec_lower == "needs_review":
                draft.review_status = ReviewStatus.NEEDS_REVIEW
                action = "flag_review"
            else:
                raise ValueError(f"Unsupported review decision: {decision}")
            draft.audit_trail.append(
                ReviewAuditEntry(
                    reviewer=reviewer,
                    action=action,  # type: ignore[arg-type]
                    field_path="/review_status",
                    old_value=None,
                    new_value=draft.review_status.value,
                    reason=reason,
                )
            )

        source_doc = self.repository.load_normalized_document(draft.source_document_id)
        report = self.validator.validate(draft, source_doc=source_doc)
        draft.validation_status = report.validation_status
        draft.readiness_status = report.readiness_status

        self.repository.save_draft(draft)
        self.repository.save_validation(report)
        return draft, report
