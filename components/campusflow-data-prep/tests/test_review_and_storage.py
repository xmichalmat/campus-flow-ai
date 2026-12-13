"""Tests for audited manual corrections and immutability of frozen raw predictions."""

from __future__ import annotations

from pathlib import Path

from campusflow_prep.config import AppConfig, LLMConfig
from campusflow_prep.llm.mock_provider import MockProvider
from campusflow_prep.models.course_draft import FieldClassification, ReviewStatus
from campusflow_prep.pipeline.runner import ExtractionPipeline
from campusflow_prep.review.service import ReviewService
from campusflow_prep.storage.repository import CourseRepository


def test_manual_correction_keeps_audit_trail_and_preserves_frozen_prediction(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    runs_dir = tmp_path / "runs"
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    pipeline = ExtractionPipeline(config=cfg, provider=MockProvider())
    summary, drafts, _ = pipeline.run(
        [fixtures_dir / "conflicting_credits.pdf"],
        run_id="review_run_01",
        runs_dir=runs_dir,
    )

    repo = CourseRepository(runs_dir, summary.run_id)
    raw_before = repo.load_frozen_predictions()
    assert raw_before[0]["bundle"]["courses"][0]["credits"]["classification"] == "ambiguous"

    service = ReviewService(repo)
    pending = service.list_pending_reviews()
    assert len(pending) == 1
    draft_id = drafts[0].draft_id

    updated_draft, val_report = service.apply_correction(
        draft_id,
        reviewer="alice.reviewer",
        reason="Confirmed 5 ECTS with department syllabus office.",
        edits=[
            {
                "field_path": "credits",
                "value": 5,
                "classification": FieldClassification.OBSERVED.value,
            }
        ],
        decision="approve",
    )

    assert updated_draft.credits.value == 5
    assert updated_draft.credits.classification == FieldClassification.OBSERVED
    assert updated_draft.review_status == ReviewStatus.APPROVED
    assert len(updated_draft.audit_trail) == 2
    assert updated_draft.audit_trail[0].reviewer == "alice.reviewer"
    assert updated_draft.audit_trail[0].old_value is None
    assert updated_draft.audit_trail[0].new_value == 5
    assert val_report.schema_valid is True

    # Frozen raw predictions must remain completely untouched
    raw_after = repo.load_frozen_predictions()
    assert raw_after == raw_before
