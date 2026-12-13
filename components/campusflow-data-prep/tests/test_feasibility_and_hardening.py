"""Offline tests for independent feasibility checking (H01-H11), Mode A/B demo hardening,
stable correction verification, stale ZIP protection, and subprocess CLI invocation."""

from __future__ import annotations

import importlib.util
import json
import shutil
import sys
from pathlib import Path

from campusflow_prep.cli import main
from campusflow_prep.feasibility.checker import ScheduleAssignment, validate_schedule
from campusflow_prep.feasibility.solver import FeasibilityStatus, check_feasibility


def _load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, str(path))
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _build_valid_supp_dir(base: Path, fixtures_dir: Path) -> Path:
    mod = _load_module(Path(__file__).parent / "test_supplementary_and_demo.py", "_supp_helper")
    return mod._build_valid_supp_dir(base, fixtures_dir)


def test_feasibility_check_feasible_and_independent_h01_h11_mutations(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    inp = _build_valid_supp_dir(tmp_path / "demo_in", fixtures_dir)
    out = tmp_path / "demo_out"
    runs_dir = tmp_path / "runs"

    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "demo",
                "--input",
                str(inp),
                "--output",
                str(out),
                "--provider",
                "mock",
                "--run-id",
                "feas_run_01",
            ]
        )
        == 0
    )
    zip_path = out / "campusflow_dataset_v1.zip"
    res = check_feasibility(zip_path, timeout_seconds=5.0, prefer_ortools=False)
    assert res.status == FeasibilityStatus.FEASIBLE
    assert res.schedule_verified_by_independent_checker is True
    assert res.hard_violation_count == 0
    assert len(res.assignments) == 5

    # Mutation 1: room/teacher conflict (assign two events to same day/period/room)
    mutated = [a.model_copy() for a in res.assignments]
    mutated[1] = ScheduleAssignment(
        event_id=mutated[1].event_id,
        day=mutated[0].day,
        period=mutated[0].period,
        room_id=mutated[0].room_id,
    )
    chk = validate_schedule(zip_path, mutated)
    assert chk.valid is False
    assert any(v.constraint_id == "H05" for v in chk.violations)

    # Mutation 2: bounded search with max_nodes=1 returns UNKNOWN (never falsely INFEASIBLE)
    res_unknown = check_feasibility(zip_path, max_nodes=1, prefer_ortools=False)
    assert res_unknown.status == FeasibilityStatus.UNKNOWN


