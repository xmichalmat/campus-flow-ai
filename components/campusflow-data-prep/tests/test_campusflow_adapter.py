"""Tests for CampusFlow v1.0 adapter: valid export, SHA-256 manifest, and fail-closed rejections."""

from __future__ import annotations

import json
from pathlib import Path

from campusflow_prep.adapter.campusflow_v1 import CampusFlowAdapter
from campusflow_prep.config import AppConfig, LLMConfig
from campusflow_prep.llm.mock_provider import MockProvider
from campusflow_prep.models.campusflow import ExternalSchedulingContext
from campusflow_prep.pipeline.runner import ExtractionPipeline
from campusflow_prep.security import compute_sha256


def test_campusflow_v1_valid_export_and_manifest_hashes(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    pipeline = ExtractionPipeline(config=cfg, provider=MockProvider())
    _, drafts, _ = pipeline.run(
        [fixtures_dir / "single_course_en.pdf"],
        runs_dir=tmp_path / "runs",
    )
    context = ExternalSchedulingContext.model_validate_json(
        (fixtures_dir / "external_context_valid.json").read_text(encoding="utf-8")
    )

    out_dir = tmp_path / "cf_export"
    report = CampusFlowAdapter().export(drafts, context, out_dir)
    assert report.status == "ACCEPTED", report.issues
    assert report.manifest_sha256 is not None
    assert (out_dir / "catalog_manifest.json").exists()

    # Verify manifest format_version and exact SHA-256 of every file listed
    manifest = json.loads((out_dir / "catalog_manifest.json").read_text(encoding="utf-8"))
    assert manifest["format_version"] == "campusflowai/1.0"
    listed_files = {entry["file"]: entry["sha256"] for entry in manifest["files"]}
    for required in (
        "calendar.json",
        "buildings.json",
        "rooms.json",
        "teachers.json",
        "groups.json",
        "students.json",
        "agents.json",
        "courses.json",
        "sections.json",
        "events.json",
        "provenance.json",
    ):
        assert required in listed_files
        assert compute_sha256(out_dir / required) == listed_files[required]

    # Verify inverse teacher.course_ids and exact event ordinals
    teachers = json.loads((out_dir / "teachers.json").read_text(encoding="utf-8"))
    t_map = {t["teacher_id"]: t["course_ids"] for t in teachers}
    assert t_map["TCH-01"] == ["C:SYN-101:LECTURE"]
    assert t_map["TCH-02"] == ["C:SYN-101:EXERCISE"]

    events = json.loads((out_dir / "events.json").read_text(encoding="utf-8"))
    # Lecture: 1 section * 1 block = 1 event; Exercise: 2 sections * 2 blocks = 4 events -> 5 total
    assert len(events) == 5


def test_campusflow_adapter_rejects_missing_context(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    _, drafts, _ = ExtractionPipeline(config=cfg, provider=MockProvider()).run(
        [fixtures_dir / "single_course_en.pdf"],
        runs_dir=tmp_path / "runs",
    )
    out_dir = tmp_path / "should_not_exist"
    report = CampusFlowAdapter().export(drafts, None, out_dir)
    assert report.status == "REJECTED"
    assert any(i.code == "MISSING_EXTERNAL_CONTEXT" for i in report.issues)
    assert not out_dir.exists()


def test_campusflow_adapter_rejects_incomplete_draft_and_undocumented_units(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    _, drafts, _ = ExtractionPipeline(config=cfg, provider=MockProvider()).run(
        [fixtures_dir / "missing_fields.pdf"],
        runs_dir=tmp_path / "runs",
    )
    raw_ctx = json.loads(
        (fixtures_dir / "external_context_valid.json").read_text(encoding="utf-8")
    )
    raw_ctx["component_bindings"] = [
        {
            "course_code": "SYN-301",
            "activity_type": "seminar",
            "owner_agent_id": "A:CS1",
            "teacher_id": "TCH-01",
            "group_priorities": {"G:CS1": "P"},
            "section_groups": [["G:CS1"]],
            "allowed_room_ids": ["R:A1"],
        }
    ]
    raw_ctx["students"] = [
        {
            "student_id": "U:1",
            "group_id": "G:CS1",
            "enrolled_section_ids": ["S:SYN-301:SEMINAR:1"],
            "unavailable_slots": [],
        },
        {
            "student_id": "U:2",
            "group_id": "G:CS2",
            "enrolled_section_ids": ["S:SYN-301:SEMINAR:1"],
            "unavailable_slots": [],
        },
    ]
    ctx = ExternalSchedulingContext.model_validate(raw_ctx)

    out_dir = tmp_path / "rejected_incomplete"
    report = CampusFlowAdapter().export(drafts, ctx, out_dir)
    assert report.status == "REJECTED"
    assert any(i.code == "UNRESOLVED_ROOM_TYPE" for i in report.issues)
    assert not out_dir.exists()


def test_campusflow_adapter_rejects_room_type_mismatch_and_dry_run_writes_nothing(
    fixtures_dir: Path, tmp_path: Path
) -> None:
    cfg = AppConfig(llm=LLMConfig(provider="mock", temperature=0.01))
    _, drafts, _ = ExtractionPipeline(config=cfg, provider=MockProvider()).run(
        [fixtures_dir / "single_course_en.pdf"],
        runs_dir=tmp_path / "runs",
    )
    raw_ctx = json.loads(
        (fixtures_dir / "external_context_valid.json").read_text(encoding="utf-8")
    )
    # Dry-run on valid context writes nothing
    dry_dir = tmp_path / "dry_run_out"
    dry_report = CampusFlowAdapter().export(
        drafts,
        ExternalSchedulingContext.model_validate(raw_ctx),
        dry_dir,
        dry_run=True,
    )
    assert dry_report.status == "ACCEPTED"
    assert not dry_dir.exists()

    # Corrupt allowed_room_ids: assign BASIC room R:A1 to COMPUTER exercise
    raw_ctx["component_bindings"][1]["allowed_room_ids"] = ["R:A1"]
    bad_out = tmp_path / "bad_export"
    bad_report = CampusFlowAdapter().export(
        drafts,
        ExternalSchedulingContext.model_validate(raw_ctx),
        bad_out,
    )
    assert bad_report.status == "REJECTED"
    assert any(i.code == "ROOM_TYPE_MISMATCH" for i in bad_report.issues)
    assert not bad_out.exists()
