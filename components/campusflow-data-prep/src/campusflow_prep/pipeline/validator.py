"""Deterministic validator for CourseDraft schema, semantics, evidence grounding, and duplicates."""

from __future__ import annotations

import re
from collections import defaultdict
from typing import Any

from jsonschema import Draft202012Validator

from campusflow_prep.models.course_draft import (
    ActivityType,
    CourseDraft,
    DurationUnit,
    ExtractionStatus,
    FieldClassification,
    FieldValue,
    FrequencyUnit,
    ReadinessStatus,
    ReviewStatus,
    RoomTypeDraft,
    ValidationStatus,
)
from campusflow_prep.models.document import NormalizedDocument
from campusflow_prep.models.schema_export import build_course_draft_json_schema
from campusflow_prep.models.validation import (
    IssueSeverity,
    ValidationIssue,
    ValidationReport,
)


def _norm_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _page_searchable_text(doc: NormalizedDocument, page_num: int) -> str | None:
    for p in doc.pages:
        if p.page == page_num:
            table_txt = " ".join(
                " ".join(" ".join(row) for row in t.rows) for t in p.tables
            )
            return _norm_ws(f"{p.text} {table_txt}")
    return None


def _value_tokens_present(value: Any, text: str) -> bool:
    """Check whether a scalar or list value has plausible lexical grounding in source text."""
    if value is None or isinstance(value, bool):
        return True
    if isinstance(value, (int, float)):
        s_val = str(int(value)) if float(value).is_integer() else str(value)
        return s_val.lower() in text
    if isinstance(value, str):
        norm_v = _norm_ws(value)
        if not norm_v:
            return True
        # Enum values like "lecture" / "BASIC" may be normalized from Czech labels (e.g. "přednáška")
        if norm_v in {
            "lecture",
            "exercise",
            "seminar",
            "laboratory",
            "other",
            "unknown",
            "basic",
            "computer",
            "chemistry",
            "electro",
        }:
            return True
        return norm_v in text
    if isinstance(value, list):
        return all(_value_tokens_present(item, text) for item in value)
    return True


