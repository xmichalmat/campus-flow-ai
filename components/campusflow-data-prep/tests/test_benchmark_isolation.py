"""Tests for programmatic ground-truth isolation, path traversal & symlink guards,
scenario isolation, unique run_id namespaces, and post-freeze benchmark evaluation."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

import pytest

from campusflow_prep.benchmark.evaluator import BenchmarkEvaluator
from campusflow_prep.benchmark.isolation import (
    BenchmarkIsolationGuard,
    ScenarioIsolationError,
)
from campusflow_prep.benchmark.runner import BenchmarkRunner
from campusflow_prep.config import AppConfig, LLMConfig
from campusflow_prep.llm.mock_provider import MockProvider
from campusflow_prep.security import GroundTruthLeakageError, PathTraversalError
from campusflow_prep.storage.repository import CourseRepository


def test_ground_truth_paths_rejected_programmatically(tmp_path: Path) -> None:
    gt_dir = tmp_path / "scenarios" / "small" / "s1" / "ground_truth"
    gt_dir.mkdir(parents=True)
    expected = gt_dir / "expected.json"
    expected.write_text("{}", encoding="utf-8")
    sneaky_pdf = gt_dir / "fake.pdf"
    sneaky_pdf.write_bytes(b"%PDF-1.4")

    guard = BenchmarkIsolationGuard()
    with pytest.raises(GroundTruthLeakageError):
        guard.collect_authorized_pdfs([expected])
    with pytest.raises(GroundTruthLeakageError):
        guard.collect_authorized_pdfs([sneaky_pdf])
    with pytest.raises(GroundTruthLeakageError):
        guard.collect_authorized_pdfs([gt_dir])

    # Even outside a ground_truth dir, expected.json / source_mapping.json are forbidden
    mapping = tmp_path / "source_mapping.json"
    mapping.write_text("{}", encoding="utf-8")
    with pytest.raises(GroundTruthLeakageError):
        guard.collect_authorized_pdfs([mapping])


def test_path_traversal_and_symlink_escapes_rejected(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    allowed = tmp_path / "allowed"
    outside = tmp_path / "outside"
    gt_dir = tmp_path / "ground_truth"
    allowed.mkdir()
    outside.mkdir()
    gt_dir.mkdir()

    legit_pdf = allowed / "legit.pdf"
    shutil.copy2(fixtures_dir / "single_course_en.pdf", legit_pdf)

    outside_pdf = outside / "secret.pdf"
    shutil.copy2(fixtures_dir / "single_course_en.pdf", outside_pdf)

    gt_pdf = gt_dir / "leak.pdf"
    shutil.copy2(fixtures_dir / "single_course_en.pdf", gt_pdf)

    # 1. Parent traversal '..' rejected
    guard = BenchmarkIsolationGuard(allowed_root=allowed)
    with pytest.raises(PathTraversalError):
        guard.validate_input_file(allowed / ".." / "outside" / "secret.pdf")

    # 2. Symlink inside allowed_root escaping to outside directory rejected
    escape_link = allowed / "escape.pdf"
    os.symlink(outside_pdf, escape_link)
    with pytest.raises(PathTraversalError):
        guard.validate_input_file(escape_link)

    # 3. Symlink inside allowed_root pointing into ground_truth rejected
    gt_link = allowed / "to_gt.pdf"
    os.symlink(gt_pdf, gt_link)
    with pytest.raises((PathTraversalError, GroundTruthLeakageError)):
        guard.validate_input_file(gt_link)

    # 4. Legit PDF inside allowed_root accepted
    assert guard.validate_input_file(legit_pdf) == legit_pdf.resolve()


def test_scenario_isolation_blocks_mixed_scenarios(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    s1_in = tmp_path / "scenarios" / "small" / "seed-42-matched" / "input"
    s2_in = tmp_path / "scenarios" / "small" / "seed-43" / "input"
    s1_in.mkdir(parents=True)
    s2_in.mkdir(parents=True)

    f1 = s1_in / "a.pdf"
    f2 = s2_in / "b.pdf"
    shutil.copy2(fixtures_dir / "single_course_en.pdf", f1)
    shutil.copy2(fixtures_dir / "missing_fields.pdf", f2)

    guard = BenchmarkIsolationGuard()
    with pytest.raises(ScenarioIsolationError):
        guard.collect_authorized_pdfs([f1, f2])

    # Single scenario passes cleanly
    assert guard.collect_authorized_pdfs([s1_in]) == [f1.resolve()]


def test_two_phase_benchmark_freeze_before_evaluate(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    runs_dir = tmp_path / "runs"
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    provider = MockProvider()
    runner = BenchmarkRunner(config=cfg, provider=provider)

    # Phase A: Extraction ONLY (no ground truth passed or visible to provider)
    summary = runner.run_extraction_only(
        [fixtures_dir / "single_course_en.pdf"],
        allowed_input_root=fixtures_dir,
        run_id="stage0_demo_run",
        runs_dir=runs_dir,
        scenario_name="synthetic_stage0",
    )
    assert summary.frozen is True
    assert summary.documents_succeeded == 1
    assert "expected.json" not in provider.calls[0].user_prompt
    assert "source_mapping.json" not in provider.calls[0].user_prompt

    # Refuses to overwrite existing run_id
    with pytest.raises(FileExistsError):
        runner.run_extraction_only(
            [fixtures_dir / "single_course_en.pdf"],
            allowed_input_root=fixtures_dir,
            run_id="stage0_demo_run",
            runs_dir=runs_dir,
        )

    # Phase B: Post-freeze deterministic evaluation
    eval_report = runner.evaluate_frozen_run(
        run_id="stage0_demo_run",
        expected_json_path=fixtures_dir / "synthetic_expected.json",
        runs_dir=runs_dir,
    )
    assert eval_report.documents_evaluated == 1
    assert eval_report.matched_components == 2
    assert eval_report.component_precision == 1.0
    assert eval_report.component_recall == 1.0
    assert eval_report.field_exact_match["credits"]["accuracy"] == 1.0
    assert eval_report.field_exact_match["weekly_contact_minutes"]["accuracy"] == 1.0
    assert eval_report.promotion_gate_blocked is False


def test_evaluator_refuses_unfrozen_run(tmp_path: Path, fixtures_dir: Path) -> None:
    repo = CourseRepository(tmp_path / "runs", "unfrozen_run")
    repo.initialize(metadata={"provider": "mock"})
    with pytest.raises(RuntimeError, match="not frozen"):
        BenchmarkEvaluator().evaluate_run(repo, fixtures_dir / "synthetic_expected.json")


def test_evaluator_blocks_promotion_on_invented_critical_fact(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    # Expected JSON declares teacher_code=null (missing), but MockProvider extracts TCH-01 -> invented!
    modified_expected = json.loads(
        (fixtures_dir / "synthetic_expected.json").read_text(encoding="utf-8")
    )
    modified_expected["documents"][0]["components"][0]["teacher_code"] = None
    exp_file = tmp_path / "expected_missing_teacher.json"
    exp_file.write_text(json.dumps(modified_expected), encoding="utf-8")

    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    runner = BenchmarkRunner(config=cfg, provider=MockProvider())
    summary = runner.run_extraction_only(
        [fixtures_dir / "single_course_en.pdf"],
        runs_dir=tmp_path / "runs",
    )
    report = runner.evaluate_frozen_run(
        run_id=summary.run_id,
        expected_json_path=exp_file,
        runs_dir=tmp_path / "runs",
    )
    assert report.invented_critical_facts_count >= 1
    assert report.promotion_gate_blocked is True


def test_evaluator_handles_nested_expected_courses_with_relative_file_path(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    nested_expected = [
        {
            "file": "input/single_course_en.pdf",
            "layout": "en_sheet",
            "expected_courses": [
                {
                    "code": "SYN-101",
                    "name": "Algorithms and Data Structures",
                    "credits": 6,
                    "components": [
                        {
                            "activity_type": "lecture",
                            "teacher_code": "TCH-01",
                            "room_type": "BASIC",
                            "blocks_per_section": 1,
                            "duration_minutes": 75,
                            "section_count": 1,
                            "distinct_days": False,
                            "weekly_contact_minutes": 75,
                        },
                        {
                            "activity_type": "exercise",
                            "teacher_code": "TCH-02",
                            "room_type": "COMPUTER",
                            "blocks_per_section": 2,
                            "duration_minutes": 75,
                            "section_count": 2,
                            "distinct_days": True,
                            "weekly_contact_minutes": 150,
                        },
                    ],
                }
            ],
        }
    ]
    exp_file = tmp_path / "nested_expected.json"
    exp_file.write_text(json.dumps(nested_expected), encoding="utf-8")

    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    runner = BenchmarkRunner(config=cfg, provider=MockProvider())
    summary = runner.run_extraction_only(
        [fixtures_dir / "single_course_en.pdf"],
        runs_dir=tmp_path / "runs",
    )
    report = runner.evaluate_frozen_run(
        run_id=summary.run_id,
        expected_json_path=exp_file,
        runs_dir=tmp_path / "runs",
    )
    assert report.matched_components == 2
    assert report.component_precision == 1.0
    assert report.component_recall == 1.0
    assert report.token_usage_totals["total_tokens"] > 0

