"""Deterministic importer converting structured supplementary tables (CSV/JSON)
into an ExternalSchedulingContext for CampusFlowAdapter.

No LLMs are used here. All parsing, ID checks, and relationship checks are deterministic.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from campusflow_prep.models.campusflow import (
    CFActivityType,
    CFAgent,
    CFBoardType,
    CFBuilding,
    CFCalendar,
    CFDataKind,
    CFGroup,
    CFPriority,
    CFRoom,
    CFRoomEquipment,
    CFRoomType,
    CFSlot,
    CFStudent,
    CFTeacher,
    ComponentSchedulingBinding,
    ExternalSchedulingContext,
)
from campusflow_prep.models.course_draft import CourseDraft


class SupplementaryImportIssue(BaseModel):
    """Structured diagnostic emitted during deterministic supplementary data import."""

    model_config = ConfigDict(extra="forbid")

    severity: Literal["ERROR", "WARNING"]
    code: str
    file: str
    row: int | None = None
    entity_id: str | None = None
    message: str


class SupplementaryImportResult(BaseModel):
    """Outcome of loading and validating supplementary scheduling tables."""

    model_config = ConfigDict(extra="forbid")

    ok: bool
    context: ExternalSchedulingContext | None = None
    provenance_notes: list[str] = Field(default_factory=list)
    files_loaded: list[str] = Field(default_factory=list)
    issues: list[SupplementaryImportIssue] = Field(default_factory=list)


def _read_csv_rows(path: Path) -> list[tuple[int, dict[str, str]]]:
    rows: list[tuple[int, dict[str, str]]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        for row_num, row in enumerate(reader, start=2):
            cleaned = {
                (k.strip() if k else ""): (v.strip() if v is not None else "")
                for k, v in row.items()
            }
            if any(cleaned.values()):
                rows.append((row_num, cleaned))
    return rows


def _parse_bool(raw: str, *, field: str, file: str, row: int) -> bool:
    low = raw.strip().lower()
    if low in ("true", "1", "yes"):
        return True
    if low in ("false", "0", "no"):
        return False
    raise ValueError(f"{file}:{row} field '{field}' must be boolean (true/false), got '{raw}'")


def _parse_optional_bool(raw: str, *, field: str, file: str, row: int) -> bool | None:
    if not raw.strip():
        return None
    return _parse_bool(raw, field=field, file=file, row=row)


def _parse_int(raw: str, *, field: str, file: str, row: int) -> int:
    try:
        return int(raw.strip())
    except ValueError as exc:
        raise ValueError(f"{file}:{row} field '{field}' must be integer, got '{raw}'") from exc


def _parse_optional_int(raw: str, *, field: str, file: str, row: int) -> int | None:
    if not raw.strip():
        return None
    return _parse_int(raw, field=field, file=file, row=row)


def _parse_list(raw: str, sep: str = ";") -> list[str]:
    if not raw.strip():
        return []
    return [item.strip() for item in raw.split(sep) if item.strip()]


def _parse_slots(raw: str, *, file: str, row: int) -> list[CFSlot]:
    """Parse semicolon-separated 'day:period' entries (e.g. '0:0;2:3')."""
    slots: list[CFSlot] = []
    for token in _parse_list(raw, ";"):
        if ":" not in token:
            raise ValueError(f"{file}:{row} invalid slot '{token}', expected 'day:period'")
        d_str, p_str = token.split(":", 1)
        slots.append(
            CFSlot(
                day=_parse_int(d_str, field="day", file=file, row=row),
                period=_parse_int(p_str, field="period", file=file, row=row),
            )
        )
    return slots


def load_supplementary_context(
    input_dir: Path,
    *,
    drafts: list[CourseDraft] | None = None,
) -> SupplementaryImportResult:
    """Load supplementary CSV/JSON files from input_dir into ExternalSchedulingContext.

    Expected files inside input_dir:
      - dataset_meta.json
      - academic_calendar.json
      - buildings.csv
      - building_travel.csv
      - rooms.csv
      - teachers.csv
      - groups.csv
      - agents.csv
      - students.csv
      - study_plans.csv
      - sections.csv
      - planning_ownership.csv
    """
    base = Path(input_dir)
    issues: list[SupplementaryImportIssue] = []
    files_loaded: list[str] = []
    provenance_notes: list[str] = []

    required_files = [
        "dataset_meta.json",
        "academic_calendar.json",
        "buildings.csv",
        "building_travel.csv",
        "rooms.csv",
        "teachers.csv",
        "groups.csv",
        "agents.csv",
        "students.csv",
        "study_plans.csv",
        "sections.csv",
        "planning_ownership.csv",
    ]
    for fname in required_files:
        if not (base / fname).exists():
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="MISSING_SUPPLEMENTARY_FILE",
                    file=fname,
                    message=f"Required supplementary file '{fname}' is missing in {base}.",
                )
            )
    if issues:
        return SupplementaryImportResult(ok=False, issues=issues)

    # 1. dataset_meta.json
    try:
        meta = json.loads((base / "dataset_meta.json").read_text(encoding="utf-8"))
        files_loaded.append("dataset_meta.json")
        if isinstance(meta.get("provenance_notes"), list):
            provenance_notes = [str(n) for n in meta["provenance_notes"]]
    except Exception as exc:
        issues.append(
            SupplementaryImportIssue(
                severity="ERROR",
                code="INVALID_JSON",
                file="dataset_meta.json",
                message=f"Failed to parse dataset_meta.json: {exc}",
            )
        )
        return SupplementaryImportResult(ok=False, issues=issues)

    # 2. academic_calendar.json
    calendar: CFCalendar | None = None
    try:
        cal_raw = json.loads((base / "academic_calendar.json").read_text(encoding="utf-8"))
        calendar = CFCalendar.model_validate(cal_raw)
        files_loaded.append("academic_calendar.json")
    except Exception as exc:
        issues.append(
            SupplementaryImportIssue(
                severity="ERROR",
                code="INVALID_CALENDAR",
                file="academic_calendar.json",
                message=f"Invalid academic_calendar.json: {exc}",
            )
        )

    # 3. buildings.csv + building_travel.csv
    building_dom: dict[str, CFRoomType] = {}
    for row_num, row in _read_csv_rows(base / "buildings.csv"):
        bid = row.get("building_id", "")
        if not bid:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="MISSING_ID",
                    file="buildings.csv",
                    row=row_num,
                    message="Empty building_id.",
                )
            )
            continue
        if bid in building_dom:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="buildings.csv",
                    row=row_num,
                    entity_id=bid,
                    message=f"Duplicate building_id '{bid}'.",
                )
            )
            continue
        try:
            building_dom[bid] = CFRoomType(row.get("dominant_type", ""))
        except ValueError as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_ENUM",
                    file="buildings.csv",
                    row=row_num,
                    entity_id=bid,
                    message=str(exc),
                )
            )
    files_loaded.append("buildings.csv")

    travel_map: dict[str, dict[str, int]] = {bid: {} for bid in building_dom}
    for row_num, row in _read_csv_rows(base / "building_travel.csv"):
        src = row.get("from_building_id", "")
        dst = row.get("to_building_id", "")
        if src not in building_dom or dst not in building_dom:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="building_travel.csv",
                    row=row_num,
                    entity_id=f"{src}->{dst}",
                    message=f"Unknown building reference in travel matrix: '{src}' -> '{dst}'.",
                )
            )
            continue
        try:
            mins = _parse_int(
                row.get("travel_minutes", ""),
                field="travel_minutes",
                file="building_travel.csv",
                row=row_num,
            )
            if dst in travel_map[src]:
                issues.append(
                    SupplementaryImportIssue(
                        severity="ERROR",
                        code="DUPLICATE_ID",
                        file="building_travel.csv",
                        row=row_num,
                        entity_id=f"{src}->{dst}",
                        message=f"Duplicate travel entry '{src}' -> '{dst}'.",
                    )
                )
            else:
                travel_map[src][dst] = mins
        except ValueError as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_VALUE",
                    file="building_travel.csv",
                    row=row_num,
                    message=str(exc),
                )
            )
    files_loaded.append("building_travel.csv")

    buildings: list[CFBuilding] = []
    for bid, dom in building_dom.items():
        try:
            buildings.append(
                CFBuilding(
                    building_id=bid,
                    dominant_type=dom,
                    travel_minutes=travel_map[bid],
                )
            )
        except ValidationError as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="SCHEMA_ERROR",
                    file="buildings.csv",
                    entity_id=bid,
                    message=str(exc),
                )
            )

    # 4. rooms.csv
    rooms: list[CFRoom] = []
    rooms_by_id: dict[str, CFRoom] = {}
    for row_num, row in _read_csv_rows(base / "rooms.csv"):
        rid = row.get("room_id", "")
        if rid in rooms_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="rooms.csv",
                    row=row_num,
                    entity_id=rid,
                    message=f"Duplicate room_id '{rid}'.",
                )
            )
            continue
        bid = row.get("building_id", "")
        if bid not in building_dom:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="rooms.csv",
                    row=row_num,
                    entity_id=rid,
                    message=f"Room '{rid}' references unknown building '{bid}'.",
                )
            )
            continue
        try:
            room = CFRoom(
                room_id=rid,
                building_id=bid,
                room_type=CFRoomType(row.get("room_type", "")),
                capacity=_parse_int(row.get("capacity", ""), field="capacity", file="rooms.csv", row=row_num),
                equipment=CFRoomEquipment(
                    pc_count=_parse_int(row.get("pc_count", "0"), field="pc_count", file="rooms.csv", row=row_num),
                    chemistry_count=_parse_int(row.get("chemistry_count", "0"), field="chemistry_count", file="rooms.csv", row=row_num),
                    electro_count=_parse_int(row.get("electro_count", "0"), field="electro_count", file="rooms.csv", row=row_num),
                    isolated_circuit=_parse_bool(row.get("isolated_circuit", "false"), field="isolated_circuit", file="rooms.csv", row=row_num),
                    board=CFBoardType(row.get("board", "NONE")),
                ),
                unavailable_slots=_parse_slots(row.get("unavailable_slots", ""), file="rooms.csv", row=row_num),
            )
            rooms.append(room)
            rooms_by_id[rid] = room
        except Exception as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_ROOM",
                    file="rooms.csv",
                    row=row_num,
                    entity_id=rid,
                    message=str(exc),
                )
            )
    files_loaded.append("rooms.csv")

    # 5. teachers.csv
    teachers: list[CFTeacher] = []
    teachers_by_id: dict[str, CFTeacher] = {}
    for row_num, row in _read_csv_rows(base / "teachers.csv"):
        tid = row.get("teacher_id", "")
        if tid in teachers_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="teachers.csv",
                    row=row_num,
                    entity_id=tid,
                    message=f"Duplicate teacher_id '{tid}'.",
                )
            )
            continue
        try:
            pref = [
                _parse_int(p, field="preferred_periods", file="teachers.csv", row=row_num)
                for p in _parse_list(row.get("preferred_periods", ""), ";")
            ]
            teacher = CFTeacher(
                teacher_id=tid,
                course_ids=[],
                unavailable_slots=_parse_slots(row.get("unavailable_slots", ""), file="teachers.csv", row=row_num),
                preferred_periods=pref,
            )
            teachers.append(teacher)
            teachers_by_id[tid] = teacher
        except Exception as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_TEACHER",
                    file="teachers.csv",
                    row=row_num,
                    entity_id=tid,
                    message=str(exc),
                )
            )
    files_loaded.append("teachers.csv")

    # 6. groups.csv
    groups: list[CFGroup] = []
    groups_by_id: dict[str, CFGroup] = {}
    for row_num, row in _read_csv_rows(base / "groups.csv"):
        gid = row.get("group_id", "")
        if gid in groups_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="groups.csv",
                    row=row_num,
                    entity_id=gid,
                    message=f"Duplicate group_id '{gid}'.",
                )
            )
            continue
        try:
            grp = CFGroup(group_id=gid, name=row.get("name", ""))
            groups.append(grp)
            groups_by_id[gid] = grp
        except Exception as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_GROUP",
                    file="groups.csv",
                    row=row_num,
                    entity_id=gid,
                    message=str(exc),
                )
            )
    files_loaded.append("groups.csv")

    # 7. agents.csv
    agents: list[CFAgent] = []
    agents_by_id: dict[str, CFAgent] = {}
    for row_num, row in _read_csv_rows(base / "agents.csv"):
        aid = row.get("agent_id", "")
        gid = row.get("group_id", "")
        hbid = row.get("home_building_id", "")
        if aid in agents_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="agents.csv",
                    row=row_num,
                    entity_id=aid,
                    message=f"Duplicate agent_id '{aid}'.",
                )
            )
            continue
        if gid not in groups_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="agents.csv",
                    row=row_num,
                    entity_id=aid,
                    message=f"Agent '{aid}' references unknown group_id '{gid}'.",
                )
            )
            continue
        if hbid not in building_dom:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="agents.csv",
                    row=row_num,
                    entity_id=aid,
                    message=f"Agent '{aid}' references unknown home_building_id '{hbid}'.",
                )
            )
            continue
        try:
            ag = CFAgent(
                agent_id=aid,
                group_id=gid,
                home_building_id=hbid,
                theme=row.get("theme", ""),
                memberships=[],
            )
            agents.append(ag)
            agents_by_id[aid] = ag
        except Exception as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_AGENT",
                    file="agents.csv",
                    row=row_num,
                    entity_id=aid,
                    message=str(exc),
                )
            )
    files_loaded.append("agents.csv")

    # 8. students.csv
    students: list[CFStudent] = []
    seen_students: set[str] = set()
    for row_num, row in _read_csv_rows(base / "students.csv"):
        sid = row.get("student_id", "")
        gid = row.get("group_id", "")
        if sid in seen_students:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="students.csv",
                    row=row_num,
                    entity_id=sid,
                    message=f"Duplicate student_id '{sid}'.",
                )
            )
            continue
        if gid not in groups_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="students.csv",
                    row=row_num,
                    entity_id=sid,
                    message=f"Student '{sid}' references unknown group_id '{gid}'.",
                )
            )
            continue
        seen_students.add(sid)
        try:
            st = CFStudent(
                student_id=sid,
                group_id=gid,
                enrolled_section_ids=_parse_list(row.get("enrolled_section_ids", ""), ";"),
                unavailable_slots=_parse_slots(row.get("unavailable_slots", ""), file="students.csv", row=row_num),
            )
            students.append(st)
        except Exception as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_STUDENT",
                    file="students.csv",
                    row=row_num,
                    entity_id=sid,
                    message=str(exc),
                )
            )
    files_loaded.append("students.csv")

    # 9. study_plans.csv -> (course_code, activity_type) -> {group_id: priority}
    study_priorities: dict[tuple[str, str], dict[str, CFPriority]] = defaultdict(dict)
    for row_num, row in _read_csv_rows(base / "study_plans.csv"):
        code = row.get("course_code", "")
        act = row.get("activity_type", "")
        gid = row.get("group_id", "")
        prio_raw = row.get("priority", "")
        if gid not in groups_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="study_plans.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=f"Study plan references unknown group_id '{gid}'.",
                )
            )
            continue
        try:
            CFActivityType(act)
            prio = CFPriority(prio_raw)
        except ValueError as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_ENUM",
                    file="study_plans.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=str(exc),
                )
            )
            continue
        key = (code, act)
        if gid in study_priorities[key] and study_priorities[key][gid] != prio:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="CONFLICTING_PRIORITY",
                    file="study_plans.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}:{gid}",
                    message=f"Conflicting priorities for '{code}:{act}' group '{gid}'.",
                )
            )
        else:
            study_priorities[key][gid] = prio
    files_loaded.append("study_plans.csv")

    # 10. sections.csv -> (course_code, activity_type) -> list of (section_index, group_ids, allowed_room_ids)
    sections_by_comp: dict[tuple[str, str], list[tuple[int, list[str], list[str]]]] = defaultdict(list)
    for row_num, row in _read_csv_rows(base / "sections.csv"):
        code = row.get("course_code", "")
        act = row.get("activity_type", "")
        try:
            CFActivityType(act)
            sec_idx = _parse_int(row.get("section_index", "1"), field="section_index", file="sections.csv", row=row_num)
        except ValueError as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_SECTION",
                    file="sections.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=str(exc),
                )
            )
            continue
        gids = _parse_list(row.get("group_ids", ""), ";")
        rids = _parse_list(row.get("allowed_room_ids", ""), ";")
        for g in gids:
            if g not in groups_by_id:
                issues.append(
                    SupplementaryImportIssue(
                        severity="ERROR",
                        code="UNKNOWN_REFERENCE",
                        file="sections.csv",
                        row=row_num,
                        entity_id=f"{code}:{act}:{sec_idx}",
                        message=f"Section references unknown group_id '{g}'.",
                    )
                )
        for r in rids:
            if r not in rooms_by_id:
                issues.append(
                    SupplementaryImportIssue(
                        severity="ERROR",
                        code="UNKNOWN_ROOM_ID",
                        file="sections.csv",
                        row=row_num,
                        entity_id=f"{code}:{act}:{sec_idx}",
                        message=f"Section references unknown room_id '{r}'.",
                    )
                )
        sections_by_comp[(code, act)].append((sec_idx, gids, rids))
    files_loaded.append("sections.csv")

    # 11. planning_ownership.csv -> ComponentSchedulingBinding list
    bindings: list[ComponentSchedulingBinding] = []
    seen_comp_keys: set[tuple[str, str]] = set()

    # Optional cross-check against extracted drafts for conflicts (teacher, section count, room type)
    draft_comp_map: dict[tuple[str, str], tuple[CourseDraft, Any]] = {}
    for d in drafts or []:
        c_code = d.course_code.value
        if isinstance(c_code, str) and c_code.strip():
            for comp in d.components:
                act = comp.activity_type.value
                if isinstance(act, str):
                    draft_comp_map[(c_code.strip(), act)] = (d, comp)

    for row_num, row in _read_csv_rows(base / "planning_ownership.csv"):
        code = row.get("course_code", "")
        act = row.get("activity_type", "")
        owner_id = row.get("owner_agent_id", "")
        teacher_id = row.get("teacher_id", "")
        key = (code, act)

        if key in seen_comp_keys:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="planning_ownership.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=f"Duplicate ownership row for '{code}:{act}'.",
                )
            )
            continue
        seen_comp_keys.add(key)

        if owner_id not in agents_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="planning_ownership.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=f"Unknown owner_agent_id '{owner_id}'.",
                )
            )
            continue
        if teacher_id not in teachers_by_id:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="UNKNOWN_REFERENCE",
                    file="planning_ownership.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=f"Unknown teacher_id '{teacher_id}'.",
                )
            )
            continue

        sec_rows = sorted(sections_by_comp.get(key, []), key=lambda x: x[0])
        if not sec_rows:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="MISSING_SECTIONS",
                    file="sections.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=f"No section definitions found for '{code}:{act}'.",
                )
            )
            continue

        prios = study_priorities.get(key, {})
        if not prios:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="MISSING_STUDY_PLAN",
                    file="study_plans.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=f"No group priority entries found in study_plans.csv for '{code}:{act}'.",
                )
            )
            continue

        # Validate consistent allowed_room_ids across sections of the same component
        allowed_rooms: list[str] = []
        seen_r: set[str] = set()
        sec_groups: list[list[str]] = []
        for _, gids, rids in sec_rows:
            sec_groups.append(gids)
            for r in rids:
                if r not in seen_r:
                    seen_r.add(r)
                    allowed_rooms.append(r)

        # Cross-check against extracted CourseDraft when supplied
        if key in draft_comp_map:
            _, comp = draft_comp_map[key]
            extracted_teachers = comp.teacher_refs.value
            if isinstance(extracted_teachers, list) and extracted_teachers:
                if teacher_id not in extracted_teachers:
                    issues.append(
                        SupplementaryImportIssue(
                            severity="ERROR",
                            code="CONFLICTING_TEACHER",
                            file="planning_ownership.csv",
                            row=row_num,
                            entity_id=f"{code}:{act}",
                            message=(
                                f"Teacher conflict for '{code}:{act}': syllabus extracted "
                                f"{extracted_teachers}, supplementary planning_ownership.csv specifies '{teacher_id}'."
                            ),
                        )
                    )
            extracted_sections = comp.section_count.value
            if isinstance(extracted_sections, int) and extracted_sections != len(sec_groups):
                issues.append(
                    SupplementaryImportIssue(
                        severity="ERROR",
                        code="CONFLICTING_SECTION_COUNT",
                        file="sections.csv",
                        row=row_num,
                        entity_id=f"{code}:{act}",
                        message=(
                            f"Section count conflict for '{code}:{act}': syllabus extracted "
                            f"{extracted_sections}, sections.csv defines {len(sec_groups)}."
                        ),
                    )
                )
            extracted_room_type = comp.room_type.value
            if isinstance(extracted_room_type, str) and extracted_room_type != "UNKNOWN":
                for r in allowed_rooms:
                    room_obj = rooms_by_id.get(r)
                    if room_obj and room_obj.room_type.value != extracted_room_type:
                        issues.append(
                            SupplementaryImportIssue(
                                severity="ERROR",
                                code="CONFLICTING_ROOM_TYPE",
                                file="sections.csv",
                                row=row_num,
                                entity_id=f"{code}:{act}",
                                message=(
                                    f"Allowed room '{r}' has type {room_obj.room_type.value}, "
                                    f"conflicting with extracted syllabus room_type {extracted_room_type}."
                                ),
                            )
                        )

        try:
            exp_blocks = _parse_optional_int(
                row.get("explicit_blocks_per_section", ""),
                field="explicit_blocks_per_section",
                file="planning_ownership.csv",
                row=row_num,
            )
            exp_distinct = _parse_optional_bool(
                row.get("explicit_distinct_days", ""),
                field="explicit_distinct_days",
                file="planning_ownership.csv",
                row=row_num,
            )
            bindings.append(
                ComponentSchedulingBinding(
                    course_code=code,
                    activity_type=CFActivityType(act),
                    course_id=row.get("course_id") or None,
                    owner_agent_id=owner_id,
                    teacher_id=teacher_id,
                    group_priorities=prios,
                    section_groups=sec_groups,
                    allowed_room_ids=allowed_rooms,
                    section_room_ids=[rids for _, _, rids in sec_rows],
                    explicit_blocks_per_section=exp_blocks,
                    explicit_distinct_days=exp_distinct,
                )
            )
        except Exception as exc:
            issues.append(
                SupplementaryImportIssue(
                    severity="ERROR",
                    code="INVALID_OWNERSHIP",
                    file="planning_ownership.csv",
                    row=row_num,
                    entity_id=f"{code}:{act}",
                    message=str(exc),
                )
            )
    files_loaded.append("planning_ownership.csv")

    if any(i.severity == "ERROR" for i in issues) or calendar is None:
        return SupplementaryImportResult(
            ok=False,
            provenance_notes=provenance_notes,
            files_loaded=files_loaded,
            issues=issues,
        )

    try:
        context = ExternalSchedulingContext(
            dataset_id=str(meta["dataset_id"]),
            revision=int(meta.get("revision", 1)),
            name=str(meta["name"]),
            academic_period=str(meta["academic_period"]),
            data_kind=CFDataKind(meta.get("data_kind", "synthetic")),
            calendar=calendar,
            buildings=buildings,
            rooms=rooms,
            teachers=teachers,
            groups=groups,
            students=students,
            agents=agents,
            component_bindings=bindings,
            allow_academic_hour_conversion_minutes=meta.get("allow_academic_hour_conversion_minutes"),
            include_provenance=bool(meta.get("include_provenance", True)),
        )
    except Exception as exc:
        issues.append(
            SupplementaryImportIssue(
                severity="ERROR",
                code="CONTEXT_VALIDATION_ERROR",
                file="dataset_meta.json",
                message=str(exc),
            )
        )
        return SupplementaryImportResult(
            ok=False,
            provenance_notes=provenance_notes,
            files_loaded=files_loaded,
            issues=issues,
        )

    return SupplementaryImportResult(
        ok=True,
        context=context,
        provenance_notes=provenance_notes,
        files_loaded=files_loaded,
        issues=issues,
    )
