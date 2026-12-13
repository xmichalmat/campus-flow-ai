"""Server-side persistent dataset editor drafts, teacher competencies sidecar, and immutable revision publishing."""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import tempfile
from time import time
from typing import Annotated, Literal
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from pydantic import Field, StringConstraints

from campusflow.phase6_4.domain import FORMAT, Id as DomainId
from campusflow.phase6_4.importer import load, validate

from .contracts import RequestId, Strict
from .manager import APIError, stable
from .settings import write_private_json
from .storage import private_directory, private_read

MAX_DRAFTS = 32
ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}\Z")
TEXT_PATTERN = re.compile(r"^[^\x00-\x1f\x7f-\x9f]+\Z")
ROOM_TYPES = frozenset({"BASIC", "COMPUTER", "CHEMISTRY", "ELECTRO"})
BOARDS = frozenset({"NONE", "WHITEBOARD", "SMART"})


class SlotInput(Strict):
    day: Annotated[int, Field(ge=0, le=6)]
    period: Annotated[int, Field(ge=0, le=64)]


class EquipmentInput(Strict):
    pc_count: Annotated[int, Field(ge=0, le=10000)]
    chemistry_count: Annotated[int, Field(ge=0, le=10000)]
    electro_count: Annotated[int, Field(ge=0, le=10000)]
    isolated_circuit: bool
    board: Literal["NONE", "WHITEBOARD", "SMART"]


class DraftMutateRequest(Strict):
    request_id: RequestId
    expected_draft_revision: Annotated[int, Field(ge=0)]
    operations: Annotated[list[dict], Field(min_length=1, max_length=64)]