class DraftValidator:
    """Independent deterministic validator for CourseDraft records."""

    def __init__(self) -> None:
        self._schema = build_course_draft_json_schema()
        self._json_validator = Draft202012Validator(self._schema)

    def validate(
        self,
        draft: CourseDraft,
        *,
        source_doc: NormalizedDocument | None = None,
    ) -> ValidationReport:
        """Validate schema, epistemic classifications, units, and evidence grounding."""
        issues: list[ValidationIssue] = []
        draft_dict = draft.model_dump(mode="json")

        schema_errors = list(self._json_validator.iter_errors(draft_dict))
        schema_valid = len(schema_errors) == 0
        for err in schema_errors:
            path = "/" + "/".join(str(p) for p in err.path)
            issues.append(
                ValidationIssue(
                    severity=IssueSeverity.ERROR,
                    code="SCHEMA_ERROR",
                    field_path=path or "/",
                    message=err.message,
                    draft_id=draft.draft_id,
                    document_id=draft.source_document_id,
                )
            )

        evidence_grounded = True
        requires_review = draft.review_status == ReviewStatus.NEEDS_REVIEW

        if draft.extraction_status in (
            ExtractionStatus.NEEDS_OCR,
            ExtractionStatus.MALFORMED,
            ExtractionStatus.FAILED,
        ):
            issues.append(
                ValidationIssue(
                    severity=IssueSeverity.ERROR,
                    code=f"EXTRACTION_{draft.extraction_status.value.upper()}",
                    field_path="/extraction_status",
                    message=f"Draft cannot be validated cleanly due to extraction_status={draft.extraction_status.value}.",
                    draft_id=draft.draft_id,
                    document_id=draft.source_document_id,
                )
            )

        if draft.warnings:
            for w in draft.warnings:
                if "prompt-injection" in w.lower():
                    requires_review = True
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.WARNING,
                            code="PROMPT_INJECTION_WARNING",
                            field_path="/warnings",
                            message=w,
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )

        def check_field(field_path: str, field: FieldValue) -> None:
            nonlocal evidence_grounded, requires_review

            cls = field.classification
            if cls == FieldClassification.OBSERVED:
                if field.value is None:
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="OBSERVED_NULL_VALUE",
                            field_path=field_path,
                            message="Observed field must carry a non-null value.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
                if not field.evidence:
                    evidence_grounded = False
                    requires_review = True
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="UNSUPPORTED_OBSERVED_VALUE",
                            field_path=field_path,
                            message="Observed value is missing supporting evidence.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
            elif cls == FieldClassification.MISSING:
                if field.value is not None:
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="MISSING_WITH_VALUE",
                            field_path=field_path,
                            message="Field classified as 'missing' must have value=null.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
            elif cls == FieldClassification.DERIVED:
                if not field.transformation_rule:
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="DERIVED_WITHOUT_RULE",
                            field_path=field_path,
                            message="Derived field must declare a deterministic transformation_rule.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
            elif cls == FieldClassification.INFERRED:
                requires_review = True
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.WARNING,
                        code="INFERRED_REQUIRES_REVIEW",
                        field_path=field_path,
                        message="Inferred value requires human review before acceptance.",
                        draft_id=draft.draft_id,
                        document_id=draft.source_document_id,
                    )
                )
            elif cls == FieldClassification.AMBIGUOUS:
                requires_review = True
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.WARNING,
                        code="AMBIGUOUS_VALUE",
                        field_path=field_path,
                        message=f"Ambiguous/conflicting value requires manual resolution (alternatives={field.alternatives}).",
                        draft_id=draft.draft_id,
                        document_id=draft.source_document_id,
                    )
                )

            # Grounding verification against actual source document pages
            if source_doc is not None and field.evidence:
                any_page_contains_value = False
                for ev_idx, ev in enumerate(field.evidence):
                    if ev.page < 1 or ev.page > max(source_doc.page_count, 1):
                        evidence_grounded = False
                        requires_review = True
                        issues.append(
                            ValidationIssue(
                                severity=IssueSeverity.ERROR,
                                code="EVIDENCE_PAGE_OUT_OF_RANGE",
                                field_path=f"{field_path}/evidence/{ev_idx}",
                                message=f"Cited page {ev.page} is outside document page range 1..{source_doc.page_count}.",
                                draft_id=draft.draft_id,
                                document_id=draft.source_document_id,
                            )
                        )
                        continue

                    page_txt = _page_searchable_text(source_doc, ev.page)
                    if page_txt is None:
                        continue
                    norm_excerpt = _norm_ws(ev.excerpt)
                    if norm_excerpt and norm_excerpt not in page_txt:
                        evidence_grounded = False
                        requires_review = True
                        issues.append(
                            ValidationIssue(
                                severity=IssueSeverity.ERROR,
                                code="EVIDENCE_EXCERPT_NOT_FOUND",
                                field_path=f"{field_path}/evidence/{ev_idx}",
                                message=f"Evidence excerpt was not found on page {ev.page}.",
                                draft_id=draft.draft_id,
                                document_id=draft.source_document_id,
                            )
                        )
                    if _value_tokens_present(field.value, page_txt):
                        any_page_contains_value = True

                if (
                    cls == FieldClassification.OBSERVED
                    and field.value is not None
                    and field.review_status != ReviewStatus.MANUALLY_CORRECTED
                    and not any_page_contains_value
                ):
                    evidence_grounded = False
                    requires_review = True
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="UNSUPPORTED_VALUE_NOT_IN_SOURCE",
                            field_path=field_path,
                            message=(
                                f"Observed value '{field.value}' is not supported by text on cited page(s)."
                            ),
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )

        # Validate top-level fields
        check_field("/course_code", draft.course_code)
        check_field("/course_name", draft.course_name)
        check_field("/credits", draft.credits)
        check_field("/academic_context", draft.academic_context)

        if draft.credits.value is not None:
            if isinstance(draft.credits.value, bool) or not isinstance(
                draft.credits.value, (int, float)
            ):
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.ERROR,
                        code="INVALID_CREDITS_TYPE",
                        field_path="/credits",
                        message="Credits must be numeric when present.",
                        draft_id=draft.draft_id,
                        document_id=draft.source_document_id,
                    )
                )
            elif draft.credits.value < 0 or draft.credits.value > 60:
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.ERROR,
                        code="INVALID_CREDITS_RANGE",
                        field_path="/credits",
                        message=f"Credits value {draft.credits.value} is outside realistic bounds 0..60.",
                        draft_id=draft.draft_id,
                        document_id=draft.source_document_id,
                    )
                )

        valid_activities = {e.value for e in ActivityType}
        valid_rooms = {e.value for e in RoomTypeDraft}
        valid_dur_units = {e.value for e in DurationUnit}
        valid_freq_units = {e.value for e in FrequencyUnit}

        for idx, comp in enumerate(draft.components):
            prefix = f"/components/{idx}"
            for fname in (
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
                check_field(f"{prefix}/{fname}", getattr(comp, fname))

            if comp.activity_type.value is not None and comp.activity_type.value not in valid_activities:
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.ERROR,
                        code="INVALID_ACTIVITY_TYPE",
                        field_path=f"{prefix}/activity_type",
                        message=f"Unsupported activity_type '{comp.activity_type.value}'.",
                        draft_id=draft.draft_id,
                        document_id=draft.source_document_id,
                    )
                )
            if comp.room_type.value is not None and comp.room_type.value not in valid_rooms:
                issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.ERROR,
                        code="INVALID_ROOM_TYPE",
                        field_path=f"{prefix}/room_type",
                        message=f"Unsupported room_type '{comp.room_type.value}'.",
                        draft_id=draft.draft_id,
                        document_id=draft.source_document_id,
                    )
                )
            if comp.duration.value is not None:
                if comp.duration.unit not in valid_dur_units:
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="MISSING_OR_INVALID_DURATION_UNIT",
                            field_path=f"{prefix}/duration",
                            message=f"Duration value requires an explicit DurationUnit, got '{comp.duration.unit}'.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
                if isinstance(comp.duration.value, bool) or not isinstance(
                    comp.duration.value, (int, float)
                ) or comp.duration.value <= 0:
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="INVALID_DURATION_VALUE",
                            field_path=f"{prefix}/duration",
                            message="Duration value must be a positive number.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
            if comp.frequency.value is not None:
                if comp.frequency.unit not in valid_freq_units:
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="MISSING_OR_INVALID_FREQUENCY_UNIT",
                            field_path=f"{prefix}/frequency",
                            message=f"Frequency value requires an explicit FrequencyUnit, got '{comp.frequency.unit}'.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
                if isinstance(comp.frequency.value, bool) or not isinstance(
                    comp.frequency.value, (int, float)
                ) or comp.frequency.value <= 0:
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code="INVALID_FREQUENCY_VALUE",
                            field_path=f"{prefix}/frequency",
                            message="Frequency value must be a positive number.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )
            for count_name in ("section_count", "student_count"):
                cfield = getattr(comp, count_name)
                if cfield.value is not None and (
                    isinstance(cfield.value, bool)
                    or not isinstance(cfield.value, int)
                    or cfield.value < 1
                ):
                    issues.append(
                        ValidationIssue(
                            severity=IssueSeverity.ERROR,
                            code=f"INVALID_{count_name.upper()}",
                            field_path=f"{prefix}/{count_name}",
                            message=f"{count_name} must be an integer >= 1 when present.",
                            draft_id=draft.draft_id,
                            document_id=draft.source_document_id,
                        )
                    )

        has_errors = any(i.severity == IssueSeverity.ERROR for i in issues)
        has_warnings = any(i.severity == IssueSeverity.WARNING for i in issues)
        semantic_valid = not has_errors

        if not schema_valid or not semantic_valid:
            val_status = ValidationStatus.INVALID
            readiness = ReadinessStatus.NOT_READY
        elif has_warnings or requires_review:
            val_status = ValidationStatus.VALID_WITH_WARNINGS
            readiness = (
                ReadinessStatus.NOT_READY
                if draft.review_status
                not in (ReviewStatus.APPROVED, ReviewStatus.MANUALLY_CORRECTED)
                else ReadinessStatus.NEEDS_CONTEXT
            )
        else:
            val_status = ValidationStatus.VALID
            # A valid draft still needs explicit external scheduling context before CampusFlow export
            readiness = ReadinessStatus.NEEDS_CONTEXT

        if draft.review_status == ReviewStatus.REJECTED:
            readiness = ReadinessStatus.REJECTED

        return ValidationReport(
            draft_id=draft.draft_id,
            schema_valid=schema_valid,
            semantic_valid=semantic_valid,
            evidence_grounded=evidence_grounded,
            validation_status=val_status,
            readiness_status=readiness,
            requires_manual_review=requires_review or has_errors,
            issues=issues,
        )

    def validate_batch(
        self,
        drafts: list[CourseDraft],
        *,
        docs_by_id: dict[str, NormalizedDocument] | None = None,
    ) -> dict[str, ValidationReport]:
        """Validate each draft and detect cross-document duplicates and conflicts within a run."""
        reports: dict[str, ValidationReport] = {}
        by_code: dict[str, list[CourseDraft]] = defaultdict(list)

        for draft in drafts:
            doc = docs_by_id.get(draft.source_document_id) if docs_by_id else None
            reports[draft.draft_id] = self.validate(draft, source_doc=doc)
            if isinstance(draft.course_code.value, str) and draft.course_code.value.strip():
                by_code[draft.course_code.value.strip().upper()].append(draft)

        # Duplicate & conflicting course code detection within the same run/scenario
        for code, group in by_code.items():
            if len(group) <= 1:
                continue
            names = {
                str(d.course_name.value).strip()
                for d in group
                if d.course_name.value is not None
            }
            credits_set = {d.credits.value for d in group if d.credits.value is not None}
            has_conflict = len(names) > 1 or len(credits_set) > 1

            for d in group:
                rep = reports[d.draft_id]
                other_ids = [o.draft_id for o in group if o.draft_id != d.draft_id]
                rep.issues.append(
                    ValidationIssue(
                        severity=IssueSeverity.ERROR if has_conflict else IssueSeverity.WARNING,
                        code="CONFLICTING_DUPLICATE_COURSE" if has_conflict else "DUPLICATE_COURSE_CODE",
                        field_path="/course_code",
                        message=(
                            f"Duplicate course_code '{code}' detected across drafts {other_ids}"
                            + (" with conflicting metadata." if has_conflict else ".")
                        ),
                        draft_id=d.draft_id,
                        document_id=d.source_document_id,
                    )
                )
                rep.requires_manual_review = True
                if has_conflict:
                    rep.semantic_valid = False
                    rep.validation_status = ValidationStatus.INVALID
                    rep.readiness_status = ReadinessStatus.NOT_READY
                elif rep.validation_status == ValidationStatus.VALID:
                    rep.validation_status = ValidationStatus.VALID_WITH_WARNINGS

        return reports
