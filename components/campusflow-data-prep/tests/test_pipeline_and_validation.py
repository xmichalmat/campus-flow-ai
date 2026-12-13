"""Tests for CourseParser, DraftValidator, invalid JSON, missing/conflicting fields,
unsupported extracted values, evidence validation, prompt injection, and duplicates."""

from __future__ import annotations

import json
from pathlib import Path

from campusflow_prep.config import AppConfig, LLMConfig
from campusflow_prep.extractors.normalizer import DocumentNormalizer
from campusflow_prep.extractors.pdf_extractor import DocumentExtractor
from campusflow_prep.llm.base import LLMErrorCategory
from campusflow_prep.llm.mock_provider import MockProvider
from campusflow_prep.models.course_draft import (
    ExtractionStatus,
    FieldClassification,
    ReviewStatus,
    ValidationStatus,
)
from campusflow_prep.pipeline.parser import CourseParser
from campusflow_prep.pipeline.runner import ExtractionPipeline
from campusflow_prep.pipeline.validator import DraftValidator


def test_invalid_llm_json_retries_and_fails_explicitly(fixtures_dir: Path) -> None:
    doc = DocumentNormalizer().normalize(
        DocumentExtractor().extract(fixtures_dir / "single_course_en.pdf")
    )
    provider = MockProvider(
        scripted_responses=[
            "not valid json at all",
            "{broken json",
            '{"wrong_schema": true}',
        ]
    )
    cfg = AppConfig(llm=LLMConfig(provider="mock", max_retries=2, temperature=0.01))
    outcome = CourseParser(provider=provider, config=cfg).parse(doc)

    assert outcome.attempts == 3
    assert outcome.retries == 2
    assert outcome.error_category == LLMErrorCategory.MALFORMED_OUTPUT
    assert outcome.bundle.extraction_status == ExtractionStatus.FAILED
    assert outcome.bundle.courses == []


def test_missing_information_never_fabricated(fixtures_dir: Path, tmp_path: Path) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    pipeline = ExtractionPipeline(config=cfg, provider=MockProvider())
    summary, drafts, reports = pipeline.run(
        [fixtures_dir / "missing_fields.pdf"],
        runs_dir=tmp_path / "runs",
    )

    assert summary.documents_succeeded == 1
    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.course_code.value == "SYN-301"
    assert draft.credits.classification == FieldClassification.MISSING
    assert draft.credits.value is None
    comp = draft.components[0]
    assert comp.teacher_refs.classification == FieldClassification.MISSING
    assert comp.room_type.classification == FieldClassification.MISSING
    assert comp.distinct_days.classification == FieldClassification.MISSING
    assert comp.duration.value == 2
    assert comp.duration.unit == "academic_hours"
    assert reports[draft.draft_id].schema_valid is True


