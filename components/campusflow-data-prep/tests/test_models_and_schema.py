"""Tests for CourseDraft models, formal JSON Schemas, and secret redaction."""

from __future__ import annotations

import json
from pathlib import Path

from jsonschema import Draft202012Validator

from campusflow_prep.models.course_draft import (
    COURSE_DRAFT_SCHEMA_VERSION,
    CourseDraft,
    CoursePriority,
    EvidenceRef,
    FieldClassification,
    FieldValue,
    GroupPriorityDraft,
    TeachingComponentDraft,
)
from campusflow_prep.models.schema_export import (
    build_bundle_json_schema,
    build_course_draft_json_schema,
)
from campusflow_prep.security import redact_secrets


def test_formal_json_schemas_exist_and_match_models() -> None:
    draft_schema_path = Path("schemas/course_draft_v1.schema.json")
    bundle_schema_path = Path("schemas/document_extraction_bundle_v1.schema.json")
    assert draft_schema_path.exists()
    assert bundle_schema_path.exists()

    on_disk_draft = json.loads(draft_schema_path.read_text(encoding="utf-8"))
    on_disk_bundle = json.loads(bundle_schema_path.read_text(encoding="utf-8"))

    assert on_disk_draft == build_course_draft_json_schema()
    assert on_disk_bundle == build_bundle_json_schema()
    assert on_disk_draft["x-schema-version"] == COURSE_DRAFT_SCHEMA_VERSION
    Draft202012Validator.check_schema(on_disk_draft)
    Draft202012Validator.check_schema(on_disk_bundle)


def test_course_draft_epistemic_classifications_and_priorities() -> None:
    ev = EvidenceRef(
        document_id="doc_abc123",
        filename="sample.pdf",
        sha256="a" * 64,
        page=1,
        excerpt="Course Code: SYN-101",
    )
    draft = CourseDraft(
        draft_id="doc_abc123:SYN-101",
        source_document_id="doc_abc123",
        source_filename="sample.pdf",
        source_sha256="a" * 64,
        course_code=FieldValue(
            value="SYN-101",
            classification=FieldClassification.OBSERVED,
            evidence=[ev],
        ),
        course_name=FieldValue(
            value="Algorithms",
            classification=FieldClassification.OBSERVED,
            evidence=[ev],
        ),
        credits=FieldValue.missing("Not listed in document"),
        priorities=[
            GroupPriorityDraft(
                group_or_programme="CS-BSc",
                priority=CoursePriority.P,
                classification=FieldClassification.OBSERVED,
                evidence=[ev],
            ),
            GroupPriorityDraft(
                group_or_programme="MATH-BSc",
                priority=CoursePriority.PV,
                classification=FieldClassification.OBSERVED,
                evidence=[ev],
            ),
        ],
        components=[
            TeachingComponentDraft(
                component_id="comp-1",
                activity_type=FieldValue(
                    value="lecture",
                    classification=FieldClassification.OBSERVED,
                    evidence=[ev],
                ),
                duration=FieldValue(
                    value=75,
                    unit="minutes",
                    classification=FieldClassification.OBSERVED,
                    evidence=[ev],
                ),
                weekly_contact_minutes=FieldValue(
                    value=75,
                    unit="minutes",
                    classification=FieldClassification.DERIVED,
                    transformation_rule="1 per_week * 75 minutes",
                ),
            )
        ],
    )
    validator = Draft202012Validator(build_course_draft_json_schema())
    errors = list(validator.iter_errors(draft.model_dump(mode="json")))
    assert errors == []
    assert len(draft.priorities) == 2
    assert draft.credits.classification == FieldClassification.MISSING
    assert draft.credits.value is None


def test_secret_redaction() -> None:
    raw = {
        "api_key": "sk-super-secret",
        "auth_token": "tok-secret-1",
        "nested": {
            "authorization": "Bearer abc123.xyz",
            "safe": "ok",
            "prompt_tokens": 120,
            "completion_tokens": 45,
            "total_tokens": 165,
            "max_output_tokens": 4096,
        },
        "note": "Header Bearer secret_token_999 leaked",
    }
    redacted = redact_secrets(raw)
    assert redacted["api_key"] == "[REDACTED]"
    assert redacted["auth_token"] == "[REDACTED]"
    assert redacted["nested"]["authorization"] == "[REDACTED]"
    assert redacted["nested"]["safe"] == "ok"
    assert redacted["nested"]["prompt_tokens"] == 120
    assert redacted["nested"]["completion_tokens"] == 45
    assert redacted["nested"]["total_tokens"] == 165
    assert redacted["nested"]["max_output_tokens"] == 4096
    assert "secret_token_999" not in redacted["note"]
