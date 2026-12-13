"""Independent deterministic checker for CampusFlowAI v1.0 hard constraints (H01-H11)."""

from __future__ import annotations

import json
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class ScheduleAssignment(BaseModel):
    """One concrete event assignment matching CampusFlow v1.0 §3.2 Assignment."""

    model_config = ConfigDict(extra="forbid")

    event_id: str
    day: int
    period: int
    room_id: str


class ScheduleViolation(BaseModel):
    """Single hard-constraint violation identified by the independent checker."""

    model_config = ConfigDict(extra="forbid")

    constraint_id: str
    entity_id: str
    message: str


class ScheduleCheckReport(BaseModel):
    """Independent verification report over H01-H11."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    hard_violation_count: int = Field(ge=0)
    checked_constraints: list[str] = Field(default_factory=list)
    violations: list[ScheduleViolation] = Field(default_factory=list)


def load_package_json_files(package_path: Path) -> dict[str, Any]:
    """Load JSON files from a CampusFlow v1.0 directory or flat ZIP archive."""
    p = Path(package_path)
    loaded: dict[str, Any] = {}
    if p.is_file() and p.suffix.lower() == ".zip":
        with zipfile.ZipFile(p, "r") as zf:
            for name in zf.namelist():
                if name.endswith(".json"):
                    loaded[name] = json.loads(zf.read(name).decode("utf-8"))
    elif p.is_dir():
        for child in sorted(p.glob("*.json")):
            loaded[child.name] = json.loads(child.read_text(encoding="utf-8"))
    else:
        raise FileNotFoundError(f"Package target not found: {p}")
    return loaded


def validate_schedule(
    package_path: Path,
    assignments: list[ScheduleAssignment | dict[str, Any]],
) -> ScheduleCheckReport:
    """Independently verify all CampusFlow v1.0 hard constraints H01-H11."""
    data = load_package_json_files(package_path)
    checked = [f"H{i:02d}" for i in range(1, 12)]
    violations: list[ScheduleViolation] = []

    calendar = data["calendar.json"]
    buildings = {b["building_id"]: b for b in data["buildings.json"]}
    rooms = {r["room_id"]: r for r in data["rooms.json"]}
    teachers = {t["teacher_id"]: t for t in data["teachers.json"]}
    students = {s["student_id"]: s for s in data["students.json"]}
    courses = {c["course_id"]: c for c in data["courses.json"]}
    sections = {s["section_id"]: s for s in data["sections.json"]}
    events = {e["event_id"]: e for e in data["events.json"]}
    existing_schedule = data.get("existing_schedule.json") or []

    valid_days = set(calendar["days"])
    period_map = {p["period"]: (p["start_minute"], p["end_minute"]) for p in calendar["periods"]}

    # Derive section attendees & demand strictly from students.enrolled_section_ids
    section_students: dict[str, list[str]] = defaultdict(list)
    for st in students.values():
        for sid in st["enrolled_section_ids"]:
            section_students[sid].append(st["student_id"])

    parsed_assignments: list[ScheduleAssignment] = [
        a if isinstance(a, ScheduleAssignment) else ScheduleAssignment.model_validate(a)
        for a in assignments
    ]

    # H01: Every event assigned exactly once, valid slot and room
    by_event: dict[str, list[ScheduleAssignment]] = defaultdict(list)
    for a in parsed_assignments:
        by_event[a.event_id].append(a)
        if a.event_id not in events:
            violations.append(
                ScheduleViolation(
                    constraint_id="H01",
                    entity_id=a.event_id,
                    message=f"Unknown event_id '{a.event_id}'.",
                )
            )
        if a.day not in valid_days or a.period not in period_map:
            violations.append(
                ScheduleViolation(
                    constraint_id="H01",
                    entity_id=a.event_id,
                    message=f"Invalid slot ({a.day}, {a.period}).",
                )
            )
        if a.room_id not in rooms:
            violations.append(
                ScheduleViolation(
                    constraint_id="H01",
                    entity_id=a.event_id,
                    message=f"Unknown room_id '{a.room_id}'.",
                )
            )

    for eid in events:
        cnt = len(by_event.get(eid, []))
        if cnt != 1:
            violations.append(
                ScheduleViolation(
                    constraint_id="H01",
                    entity_id=eid,
                    message=f"Event '{eid}' assigned {cnt} times (expected 1).",
                )
            )

    # Indexes for conflict & travel checks
    room_slots: dict[tuple[str, int, int], list[str]] = defaultdict(list)
    teacher_slots: dict[tuple[str, int, int], list[str]] = defaultdict(list)
    student_slots: dict[tuple[str, int, int], list[str]] = defaultdict(list)
    section_days: dict[str, list[int]] = defaultdict(list)
    teacher_day_events: dict[tuple[str, int], list[tuple[int, int, str, str]]] = defaultdict(list)
    student_day_events: dict[tuple[str, int], list[tuple[int, int, str, str]]] = defaultdict(list)

    room_unavail = {
        rid: {(s["day"], s["period"]) for s in r["unavailable_slots"]}
        for rid, r in rooms.items()
    }
    teacher_unavail = {
        tid: {(s["day"], s["period"]) for s in t["unavailable_slots"]}
        for tid, t in teachers.items()
    }
    student_unavail = {
        uid: {(s["day"], s["period"]) for s in u["unavailable_slots"]}
        for uid, u in students.items()
    }

    for a in parsed_assignments:
        if a.event_id not in events or a.room_id not in rooms or a.period not in period_map:
            continue
        ev = events[a.event_id]
        sec = sections[ev["section_id"]]
        course = courses[sec["course_id"]]
        room = rooms[a.room_id]
        tid = course["teacher_id"]
        attendees = section_students[sec["section_id"]]
        demand = len(attendees)

        # H02: allowed_room_ids & exact room_type
        if a.room_id not in sec["allowed_room_ids"]:
            violations.append(
                ScheduleViolation(
                    constraint_id="H02",
                    entity_id=a.event_id,
                    message=f"Room '{a.room_id}' not in section '{sec['section_id']}' allowed_room_ids.",
                )
            )
        if room["room_type"] != course["room_type"]:
            violations.append(
                ScheduleViolation(
                    constraint_id="H02",
                    entity_id=a.event_id,
                    message=f"Room '{a.room_id}' type {room['room_type']} != required {course['room_type']}.",
                )
            )

        # H03: room capacity >= demand
        if room["capacity"] < demand:
            violations.append(
                ScheduleViolation(
                    constraint_id="H03",
                    entity_id=a.event_id,
                    message=f"Room '{a.room_id}' capacity {room['capacity']} < demand {demand}.",
                )
            )

        # H04: room equipment requirements
        eq = room["equipment"]
        rt = course["room_type"]
        if rt == "COMPUTER" and eq["pc_count"] < demand:
            violations.append(
                ScheduleViolation(
                    constraint_id="H04",
                    entity_id=a.event_id,
                    message=f"COMPUTER room '{a.room_id}' pc_count {eq['pc_count']} < demand {demand}.",
                )
            )
        elif rt == "CHEMISTRY" and eq["chemistry_count"] < demand:
            violations.append(
                ScheduleViolation(
                    constraint_id="H04",
                    entity_id=a.event_id,
                    message=f"CHEMISTRY room '{a.room_id}' chemistry_count {eq['chemistry_count']} < demand {demand}.",
                )
            )
        elif rt == "ELECTRO" and (eq["electro_count"] < demand or not eq["isolated_circuit"]):
            violations.append(
                ScheduleViolation(
                    constraint_id="H04",
                    entity_id=a.event_id,
                    message=f"ELECTRO room '{a.room_id}' fails electro_count/isolated_circuit requirement.",
                )
            )

        # H08: unavailability
        slot = (a.day, a.period)
        if slot in room_unavail[a.room_id]:
            violations.append(
                ScheduleViolation(
                    constraint_id="H08",
                    entity_id=a.event_id,
                    message=f"Room '{a.room_id}' unavailable at slot {slot}.",
                )
            )
        if slot in teacher_unavail[tid]:
            violations.append(
                ScheduleViolation(
                    constraint_id="H08",
                    entity_id=a.event_id,
                    message=f"Teacher '{tid}' unavailable at slot {slot}.",
                )
            )
        for uid in attendees:
            if slot in student_unavail[uid]:
                violations.append(
                    ScheduleViolation(
                        constraint_id="H08",
                        entity_id=a.event_id,
                        message=f"Student '{uid}' unavailable at slot {slot}.",
                    )
                )

        # Accumulate for H05, H06, H07, H09, H10
        room_slots[(a.room_id, a.day, a.period)].append(a.event_id)
        teacher_slots[(tid, a.day, a.period)].append(a.event_id)
        section_days[sec["section_id"]].append(a.day)
        start_m, end_m = period_map[a.period]
        bid = room["building_id"]
        teacher_day_events[(tid, a.day)].append((start_m, end_m, bid, a.event_id))
        for uid in attendees:
            student_slots[(uid, a.day, a.period)].append(a.event_id)
            student_day_events[(uid, a.day)].append((start_m, end_m, bid, a.event_id))

    # H05: Room conflicts
    for (rid, day, per), eids in room_slots.items():
        if len(eids) > 1:
            violations.append(
                ScheduleViolation(
                    constraint_id="H05",
                    entity_id=rid,
                    message=f"Room '{rid}' double-booked at ({day},{per}): {eids}.",
                )
            )

    # H06: Teacher conflicts
    for (tid, day, per), eids in teacher_slots.items():
        if len(eids) > 1:
            violations.append(
                ScheduleViolation(
                    constraint_id="H06",
                    entity_id=tid,
                    message=f"Teacher '{tid}' double-booked at ({day},{per}): {eids}.",
                )
            )

    # H07: Student conflicts
    for (uid, day, per), eids in student_slots.items():
        if len(eids) > 1:
            violations.append(
                ScheduleViolation(
                    constraint_id="H07",
                    entity_id=uid,
                    message=f"Student '{uid}' double-booked at ({day},{per}): {eids}.",
                )
            )

    # H09: distinct_days and block count
    for sid, sec in sections.items():
        course = courses[sec["course_id"]]
        days_list = section_days.get(sid, [])
        if len(days_list) != course["blocks_per_section"]:
            violations.append(
                ScheduleViolation(
                    constraint_id="H09",
                    entity_id=sid,
                    message=f"Section '{sid}' has {len(days_list)} scheduled blocks, expected {course['blocks_per_section']}.",
                )
            )
        if course["distinct_days"] and len(set(days_list)) != len(days_list):
            violations.append(
                ScheduleViolation(
                    constraint_id="H09",
                    entity_id=sid,
                    message=f"Section '{sid}' violates distinct_days=true (days={days_list}).",
                )
            )

    # H10: Travel time between consecutive events on the same day for teachers and students
    def check_travel(entity_kind: str, day_map: dict[tuple[str, int], list[tuple[int, int, str, str]]]) -> None:
        for (ent_id, day), ev_list in day_map.items():
            ordered = sorted(ev_list, key=lambda x: x[0])
            for prev, nxt in zip(ordered, ordered[1:]):
                gap = nxt[0] - prev[1]
                req_travel = buildings[prev[2]]["travel_minutes"][nxt[2]]
                if gap < req_travel:
                    violations.append(
                        ScheduleViolation(
                            constraint_id="H10",
                            entity_id=ent_id,
                            message=(
                                f"{entity_kind} '{ent_id}' day {day}: gap {gap}m between "
                                f"{prev[3]} ({prev[2]}) and {nxt[3]} ({nxt[2]}) < travel_minutes {req_travel}m."
                            ),
                        )
                    )

    check_travel("Teacher", teacher_day_events)
    check_travel("Student", student_day_events)

    # H11: Locked assignments from existing_schedule.json
    for item in existing_schedule:
        if not item.get("locked"):
            continue
        eid = item["event_id"]
        assigned = by_event.get(eid, [])
        if len(assigned) != 1 or (
            assigned[0].day != item["day"]
            or assigned[0].period != item["period"]
            or assigned[0].room_id != item["room_id"]
        ):
            violations.append(
                ScheduleViolation(
                    constraint_id="H11",
                    entity_id=eid,
                    message=f"Locked assignment for '{eid}' was not preserved.",
                )
            )

    return ScheduleCheckReport(
        valid=len(violations) == 0,
        hard_violation_count=len(violations),
        checked_constraints=checked,
        violations=violations,
    )
