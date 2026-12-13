"""Deterministic demonstration tables from reviewed, evidence-backed scheduling facts."""
from collections import Counter, defaultdict
import csv
from dataclasses import dataclass
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
from random import Random
import re
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from pydantic import BaseModel, ConfigDict, Field, model_validator

from campusflow_prep.adapter.campusflow_v1 import _make_cf_id
from campusflow_prep.models.campusflow import CFActivityType, CFCalendar, CFRoomType

HEADERS = {
    "buildings.csv": "building_id,dominant_type",
    "building_travel.csv": "from_building_id,to_building_id,travel_minutes",
    "rooms.csv": "room_id,building_id,room_type,capacity,pc_count,chemistry_count,electro_count,isolated_circuit,board,unavailable_slots",
    "teachers.csv": "teacher_id,unavailable_slots,preferred_periods",
    "groups.csv": "group_id,name",
    "agents.csv": "agent_id,group_id,home_building_id,theme",
    "students.csv": "student_id,group_id,enrolled_section_ids,unavailable_slots",
    "study_plans.csv": "course_code,activity_type,group_id,priority",
    "sections.csv": "course_code,activity_type,section_index,group_ids,allowed_room_ids",
    "planning_ownership.csv": "course_code,activity_type,owner_agent_id,teacher_id,explicit_blocks_per_section,explicit_distinct_days",
}
TABLES = ("dataset_meta.json", "academic_calendar.json", *HEADERS)
EQUIPMENT_COUNTS = ("pc_count", "chemistry_count", "electro_count")
TEACHER_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,159}\Z")
ASSUMPTIONS = [
    "Approved demonstration supplementation. Generated IDs, cohorts, scheduling resources and priorities are synthetic.",
    "Students from the same course cohort attend each required teaching component. Parallel sections partition that cohort.",
    "Generated room, teacher and student availability is unrestricted, with no generated soft preferences.",
    "Generated travel is an illustrative directed matrix, not a campus measurement. Zero denotes the same building only.",
    "Retained user tables are authoritative. Incompatible references and source constraints require review.",
]


