"""Deterministic validation report models."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field

from campusflow_prep.models.course_draft import ReadinessStatus, ValidationStatus


class IssueSeverity(StrEnum):
    """Severity of a deterministic validation issue."""

    ERROR = "ERROR"
    WARNING = "WARNING"
    INFO = "INFO"


class ValidationIssue(BaseModel):
    """Structured diagnostic issue produced by deterministic validators."""

    model_config = ConfigDict(extra="forbid")

    severity: IssueSeverity
    code: str = Field(min_length=1)
    field_path: str = Field(min_length=1)
    message: str = Field(min_length=1)
    draft_id: str | None = None
    document_id: str | None = None


class ValidationReport(BaseModel):
    """Deterministic validation result for a CourseDraft or batch."""

    model_config = ConfigDict(extra="forbid")

    draft_id: str
    schema_valid: bool
    semantic_valid: bool
    evidence_grounded: bool
    validation_status: ValidationStatus
    readiness_status: ReadinessStatus
    requires_manual_review: bool
    issues: list[ValidationIssue] = Field(default_factory=list)