def test_feasibility_proves_infeasible_on_impossible_distinct_days(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    inp = _build_valid_supp_dir(tmp_path / "infeas_in", fixtures_dir)
    # Restrict calendar to 1 day while SYN-101 exercise requires 2 blocks on distinct_days=true
    (inp / "academic_calendar.json").write_text(
        json.dumps(
            {
                "days": [0],
                "periods": [
                    {"period": 0, "start_minute": 480, "end_minute": 555},
                    {"period": 1, "start_minute": 570, "end_minute": 645},
                ],
            }
        ),
        encoding="utf-8",
    )
    out = tmp_path / "infeas_out"
    assert (
        main(
            [
                "--runs-dir",
                str(tmp_path / "runs"),
                "demo",
                "--input",
                str(inp),
                "--output",
                str(out),
                "--provider",
                "mock",
                "--run-id",
                "infeas_run_01",
            ]
        )
        == 0
    )
    res = check_feasibility(out / "campusflow_dataset_v1.zip", prefer_ortools=False)
    assert res.status == FeasibilityStatus.INFEASIBLE


def test_mode_a_live_demo_outputs_partial_diagnostics(
    fixtures_dir: Path, tmp_path: Path, capsys
) -> None:
    rc = main(
        [
            "--runs-dir",
            str(tmp_path / "runs"),
            "live-demo",
            str(fixtures_dir / "single_course_en.pdf"),
            str(fixtures_dir / "missing_fields.pdf"),
            "--provider",
            "mock",
            "--run-id",
            "live_demo_test_01",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "live_extraction"
    assert payload["partial_extraction_only"] is True
    assert payload["documents_succeeded"] == 2
    assert len(payload["courses"]) == 2
    assert any("credits" in c["missing_fields"] for c in payload["courses"])


def test_prepared_demo_checksum_guard_stale_correction_and_stale_zip_cleanup(
    fixtures_dir: Path, tmp_path: Path, capsys
) -> None:
    inp = _build_valid_supp_dir(tmp_path / "prep_in", fixtures_dir)
    out = tmp_path / "prep_out"
    runs_dir = tmp_path / "runs"

    # Initial valid run creates a ZIP
    assert (
        main(
            [
                "--runs-dir",
                str(runs_dir),
                "demo",
                "--input",
                str(inp),
                "--output",
                str(out),
                "--provider",
                "mock",
                "--run-id",
                "prep_run_01",
            ]
        )
        == 0
    )
    capsys.readouterr()
    assert (out / "campusflow_dataset_v1.zip").exists()

    # 1. Stale correction with wrong expected_source_sha256 must be REJECTED and delete stale ZIP
    bad_corr = tmp_path / "stale_corr.json"
    bad_corr.write_text(
        json.dumps(
            {
                "corrections": [
                    {
                        "course_code": "SYN-101",
                        "expected_source_sha256": "0" * 64,
                        "reviewer": "qa",
                        "reason": "Stale test",
                        "edits": [
                            {
                                "component_activity_type": "lecture",
                                "field_path": "distinct_days",
                                "value": False,
                            }
                        ],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    rc_stale = main(
        [
            "--runs-dir",
            str(runs_dir),
            "demo",
            "--input",
            str(inp),
            "--output",
            str(out),
            "--reuse-run-id",
            "prep_run_01",
            "--corrections",
            str(bad_corr),
        ]
    )
    assert rc_stale == 1
    stale_out = json.loads(capsys.readouterr().out)
    assert stale_out["status"] == "REJECTED"
    assert stale_out["execution_mode"] == "prepared_reused_predictions"
    assert any(i["code"] == "STALE_CORRECTION" for i in stale_out["supplementary_issues"])
    assert not (out / "campusflow_dataset_v1.zip").exists()

    # 2. Modifying an input syllabus breaks reused run checksum verification
    shutil.copy2(fixtures_dir / "missing_fields.pdf", inp / "syllabi" / "single_course_en.pdf")
    rc_mismatch = main(
        [
            "--runs-dir",
            str(runs_dir),
            "demo",
            "--input",
            str(inp),
            "--output",
            str(out),
            "--reuse-run-id",
            "prep_run_01",
        ]
    )
    assert rc_mismatch == 1
    mm_out = json.loads(capsys.readouterr().out)
    assert mm_out["reused_checksums_verified"] is False
    assert any(i["code"] == "REUSED_RUN_CHECKSUM_MISMATCH" for i in mm_out["supplementary_issues"])


def test_external_subprocess_invocation_helper(fixtures_dir: Path, tmp_path: Path) -> None:
    mod = _load_module(
        Path(__file__).resolve().parent.parent / "examples" / "invoke_from_campusflow.py",
        "_invoke_example",
    )
    run_prepared_demo_subprocess = mod.run_prepared_demo_subprocess

    inp = _build_valid_supp_dir(tmp_path / "sub_in", fixtures_dir)
    out = tmp_path / "sub_out"
    runs_dir = tmp_path / "runs"

    cli_bin = str(Path(sys.executable).parent / "campusflow-prep")
    rc, payload, stderr_txt = run_prepared_demo_subprocess(
        cli_executable=cli_bin,
        input_dir=inp,
        output_dir=out,
        runs_dir=runs_dir,
        provider="mock",
        model="mock-deterministic-v1",
        temperature=0.01,
        timeout_seconds=60,
    )
    assert rc == 0, stderr_txt
    assert payload is not None
    assert payload["status"] == "ACCEPTED"
    assert (out / "campusflow_dataset_v1.zip").exists()
