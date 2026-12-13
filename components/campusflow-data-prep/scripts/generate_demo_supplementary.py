"""Deterministically generate clearly labelled synthetic supplementary scheduling tables
for data/demo/input/ from an extracted/reviewed CourseDraft run.

NEVER reads data/mock/ground_truth/. All institutional entities (calendar, buildings,
rooms, groups, agents, students, priorities, ownership) are explicitly documented
as synthetic demonstration assumptions because the original CampusFlow supplementary
dataset (campusflow/*.json) is not present in this workspace.
"""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

from campusflow_prep.storage.repository import CourseRepository


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict[str, object]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def generate_supplementary_tables(
    *,
    runs_dir: Path,
    run_id: str,
    demo_input_dir: Path,
) -> dict[str, int]:
    """Generate deterministic synthetic CSV/JSON supplementary tables matching extracted drafts."""
    repo = CourseRepository(runs_dir, run_id)
    drafts = repo.list_drafts()
    if not drafts:
        raise RuntimeError(f"No CourseDraft records found in run '{run_id}'.")

    out = Path(demo_input_dir)
    out.mkdir(parents=True, exist_ok=True)

    # 1. dataset_meta.json (revision 2: cohort assignment aligned at academic course level)
    meta = {
        "dataset_id": "DEMO:SEED42:MATCHED",
        "revision": 2,
        "name": "CampusFlow Data Preparation Demo (small/seed-42-matched)",
        "academic_period": "2026/2027-ZS",
        "data_kind": "synthetic",
        "include_provenance": True,
        "provenance_notes": [
            "Course identities, teaching components, frequencies, durations, room types, teachers, section counts, and distinct-day constraints were extracted from data/demo/input/syllabi/*.pdf by local Ollama qwen3.5:9b (temperature=0.01) with explicit audited manual corrections where needed.",
            "Supplementary scheduling entities (calendar, buildings, travel times, rooms/equipment, groups, agents, pseudonymized students, study plan priorities, and ownership) are clearly labelled SYNTHETIC demonstration tables because the original CampusFlow source tables (mendelu-v0.3 campusflow/*.json) are not supplied in this workspace.",
            "Revision 2 assigns all teaching components of the same academic course (e.g. lecture + exercise for MOCK-122107, MOCK-128277, MOCK-154525, MOCK-154527) to academically consistent student cohorts so enrolled students attend both required components.",
            "No benchmark ground_truth files (expected.json or source_mapping.json) were read or substituted during extraction or supplementary table generation.",
        ],
    }
    (out / "dataset_meta.json").write_text(
        json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )

    # 2. academic_calendar.json (5 days x 6 75-minute blocks = 30 slots)
    calendar = {
        "days": [0, 1, 2, 3, 4],
        "periods": [
            {"period": 0, "start_minute": 480, "end_minute": 555},
            {"period": 1, "start_minute": 570, "end_minute": 645},
            {"period": 2, "start_minute": 660, "end_minute": 735},
            {"period": 3, "start_minute": 780, "end_minute": 855},
            {"period": 4, "start_minute": 870, "end_minute": 945},
            {"period": 5, "start_minute": 960, "end_minute": 1035},
        ],
    }
    (out / "academic_calendar.json").write_text(
        json.dumps(calendar, indent=2) + "\n", encoding="utf-8"
    )

    # 3. buildings.csv & building_travel.csv
    _write_csv(
        out / "buildings.csv",
        ["building_id", "dominant_type"],
        [
            {"building_id": "B:MAIN", "dominant_type": "BASIC"},
            {"building_id": "B:LAB", "dominant_type": "COMPUTER"},
        ],
    )
    _write_csv(
        out / "building_travel.csv",
        ["from_building_id", "to_building_id", "travel_minutes"],
        [
            {"from_building_id": "B:MAIN", "to_building_id": "B:MAIN", "travel_minutes": 0},
            {"from_building_id": "B:MAIN", "to_building_id": "B:LAB", "travel_minutes": 10},
            {"from_building_id": "B:LAB", "to_building_id": "B:MAIN", "travel_minutes": 10},
            {"from_building_id": "B:LAB", "to_building_id": "B:LAB", "travel_minutes": 0},
        ],
    )

    # 4. rooms.csv (13 rooms across BASIC, COMPUTER, CHEMISTRY, ELECTRO)
    rooms = [
        {"room_id": "R:M101", "building_id": "B:MAIN", "room_type": "BASIC", "capacity": 60, "pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "SMART", "unavailable_slots": ""},
        {"room_id": "R:M102", "building_id": "B:MAIN", "room_type": "BASIC", "capacity": 50, "pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:M103", "building_id": "B:MAIN", "room_type": "BASIC", "capacity": 40, "pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:M104", "building_id": "B:MAIN", "room_type": "BASIC", "capacity": 35, "pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:M105", "building_id": "B:MAIN", "room_type": "BASIC", "capacity": 35, "pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "NONE", "unavailable_slots": ""},
        {"room_id": "R:L201", "building_id": "B:LAB", "room_type": "COMPUTER", "capacity": 30, "pc_count": 30, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "SMART", "unavailable_slots": ""},
        {"room_id": "R:L202", "building_id": "B:LAB", "room_type": "COMPUTER", "capacity": 25, "pc_count": 25, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "SMART", "unavailable_slots": ""},
        {"room_id": "R:L203", "building_id": "B:LAB", "room_type": "COMPUTER", "capacity": 25, "pc_count": 25, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:L301", "building_id": "B:LAB", "room_type": "CHEMISTRY", "capacity": 25, "pc_count": 0, "chemistry_count": 25, "electro_count": 0, "isolated_circuit": "false", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:L302", "building_id": "B:LAB", "room_type": "CHEMISTRY", "capacity": 25, "pc_count": 0, "chemistry_count": 25, "electro_count": 0, "isolated_circuit": "false", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:L401", "building_id": "B:LAB", "room_type": "ELECTRO", "capacity": 25, "pc_count": 0, "chemistry_count": 0, "electro_count": 25, "isolated_circuit": "true", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:L402", "building_id": "B:LAB", "room_type": "ELECTRO", "capacity": 25, "pc_count": 0, "chemistry_count": 0, "electro_count": 25, "isolated_circuit": "true", "board": "WHITEBOARD", "unavailable_slots": ""},
        {"room_id": "R:M106", "building_id": "B:MAIN", "room_type": "BASIC", "capacity": 60, "pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": "false", "board": "SMART", "unavailable_slots": ""},
    ]
    _write_csv(
        out / "rooms.csv",
        [
            "room_id",
            "building_id",
            "room_type",
            "capacity",
            "pc_count",
            "chemistry_count",
            "electro_count",
            "isolated_circuit",
            "board",
            "unavailable_slots",
        ],
        rooms,
    )
    rooms_by_type: dict[str, list[str]] = defaultdict(list)
    for r in rooms:
        rooms_by_type[str(r["room_type"])].append(str(r["room_id"]))

    # 5. groups.csv & agents.csv (5 synthetic study groups & planning agents)
    groups = [
        {"group_id": "G:1", "name": "Wood Technology - Cohort 1"},
        {"group_id": "G:2", "name": "Wood Technology - Cohort 2"},
        {"group_id": "G:3", "name": "Furniture Design - Cohort 1"},
        {"group_id": "G:4", "name": "Forestry Management - Cohort 1"},
        {"group_id": "G:5", "name": "Applied Informatics - Cohort 1"},
    ]
    agents = [
        {"agent_id": "A:1", "group_id": "G:1", "home_building_id": "B:MAIN", "theme": "Wood Technology 1"},
        {"agent_id": "A:2", "group_id": "G:2", "home_building_id": "B:MAIN", "theme": "Wood Technology 2"},
        {"agent_id": "A:3", "group_id": "G:3", "home_building_id": "B:MAIN", "theme": "Furniture Design"},
        {"agent_id": "A:4", "group_id": "G:4", "home_building_id": "B:LAB", "theme": "Forestry Management"},
        {"agent_id": "A:5", "group_id": "G:5", "home_building_id": "B:LAB", "theme": "Applied Informatics"},
    ]
    _write_csv(out / "groups.csv", ["group_id", "name"], groups)
    _write_csv(out / "agents.csv", ["agent_id", "group_id", "home_building_id", "theme"], agents)

    # 6. Collect observed components and teachers from drafts (sorted deterministically)
    teacher_ids: set[str] = set()
    study_plan_rows: list[dict[str, object]] = []
    section_rows: list[dict[str, object]] = []
    ownership_rows: list[dict[str, object]] = []
    group_enrolled_sections: dict[str, list[str]] = {g["group_id"]: [] for g in groups}

    group_ids_order = [g["group_id"] for g in groups]
    agent_ids_order = [a["agent_id"] for a in agents]

    comp_counter = 0
    for course_idx, d in enumerate(sorted(drafts, key=lambda x: str(x.course_code.value or x.draft_id))):
        code = str(d.course_code.value or "").strip()
        if not code:
            continue
        # Assign primary cohort at the academic course level so lectures & exercises
        # belonging to the same course are taken by academically consistent student groups.
        course_primary_group_idx = course_idx % len(group_ids_order)
        course_owner_agent = agent_ids_order[course_primary_group_idx]

        # Determine how many parallel cohorts participate in this course (max section_count across components)
        valid_comps = [
            comp
            for comp in d.components
            if str(comp.activity_type.value or "").strip() not in ("", "unknown")
            and isinstance(comp.teacher_refs.value, list)
            and bool(comp.teacher_refs.value)
        ]
        if not valid_comps:
            continue

        max_sec = max(
            (
                comp.section_count.value
                if isinstance(comp.section_count.value, int) and comp.section_count.value >= 1
                else 1
            )
            for comp in valid_comps
        )
        course_cohorts = [
            group_ids_order[(course_primary_group_idx + offset) % len(group_ids_order)]
            for offset in range(min(max_sec, len(group_ids_order)))
        ]

        for comp in valid_comps:
            act = str(comp.activity_type.value).strip()
            tid = str(comp.teacher_refs.value[0]).strip()
            teacher_ids.add(tid)

            rtype = str(comp.room_type.value or "BASIC").strip()
            allowed_rooms = rooms_by_type.get(rtype, rooms_by_type["BASIC"])
            sec_count = (
                comp.section_count.value
                if isinstance(comp.section_count.value, int) and comp.section_count.value >= 1
                else 1
            )

            assigned_groups: list[str] = []
            if sec_count == 1:
                # Single section serves all cohorts participating in this academic course
                gids_for_sec = list(course_cohorts)
                sec_id = f"S:{code}:{act.upper()}:1"
                for gid in gids_for_sec:
                    group_enrolled_sections[gid].append(sec_id)
                    assigned_groups.append(gid)
                section_rows.append(
                    {
                        "course_code": code,
                        "activity_type": act,
                        "section_index": 1,
                        "group_ids": ";".join(gids_for_sec),
                        "allowed_room_ids": ";".join(allowed_rooms),
                    }
                )
            else:
                # Multiple parallel sections: partition cohorts across sections deterministically
                for s_idx in range(1, sec_count + 1):
                    gid = course_cohorts[(s_idx - 1) % len(course_cohorts)]
                    assigned_groups.append(gid)
                    sec_id = f"S:{code}:{act.upper()}:{s_idx}"
                    group_enrolled_sections[gid].append(sec_id)
                    section_rows.append(
                        {
                            "course_code": code,
                            "activity_type": act,
                            "section_index": s_idx,
                            "group_ids": gid,
                            "allowed_room_ids": ";".join(allowed_rooms),
                        }
                    )

            unique_groups = list(dict.fromkeys(assigned_groups))
            for idx_g, gid in enumerate(unique_groups):
                prio = "P" if idx_g == 0 else "PV"
                study_plan_rows.append(
                    {
                        "course_code": code,
                        "activity_type": act,
                        "group_id": gid,
                        "priority": prio,
                    }
                )

            ownership_rows.append(
                {
                    "course_code": code,
                    "activity_type": act,
                    "owner_agent_id": course_owner_agent,
                    "teacher_id": tid,
                    "explicit_blocks_per_section": "",
                    "explicit_distinct_days": "",
                }
            )
            comp_counter += 1

    # 7. teachers.csv
    teacher_rows = [
        {
            "teacher_id": tid,
            "unavailable_slots": "",
            "preferred_periods": f"{idx % 3};{(idx % 3) + 1}",
        }
        for idx, tid in enumerate(sorted(teacher_ids))
    ]
    _write_csv(
        out / "teachers.csv",
        ["teacher_id", "unavailable_slots", "preferred_periods"],
        teacher_rows,
    )

    # 8. students.csv (50 synthetic pseudonymized students, 10 per group)
    student_rows: list[dict[str, object]] = []
    stu_num = 1
    for g in groups:
        gid = g["group_id"]
        enrolled = group_enrolled_sections[gid]
        for _ in range(10):
            student_rows.append(
                {
                    "student_id": f"U:{stu_num:03d}",
                    "group_id": gid,
                    "enrolled_section_ids": ";".join(enrolled),
                    "unavailable_slots": "",
                }
            )
            stu_num += 1
    _write_csv(
        out / "students.csv",
        ["student_id", "group_id", "enrolled_section_ids", "unavailable_slots"],
        student_rows,
    )

    _write_csv(
        out / "study_plans.csv",
        ["course_code", "activity_type", "group_id", "priority"],
        study_plan_rows,
    )
    _write_csv(
        out / "sections.csv",
        ["course_code", "activity_type", "section_index", "group_ids", "allowed_room_ids"],
        section_rows,
    )
    _write_csv(
        out / "planning_ownership.csv",
        [
            "course_code",
            "activity_type",
            "owner_agent_id",
            "teacher_id",
            "explicit_blocks_per_section",
            "explicit_distinct_days",
        ],
        ownership_rows,
    )

    return {
        "drafts_seen": len(drafts),
        "components_bound": comp_counter,
        "teachers": len(teacher_rows),
        "rooms": len(rooms),
        "groups": len(groups),
        "students": len(student_rows),
        "sections": len(section_rows),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--runs-dir", default="data/output/runs")
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--out", default="data/demo/input")
    args = parser.parse_args()
    counts = generate_supplementary_tables(
        runs_dir=Path(args.runs_dir),
        run_id=args.run_id,
        demo_input_dir=Path(args.out),
    )
    print(json.dumps(counts, indent=2))


if __name__ == "__main__":
    main()
