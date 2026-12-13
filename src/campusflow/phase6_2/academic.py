"""Validated, read-only academic context and directional evidence for arbitration."""

from collections import Counter
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field

from campusflow.domain.models import Priority, StrictModel
from campusflow.phase5.proof import digest

VERSION = "campusflow-academic/6.2"
ECTS = Annotated[float, Field(gt=0, le=60, allow_inf_nan=False)]


class Program(StrictModel):
    student_ids: tuple[str, ...]
    teacher_ids: tuple[str, ...]
    course_priorities: dict[str, Priority]


class AcademicSidecar(StrictModel):
    version: Literal["campusflow-academic/6.2"] = VERSION
    provenance: Literal["SYNTHETIC"] = "SYNTHETIC"
    seed: int
    campus_sha256: str
    credits_ects: dict[str, ECTS]
    programs: dict[str, Program]
    prerequisites: dict[str, tuple[str, ...]] = Field(default_factory=dict)


@dataclass
class AcademicContext:
    campus: object
    sidecar: AcademicSidecar | None
    catalog_hash: str

    def __post_init__(self):
        if not self.sidecar:
            return
        data = self.sidecar
        courses = self.campus.courses.keys()
        if data.campus_sha256 != self.catalog_hash or not data.credits_ects.keys() <= courses:
            raise ValueError("foreign catalog or credit record")
        for program in data.programs.values():
            if (not set(program.student_ids) <= self.campus.students.keys()
                    or not set(program.teacher_ids) <= self.campus.teachers.keys()
                    or not program.course_priorities.keys() <= courses
                    or len(set(program.student_ids)) != len(program.student_ids)
                    or len(set(program.teacher_ids)) != len(program.teacher_ids)):
                raise ValueError("invalid or duplicate program membership")
        for course, prerequisites in data.prerequisites.items():
            if course not in courses or not set(prerequisites) <= courses - {course} or len(set(prerequisites)) != len(prerequisites):
                raise ValueError("invalid prerequisite relation")
        current = set()
        done = set()

        def walk(course):
            if course in done:
                return
            if course in current:
                raise ValueError("cyclic prerequisite relation")
            current.add(course)
            for p in data.prerequisites.get(course, ()):
                walk(p)
            current.remove(course)
            done.add(course)

        for course in data.prerequisites:
            walk(course)

    def course(self, course_id):
        unknown = {"credits_ects": None, "program_student_count": None, "program_teacher_count": None,
                   "study_programs": None, "program_priority_counts": None, "prerequisite_count": None}
        if not self.sidecar:
            return {**unknown, "academic_source": "NO_SIDECAR", "missing_reason": "No verified metadata for this catalog."}
        data = self.sidecar
        programs = [p for p in data.programs.values() if course_id in p.course_priorities]
        return {
            "credits_ects": data.credits_ects.get(course_id),
            "program_student_count": len({s for p in programs for s in p.student_ids}) if programs else None,
            "program_teacher_count": len({s for p in programs for s in p.teacher_ids}) if programs else None,
            "study_programs": sorted([{"students": len(p.student_ids), "teachers": len(p.teacher_ids),
                                       "priority": p.course_priorities[course_id]} for p in programs],
                                     key=lambda p: (p["priority"], p["students"], p["teachers"])) or None,
            "program_priority_counts": dict(Counter(p.course_priorities[course_id] for p in programs)) or None,
            "prerequisite_count": len(data.prerequisites[course_id]) if course_id in data.prerequisites else None,
            "academic_source": digest(data.model_dump(mode="json")), "missing_reason": "Fields without observations are unknown.",
        }

    def overlap(self, left, right):
        if not self.sidecar:
            return None
        left_programs = {k for k, p in self.sidecar.programs.items() if left in p.course_priorities}
        right_programs = {k for k, p in self.sidecar.programs.items() if right in p.course_priorities}
        if not left_programs or not right_programs:
            return None

        def members(keys, attr):
            return {m for k in keys for m in getattr(self.sidecar.programs[k], attr)}

        return {"programs": len(left_programs & right_programs),
                "students": len(members(left_programs, "student_ids") & members(right_programs, "student_ids")),
                "teachers": len(members(left_programs, "teacher_ids") & members(right_programs, "teacher_ids"))}


def fact_ledger(sides, eligible, revision):
    facts = {}

    def add(code, subject, value, support=(), oppose=(), source="validated_board", limits=None):
        fact_id = f"{code}_{subject}"
        facts[fact_id] = {"claim": code, "subject": subject, "value": value,
                          "supports": sorted(support), "opposes": sorted(oppose),
                          "revision": revision, "provenance": source, "limitation": limits}

    releases = [f"RELEASE_{label}" for label in sorted(eligible)]
    if not eligible:
        add("NO_AUTHORIZED_RELEASE", "ALL", True, ("ESCALATE",), source="delegation_gateway")
    for s in sides:
        label = s["label"]
        if label in eligible:
            add("PERMITTED", label, True, (f"RELEASE_{label}",), source="delegation_gateway",
                limits="Consent and a verified repair are still required.")
    if len(eligible) == 1:
        add("SINGLE_ELIGIBLE", next(iter(eligible)), True, releases, source="delegation_gateway")
    add("ABSTAIN_ALLOWED", "ALL", True, ("ESCALATE",), source="protocol")
    if len(sides) != 2:
        return facts
    a, b = sides
    if a["priority"] == b["priority"]:
        add("EQUAL_PRIORITY", "ALL", a["priority"], releases)
    else:
        ranks = {"P": 0, "PV": 1, "V": 2}
        low = max(sides, key=lambda x: ranks[x["priority"]])
        d = f'RELEASE_{low["label"]}'
        add("LOWER_ACADEMIC_PRIORITY", low["label"], low["priority"], (d,) if d in releases else ())
    criteria = (
        ("PLACEMENTS", "compatible_placements", True, "static_catalog", "Compatibility alone does not establish feasibility."),
        ("DIRECT_STUDENTS", "direct_students", False, "enrolled_students", None),
        ("DIRECT_TEACHERS", "direct_teachers", False, "course_teacher", None),
        ("PROGRAM_STUDENTS", "program_student_count", False, "academic_sidecar", None),
        ("PROGRAM_TEACHERS", "program_teacher_count", False, "academic_sidecar", None),
        ("CREDITS_ECTS", "credits_ects", False, "academic_sidecar", "ECTS is contextual, not a hard priority."),
        ("PRIOR_RELOCATIONS", "prior_relocations", False, "committed_revisions", None),
        ("NORMALIZED_CONCESSION", "prior_normalized_concession", False, "committed_revisions", None),
        ("SIMULATED_MOVES", "simulated_moves", False, "scoped_solver", "Only the specific simulated scope is verified."),
    )
    for code, field, higher, source, limitations in criteria:
        x, y = a.get(field), b.get(field)
        if x is None or y is None or x == y:
            continue
        preferred, other = (a, b) if (x > y) == higher else (b, a)
        for side, favorable in ((preferred, True), (other, False)):
            decision = f'RELEASE_{side["label"]}'
            relation = "MORE" if side[field] > (b if side is a else a)[field] else "FEWER"
            add(f"{relation}_{code}", side["label"], side[field],
                (decision,) if favorable and decision in releases else (),
                (decision,) if not favorable and decision in releases else (), source, limitations)
    return facts