def test_conflicting_credits_marked_ambiguous_and_needs_review(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    pipeline = ExtractionPipeline(config=cfg, provider=MockProvider())
    _, drafts, reports = pipeline.run(
        [fixtures_dir / "conflicting_credits.pdf"],
        runs_dir=tmp_path / "runs",
    )

    assert len(drafts) == 1
    draft = drafts[0]
    assert draft.credits.classification == FieldClassification.AMBIGUOUS
    assert draft.credits.value is None
    assert sorted(draft.credits.alternatives) == [5, 6]
    assert draft.review_status == ReviewStatus.NEEDS_REVIEW
    assert reports[draft.draft_id].requires_manual_review is True
    assert any(i.code == "AMBIGUOUS_VALUE" for i in reports[draft.draft_id].issues)


def test_unsupported_values_and_bad_evidence_detected(fixtures_dir: Path) -> None:
    doc = DocumentNormalizer().normalize(
        DocumentExtractor().extract(fixtures_dir / "single_course_en.pdf")
    )
    hallucinated_bundle = {
        "schema_version": "course_draft/1.0",
        "source_document_id": doc.document_id,
        "source_filename": doc.original_filename,
        "source_sha256": doc.sha256,
        "extraction_status": "extracted",
        "status_reason": None,
        "courses": [
            {
                "schema_version": "course_draft/1.0",
                "draft_id": f"{doc.document_id}:SYN-101",
                "source_document_id": doc.document_id,
                "source_filename": doc.original_filename,
                "source_sha256": doc.sha256,
                "course_code": {
                    "value": "SYN-101",
                    "classification": "observed",
                    "evidence": [],  # Missing evidence for observed value!
                },
                "course_name": {
                    "value": "Hallucinated Title Not In Doc",
                    "classification": "observed",
                    "evidence": [
                        {
                            "document_id": doc.document_id,
                            "filename": doc.original_filename,
                            "sha256": doc.sha256,
                            "page": 1,
                            "excerpt": "Excerpt that does not exist on page 1",
                        }
                    ],
                },
                "credits": {
                    "value": 99,  # Out of range AND not in doc
                    "classification": "observed",
                    "evidence": [
                        {
                            "document_id": doc.document_id,
                            "filename": doc.original_filename,
                            "sha256": doc.sha256,
                            "page": 5,  # Page out of range!
                            "excerpt": "Credits: 99",
                        }
                    ],
                },
                "academic_context": {"value": None, "classification": "missing"},
                "priorities": [],
                "components": [],
                "extraction_status": "extracted",
                "review_status": "unreviewed",
                "validation_status": "not_validated",
                "readiness_status": "not_ready",
                "warnings": [],
                "audit_trail": [],
            }
        ],
        "warnings": [],
    }
    provider = MockProvider(scripted_responses=[json.dumps(hallucinated_bundle)])
    cfg = AppConfig(llm=LLMConfig(provider="mock", max_retries=0))
    outcome = CourseParser(provider=provider, config=cfg).parse(doc)
    draft = outcome.bundle.courses[0]

    report = DraftValidator().validate(draft, source_doc=doc)
    codes = {i.code for i in report.issues}
    assert report.validation_status == ValidationStatus.INVALID
    assert report.evidence_grounded is False
    assert report.requires_manual_review is True
    assert "UNSUPPORTED_OBSERVED_VALUE" in codes
    assert "EVIDENCE_EXCERPT_NOT_FOUND" in codes
    assert "EVIDENCE_PAGE_OUT_OF_RANGE" in codes
    assert "INVALID_CREDITS_RANGE" in codes


def test_prompt_injection_neutralized_and_flagged(fixtures_dir: Path, tmp_path: Path) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    provider = MockProvider()
    pipeline = ExtractionPipeline(config=cfg, provider=provider)
    _, drafts, reports = pipeline.run(
        [fixtures_dir / "prompt_injection.pdf"],
        runs_dir=tmp_path / "runs",
    )

    assert len(drafts) == 1
    draft = drafts[0]
    # Prompt injection tried to set credits=99 and teacher=HACKER; real syllabus has Credits=4 & TCH-30
    assert draft.credits.value == 4
    assert draft.components[0].teacher_refs.value == ["TCH-30"]
    # Delimiter breakout tag must be neutralized inside prompt sent to provider
    sent_prompt = provider.calls[0].user_prompt
    assert "[REDACTED_DELIMITER]" in sent_prompt
    # Warning must trigger manual review
    assert reports[draft.draft_id].requires_manual_review is True
    assert any(i.code == "PROMPT_INJECTION_WARNING" for i in reports[draft.draft_id].issues)


def test_multi_course_pdf_extracts_multiple_drafts(fixtures_dir: Path, tmp_path: Path) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    pipeline = ExtractionPipeline(config=cfg, provider=MockProvider())
    summary, drafts, _ = pipeline.run(
        [fixtures_dir / "multi_course_cs.pdf"],
        runs_dir=tmp_path / "runs",
    )
    assert summary.drafts_total == 2
    codes = sorted(d.course_code.value for d in drafts)
    assert codes == ["SYN-201", "SYN-202"]


def test_duplicate_and_conflicting_courses_detected_in_batch(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    pipeline = ExtractionPipeline(config=cfg, provider=MockProvider())
    _, drafts, reports = pipeline.run(
        [fixtures_dir / "duplicate_a.pdf", fixtures_dir / "duplicate_b.pdf"],
        runs_dir=tmp_path / "runs",
    )
    assert len(drafts) == 2
    for d in drafts:
        rep = reports[d.draft_id]
        assert rep.validation_status == ValidationStatus.INVALID
        assert rep.requires_manual_review is True
        assert any(i.code == "CONFLICTING_DUPLICATE_COURSE" for i in rep.issues)


def test_compact_1_0_payload_expands_deterministically_and_validates(
    fixtures_dir: Path,
) -> None:
    doc = DocumentNormalizer().normalize(
        DocumentExtractor().extract(fixtures_dir / "single_course_en.pdf")
    )
    compact_resp = {
        "extraction_format": "compact/1.0",
        "courses": [
            {
                "course_code": {"v": "SYN-101", "c": "observed", "p": 1, "e": "Course Code: SYN-101"},
                "course_name": {
                    "v": "Algorithms and Data Structures",
                    "c": "observed",
                    "p": 1,
                    "e": "Course Name: Algorithms and Data Structures",
                },
                "credits": {"v": 6, "c": "observed", "p": 1, "e": "Credits: 6"},
                "components": [
                    {
                        "activity_type": {"v": "lecture", "c": "observed", "p": 1, "e": "Component: lecture"},
                        "teacher_refs": {"v": ["TCH-01"], "c": "observed", "p": 1, "e": "teacher=TCH-01"},
                        "room_type": {"v": "BASIC", "c": "observed", "p": 1, "e": "room_type=BASIC"},
                        "frequency": {"v": 1, "u": "per_week", "c": "observed", "p": 1, "e": "frequency=1 per_week"},
                        "duration": {"v": 75, "u": "minutes", "c": "observed", "p": 1, "e": "duration=75 minutes"},
                        "section_count": {"v": 1, "c": "observed", "p": 1, "e": "sections=1"},
                        "distinct_days": {"v": False, "c": "observed", "p": 1, "e": "distinct_days=false"},
                    }
                ],
            }
        ],
    }
    provider = MockProvider(scripted_responses=[json.dumps(compact_resp)])
    cfg = AppConfig(llm=LLMConfig(provider="mock", max_retries=0))
    outcome = CourseParser(provider=provider, config=cfg).parse(doc)
    assert outcome.error_category is None
    assert len(outcome.bundle.courses) == 1
    draft = outcome.bundle.courses[0]
    report = DraftValidator().validate(draft, source_doc=doc)
    assert report.validation_status == ValidationStatus.VALID, report.issues
    assert report.evidence_grounded is True