class SupplementProfile(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    seed: int = Field(default=42, ge=0, le=2**31 - 1)
    students: int = Field(default=1000, ge=1, le=4000)
    groups: int = Field(default=20, ge=1, le=80)
    owners: int = Field(default=20, ge=1, le=80)
    rooms: int = Field(default=40, ge=1, le=200)
    buildings: int = Field(default=4, ge=1, le=20)
    days: int = Field(default=5, ge=1, le=7)
    slots: int = Field(default=6, ge=1, le=12)
    minutes: int = Field(default=75, ge=15, le=180)

    @model_validator(mode="after")
    def consistent(self):
        if self.students < self.groups or self.groups != self.owners or self.buildings > self.rooms:
            raise ValueError("Every group requires students and its own owner; every building requires a room")
        if 480 + self.slots * self.minutes + 15 * (self.slots - 1) + (30 if self.slots > 3 else 0) > 1440:
            raise ValueError("Calendar extends beyond midnight")
        return self


class SupplementApproval(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    approved: bool
    synthetic_sources_attested: bool = False
    profile: SupplementProfile


@dataclass(frozen=True)
class ComponentFacts:
    code: str
    activity: str
    teacher: str
    room_type: str
    blocks: int
    sections: int
    distinct_days: bool
    students: int | None
    equipment: dict


class SupplementProblem(ValueError):
    def __init__(self, code, **location):
        self.issue = {"code": code, **location}
        super().__init__(code)


def value(field, *, optional=False):
    if field.review_status.value == "manually_corrected":
        return field.value
    if field.classification.value == "observed" and field.evidence:
        return field.value
    if field.classification.value == "derived" and field.transformation_rule and field.evidence:
        return field.value
    if optional and field.classification.value == "missing":
        return None
    raise SupplementProblem("SUPPLEMENT_FACT_REVIEW_REQUIRED")


def read_facts(drafts, calendar):
    facts = {}
    for draft in drafts:
        try:
            code = value(draft.course_code)
            if not isinstance(code, str) or not code.strip() or not value(draft.course_name):
                raise SupplementProblem("SUPPLEMENT_COURSE_IDENTITY_REQUIRED")
            code = code.strip()
        except SupplementProblem as error:
            raise SupplementProblem(error.issue["code"], draft_id=draft.draft_id) from None
        for component in draft.components:
            def fact(name, *, optional=False):
                try:
                    return value(getattr(component, name), optional=optional)
                except SupplementProblem as error:
                    raise SupplementProblem(error.issue["code"], draft_id=draft.draft_id,
                                            component_id=component.component_id, field=name) from None

            activity = fact("activity_type")
            if activity not in {a.value for a in CFActivityType} or (code, activity) in facts:
                raise SupplementProblem("SUPPLEMENT_COMPONENT_IDENTITY_CONFLICT", draft_id=draft.draft_id)
            location = {"draft_id": draft.draft_id, "component_id": component.component_id}
            teachers = fact("teacher_refs")
            if not isinstance(teachers, list) or len(teachers) != 1 or not isinstance(teachers[0], str) or not TEACHER_ID.fullmatch(teachers[0]):
                raise SupplementProblem("SUPPLEMENT_ONE_TEACHER_REQUIRED", **location)
            sections = fact("section_count")
            frequency = fact("frequency")
            duration = fact("duration")
            room_type = fact("room_type")
            distinct = fact("distinct_days")
            if type(sections) is not int or not 1 <= sections <= 200:
                raise SupplementProblem("SUPPLEMENT_SECTION_COUNT_REQUIRED", **location)
            if type(frequency) is not int or not 1 <= frequency <= 84 or component.frequency.unit != "per_week":
                raise SupplementProblem("SUPPLEMENT_WEEKLY_FREQUENCY_REQUIRED", **location)
            unit = component.duration.unit
            exact = type(duration) in (int, float) and (
                unit == "campusflow_blocks" and duration == 1
                or unit == "minutes" and duration == calendar.block_duration_minutes
                or unit == "clock_hours" and duration * 60 == calendar.block_duration_minutes)
            if not exact:
                raise SupplementProblem("SUPPLEMENT_DURATION_CALENDAR_MISMATCH", **location)
            if room_type not in {r.value for r in CFRoomType} or type(distinct) is not bool:
                raise SupplementProblem("SUPPLEMENT_ROOM_OR_DISTINCT_DAYS_REQUIRED", **location)
            student_count = fact("student_count", optional=True)
            if student_count is not None and (type(student_count) is not int or student_count < 1):
                raise SupplementProblem("SUPPLEMENT_ENROLLMENT_REVIEW_REQUIRED", **location)
            equipment = fact("room_equipment_requirements", optional=True)
            if equipment is None or equipment == []:
                equipment = {}
            if (not isinstance(equipment, dict) or set(equipment) - {*EQUIPMENT_COUNTS, "isolated_circuit", "board"}
                    or any(type(equipment[key]) is not int or equipment[key] < 0 for key in EQUIPMENT_COUNTS if key in equipment)
                    or type(equipment.get("isolated_circuit", False)) is not bool
                    or equipment.get("board", "NONE") not in ("NONE", "WHITEBOARD", "SMART")):
                raise SupplementProblem("SUPPLEMENT_UNSUPPORTED_EQUIPMENT_REVIEW", **location)
            facts[code, activity] = ComponentFacts(code, activity, teachers[0], room_type,
                frequency, sections, distinct, student_count, equipment)
    if not facts:
        raise SupplementProblem("SUPPLEMENT_NO_REVIEWED_COMPONENTS")
    return tuple(facts[key] for key in sorted(facts))


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, indent=2) + "\n", encoding="utf-8")


