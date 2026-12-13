"""Frozen-design synthetic scenarios and academic context extensions."""

from dataclasses import replace

from campusflow.coordination.dependencies import campus_hash
from campusflow.domain.models import Slot
from campusflow.phase5.proof import digest
from campusflow.phase6_1.locks import Delegation
from campusflow.phase6_1.scenarios import ANCHOR, BLOCK, KINDS, YIELD, fixture

from .academic import AcademicSidecar, Program

SCENARIOS = {
    "CF62-D01": ("context", "credit_tradeoff"),
    "CF62-D02": ("context", "large_program"),
    "CF62-D03": ("context", "overlap"),
    "CF62-D04": ("restriction", "prior_burden"),
    "CF62-D05": ("delegation", "sole"),
    "CF62-D06": ("delegation", "none"),
    "CF62-H01": ("missing", "unknown_fields"),
    "CF62-H02": ("diagnostic", "placement_vs_solver"),
    "CF62-H03": ("bundle", "chain"),
    "CF62-H04": ("bundle", "missing_peer_delegation"),
    "CF62-H05": ("bundle", "consent_block"),
    "CF62-H06": ("outage", "immutable_alternate"),
}


def make(key):
    family, variant = SCENARIOS[key]
    base = {"sole": "CF61-D01", "none": "CF61-D03", "immutable_alternate": "CF61-H09",
            "prior_burden": "CF61-H12", "placement_vs_solver":"CF61-H11"}
    case, delegations = fixture(base.get(variant, "CF61-D02"))
    campus = case.campus
    if family == "bundle":
        case, delegations = fixture("CF61-H08")
        campus = case.campus
        allowed = {"G1-01": {(0, 0), (0, 1), (1, 1)}, "G2-01": {(0, 1), (0, 2), (1, 2)}}
        students = {s: student.model_copy(update={
            "unavailable_slots": tuple(Slot(day=d, period=p) for d in campus.calendar.days
                                       for p in range(len(campus.calendar.periods)) if (d, p) not in allowed[s])
        }) if s in allowed else student for s, student in campus.students.items()}
        campus = replace(campus, students=students)
        profiles = dict(case.profiles)
        profiles["S2"] = profiles["S2"].model_copy(update={"must_not_move_priority": "V", "concession_budget": 3})
        terms = dict(case.terms)
        if variant == "consent_block":
            # Prefer the source placement so moving the blocker incurs real S2 cost.
            profiles["S2"] = profiles["S2"].model_copy(update={"concession_budget": 0,
                "soft": profiles["S2"].soft.model_copy(update={"preferred_periods": (1,)})})
        case = replace(case, profiles=profiles, terms=terms, mutable=case.mutable | {BLOCK})
        if variant != "missing_peer_delegation":
            delegations += (Delegation(BLOCK, "S2", KINDS),)
    seed = 62000 + list(SCENARIOS).index(key)
    catalog = campus_hash(campus)
    course_ids = list(sorted(campus.courses))
    students = tuple(sorted(campus.students))
    teachers = tuple(sorted(campus.teachers))
    a, b = course_ids[:2]
    credits = {a: 5., b: 3.} if variant != "unknown_fields" else {a: 2.}
    if variant in ("large_program", "placement_vs_solver"):
        credits = {a: 2., b: 6.}
    programs = {
        "program-small": Program(student_ids=students[:1], teacher_ids=teachers[:1], course_priorities={a: "P"}),
        "program-larger": Program(student_ids=students, teacher_ids=teachers[:2], course_priorities={b: "PV"}),
    }
    if variant in ("overlap", "placement_vs_solver"):
        programs["program-shared"] = Program(student_ids=students[1:], teacher_ids=teachers[1:],
                                             course_priorities={a: "PV", b: "P"})
    if variant == "unknown_fields":
        programs = {}
    sidecar = AcademicSidecar(seed=seed, campus_sha256=catalog, credits_ects=credits, programs=programs,
                              prerequisites={b: (a,)} if variant == "overlap" else {})
    scenario_hash = digest({"version": "6.2", "id": key, "catalog": catalog, "family": family, "variant": variant,
                            "origin": case.scenario_sha, "seed": seed,
                            "profiles": {a: p.model_dump() for a, p in case.profiles.items()},
                            "terms": {a: t.model_dump() for a, t in case.terms.items()}})
    return replace(case, campus=campus, campus_sha=catalog, scenario_sha=scenario_hash, scenario_id=key, seed=seed), delegations, sidecar
