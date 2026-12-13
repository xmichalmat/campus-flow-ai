"""Deterministic automatic supplementation with explicit reviewed test facts."""
from collections import Counter, defaultdict
import json
from zipfile import ZipFile

import pytest
from pydantic import ValidationError

from campusflow_prep.adapter.campusflow_v1 import CampusFlowAdapter
from campusflow_prep.importer.automatic import (TABLES, SupplementApproval, SupplementProblem,
                                                SupplementProfile, generate_tables, package_tables, read_csv)
from campusflow_prep.importer.supplementary import load_supplementary_context
from campusflow_prep.models.course_draft import CourseDraft, FieldValue, TeachingComponentDraft


def reviewed(value, unit=None):
    return FieldValue(value=value, unit=unit, classification="observed", review_status="manually_corrected")


def example(index):
    group_room = "COMPUTER" if index % 2 == 0 else "CHEMISTRY"
    return CourseDraft(
        draft_id=f"offline-{index}", source_document_id=f"unit-test-{index}", source_filename="fixture.pdf",
        source_sha256=f"{index:064x}", course_code=reviewed(f"TST-{index}"), course_name=reviewed("Demonstration"),
        components=[TeachingComponentDraft(component_id="lecture", activity_type=reviewed("lecture"),
            teacher_refs=reviewed([f"T-{index%38:04}"]), section_count=reviewed(1),
            room_type=reviewed("BASIC"), frequency=reviewed(2,"per_week"), duration=reviewed(75,"minutes"), distinct_days=reviewed(True)),
            TeachingComponentDraft(component_id="practice", activity_type=reviewed("exercise"),
            teacher_refs=reviewed([f"T-{(index+1)%38:04}"]), section_count=reviewed(2),
            room_type=reviewed(group_room), frequency=reviewed(1,"per_week"), duration=reviewed(75,"minutes"),
            distinct_days=reviewed(False), room_equipment_requirements=reviewed({"board":"SMART"}))],
    )


def approval(**profile):
    return SupplementApproval(approved=True, profile=SupplementProfile(**profile))


def test_automatic_large_profile_preserves_facts_and_parallel_enrollments(tmp_path):
    drafts = [example(index) for index in range(1,114)]
    out = tmp_path / "tables"
    replay = tmp_path / "replay"
    changed = tmp_path / "new-seed"
    info = generate_tables(drafts, approval(), None, out)
    assert (info["courses"], info["components"], info["sections"], info["events"]) == (113,226,339,452)
    assert info["kind"] == "hybrid"
    generate_tables(list(reversed(drafts)), approval(), None, replay)
    generate_tables(drafts, approval(seed=43), None, changed)
    assert set(p.name for p in out.iterdir()) == set(TABLES)
    assert all((out/name).read_bytes() == (replay/name).read_bytes() for name in TABLES)
    assert (out/"rooms.csv").read_bytes() != (changed/"rooms.csv").read_bytes()
    z1, z2 = tmp_path/"first.zip", tmp_path/"second.zip"
    package_tables(out, z1)
    package_tables(replay, z2)
    assert z1.read_bytes() == z2.read_bytes()
    with ZipFile(z1) as archive:
        assert archive.testzip() is None and len(archive.infolist()) == 12
    context = load_supplementary_context(out, drafts=drafts)
    assert context.ok, context.issues
    solved = CampusFlowAdapter().export(drafts, context.context, tmp_path/"package")
    assert solved.status == "ACCEPTED", solved.issues
    assert len(context.context.students) == 1000 and len(context.context.agents) == 20
    assert len(context.context.rooms) == 40 and len(context.context.buildings) == 4
    assert len(read_csv(out/"building_travel.csv")) == 16
    sections_by_course = defaultdict(Counter)
    for student in context.context.students:
        for section in student.enrolled_section_ids:
            _, code, activity, _ = section.split(":")
            sections_by_course[student.student_id,code][activity] += 1
    assert all(counts == {"LECTURE":1,"EXERCISE":1} for counts in sections_by_course.values())
    with (out/"sections.csv").open() as source:
        assert "R:SIM:" in source.read()


def test_automatic_requires_underlying_facts_and_precise_calendar(tmp_path):
    primary = example(1)
    with pytest.raises(SupplementProblem, match="SYNTHETIC_SUPPLEMENTATION_APPROVAL_REQUIRED"):
        generate_tables([primary], SupplementApproval(approved=False,profile=SupplementProfile()), None, tmp_path/"none")
    with pytest.raises(SupplementProblem, match="DURATION_CALENDAR_MISMATCH"):
        generate_tables([primary], approval(minutes=60), None, tmp_path/"duration")
    primary.components[0].section_count = FieldValue(value=2, classification="ambiguous")
    with pytest.raises(SupplementProblem, match="SUPPLEMENT_FACT_REVIEW_REQUIRED") as problem:
        generate_tables([primary], approval(), None, tmp_path/"facts")
    assert problem.value.issue["field"] == "section_count"
    with pytest.raises(ValidationError):
        SupplementProfile(groups=2, owners=1)


def test_mixed_preserves_supplied_room_constraints_and_classification(tmp_path):
    authoritative = tmp_path/"input"
    authoritative.mkdir()
    approved = approval(students=36, groups=3, owners=3, rooms=8, buildings=2)
    approved.synthetic_sources_attested = True
    pure = tmp_path/"pure"
    drafts = [example(1)]
    assert generate_tables(drafts, approved, None, pure)["kind"] == "synthetic"
    teacher_table = (pure/"teachers.csv").read_bytes().replace(b",,\n", b",,0\n")
    (authoritative/"teachers.csv").write_bytes(teacher_table)
    mixed = tmp_path/"mixed"
    result = generate_tables(drafts, approved, authoritative, mixed)
    assert result["kind"] == "hybrid" and result["tables"]["teachers.csv"] == "supplied"
    assert (mixed/"teachers.csv").read_bytes() == teacher_table
    assert json.loads((mixed/"dataset_meta.json").read_bytes())["data_kind"] == "hybrid"
    assert load_supplementary_context(mixed, drafts=drafts).ok
    (authoritative/"dataset_meta.json").write_bytes((pure/"dataset_meta.json").read_bytes())
    with pytest.raises(SupplementProblem, match="METADATA_CLASSIFICATION_CONFLICT"):
        generate_tables(drafts, approved, authoritative, tmp_path/"bad-kind")
    (authoritative/"dataset_meta.json").unlink()
    replacement = (pure/"planning_ownership.csv").read_text().replace("T-0001", "T-0099")
    (authoritative/"planning_ownership.csv").write_text(replacement)
    with pytest.raises(SupplementProblem, match="SUPPLEMENT_SOURCE_BINDING_CONFLICT"):
        generate_tables(drafts, approved, authoritative, tmp_path/"bad-teacher")