def read_csv(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def compatible(room, facts, size):
    equipment = facts.equipment
    counts = {key: int(room.get(key) or 0) for key in EQUIPMENT_COUNTS}
    for room_type, counter in zip(("COMPUTER", "CHEMISTRY", "ELECTRO"), EQUIPMENT_COUNTS):
        if facts.room_type == room_type and counts[counter] < size:
            return False
    return (room["room_type"] == facts.room_type and int(room["capacity"]) >= size
            and all(counts[key] >= equipment.get(key, 0) for key in EQUIPMENT_COUNTS)
            and (not equipment.get("isolated_circuit") or room.get("isolated_circuit", "").lower() in ("true", "1", "yes"))
            and (equipment.get("board", "NONE") == "NONE" or room.get("board") == equipment["board"]))


def generated_calendar(profile):
    start = 480
    periods = []
    for slot in range(profile.slots):
        periods.append({"period": slot, "start_minute": start, "end_minute": start + profile.minutes})
        start += profile.minutes + (45 if slot == 2 else 15)
    return {"days": list(range(profile.days)), "periods": periods}


def generated_rooms(random, profile, facts, building_ids, capacity_by_type):
    room_types = sorted({f.room_type for f in facts})
    if profile.rooms < len(room_types):
        raise SupplementProblem("SUPPLEMENT_ROOM_PROFILE_TOO_SMALL")
    types = room_types + [room_types[i % len(room_types)] for i in range(profile.rooms - len(room_types))]
    random.shuffle(types)
    needs = defaultdict(dict)
    for fact in facts:
        equipment = needs[fact.room_type]
        for key in EQUIPMENT_COUNTS:
            equipment[key] = max(equipment.get(key, 0), fact.equipment.get(key, 0))
        equipment["isolated_circuit"] = equipment.get("isolated_circuit", False) or fact.equipment.get("isolated_circuit", False)
    boards = {kind: sorted({f.equipment.get("board", "NONE") for f in facts if f.room_type == kind} - {"NONE"}) or ["WHITEBOARD"]
              for kind in room_types}
    counters = Counter()
    rooms = []
    for i, kind in enumerate(types):
        capacity = max(16, capacity_by_type[kind]) + random.randrange(0, 9)
        equipment = needs[kind]
        counts = [max(equipment[key], capacity if kind == special else 0)
                  for key, special in zip(EQUIPMENT_COUNTS, ("COMPUTER", "CHEMISTRY", "ELECTRO"))]
        board = boards[kind][counters[kind] % len(boards[kind])]
        counters[kind] += 1
        rooms.append((f"R:SIM:{i+1:03}", building_ids[i % len(building_ids)], kind, capacity, *counts,
                     str(equipment["isolated_circuit"]).lower(), board, ""))
    return rooms


def generate_tables(drafts, approval, authoritative, directory):
    if not approval.approved:
        raise SupplementProblem("SYNTHETIC_SUPPLEMENTATION_APPROVAL_REQUIRED")
    profile = approval.profile
    supplied = {name: authoritative / name for name in TABLES if authoritative and (authoritative / name).is_file()}
    assumed_missing = {}
    optional = {"rooms.csv": {*EQUIPMENT_COUNTS, "isolated_circuit", "board", "unavailable_slots"},
                "teachers.csv": {"unavailable_slots", "preferred_periods"}, "students.csv": {"unavailable_slots"}}
    for name in optional.keys() & supplied.keys():
        with supplied[name].open(encoding="utf-8-sig", newline="") as stream:
            header = next(csv.reader(stream), [])
        missing = sorted(optional[name] - {column.strip() for column in header})
        if missing:
            assumed_missing[name] = missing
    kind = "synthetic" if approval.synthetic_sources_attested and not supplied else "hybrid"
    calendar_data = json.loads(supplied["academic_calendar.json"].read_text()) if "academic_calendar.json" in supplied else generated_calendar(profile)
    calendar = CFCalendar.model_validate(calendar_data)
    facts = read_facts(drafts, calendar)
    random = Random(profile.seed)
    by_course = defaultdict(list)
    for fact in facts:
        by_course[fact.code].append(fact)

    group_ids = [f"G:SIM:{i+1:03}" for i in range(profile.groups)]
    owner_by_group = {group: f"A:SIM:{i+1:03}" for i, group in enumerate(group_ids)}
    people = [(f"U:SIM:{i+1:05}", group_ids[i % len(group_ids)]) for i in range(profile.students)]
    people_by_group = defaultdict(list)
    for student, group in people:
        people_by_group[group].append((student, group))
    group_order = list(group_ids)
    random.shuffle(group_order)
    populations = {}
    flexible = []
    covered = set()
    for i, (code, components) in enumerate(by_course.items()):
        counts = {f.students for f in components if f.students is not None}
        if len(counts) > 1:
            raise SupplementProblem("SUPPLEMENT_COURSE_ENROLLMENT_CONFLICT", course_code=code)
        offset = i * len(group_order) // len(by_course) if len(by_course) < len(group_order) else i % len(group_order)
        owner_group = group_order[offset]
        ordered_groups = group_order[offset:] + group_order[:offset]
        candidates = [person for group in ordered_groups for person in people_by_group[group]]
        smallest = max(f.sections for f in components)
        if counts:
            total, = counts
            if not smallest <= total <= len(people):
                raise SupplementProblem("SUPPLEMENT_ENROLLMENT_PROFILE_MISMATCH", course_code=code)
            # Keep the owning group represented, then prefer students without a course.
            owner_student = next((person for person in people_by_group[owner_group] if person not in covered), candidates[0])
            ordered = sorted((person for person in candidates if person != owner_student), key=lambda person: person in covered)
            population = [owner_student, *ordered[:total - 1]]
        else:
            flexible.append(code)
            width = max(1, (i + 1) * len(group_order) // len(by_course) - offset) if len(by_course) < len(group_order) else 1
            total = max(smallest, sum(len(people_by_group[group]) for group in ordered_groups[:width]))
            if total > len(people):
                raise SupplementProblem("SUPPLEMENT_ENROLLMENT_PROFILE_MISMATCH", course_code=code)
            population = candidates[:total]
        populations[code] = (owner_group, population)
        covered.update(population)
    unassigned = [person for person in people if person not in covered]
    if unassigned and not flexible and "students.csv" not in supplied:
        raise SupplementProblem("SUPPLEMENT_ENROLLMENT_PROFILE_MISMATCH")
    if flexible:
        for index, person in enumerate(unassigned):
            populations[flexible[index % len(flexible)]][1].append(person)
    capacity_by_type = Counter()
    for fact in facts:
        population = populations[fact.code][1]
        capacity_by_type[fact.room_type] = max(capacity_by_type[fact.room_type], ceil(len(population) / fact.sections))

    building_ids = [f"B:SIM:{i+1:03}" for i in range(profile.buildings)]
    if "buildings.csv" in supplied:
        building_ids = [row["building_id"] for row in read_csv(supplied["buildings.csv"])]
    if not building_ids:
        raise SupplementProblem("SUPPLEMENT_BUILDINGS_REQUIRED")
    room_rows = [] if "rooms.csv" in supplied else generated_rooms(random, profile, facts, building_ids, capacity_by_type)
    room_headers = HEADERS["rooms.csv"].split(",")
    rooms = read_csv(supplied["rooms.csv"]) if "rooms.csv" in supplied else [dict(zip(room_headers, row)) for row in room_rows]
    group_defaults = [(group, f"Simulation cohort {i+1}") for i, group in enumerate(group_ids)]
    rows = {
        "buildings.csv": [(building, next((r["room_type"] for r in rooms if r["building_id"] == building), "BASIC")) for building in building_ids],
        "building_travel.csv": [(a, b, 0 if a == b else 5 + random.randrange(0, 8)) for a in building_ids for b in building_ids],
        "rooms.csv": room_rows,
        "teachers.csv": [(teacher, "", "") for teacher in sorted({f.teacher for f in facts})],
        "groups.csv": group_defaults,
        "agents.csv": [(owner_by_group[group], group, building_ids[i % len(building_ids)], name)
                       for i, (group, name) in enumerate(group_defaults)],
        "sections.csv": [], "study_plans.csv": [], "planning_ownership.csv": [],
    }
    enrollments = defaultdict(list)
    for fact in facts:
        owner_group, population = populations[fact.code]
        groups = sorted({group for _, group in population})
        rows["study_plans.csv"].extend((fact.code, fact.activity, group, "P") for group in groups)
        rows["planning_ownership.csv"].append((fact.code, fact.activity, owner_by_group[owner_group], fact.teacher,
                                               fact.blocks, str(fact.distinct_days).lower()))
        for index in range(fact.sections):
            students = population[index::fact.sections]
            possible = [room["room_id"] for room in rooms if compatible(room, fact, len(students))]
            if not possible and "sections.csv" not in supplied:
                raise SupplementProblem("SUPPLEMENT_NO_COMPATIBLE_ROOM", course_code=fact.code, activity_type=fact.activity)
            section = _make_cf_id(f"S:{fact.code}:{fact.activity.upper()}:{index+1}")
            for student, _ in students:
                enrollments[student].append(section)
            rows["sections.csv"].append((fact.code, fact.activity, index+1, ";".join(sorted({g for _, g in students})), ";".join(possible)))
    rows["students.csv"] = [(student, group, ";".join(enrollments[student]), "") for student, group in people]

    identity = {"profile": profile.model_dump(), "sources": sorted({d.source_sha256 for d in drafts}),
                "facts": [(f.code,f.activity,f.teacher,f.room_type,f.sections,f.blocks,f.distinct_days,f.students,f.equipment) for f in facts],
                "supplied": {name: sha256(path.read_bytes()).hexdigest() for name, path in supplied.items()}, "kind": kind}
    tag = sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()[:16]
    meta = {"dataset_id": f"SIM:SUPPLEMENT:{tag}", "revision": 1,
            "name": "CampusFlow syllabus demonstration", "academic_period": "SIMULATION",
            "data_kind": kind, "include_provenance": True, "provenance_notes": ASSUMPTIONS + [
                f"Deterministic profile: {json.dumps(profile.model_dump(), sort_keys=True)}",
                "Supplied tables retained: " + (", ".join(sorted(supplied)) or "none"),
                "Teacher identity, activity, section count, room constraints, distinct days and weekly blocks are extracted or reviewed.",
            ]}
    if assumed_missing:
        meta["provenance_notes"].append("Missing optional supplied columns use empty availability/preferences and zero/none equipment: "
                                        + json.dumps(assumed_missing, sort_keys=True))
    if "dataset_meta.json" in supplied:
        authoritative_meta = json.loads(supplied["dataset_meta.json"].read_text())
        if authoritative_meta.get("data_kind") != kind or authoritative_meta.get("include_provenance") is not True:
            raise SupplementProblem("SUPPLEMENT_METADATA_CLASSIFICATION_CONFLICT", file="dataset_meta.json")
    directory.mkdir()
    for name in TABLES:
        target = directory / name
        if name in supplied:
            target.write_bytes(supplied[name].read_bytes())
        elif name == "dataset_meta.json":
            write_json(target, meta)
        elif name == "academic_calendar.json":
            write_json(target, calendar_data)
        else:
            with target.open("w", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream, lineterminator="\n")
                writer.writerow(HEADERS[name].split(","))
                writer.writerows(rows[name])
    verify_authoritative(directory, supplied, facts, rooms)
    return {"kind": kind, "profile": profile.model_dump(), "assumptions": ASSUMPTIONS,
            "optional_columns_assumed": assumed_missing,
            "tables": {name: "supplied" if name in supplied else
                        "derived" if name in {"teachers.csv", "sections.csv", "planning_ownership.csv"} else "generated"
                        for name in TABLES}, "courses": len(by_course), "components": len(facts),
            "sections": sum(f.sections for f in facts), "events": sum(f.sections*f.blocks for f in facts)}


def verify_authoritative(directory, supplied, facts, rooms):
    if "planning_ownership.csv" in supplied:
        by_component = {(r["course_code"], r["activity_type"]): r for r in read_csv(directory / "planning_ownership.csv")}
        for fact in facts:
            row = by_component.get((fact.code, fact.activity), {})
            if (row.get("teacher_id") != fact.teacher or row.get("explicit_blocks_per_section", "") not in ("", str(fact.blocks))
                    or row.get("explicit_distinct_days", "").lower() not in ("", str(fact.distinct_days).lower())):
                raise SupplementProblem("SUPPLEMENT_SOURCE_BINDING_CONFLICT", course_code=fact.code, activity_type=fact.activity)
    if "sections.csv" in supplied or "students.csv" in supplied:
        sections = defaultdict(list)
        enrollment = Counter(sec for student in read_csv(directory / "students.csv")
                             for sec in student.get("enrolled_section_ids", "").split(";") if sec)
        room_by_id = {room["room_id"]: room for room in rooms}
        for row in read_csv(directory / "sections.csv"):
            sections[row["course_code"], row["activity_type"]].append(row)
        for fact in facts:
            group = sections[fact.code, fact.activity]
            if len(group) != fact.sections:
                raise SupplementProblem("SUPPLEMENT_SOURCE_SECTION_COUNT_CONFLICT", course_code=fact.code, activity_type=fact.activity)
            students = 0
            for section in group:
                section_id = _make_cf_id(f'S:{fact.code}:{fact.activity.upper()}:{section["section_index"]}')
                size = enrollment[section_id]
                students += size
                ids = section.get("allowed_room_ids", "").split(";")
                if not all(room_id in room_by_id and compatible(room_by_id[room_id], fact, size) for room_id in ids):
                    raise SupplementProblem("SUPPLEMENT_SOURCE_ROOM_CONFLICT", course_code=fact.code, activity_type=fact.activity)
            if fact.students is not None and students != fact.students:
                raise SupplementProblem("SUPPLEMENT_COURSE_ENROLLMENT_CONFLICT", course_code=fact.code)


def package_tables(directory, target):
    with ZipFile(target, "w", compression=ZIP_DEFLATED) as archive:
        for name in TABLES:
            entry = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
            entry.compress_type = ZIP_DEFLATED
            archive.writestr(entry, (directory / name).read_bytes())
