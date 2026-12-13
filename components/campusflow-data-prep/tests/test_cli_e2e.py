"""Offline end-to-end CLI tests covering all campusflow-prep commands."""

from __future__ import annotations

import json
from pathlib import Path

from campusflow_prep.cli import main


def test_cli_full_offline_workflow(
    fixtures_dir: Path, tmp_path: Path, capsys
) -> None:
    runs_dir = tmp_path / "runs"

    # 1. doctor
    assert main(["doctor"]) == 0
    doc_out = json.loads(capsys.readouterr().out)
    assert doc_out["default_temperature_0_01"] is True
    assert doc_out["paid_api_disabled"] is True

    # 2. inspect (valid PDF and scanned PDF)
    assert main(["inspect", str(fixtures_dir / "single_course_en.pdf")]) == 0
    ins_ok = json.loads(capsys.readouterr().out)
    assert ins_ok["status"] == "ok"

    assert main(["inspect", str(fixtures_dir / "scanned_image_only.pdf")]) == 1
    ins_scan = json.loads(capsys.readouterr().out)
    assert ins_scan["status"] == "needs_ocr"

    # 3. parse single PDF
    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "parse",
                str(fixtures_dir / "single_course_en.pdf"),
                "--provider",
                "mock",
                "--run-id",
                "cli_run_single",
            ]
        )
        == 0
    )
    parse_out = json.loads(capsys.readouterr().out)
    assert parse_out["run_id"] == "cli_run_single"
    assert parse_out["model_id"] == "mock-deterministic-v1"
    assert parse_out["requested_temperature"] == 0.01

    # 4. list runs & list drafts
    assert main(["--runs-dir", str(runs_dir), "list"]) == 0
    list_runs = json.loads(capsys.readouterr().out)
    assert "cli_run_single" in list_runs["runs"]

    assert main(["--runs-dir", str(runs_dir), "list", "--run-id", "cli_run_single"]) == 0
    list_drafts = json.loads(capsys.readouterr().out)
    assert len(list_drafts["drafts"]) == 1
    draft_id = list_drafts["drafts"][0]["draft_id"]

    # 5. validate
    assert main(["--runs-dir", str(runs_dir), "validate", "--run-id", "cli_run_single"]) == 0
    val_out = json.loads(capsys.readouterr().out)
    assert val_out["valid"] == 1

    # 6. review & apply-review
    assert main(["--runs-dir", str(runs_dir), "review", "--run-id", "cli_run_single"]) == 0
    rev_out = json.loads(capsys.readouterr().out)
    assert len(rev_out["pending_reviews"]) == 1

    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "apply-review",
                "--run-id",
                "cli_run_single",
                "--draft-id",
                draft_id,
                "--reviewer",
                "tester",
                "--reason",
                "Verified against synthetic fixture",
                "--decision",
                "approve",
            ]
        )
        == 0
    )
    app_out = json.loads(capsys.readouterr().out)
    assert app_out["review_status"] == "approved"

    # 7. export (missing context rejected with exit code 1; valid context accepted with exit code 0)
    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "export",
                "--run-id",
                "cli_run_single",
                "--output",
                str(tmp_path / "export_fail"),
            ]
        )
        == 1
    )
    exp_fail = json.loads(capsys.readouterr().out)
    assert exp_fail["status"] == "REJECTED"

    export_ok_dir = tmp_path / "export_ok"
    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "export",
                "--run-id",
                "cli_run_single",
                "--context",
                str(fixtures_dir / "external_context_valid.json"),
                "--output",
                str(export_ok_dir),
            ]
        )
        == 0
    )
    exp_ok = json.loads(capsys.readouterr().out)
    assert exp_ok["status"] == "ACCEPTED"
    assert (export_ok_dir / "catalog_manifest.json").exists()

    # 8. batch with mixed good + scanned + malformed documents records failures explicitly
    rc_batch = main(
        [
            "--runs-dir",
            str(runs_dir),
            "batch",
            str(fixtures_dir / "single_course_en.pdf"),
            str(fixtures_dir / "scanned_image_only.pdf"),
            str(fixtures_dir / "malformed_corrupt.pdf"),
            "--provider",
            "mock",
            "--run-id",
            "cli_run_batch",
        ]
    )
    assert rc_batch == 1
    batch_out = json.loads(capsys.readouterr().out)
    assert batch_out["documents_succeeded"] == 1
    assert batch_out["documents_needs_ocr"] == 1
    assert batch_out["documents_malformed"] == 1

    # 9. benchmark extract + evaluate
    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "benchmark",
                "extract",
                str(fixtures_dir / "single_course_en.pdf"),
                "--provider",
                "mock",
                "--run-id",
                "cli_bench_01",
            ]
        )
        == 0
    )
    b_ext = json.loads(capsys.readouterr().out)
    assert b_ext["frozen"] is True

    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "benchmark",
                "evaluate",
                "--run-id",
                "cli_bench_01",
                "--expected",
                str(fixtures_dir / "synthetic_expected.json"),
            ]
        )
        == 0
    )
    b_eval = json.loads(capsys.readouterr().out)
    assert b_eval["component_precision"] == 1.0
    assert b_eval["component_recall"] == 1.0

    # 10. security exit code 2 when pointing parse at ground_truth path
    gt_file = tmp_path / "ground_truth" / "expected.json"
    gt_file.parent.mkdir(parents=True)
    gt_file.write_text("{}", encoding="utf-8")
    assert main(["--runs-dir", str(runs_dir), "parse", str(gt_file), "--provider", "mock"]) == 2
