"""Targeted offline tests for supplementary CSV/JSON importer, demo workflow,
and CampusFlow v1.0 manifest & ZIP integrity."""

from __future__ import annotations

import json
import shutil
import zipfile
from pathlib import Path

from campusflow_prep.adapter.packager import validate_campusflow_package
from campusflow_prep.cli import main
from campusflow_prep.config import AppConfig, LLMConfig
from campusflow_prep.demo.workflow import run_demo_workflow
from campusflow_prep.importer.supplementary import load_supplementary_context
from campusflow_prep.llm.mock_provider import MockProvider
from campusflow_prep.pipeline.runner import ExtractionPipeline


def _build_valid_supp_dir(base: Path, fixtures_dir: Path) -> Path:
    """Create a minimal valid supplementary + syllabi demo input directory matching single_course_en.pdf."""
    base.mkdir(parents=True, exist_ok=True)
    syllabi = base / "syllabi"
    syllabi.mkdir(exist_ok=True)
    shutil.copy2(fixtures_dir / "single_course_en.pdf", syllabi / "single_course_en.pdf")

    (base / "dataset_meta.json").write_text(
        json.dumps(
            {
                "dataset_id": "DEMO:UNIT:01",
                "revision": 1,
                "name": "Offline Demo Unit Test",
                "academic_period": "2026/2027-ZS",
                "data_kind": "synthetic",
                "include_provenance": True,
                "provenance_notes": [
                    "Syllabi extracted via MockProvider (offline test).",
                    "Supplementary tables imported deterministically from CSV/JSON.",
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (base / "academic_calendar.json").write_text(
        json.dumps(
            {
                "days": [0, 1, 2],
                "periods": [
                    {"period": 0, "start_minute": 480, "end_minute": 555},
                    {"period": 1, "start_minute": 570, "end_minute": 645},
                ],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    (base / "buildings.csv").write_text(
        "building_id,dominant_type\nB:A,BASIC\nB:B,COMPUTER\n",
        encoding="utf-8",
    )
    (base / "building_travel.csv").write_text(
        "from_building_id,to_building_id,travel_minutes\n"
        "B:A,B:A,0\nB:A,B:B,10\nB:B,B:A,10\nB:B,B:B,0\n",
        encoding="utf-8",
    )
    (base / "rooms.csv").write_text(
        "room_id,building_id,room_type,capacity,pc_count,chemistry_count,electro_count,isolated_circuit,board,unavailable_slots\n"
        "R:A1,B:A,BASIC,40,0,0,0,false,WHITEBOARD,\n"
        "R:B1,B:B,COMPUTER,20,20,0,0,false,SMART,\n",
        encoding="utf-8",
    )
    (base / "teachers.csv").write_text(
        "teacher_id,unavailable_slots,preferred_periods\n"
        "TCH-01,,0\n"
        "TCH-02,,1\n",
        encoding="utf-8",
    )
    (base / "groups.csv").write_text(
        "group_id,name\nG:CS1,Computer Science 1\nG:CS2,Computer Science 2\n",
        encoding="utf-8",
    )
    (base / "agents.csv").write_text(
        "agent_id,group_id,home_building_id,theme\n"
        "A:CS1,G:CS1,B:A,CS1\n"
        "A:CS2,G:CS2,B:B,CS2\n",
        encoding="utf-8",
    )
    (base / "students.csv").write_text(
        "student_id,group_id,enrolled_section_ids,unavailable_slots\n"
        "U:1,G:CS1,S:SYN-101:LECTURE:1;S:SYN-101:EXERCISE:1,\n"
        "U:2,G:CS2,S:SYN-101:LECTURE:1;S:SYN-101:EXERCISE:2,\n",
        encoding="utf-8",
    )
    (base / "study_plans.csv").write_text(
        "course_code,activity_type,group_id,priority\n"
        "SYN-101,lecture,G:CS1,P\n"
        "SYN-101,lecture,G:CS2,P\n"
        "SYN-101,exercise,G:CS1,P\n"
        "SYN-101,exercise,G:CS2,P\n",
        encoding="utf-8",
    )
    (base / "sections.csv").write_text(
        "course_code,activity_type,section_index,group_ids,allowed_room_ids\n"
        "SYN-101,lecture,1,G:CS1;G:CS2,R:A1\n"
        "SYN-101,exercise,1,G:CS1,R:B1\n"
        "SYN-101,exercise,2,G:CS2,R:B1\n",
        encoding="utf-8",
    )
    (base / "planning_ownership.csv").write_text(
        "course_code,activity_type,owner_agent_id,teacher_id,explicit_blocks_per_section,explicit_distinct_days\n"
        "SYN-101,lecture,A:CS1,TCH-01,,\n"
        "SYN-101,exercise,A:CS1,TCH-02,,\n",
        encoding="utf-8",
    )
    return base


def test_supplementary_import_valid(fixtures_dir: Path, tmp_path: Path) -> None:
    inp = _build_valid_supp_dir(tmp_path / "demo_in", fixtures_dir)
    res = load_supplementary_context(inp)
    assert res.ok is True, res.issues
    assert res.context is not None
    assert len(res.context.buildings) == 2
    assert len(res.context.rooms) == 2
    assert len(res.context.component_bindings) == 2


def test_supplementary_import_rejects_duplicate_ids(fixtures_dir: Path, tmp_path: Path) -> None:
    inp = _build_valid_supp_dir(tmp_path / "demo_dup", fixtures_dir)
    (inp / "rooms.csv").write_text(
        "room_id,building_id,room_type,capacity,pc_count,chemistry_count,electro_count,isolated_circuit,board,unavailable_slots\n"
        "R:A1,B:A,BASIC,40,0,0,0,false,WHITEBOARD,\n"
        "R:A1,B:A,BASIC,40,0,0,0,false,WHITEBOARD,\n",
        encoding="utf-8",
    )
    res = load_supplementary_context(inp)
    assert res.ok is False
    assert any(i.code == "DUPLICATE_ID" and i.entity_id == "R:A1" for i in res.issues)


def test_supplementary_import_rejects_missing_entity_references(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    inp = _build_valid_supp_dir(tmp_path / "demo_fk", fixtures_dir)
    (inp / "students.csv").write_text(
        "student_id,group_id,enrolled_section_ids,unavailable_slots\n"
        "U:1,G:NONEXISTENT,S:SYN-101:LECTURE:1,\n",
        encoding="utf-8",
    )
    res = load_supplementary_context(inp)
    assert res.ok is False
    assert any(i.code == "UNKNOWN_REFERENCE" and i.file == "students.csv" for i in res.issues)


def test_supplementary_import_detects_room_and_teacher_conflicts_against_drafts(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    inp = _build_valid_supp_dir(tmp_path / "demo_conflict", fixtures_dir)
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    _, drafts, _ = ExtractionPipeline(config=cfg, provider=MockProvider()).run(
        [inp / "syllabi"], runs_dir=tmp_path / "runs"
    )
    # Conflict 1: wrong teacher for lecture (syllabus has TCH-01, ownership specifies TCH-02)
    (inp / "planning_ownership.csv").write_text(
        "course_code,activity_type,owner_agent_id,teacher_id,explicit_blocks_per_section,explicit_distinct_days\n"
        "SYN-101,lecture,A:CS1,TCH-02,,\n"
        "SYN-101,exercise,A:CS1,TCH-02,,\n",
        encoding="utf-8",
    )
    # Conflict 2: wrong room type for exercise (syllabus has COMPUTER, sections specifies BASIC room R:A1)
    (inp / "sections.csv").write_text(
        "course_code,activity_type,section_index,group_ids,allowed_room_ids\n"
        "SYN-101,lecture,1,G:CS1;G:CS2,R:A1\n"
        "SYN-101,exercise,1,G:CS1,R:A1\n"
        "SYN-101,exercise,2,G:CS2,R:A1\n",
        encoding="utf-8",
    )
    res = load_supplementary_context(inp, drafts=drafts)
    assert res.ok is False
    codes = {i.code for i in res.issues}
    assert "CONFLICTING_TEACHER" in codes
    assert "CONFLICTING_ROOM_TYPE" in codes


def test_demo_end_to_end_and_zip_integrity(fixtures_dir: Path, tmp_path: Path, capsys) -> None:
    inp = _build_valid_supp_dir(tmp_path / "demo_e2e_in", fixtures_dir)
    out = tmp_path / "demo_e2e_out"
    runs_dir = tmp_path / "runs"

    rc = main(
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
            "demo_offline_test_01",
        ]
    )
    assert rc == 0
    demo_out = json.loads(capsys.readouterr().out)
    assert demo_out["status"] == "ACCEPTED"
    zip_path = Path(demo_out["zip_path"])
    assert zip_path.exists()

    # Validate ZIP independently via CLI validate-package
    assert main(["validate-package", str(zip_path)]) == 0
    v_out = json.loads(capsys.readouterr().out)
    assert v_out["status"] == "ACCEPTED"
    assert v_out["entity_counts"]["courses"] == 2
    assert v_out["entity_counts"]["sections"] == 3
    assert v_out["entity_counts"]["events"] == 5

    # Tamper with one file inside ZIP -> must fail with HASH_MISMATCH
    tampered_zip = tmp_path / "tampered.zip"
    with zipfile.ZipFile(zip_path, "r") as zin, zipfile.ZipFile(tampered_zip, "w") as zout:
        for item in zin.infolist():
            data = zin.read(item.filename)
            if item.filename == "groups.json":
                data = data + b" "
            zout.writestr(item, data)
    tampered_rep = validate_campusflow_package(tampered_zip)
    assert tampered_rep.status == "REJECTED"
    assert any(i.code == "HASH_MISMATCH" for i in tampered_rep.issues)

    # Unsafe ZIP containing traversal path -> must fail with UNSAFE_ARCHIVE
    unsafe_zip = tmp_path / "unsafe.zip"
    with zipfile.ZipFile(unsafe_zip, "w") as zf:
        zf.writestr("../escape.json", "{}")
    unsafe_rep = validate_campusflow_package(unsafe_zip)
    assert unsafe_rep.status == "REJECTED"
    assert any(i.code == "UNSAFE_ARCHIVE" for i in unsafe_rep.issues)
