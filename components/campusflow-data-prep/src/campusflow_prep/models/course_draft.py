"""Versioned intermediate schema (CourseDraft) distinct from CampusFlow v1.0."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

COURSE_DRAFT_SCHEMA_VERSION = "course_draft/1.0"


class FieldClassification(StrEnum):
    """Epistemic classification of every scheduling-relevant field."""

    OBSERVED = "observed"
    DERIVED = "derived"
    INFERRED = "inferred"
    MISSING = "missing"
    AMBIGUOUS = "ambiguous"


class ActivityType(StrEnum):
    """Normalized teaching component activity type."""

    LECTURE = "lecture"
    EXERCISE = "exercise"
    SEMINAR = "seminar"
    LABORATORY = "laboratory"
    OTHER = "other"
    UNKNOWN = "unknown"


class RoomTypeDraft(StrEnum):
    """Room type captured in a draft (UNKNOWN allowed until resolved)."""

    BASIC = "BASIC"
    COMPUTER = "COMPUTER"
    CHEMISTRY = "CHEMISTRY"
    ELECTRO = "ELECTRO"
    UNKNOWN = "UNKNOWN"


class DurationUnit(StrEnum):
    """Explicit duration unit; conversions require documented policy."""

    MINUTES = "minutes"
    ACADEMIC_HOURS = "academic_hours"
    CLOCK_HOURS = "clock_hours"
    CAMPUSFLOW_BLOCKS = "campusflow_blocks"
    UNKNOWN = "unknown"


class FrequencyUnit(StrEnum):
    """Explicit teaching frequency unit."""

    PER_WEEK = "per_week"
    PER_SEMESTER = "per_semester"
    IRREGULAR = "irregular"
    UNKNOWN = "unknown"


class CoursePriority(StrEnum):
    """Group/programme-specific course priority."""

    P = "P"
    PV = "PV"
    V = "V"
    UNKNOWN = "unknown"


class ExtractionStatus(StrEnum):
    """Extraction lifecycle status."""

    EXTRACTED = "extracted"
    PARTIAL = "partial"
    NEEDS_OCR = "needs_ocr"
    MALFORMED = "malformed"
    FAILED = "failed"


class ReviewStatus(StrEnum):
    """Human review lifecycle status."""

    UNREVIEWED = "unreviewed"
    NEEDS_REVIEW = "needs_review"
    APPROVED = "approved"
    MANUALLY_CORRECTED = "manually_corrected"
    REJECTED = "rejected"


class ValidationStatus(StrEnum):
    """Deterministic validation outcome."""

    NOT_VALIDATED = "not_validated"
    VALID = "valid"
    VALID_WITH_WARNINGS = "valid_with_warnings"
    INVALID = "invalid"


class ReadinessStatus(StrEnum):
    """Integration readiness status (distinct from schema validity)."""

    NOT_READY = "not_ready"
    NEEDS_CONTEXT = "needs_context"
    READY_FOR_EXPORT = "ready_for_export"
    REJECTED = "rejected"


class EvidenceRef(BaseModel):
    """Source document provenance supporting an observed or ambiguous claim."""

    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1)
    filename: str = Field(min_length=1)
    sha256: str = Field(min_length=64, max_length=64)
    page: int = Field(ge=1)
    excerpt: str = Field(min_length=1, max_length=1000)
    table_index: int | None = Field(default=None, ge=0)


class FieldValue(BaseModel):
    """Evidence-backed, explicitly classified value for a scheduling field.

    Note: llm_confidence is explicitly uncalibrated model metadata, not probability.
    """

    model_config = ConfigDict(extra="forbid")

    value: Any = None
    classification: FieldClassification = FieldClassification.MISSING
    unit: str | None = None
    evidence: list[EvidenceRef] = Field(default_factory=list)
    transformation_rule: str | None = None
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED
    notes: str | None = None
    llm_confidence: float | None = Field(default=None, ge=0.0, le=1.0)
    alternatives: list[Any] = Field(default_factory=list)

    @classmethod
    def missing(cls, notes: str | None = None) -> FieldValue:
        return cls(value=None, classification=FieldClassification.MISSING, notes=notes)


class GroupPriorityDraft(BaseModel):
    """Programme- or group-specific P/PV/V priority (never universal)."""

    model_config = ConfigDict(extra="forbid")

    group_or_programme: str = Field(min_length=1)
    priority: CoursePriority = CoursePriority.UNKNOWN
    classification: FieldClassification = FieldClassification.MISSING
    evidence: list[EvidenceRef] = Field(default_factory=list)
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED


class TeachingComponentDraft(BaseModel):
    """One schedulable teaching component (lecture, exercise, lab, seminar, other)."""

    model_config = ConfigDict(extra="forbid")

    component_id: str = Field(min_length=1)
    activity_type: FieldValue = Field(default_factory=FieldValue.missing)
    teacher_refs: FieldValue = Field(default_factory=FieldValue.missing)
    room_type: FieldValue = Field(default_factory=FieldValue.missing)
    room_equipment_requirements: FieldValue = Field(default_factory=FieldValue.missing)
    frequency: FieldValue = Field(default_factory=FieldValue.missing)
    duration: FieldValue = Field(default_factory=FieldValue.missing)
    section_count: FieldValue = Field(default_factory=FieldValue.missing)
    student_count: FieldValue = Field(default_factory=FieldValue.missing)
    distinct_days: FieldValue = Field(default_factory=FieldValue.missing)
    weekly_contact_minutes: FieldValue = Field(default_factory=FieldValue.missing)


class ReviewAuditEntry(BaseModel):
    """Immutable audit log record for manual corrections and review actions."""

    model_config = ConfigDict(extra="forbid")

    timestamp_utc: str = Field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    reviewer: str = Field(min_length=1)
    action: Literal["edit", "approve", "reject", "flag_review"]
    field_path: str = Field(min_length=1)
    old_value: Any = None
    new_value: Any = None
    old_classification: str | None = None
    new_classification: str | None = None
    reason: str = Field(min_length=1)


class CourseDraft(BaseModel):
    """Versioned intermediate representation of an academic course and its components."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["course_draft/1.0"] = COURSE_DRAFT_SCHEMA_VERSION
    draft_id: str = Field(min_length=1)
    source_document_id: str = Field(min_length=1)
    source_filename: str = Field(min_length=1)
    source_sha256: str = Field(min_length=64, max_length=64)

    course_code: FieldValue = Field(default_factory=FieldValue.missing)
    course_name: FieldValue = Field(default_factory=FieldValue.missing)
    credits: FieldValue = Field(default_factory=FieldValue.missing)
    academic_context: FieldValue = Field(default_factory=FieldValue.missing)
    priorities: list[GroupPriorityDraft] = Field(default_factory=list)
    components: list[TeachingComponentDraft] = Field(default_factory=list)

    extraction_status: ExtractionStatus = ExtractionStatus.EXTRACTED
    review_status: ReviewStatus = ReviewStatus.UNREVIEWED
    validation_status: ValidationStatus = ValidationStatus.NOT_VALIDATED
    readiness_status: ReadinessStatus = ReadinessStatus.NOT_READY

    prompt_version: str | None = None
    model_id: str | None = None
    warnings: list[str] = Field(default_factory=list)
    audit_trail: list[ReviewAuditEntry] = Field(default_factory=list)


class DocumentExtractionBundle(BaseModel):
    """Collection of CourseDrafts extracted from a single document (supports multi-course PDFs)."""

    model_config = ConfigDict(extra="forbid")

    schema_version: Literal["course_draft/1.0"] = COURSE_DRAFT_SCHEMA_VERSION
    source_document_id: str
    source_filename: str
    source_sha256: str
    extraction_status: ExtractionStatus
    status_reason: str | None = None
    courses: list[CourseDraft] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