class DraftSaveRequest(Strict):
    request_id: RequestId
    expected_draft_revision: Annotated[int, Field(ge=0)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None
    academic_period: Annotated[str, StringConstraints(min_length=1, max_length=80)] | None = None
    revision: Annotated[int, Field(ge=1, le=100000)] | None = None


def _canonical_json_bytes(value) -> bytes:
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode("utf-8")


def _slot_key(slot: dict) -> tuple[int, int]:
    return int(slot["day"]), int(slot["period"])


def _normalize_slots(slots, valid_slots, *, file, field):
    if not isinstance(slots, list):
        raise APIError(422, "INVALID_SLOT", issues=[{"code": "INVALID_SLOT", "file": file, "field": field}])
    seen = set()
    out = []
    for item in slots:
        if not isinstance(item, dict) or type(item.get("day")) is not int or type(item.get("period")) is not int:
            raise APIError(422, "INVALID_SLOT", issues=[{"code": "INVALID_SLOT", "file": file, "field": field}])
        key = (item["day"], item["period"])
        if key not in valid_slots:
            raise APIError(422, "UNKNOWN_CALENDAR_SLOT", issues=[{"code": "UNKNOWN_CALENDAR_SLOT", "file": file, "field": field}])
        if key not in seen:
            seen.add(key)
            out.append({"day": item["day"], "period": item["period"]})
    out.sort(key=lambda s: (s["day"], s["period"]))
    return out


def _normalize_periods(periods, valid_periods, *, file, field):
    if not isinstance(periods, list):
        raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": file, "field": field}])
    seen = set()
    out = []
    for p in periods:
        if type(p) is not int or p not in valid_periods:
            raise APIError(422, "UNKNOWN_CALENDAR_PERIOD", issues=[{"code": "UNKNOWN_CALENDAR_PERIOD", "file": file, "field": field}])
        if p not in seen:
            seen.add(p)
            out.append(p)
    out.sort()
    return out


def _pointer_resolves(plain_map: dict, filename: str, pointer: str) -> bool:
    if filename not in plain_map:
        return False
    value = plain_map[filename]
    if not pointer:
        return True
    if not pointer.startswith("/") or re.search(r"~(?![01])", pointer):
        return False
    try:
        for item in pointer.split("/")[1:]:
            token = item.replace("~1", "/").replace("~0", "~")
            if isinstance(value, list):
                if not re.fullmatch(r"0|[1-9][0-9]*", token):
                    return False
                value = value[int(token)]
            elif isinstance(value, dict):
                value = value[token]
            else:
                return False
        return True
    except (KeyError, IndexError, ValueError):
        return False


class DatasetEditor:
    """Manages persistent dataset editor drafts and revision-bound local teacher competencies."""

    def __init__(self, manager):
        self.manager = manager
        self.drafts_root = private_directory(manager.state / "editor-drafts")
        self.comp_root = private_directory(manager.state / "competencies")

    # ---------- Competencies sidecar ----------

    def _comp_path(self, fingerprint: str) -> Path:
        return self.comp_root / f"{fingerprint}.json"

    def load_competencies(self, fingerprint: str, problem=None) -> tuple[dict[str, list[str]], bool]:
        """Return (teacher_id -> sorted course_ids, explicit_sidecar_exists)."""
        path = self._comp_path(fingerprint)
        if path.is_file() and not path.is_symlink():
            raw = json.loads(private_read(path))
            inner = raw.get("data", raw) if isinstance(raw, dict) else {}
            comps = inner.get("competencies", {})
            return {k: sorted(set(v)) for k, v in comps.items()}, True
        if problem is None:
            problem = self.manager.problem(fingerprint)
        # Default candidate competencies start with current canonical assignments (never mutating v1 JSON).
        seeded = {
            tid: sorted(teacher.course_ids)
            for tid, teacher in sorted(problem.entities["teachers"].items())
        }
        return seeded, False

    def save_competencies(self, fingerprint: str, dataset_id: str, revision: int, competencies: dict[str, list[str]]):
        payload = {
            "schema_version": "campusflow-competencies/1.0",
            "dataset_fingerprint": fingerprint,
            "dataset_id": dataset_id,
            "revision": revision,
            "competencies": {tid: sorted(set(cids)) for tid, cids in sorted(competencies.items())},
        }
        class Envelope(Strict):
            data: dict
        write_private_json(self._comp_path(fingerprint), Envelope(data=payload))

    def export_competencies(self, fingerprint: str) -> dict:
        problem = self.manager.problem(fingerprint)
        comps, explicit = self.load_competencies(fingerprint, problem)
        manifest = problem.snapshot.manifest
        return {
            "schema_version": "campusflow-competencies/1.0",
            "dataset_fingerprint": fingerprint,
            "dataset_id": manifest.dataset_id,
            "revision": manifest.revision,
            "explicit_sidecar": explicit,
            "competencies": comps,
        }

    # ---------- Draft persistence ----------

    def _draft_dir(self, draft_id: str) -> Path:
        if len(draft_id) != 32 or any(ch not in "0123456789abcdef" for ch in draft_id):
            raise APIError(404, "DRAFT_NOT_FOUND")
        return self.drafts_root / draft_id

    def _save_draft(self, draft: dict):
        directory = private_directory(self._draft_dir(draft["draft_id"]))
        class Envelope(Strict):
            draft: dict
        write_private_json(directory / "draft.json", Envelope(draft=draft))

    def _load_draft(self, owner: str, draft_id: str) -> dict:
        directory = self._draft_dir(draft_id)
        path = directory / "draft.json"
        if not path.is_file() or path.is_symlink():
            raise APIError(404, "DRAFT_NOT_FOUND")
        try:
            draft = json.loads(private_read(path))["draft"]
        except (OSError, ValueError, KeyError) as exc:
            raise APIError(404, "DRAFT_NOT_FOUND") from exc
        if draft.get("owner") != owner:
            raise APIError(404, "DRAFT_NOT_FOUND")
        return draft

    def list_drafts(self, owner: str) -> list[dict]:
        rows = []
        for child in self.drafts_root.iterdir():
            if len(child.name) != 32 or not child.is_dir():
                continue
            try:
                draft = self._load_draft(owner, child.name)
            except APIError:
                continue
            rows.append({
                "draft_id": draft["draft_id"],
                "base_fingerprint": draft["base_fingerprint"],
                "dataset_id": draft["manifest"]["dataset_id"],
                "name": draft["manifest"]["name"],
                "base_revision": draft["base_revision"],
                "target_revision": draft["manifest"]["revision"],
                "data_kind": draft["manifest"]["data_kind"],
                "draft_revision": draft["draft_revision"],
                "status": draft["status"],
                "updated_at": draft["updated_at"],
                "published_fingerprint": draft.get("published_fingerprint"),
                "published_import_id": draft.get("published_import_id"),
                "changes_count": len(draft.get("change_log", [])),
            })
        return sorted(rows, key=lambda r: r["updated_at"], reverse=True)

    def create_draft(self, owner: str, snapshot_id: str) -> dict:
        problem = self.manager.problem(snapshot_id)
        existing_count = sum(1 for c in self.drafts_root.iterdir() if c.is_dir() and len(c.name) == 32)
        if existing_count >= MAX_DRAFTS:
            raise APIError(429, "EDITOR_DRAFT_LIMIT")
        snapshot = problem.snapshot
        tables = {}
        for filename, raw in snapshot.files.items():
            tables[filename] = json.loads(raw.decode("utf-8"))
        manifest = tables.pop("catalog_manifest.json")
        manifest["revision"] = manifest["revision"] + 1
        competencies, explicit_comp = self.load_competencies(snapshot_id, problem)
        now = time()
        draft_id = uuid4().hex
        draft = {
            "draft_id": draft_id,
            "owner": owner,
            "base_fingerprint": snapshot_id,
            "base_revision": snapshot.manifest.revision,
            "draft_revision": 0,
            "status": "OPEN",
            "created_at": now,
            "updated_at": now,
            "manifest": manifest,
            "tables": tables,
            "competencies": competencies,
            "competencies_explicit": explicit_comp,
            "change_log": [],
            "receipts": {},
            "published_fingerprint": None,
            "published_import_id": None,
        }
        self._save_draft(draft)
        return self.view(draft)

    def get_draft(self, owner: str, draft_id: str) -> dict:
        return self.view(self._load_draft(owner, draft_id))

    def discard_draft(self, owner: str, draft_id: str):
        self._load_draft(owner, draft_id)
        directory = self._draft_dir(draft_id)
        if directory.parent != self.drafts_root or directory.is_symlink():
            raise APIError(409, "DRAFT_PATH_INVALID")
        import shutil
        shutil.rmtree(directory)

    # ---------- Projection ----------

    def view(self, draft: dict) -> dict:
        tables = draft["tables"]
        courses = tables["courses.json"]
        sections = tables["sections.json"]
        events = tables["events.json"]
        teachers = tables["teachers.json"]
        rooms = tables["rooms.json"]
        groups = tables["groups.json"]
        students = tables["students.json"]
        agents = tables["agents.json"]
        buildings = tables["buildings.json"]
        calendar = tables["calendar.json"]
        existing = tables.get("existing_schedule.json", [])

        locked_events = {row["event_id"]: row for row in existing if row.get("locked")}
        enrolled_by_section = Counter(sid for st in students for sid in st["enrolled_section_ids"])
        students_by_group = Counter(st["group_id"] for st in students)
        events_by_section = Counter(ev["section_id"] for ev in events)
        assigned_by_teacher: dict[str, list[str]] = {t["teacher_id"]: [] for t in teachers}
        for c in courses:
            assigned_by_teacher.setdefault(c["teacher_id"], []).append(c["course_id"])

        teacher_rows = []
        for t in sorted(teachers, key=lambda x: x["teacher_id"]):
            tid = t["teacher_id"]
            assigned = sorted(assigned_by_teacher.get(tid, []))
            competent = sorted(set(draft["competencies"].get(tid, [])))
            teacher_rows.append({
                "teacher_id": tid,
                "assigned_course_ids": assigned,
                "competent_course_ids": competent,
                "unavailable_slots": t["unavailable_slots"],
                "preferred_periods": t["preferred_periods"],
            })

        room_rows = sorted(rooms, key=lambda x: x["room_id"])
        course_rows = [
            {
                **c,
                "section_ids": sorted(s["section_id"] for s in sections if s["course_id"] == c["course_id"]),
                "event_count": sum(events_by_section[s["section_id"]] for s in sections if s["course_id"] == c["course_id"]),
                "has_locked_events": any(
                    ev["event_id"] in locked_events
                    for s in sections if s["course_id"] == c["course_id"]
                    for ev in events if ev["section_id"] == s["section_id"]
                ),
            }
            for c in sorted(courses, key=lambda x: x["course_id"])
        ]
        section_rows = [
            {
                **s,
                "enrolled": enrolled_by_section[s["section_id"]],
                "event_count": events_by_section[s["section_id"]],
                "locked_room_ids": sorted({
                    locked_events[ev["event_id"]]["room_id"]
                    for ev in events if ev["section_id"] == s["section_id"] and ev["event_id"] in locked_events
                }),
            }
            for s in sorted(sections, key=lambda x: x["section_id"])
        ]
        group_rows = []
        for g in sorted(groups, key=lambda x: x["group_id"]):
            gid = g["group_id"]
            group_students = [st for st in students if st["group_id"] == gid]
            common_unavail = None
            for st in group_students:
                st_set = {(s["day"], s["period"]) for s in st["unavailable_slots"]}
                common_unavail = st_set if common_unavail is None else (common_unavail & st_set)
            group_rows.append({
                "group_id": gid,
                "name": g["name"],
                "student_count": students_by_group[gid],
                "common_unavailable_slots": [{"day": d, "period": p} for d, p in sorted(common_unavail or ())],
            })
        student_rows = [
            {
                "student_id": st["student_id"],
                "group_id": st["group_id"],
                "enrolled_section_ids": st["enrolled_section_ids"],
                "unavailable_slots": st["unavailable_slots"],
            }
            for st in sorted(students, key=lambda x: x["student_id"])[:250]
        ]
        return {
            "draft_id": draft["draft_id"],
            "base_fingerprint": draft["base_fingerprint"],
            "base_revision": draft["base_revision"],
            "draft_revision": draft["draft_revision"],
            "status": draft["status"],
            "manifest": {
                "format_version": draft["manifest"]["format_version"],
                "dataset_id": draft["manifest"]["dataset_id"],
                "revision": draft["manifest"]["revision"],
                "name": draft["manifest"]["name"],
                "academic_period": draft["manifest"]["academic_period"],
                "data_kind": draft["manifest"]["data_kind"],
            },
            "calendar": calendar,
            "counts": {
                "buildings": len(buildings),
                "rooms": len(rooms),
                "teachers": len(teachers),
                "groups": len(groups),
                "students": len(students),
                "agents": len(agents),
                "courses": len(courses),
                "sections": len(sections),
                "events": len(events),
                "locked_events": len(locked_events),
            },
            "buildings": sorted(buildings, key=lambda x: x["building_id"]),
            "rooms": room_rows,
            "teachers": teacher_rows,
            "courses": course_rows,
            "sections": section_rows,
            "groups": group_rows,
            "students_sample": student_rows,
            "students_total": len(students),
            "agents": sorted(agents, key=lambda x: x["agent_id"]),
            "change_log": draft.get("change_log", []),
            "published_fingerprint": draft.get("published_fingerprint"),
            "published_import_id": draft.get("published_import_id"),
            "read_only_notes": [
                "Strukturální pole formátu (format_version, dataset_id, data_kind, časová mřížka kalendáře, matice přesunů mezi budovami a vlastnictví agentů) jsou v editoru pouze pro čtení, aby zůstala zachována integrita datasetu a klasifikace dat.",
                "Kompetence vyučujících („může vyučovat“) jsou uloženy odděleně v lokální evidenci revize a nikdy nemění kanonický seznam skutečných přiřazení (Teacher.course_ids).",
            ],
        }

    # ---------- Atomic mutation batch ----------

    def mutate(self, owner: str, draft_id: str, req: DraftMutateRequest) -> dict:
        draft = self._load_draft(owner, draft_id)
        sig = stable({"expected_draft_revision": req.expected_draft_revision, "operations": req.operations})
        prior = draft["receipts"].get(req.request_id)
        if prior is not None:
            if prior["sig"] != sig:
                raise APIError(409, "IDEMPOTENCY_CONFLICT")
            return self.view(draft)
        if draft["status"] != "OPEN":
            raise APIError(409, "DRAFT_ALREADY_CLOSED")
        if req.expected_draft_revision != draft["draft_revision"]:
            raise APIError(409, "STALE_DRAFT_REVISION")

        # Deep-copy for full atomic rollback if any operation in the batch fails
        working = deepcopy(draft)
        summaries = []
        for idx, op in enumerate(req.operations):
            if not isinstance(op, dict) or not isinstance(op.get("op"), str):
                raise APIError(422, "INVALID_MUTATION_OPERATION", issues=[{"code": "INVALID_MUTATION_OPERATION", "row": idx + 1}])
            summaries.append(self._apply_op(working, op))

        self._rebuild_teacher_inverse(working)
        working["draft_revision"] += 1
        working["updated_at"] = time()
        working["change_log"].extend(summaries)
        working["receipts"][req.request_id] = {"sig": sig, "draft_revision": working["draft_revision"]}
        self._save_draft(working)
        return self.view(working)

    @staticmethod
    def _rebuild_teacher_inverse(draft: dict):
        by_teacher: dict[str, list[str]] = {t["teacher_id"]: [] for t in draft["tables"]["teachers.json"]}
        for course in draft["tables"]["courses.json"]:
            by_teacher[course["teacher_id"]].append(course["course_id"])
        for teacher in draft["tables"]["teachers.json"]:
            teacher["course_ids"] = sorted(by_teacher[teacher["teacher_id"]])

    def _apply_op(self, draft: dict, op: dict) -> str:
        kind = op["op"]
        tables = draft["tables"]
        calendar = tables["calendar.json"]
        valid_days = set(calendar["days"])
        valid_periods = {p["period"] for p in calendar["periods"]}
        valid_slots = {(d, p) for d in valid_days for p in valid_periods}
        teachers = tables["teachers.json"]
        courses = tables["courses.json"]
        sections = tables["sections.json"]
        events = tables["events.json"]
        rooms = tables["rooms.json"]
        students = tables["students.json"]
        groups = tables["groups.json"]
        agents = tables["agents.json"]
        existing = tables.get("existing_schedule.json", [])
        locked_events = {row["event_id"]: row for row in existing if row.get("locked")}

        teacher_by_id = {t["teacher_id"]: t for t in teachers}
        course_by_id = {c["course_id"]: c for c in courses}
        section_by_id = {s["section_id"]: s for s in sections}
        room_by_id = {r["room_id"]: r for r in rooms}
        group_by_id = {g["group_id"]: g for g in groups}
        student_by_id = {s["student_id"]: s for s in students}
        agent_by_group = {a["group_id"]: a for a in agents}

        if kind == "update_meta":
            if "name" in op:
                val = op["name"]
                if not isinstance(val, str) or not val.strip() or not TEXT_PATTERN.fullmatch(val.strip()):
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "catalog_manifest.json", "field": "name"}])
                draft["manifest"]["name"] = val.strip()
            if "academic_period" in op:
                val = op["academic_period"]
                if not isinstance(val, str) or not val.strip() or not TEXT_PATTERN.fullmatch(val.strip()):
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "catalog_manifest.json", "field": "academic_period"}])
                draft["manifest"]["academic_period"] = val.strip()
            return "Upravena metadata datasetu"

        if kind == "add_teacher":
            tid = op.get("teacher_id", "")
            if not isinstance(tid, str) or not ID_PATTERN.fullmatch(tid):
                raise APIError(422, "INVALID_TEACHER_ID", issues=[{"code": "INVALID_TEACHER_ID", "file": "teachers.json", "field": "teacher_id"}])
            if tid in teacher_by_id:
                raise APIError(422, "DUPLICATE_TEACHER_ID", issues=[{"code": "DUPLICATE_TEACHER_ID", "file": "teachers.json", "field": "teacher_id"}])
            unavail = _normalize_slots(op.get("unavailable_slots", []), valid_slots, file="teachers.json", field="unavailable_slots")
            pref = _normalize_periods(op.get("preferred_periods", []), valid_periods, file="teachers.json", field="preferred_periods")
            comp_ids = op.get("competent_course_ids", [])
            if not isinstance(comp_ids, list) or any(c not in course_by_id for c in comp_ids):
                raise APIError(422, "UNKNOWN_COURSE_REFERENCE", issues=[{"code": "UNKNOWN_COURSE_REFERENCE", "file": "competencies", "field": "competent_course_ids"}])
            teachers.append({
                "teacher_id": tid,
                "course_ids": [],
                "unavailable_slots": unavail,
                "preferred_periods": pref,
            })
            draft["competencies"][tid] = sorted(set(comp_ids))
            draft["competencies_explicit"] = True
            return f"Přidán vyučující {tid}"

        if kind == "update_teacher":
            tid = op.get("teacher_id", "")
            if tid not in teacher_by_id:
                raise APIError(404, "TEACHER_NOT_FOUND")
            t = teacher_by_id[tid]
            if "unavailable_slots" in op:
                unavail = _normalize_slots(op["unavailable_slots"], valid_slots, file="teachers.json", field="unavailable_slots")
                unavail_set = {_slot_key(s) for s in unavail}
                # Check against locked events taught by this teacher
                for ev in events:
                    if ev["event_id"] in locked_events:
                        sec = section_by_id[ev["section_id"]]
                        if course_by_id[sec["course_id"]]["teacher_id"] == tid:
                            lk = (locked_events[ev["event_id"]]["day"], locked_events[ev["event_id"]]["period"])
                            if lk in unavail_set:
                                raise APIError(422, "LOCKED_EVENT_PROTECTED", issues=[{"code": "LOCKED_EVENT_PROTECTED", "file": "teachers.json", "field": "unavailable_slots"}])
                t["unavailable_slots"] = unavail
            if "preferred_periods" in op:
                t["preferred_periods"] = _normalize_periods(op["preferred_periods"], valid_periods, file="teachers.json", field="preferred_periods")
            if "competent_course_ids" in op:
                comp_ids = op["competent_course_ids"]
                if not isinstance(comp_ids, list) or any(c not in course_by_id for c in comp_ids):
                    raise APIError(422, "UNKNOWN_COURSE_REFERENCE", issues=[{"code": "UNKNOWN_COURSE_REFERENCE", "file": "competencies", "field": "competent_course_ids"}])
                draft["competencies"][tid] = sorted(set(comp_ids))
                draft["competencies_explicit"] = True
            return f"Upraven vyučující {tid}"

        if kind == "remove_teacher":
            tid = op.get("teacher_id", "")
            if tid not in teacher_by_id:
                raise APIError(404, "TEACHER_NOT_FOUND")
            if len(teachers) <= 1:
                raise APIError(422, "LAST_TEACHER_REQUIRED", issues=[{"code": "LAST_TEACHER_REQUIRED", "file": "teachers.json", "field": "teacher_id"}])
            assigned = sorted(c["course_id"] for c in courses if c["teacher_id"] == tid)
            reassignments = op.get("reassignments") or {}
            declare = bool(op.get("declare_competencies", False))
            if not isinstance(reassignments, dict):
                raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "field": "reassignments"}])
            missing = [cid for cid in assigned if cid not in reassignments]
            if missing:
                raise APIError(
                    422,
                    "TEACHER_HAS_ASSIGNED_COURSES",
                    issues=[{"code": "TEACHER_HAS_ASSIGNED_COURSES", "file": "teachers.json", "field": cid} for cid in missing],
                )
            for cid in assigned:
                new_tid = reassignments[cid]
                if not isinstance(new_tid, str) or new_tid not in teacher_by_id or new_tid == tid:
                    raise APIError(422, "INVALID_REASSIGNMENT_TARGET", issues=[{"code": "INVALID_REASSIGNMENT_TARGET", "file": "courses.json", "field": cid}])
                target_comp = set(draft["competencies"].get(new_tid, []))
                if cid not in target_comp:
                    if declare:
                        target_comp.add(cid)
                        draft["competencies"][new_tid] = sorted(target_comp)
                        draft["competencies_explicit"] = True
                    else:
                        raise APIError(
                            422,
                            "TEACHER_COMPETENCY_REQUIRED",
                            issues=[{"code": "TEACHER_COMPETENCY_REQUIRED", "file": "competencies", "field": f"{new_tid}:{cid}"}],
                        )
                course_by_id[cid]["teacher_id"] = new_tid
            tables["teachers.json"] = [t for t in teachers if t["teacher_id"] != tid]
            draft["competencies"].pop(tid, None)
            if assigned:
                return f"Odebrán vyučující {tid} (přeřazeno {len(assigned)} předmětů)"
            return f"Odebrán vyučující {tid}"

        if kind == "update_course":
            cid = op.get("course_id", "")
            if cid not in course_by_id:
                raise APIError(404, "COURSE_NOT_FOUND")
            course = course_by_id[cid]
            if "name" in op:
                val = op["name"]
                if not isinstance(val, str) or not val.strip() or not TEXT_PATTERN.fullmatch(val.strip()):
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "courses.json", "field": "name"}])
                course["name"] = val.strip()
            if "teacher_id" in op and op["teacher_id"] != course["teacher_id"]:
                new_tid = op["teacher_id"]
                if not isinstance(new_tid, str) or new_tid not in teacher_by_id:
                    raise APIError(422, "TEACHER_NOT_FOUND", issues=[{"code": "TEACHER_NOT_FOUND", "file": "courses.json", "field": "teacher_id"}])
                target_comp = set(draft["competencies"].get(new_tid, []))
                if cid not in target_comp:
                    if op.get("declare_competency"):
                        target_comp.add(cid)
                        draft["competencies"][new_tid] = sorted(target_comp)
                        draft["competencies_explicit"] = True
                    else:
                        raise APIError(
                            422,
                            "TEACHER_COMPETENCY_REQUIRED",
                            issues=[{"code": "TEACHER_COMPETENCY_REQUIRED", "file": "competencies", "field": f"{new_tid}:{cid}"}],
                        )
                course["teacher_id"] = new_tid
            if "distinct_days" in op:
                if type(op["distinct_days"]) is not bool:
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "courses.json", "field": "distinct_days"}])
                course["distinct_days"] = op["distinct_days"]
            if "blocks_per_section" in op:
                new_blocks = op["blocks_per_section"]
                if type(new_blocks) is not int or not 1 <= new_blocks <= 14:
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "courses.json", "field": "blocks_per_section"}])
                old_blocks = course["blocks_per_section"]
                if new_blocks != old_blocks:
                    course_sections = [s for s in sections if s["course_id"] == cid]
                    removed_event_ids = set()
                    existing_event_ids = {ev["event_id"] for ev in events}
                    for sec in course_sections:
                        sec_events = sorted([ev for ev in events if ev["section_id"] == sec["section_id"]], key=lambda x: x["ordinal"])
                        if new_blocks < len(sec_events):
                            to_remove = sec_events[new_blocks:]
                            if any(ev["event_id"] in locked_events for ev in to_remove):
                                raise APIError(422, "LOCKED_EVENT_PROTECTED", issues=[{"code": "LOCKED_EVENT_PROTECTED", "file": "courses.json", "field": "blocks_per_section"}])
                            removed_event_ids.update(ev["event_id"] for ev in to_remove)
                        elif new_blocks > len(sec_events):
                            for ordinal in range(len(sec_events) + 1, new_blocks + 1):
                                base_eid = f"E:{sec['section_id']}:{ordinal}"
                                eid = base_eid
                                suffix = 1
                                while eid in existing_event_ids or not ID_PATTERN.fullmatch(eid):
                                    sec_id = sec["section_id"]
                                    eid = f"EV:{sha256(f'{sec_id}:{ordinal}:{suffix}'.encode()).hexdigest()[:16]}"
                                    suffix += 1
                                existing_event_ids.add(eid)
                                events.append({"event_id": eid, "section_id": sec["section_id"], "ordinal": ordinal})
                    if removed_event_ids:
                        tables["events.json"] = [ev for ev in events if ev["event_id"] not in removed_event_ids]
                        if "existing_schedule.json" in tables:
                            tables["existing_schedule.json"] = [
                                row for row in tables["existing_schedule.json"] if row["event_id"] not in removed_event_ids
                            ]
                    course["blocks_per_section"] = new_blocks
            return f"Upraven předmět/komponenta {cid}"

        if kind == "update_section":
            sid = op.get("section_id", "")
            if sid not in section_by_id:
                raise APIError(404, "SECTION_NOT_FOUND")
            sec = section_by_id[sid]
            course = course_by_id[sec["course_id"]]
            allowed = op.get("allowed_room_ids")
            if not isinstance(allowed, list) or not allowed or any(not isinstance(r, str) for r in allowed):
                raise APIError(422, "ALLOWED_ROOMS_REQUIRED", issues=[{"code": "ALLOWED_ROOMS_REQUIRED", "file": "sections.json", "field": "allowed_room_ids"}])
            unique_rooms = list(dict.fromkeys(allowed))
            for rid in unique_rooms:
                if rid not in room_by_id:
                    raise APIError(422, "UNKNOWN_ROOM_ID", issues=[{"code": "UNKNOWN_ROOM_ID", "file": "sections.json", "field": rid}])
                if room_by_id[rid]["room_type"] != course["room_type"]:
                    raise APIError(422, "INCOMPATIBLE_ROOM_TYPE", issues=[{"code": "INCOMPATIBLE_ROOM_TYPE", "file": "sections.json", "field": rid}])
            for ev in events:
                if ev["section_id"] == sid and ev["event_id"] in locked_events:
                    if locked_events[ev["event_id"]]["room_id"] not in unique_rooms:
                        raise APIError(422, "LOCKED_EVENT_PROTECTED", issues=[{"code": "LOCKED_EVENT_PROTECTED", "file": "sections.json", "field": "allowed_room_ids"}])
            sec["allowed_room_ids"] = unique_rooms
            return f"Upraveny povolené místnosti sekce {sid}"

        if kind == "update_room":
            rid = op.get("room_id", "")
            if rid not in room_by_id:
                raise APIError(404, "ROOM_NOT_FOUND")
            room = room_by_id[rid]
            if "capacity" in op:
                cap = op["capacity"]
                if type(cap) is not int or cap < 1 or cap > 10000:
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "rooms.json", "field": "capacity"}])
                room["capacity"] = cap
            if "room_type" in op and op["room_type"] != room["room_type"]:
                rt = op["room_type"]
                if rt not in ROOM_TYPES:
                    raise APIError(422, "INVALID_ENUM", issues=[{"code": "INVALID_ENUM", "file": "rooms.json", "field": "room_type"}])
                for sec in sections:
                    if rid in sec["allowed_room_ids"] and course_by_id[sec["course_id"]]["room_type"] != rt:
                        raise APIError(422, "INCOMPATIBLE_ROOM_TYPE", issues=[{"code": "INCOMPATIBLE_ROOM_TYPE", "file": "rooms.json", "field": sec["section_id"]}])
                room["room_type"] = rt
            if "equipment" in op:
                eq = op["equipment"]
                if not isinstance(eq, dict):
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "rooms.json", "field": "equipment"}])
                try:
                    parsed_eq = EquipmentInput.model_validate(eq)
                except Exception as exc:
                    raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "rooms.json", "field": "equipment"}]) from exc
                room["equipment"] = parsed_eq.model_dump()
            if "unavailable_slots" in op:
                unavail = _normalize_slots(op["unavailable_slots"], valid_slots, file="rooms.json", field="unavailable_slots")
                unavail_set = {_slot_key(s) for s in unavail}
                for row in locked_events.values():
                    if row["room_id"] == rid and (row["day"], row["period"]) in unavail_set:
                        raise APIError(422, "LOCKED_EVENT_PROTECTED", issues=[{"code": "LOCKED_EVENT_PROTECTED", "file": "rooms.json", "field": "unavailable_slots"}])
                room["unavailable_slots"] = unavail
            return f"Upravena místnost {rid}"

        if kind == "update_student":
            sid = op.get("student_id", "")
            if sid not in student_by_id:
                raise APIError(404, "STUDENT_NOT_FOUND")
            st = student_by_id[sid]
            if "unavailable_slots" in op:
                st["unavailable_slots"] = _normalize_slots(op["unavailable_slots"], valid_slots, file="students.json", field="unavailable_slots")
            if "enrolled_section_ids" in op:
                enr = op["enrolled_section_ids"]
                if not isinstance(enr, list) or not enr or any(s not in section_by_id for s in enr):
                    raise APIError(422, "UNKNOWN_SECTION_REFERENCE", issues=[{"code": "UNKNOWN_SECTION_REFERENCE", "file": "students.json", "field": "enrolled_section_ids"}])
                unique_enr = list(dict.fromkeys(enr))
                comp_ids = [section_by_id[s]["course_id"] for s in unique_enr]
                if len(comp_ids) != len(set(comp_ids)):
                    raise APIError(422, "DUPLICATE_COURSE_ENROLMENT", issues=[{"code": "DUPLICATE_COURSE_ENROLMENT", "file": "students.json", "field": "enrolled_section_ids"}])
                allowed_courses = {m["course_id"] for m in agent_by_group[st["group_id"]]["memberships"]}
                if not set(comp_ids) <= allowed_courses:
                    raise APIError(422, "INCONSISTENT_ENROLMENT", issues=[{"code": "INCONSISTENT_ENROLMENT", "file": "students.json", "field": "enrolled_section_ids"}])
                st["enrolled_section_ids"] = unique_enr
                # Recompute section.group_ids from current enrollments; ensure no section becomes empty
                represented = {sec["section_id"]: set() for sec in sections}
                for person in students:
                    for sec_id in person["enrolled_section_ids"]:
                        represented[sec_id].add(person["group_id"])
                for sec in sections:
                    if not represented[sec["section_id"]]:
                        raise APIError(422, "SECTION_WITHOUT_STUDENTS", issues=[{"code": "SECTION_WITHOUT_STUDENTS", "file": "sections.json", "field": sec["section_id"]}])
                    sec["group_ids"] = sorted(represented[sec["section_id"]])
            return f"Upraven student {sid}"

        if kind == "update_group_availability":
            gid = op.get("group_id", "")
            if gid not in group_by_id:
                raise APIError(404, "GROUP_NOT_FOUND")
            unavail = _normalize_slots(op.get("unavailable_slots", []), valid_slots, file="students.json", field="unavailable_slots")
            for st in students:
                if st["group_id"] == gid:
                    st["unavailable_slots"] = deepcopy(unavail)
            return f"Upravena dostupnost studijní skupiny {gid}"

        raise APIError(422, "UNSUPPORTED_MUTATION_OP", issues=[{"code": "UNSUPPORTED_MUTATION_OP", "field": kind}])

    # ---------- Publish immutable snapshot ----------

    def save_revision(self, owner: str, draft_id: str, req: DraftSaveRequest) -> dict:
        draft = self._load_draft(owner, draft_id)
        sig = stable(req.model_dump(exclude={"request_id"}))
        prior = draft["receipts"].get(f"save:{req.request_id}")
        if prior is not None:
            if prior["sig"] != sig:
                raise APIError(409, "IDEMPOTENCY_CONFLICT")
            return prior["reply"]
        if draft["status"] != "OPEN":
            raise APIError(409, "DRAFT_ALREADY_CLOSED")
        if req.expected_draft_revision != draft["draft_revision"]:
            raise APIError(409, "STALE_DRAFT_REVISION")

        working = deepcopy(draft)
        self._rebuild_teacher_inverse(working)
        manifest = working["manifest"]
        if req.name is not None:
            if not TEXT_PATTERN.fullmatch(req.name.strip()):
                raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "catalog_manifest.json", "field": "name"}])
            manifest["name"] = req.name.strip()
        if req.academic_period is not None:
            if not TEXT_PATTERN.fullmatch(req.academic_period.strip()):
                raise APIError(422, "INVALID_VALUE", issues=[{"code": "INVALID_VALUE", "file": "catalog_manifest.json", "field": "academic_period"}])
            manifest["academic_period"] = req.academic_period.strip()
        if req.revision is not None:
            if req.revision <= working["base_revision"]:
                raise APIError(422, "REVISION_MUST_INCREMENT", issues=[{"code": "REVISION_MUST_INCREMENT", "file": "catalog_manifest.json", "field": "revision"}])
            manifest["revision"] = req.revision

        tables = working["tables"]
        # Reconcile provenance.json pointers so canonical validate() always passes honestly
        prov = tables.get("provenance.json")
        if prov is not None:
            plain_for_check = {**tables, "catalog_manifest.json": manifest}
            valid_assumptions = [
                row for row in prov.get("assumptions", [])
                if _pointer_resolves(plain_for_check, row["file"], row["pointer"])
            ]
            source_id = f"LOCAL_EDITOR_REV_{manifest['revision']}"
            sources = list(prov.get("sources", []))
            if not any(s["source_id"] == source_id for s in sources):
                sources.append({
                    "source_id": source_id,
                    "description": f"Local dataset editor revision {manifest['revision']} derived from {working['base_fingerprint'][:16]}",
                    "kind": manifest["data_kind"],
                })
            if not any(a["file"] == "catalog_manifest.json" and a["pointer"] == "/revision" for a in valid_assumptions):
                valid_assumptions.append({
                    "file": "catalog_manifest.json",
                    "pointer": "/revision",
                    "classification": "transformed",
                    "method": "local_dataset_editor",
                    "source_ids": [source_id],
                })
            tables["provenance.json"] = {"sources": sources, "assumptions": valid_assumptions}

        # Serialize all data JSON files and recompute exact catalog_manifest.json digests
        serialized = {}
        digests = []
        for filename in sorted(tables.keys()):
            raw = _canonical_json_bytes(tables[filename])
            serialized[filename] = raw
            digests.append({"file": filename, "sha256": sha256(raw).hexdigest()})

        manifest_out = {
            "format_version": FORMAT,
            "dataset_id": manifest["dataset_id"],
            "revision": manifest["revision"],
            "name": manifest["name"],
            "academic_period": manifest["academic_period"],
            "data_kind": manifest["data_kind"],
            "files": digests,
        }
        serialized["catalog_manifest.json"] = _canonical_json_bytes(manifest_out)

        # Package immutable ZIP and validate through canonical importer.validate + load
        with tempfile.NamedTemporaryFile(dir=self.manager.state, suffix=".zip") as tmp_zip:
            with ZipFile(tmp_zip, "w", compression=ZIP_DEFLATED) as archive:
                for filename in sorted(serialized.keys()):
                    info = ZipInfo(filename, date_time=(1980, 1, 1, 0, 0, 0))
                    info.compress_type = ZIP_DEFLATED
                    archive.writestr(info, serialized[filename])
            tmp_zip.flush()
            zip_path = Path(tmp_zip.name)
            report = validate(zip_path, seconds=15)
            if report.import_status != "ACCEPTED" or report.snapshot is None:
                raise APIError(
                    422,
                    "CANONICAL_VALIDATION_FAILED",
                    issues=[{"code": iss.code, "file": iss.file, "field": iss.pointer} for iss in report.issues],
                )
            # Verify canonical load() succeeds cleanly
            load(report.snapshot, seconds=15)
            if report.snapshot.fingerprint == working["base_fingerprint"]:
                raise APIError(422, "NO_EFFECTIVE_CHANGES")
            imported = self.manager.import_file(zip_path)

        if imported["import_status"] != "ACCEPTED" or not imported["fingerprint"]:
            raise APIError(422, "CANONICAL_VALIDATION_FAILED", issues=imported.get("issues", []))

        new_fp = imported["fingerprint"]
        self.save_competencies(new_fp, manifest_out["dataset_id"], manifest_out["revision"], working["competencies"])

        reply = {
            "draft_id": draft_id,
            "import_id": imported["import_id"],
            "fingerprint": new_fp,
            "base_fingerprint": working["base_fingerprint"],
            "dataset_id": manifest_out["dataset_id"],
            "name": manifest_out["name"],
            "revision": manifest_out["revision"],
            "data_kind": manifest_out["data_kind"],
            "local_simulation_allowed": imported["local_simulation_allowed"],
            "authorization_required": manifest_out["data_kind"] == "hybrid" and not imported["local_simulation_allowed"],
            "changes_count": len(working["change_log"]),
            "changes": working["change_log"],
        }
        draft["status"] = "SAVED"
        draft["updated_at"] = time()
        draft["published_fingerprint"] = new_fp
        draft["published_import_id"] = imported["import_id"]
        draft["receipts"][f"save:{req.request_id}"] = {"sig": sig, "reply": reply}
        self._save_draft(draft)
        return reply

    def export_snapshot_zip(self, snapshot_id: str) -> tuple[bytes, str]:
        problem = self.manager.problem(snapshot_id)
        buf = BytesIO()
        with ZipFile(buf, "w", compression=ZIP_DEFLATED) as archive:
            for filename, raw in sorted(problem.snapshot.files.items()):
                info = ZipInfo(filename, date_time=(1980, 1, 1, 0, 0, 0))
                info.compress_type = ZIP_DEFLATED
                archive.writestr(info, raw)
        payload = buf.getvalue()
        return payload, sha256(payload).hexdigest()
