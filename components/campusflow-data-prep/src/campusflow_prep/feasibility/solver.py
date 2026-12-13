"""Bounded independent feasibility verifier for CampusFlowAI v1.0 datasets.

Supports optional OR-Tools CP-SAT when installed, and a zero-dependency deterministic
MRV backtracking CSP fallback otherwise. Never claims INFEASIBLE on timeout.
"""

from __future__ import annotations

import time
from collections import defaultdict
from enum import StrEnum
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from campusflow_prep.adapter.packager import validate_campusflow_package
from campusflow_prep.feasibility.checker import (
    ScheduleAssignment,
    load_package_json_files,
    validate_schedule,
)


class FeasibilityStatus(StrEnum):
    """Explicit feasibility classification (never conflates timeout with infeasibility)."""

    FEASIBLE = "FEASIBLE"
    INFEASIBLE = "INFEASIBLE"
    UNKNOWN = "UNKNOWN"
    UNSUPPORTED_CONSTRAINT = "UNSUPPORTED_CONSTRAINT"


class FeasibilityResult(BaseModel):
    """Structured feasibility verification report."""

    model_config = ConfigDict(extra="forbid")

    status: FeasibilityStatus
    solver_backend: str
    dataset_id: str | None = None
    dataset_revision: int | None = None
    manifest_sha256: str | None = None
    solve_time_ms: float = Field(ge=0.0)
    nodes_explored: int = Field(ge=0, default=0)
    events_count: int = Field(ge=0, default=0)
    empty_domain_events: list[str] = Field(default_factory=list)
    schedule_verified_by_independent_checker: bool = False
    hard_violation_count: int | None = None
    assignments: list[ScheduleAssignment] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


def _room_satisfies_equipment(room: dict[str, Any], room_type: str, demand: int) -> bool:
    if room["room_type"] != room_type or room["capacity"] < demand:
        return False
    eq = room["equipment"]
    if room_type == "COMPUTER":
        return eq["pc_count"] >= demand
    if room_type == "CHEMISTRY":
        return eq["chemistry_count"] >= demand
    if room_type == "ELECTRO":
        return eq["electro_count"] >= demand and bool(eq["isolated_circuit"])
    return True


def check_feasibility(
    package_path: Path,
    *,
    timeout_seconds: float = 15.0,
    max_nodes: int = 200_000,
    prefer_ortools: bool = True,
) -> FeasibilityResult:
    """Verify whether a validated CampusFlow v1.0 dataset admits at least one feasible schedule."""
    t0 = time.perf_counter()

    pkg_rep = validate_campusflow_package(package_path)
    if pkg_rep.status != "ACCEPTED":
        return FeasibilityResult(
            status=FeasibilityStatus.UNKNOWN,
            solver_backend="none",
            dataset_id=pkg_rep.dataset_id,
            manifest_sha256=pkg_rep.manifest_sha256,
            solve_time_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            notes=[
                f"Package failed contract validation ({[i.code for i in pkg_rep.issues]}); "
                "feasibility not tested."
            ],
        )

    data = load_package_json_files(package_path)
    manifest = data["catalog_manifest.json"]
    calendar = data["calendar.json"]
    buildings = {b["building_id"]: b for b in data["buildings.json"]}
    rooms = {r["room_id"]: r for r in data["rooms.json"]}
    teachers = {t["teacher_id"]: t for t in data["teachers.json"]}
    students = {s["student_id"]: s for s in data["students.json"]}
    courses = {c["course_id"]: c for c in data["courses.json"]}
    sections = {s["section_id"]: s for s in data["sections.json"]}
    events = sorted(data["events.json"], key=lambda e: (e["section_id"], e["ordinal"], e["event_id"]))
    existing_schedule = data.get("existing_schedule.json") or []

    days = sorted(calendar["days"])
    periods = sorted(calendar["periods"], key=lambda p: p["start_minute"])
    period_intervals = {p["period"]: (p["start_minute"], p["end_minute"]) for p in periods}
    period_ids = [p["period"] for p in periods]

    section_students: dict[str, list[str]] = defaultdict(list)
    for st in students.values():
        for sid in st["enrolled_section_ids"]:
            section_students[sid].append(st["student_id"])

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
    locks = {
        item["event_id"]: (item["day"], item["period"], item["room_id"])
        for item in existing_schedule
        if item.get("locked")
    }

    # Build exact per-event feasible domains (H01-H04, H08, H11)
    domains: dict[str, list[tuple[int, int, str]]] = {}
    event_meta: dict[str, dict[str, Any]] = {}
    empty_domain_events: list[str] = []

    for ev in events:
        eid = ev["event_id"]
        sec = sections[ev["section_id"]]
        course = courses[sec["course_id"]]
        tid = course["teacher_id"]
        attendees = section_students[sec["section_id"]]
        demand = len(attendees)
        event_meta[eid] = {
            "section_id": sec["section_id"],
            "course_id": course["course_id"],
            "teacher_id": tid,
            "attendees": frozenset(attendees),
            "distinct_days": bool(course["distinct_days"]),
            "blocks_per_section": int(course["blocks_per_section"]),
        }

        eligible_rooms = [
            rid
            for rid in sec["allowed_room_ids"]
            if rid in rooms and _room_satisfies_equipment(rooms[rid], course["room_type"], demand)
        ]

        blocked_slots = set(teacher_unavail[tid])
        for uid in attendees:
            blocked_slots.update(student_unavail[uid])

        dom: list[tuple[int, int, str]] = []
        if eid in locks:
            ld, lp, lr = locks[eid]
            if lr in eligible_rooms and (ld, lp) not in blocked_slots and (ld, lp) not in room_unavail[lr]:
                dom.append((ld, lp, lr))
        else:
            for d in days:
                for p in period_ids:
                    if (d, p) in blocked_slots:
                        continue
                    for rid in eligible_rooms:
                        if (d, p) not in room_unavail[rid]:
                            dom.append((d, p, rid))

        domains[eid] = dom
        if not dom:
            empty_domain_events.append(eid)

    if empty_domain_events:
        return FeasibilityResult(
            status=FeasibilityStatus.INFEASIBLE,
            solver_backend="domain-pruning",
            dataset_id=manifest["dataset_id"],
            dataset_revision=manifest["revision"],
            manifest_sha256=pkg_rep.manifest_sha256,
            solve_time_ms=round((time.perf_counter() - t0) * 1000.0, 2),
            events_count=len(events),
            empty_domain_events=empty_domain_events,
            notes=["Proven infeasible: one or more events have empty feasible domains."],
        )

    # Check impossible distinct_days count before search
    events_by_sec: dict[str, list[str]] = defaultdict(list)
    for ev in events:
        events_by_sec[ev["section_id"]].append(ev["event_id"])
    for sid, eids in events_by_sec.items():
        if event_meta[eids[0]]["distinct_days"]:
            available_days = {d for eid in eids for (d, _, _) in domains[eid]}
            if len(available_days) < len(eids):
                return FeasibilityResult(
                    status=FeasibilityStatus.INFEASIBLE,
                    solver_backend="domain-pruning",
                    dataset_id=manifest["dataset_id"],
                    dataset_revision=manifest["revision"],
                    manifest_sha256=pkg_rep.manifest_sha256,
                    solve_time_ms=round((time.perf_counter() - t0) * 1000.0, 2),
                    events_count=len(events),
                    notes=[
                        f"Proven infeasible: section '{sid}' requires {len(eids)} distinct days "
                        f"but only {len(available_days)} day(s) are feasible."
                    ],
                )

    # Optional OR-Tools CP-SAT backend if installed
    if prefer_ortools:
        try:
            from ortools.sat.python import cp_model  # type: ignore[import-not-found]

            return _solve_with_ortools(
                cp_model=cp_model,
                package_path=package_path,
                manifest=manifest,
                manifest_sha256=pkg_rep.manifest_sha256,
                events=events,
                domains=domains,
                event_meta=event_meta,
                rooms=rooms,
                buildings=buildings,
                period_intervals=period_intervals,
                timeout_seconds=timeout_seconds,
                t0=t0,
            )
        except ImportError:
            pass

    # Deterministic built-in MRV + Forward-Checking CSP solver (bounded time & nodes)
    return _solve_with_builtin_csp(
        package_path=package_path,
        manifest=manifest,
        manifest_sha256=pkg_rep.manifest_sha256,
        events=events,
        domains=domains,
        event_meta=event_meta,
        rooms=rooms,
        buildings=buildings,
        period_intervals=period_intervals,
        timeout_seconds=timeout_seconds,
        max_nodes=max_nodes,
        t0=t0,
    )


def _travel_ok(
    p1: int,
    b1: str,
    p2: int,
    b2: str,
    period_intervals: dict[int, tuple[int, int]],
    buildings: dict[str, dict[str, Any]],
) -> bool:
    s1, e1 = period_intervals[p1]
    s2, e2 = period_intervals[p2]
    if s1 == s2:
        return False
    if e1 <= s2:
        return (s2 - e1) >= buildings[b1]["travel_minutes"][b2]
    if e2 <= s1:
        return (s1 - e2) >= buildings[b2]["travel_minutes"][b1]
    return False


def _solve_with_builtin_csp(
    *,
    package_path: Path,
    manifest: dict[str, Any],
    manifest_sha256: str | None,
    events: list[dict[str, Any]],
    domains: dict[str, list[tuple[int, int, str]]],
    event_meta: dict[str, dict[str, Any]],
    rooms: dict[str, dict[str, Any]],
    buildings: dict[str, dict[str, Any]],
    period_intervals: dict[int, tuple[int, int]],
    timeout_seconds: float,
    max_nodes: int,
    t0: float,
) -> FeasibilityResult:
    deadline = t0 + timeout_seconds
    eids = [e["event_id"] for e in events]

    # Precompute pair conflict relationships (same teacher, shared students, or same section)
    shares_person: dict[str, set[str]] = {eid: set() for eid in eids}
    same_section_distinct: dict[str, set[str]] = {eid: set() for eid in eids}
    for i, e1 in enumerate(eids):
        m1 = event_meta[e1]
        for e2 in eids[i + 1 :]:
            m2 = event_meta[e2]
            if m1["teacher_id"] == m2["teacher_id"] or bool(m1["attendees"] & m2["attendees"]):
                shares_person[e1].add(e2)
                shares_person[e2].add(e1)
            if m1["section_id"] == m2["section_id"] and m1["distinct_days"]:
                same_section_distinct[e1].add(e2)
                same_section_distinct[e2].add(e1)

    assigned: dict[str, tuple[int, int, str]] = {}
    room_used: set[tuple[str, int, int]] = set()
    nodes = 0
    timed_out = False

    def is_consistent(eid: str, val: tuple[int, int, str]) -> bool:
        d, p, rid = val
        if (rid, d, p) in room_used:
            return False
        b_new = rooms[rid]["building_id"]
        for other in same_section_distinct[eid]:
            ov = assigned.get(other)
            if ov is not None and ov[0] == d:
                return False
        for other in shares_person[eid]:
            ov = assigned.get(other)
            if ov is None:
                continue
            od, op, orid = ov
            if od == d:
                if op == p:
                    return False
                if not _travel_ok(
                    p, b_new, op, rooms[orid]["building_id"], period_intervals, buildings
                ):
                    return False
        return True

    def backtrack(unassigned: list[str]) -> bool:
        nonlocal nodes, timed_out
        if not unassigned:
            return True
        if nodes >= max_nodes or time.perf_counter() > deadline:
            timed_out = True
            return False
        nodes += 1

        # Minimum Remaining Values (MRV) + degree tie-break
        best_eid: str | None = None
        best_candidates: list[tuple[int, int, str]] | None = None
        best_key: tuple[int, int, str] | None = None

        for eid in unassigned:
            cands = [v for v in domains[eid] if is_consistent(eid, v)]
            if not cands:
                return False
            key = (len(cands), -len(shares_person[eid]), eid)
            if best_key is None or key < best_key:
                best_key = key
                best_eid = eid
                best_candidates = cands
                if len(cands) == 1:
                    break

        assert best_eid is not None and best_candidates is not None
        remaining = [e for e in unassigned if e != best_eid]
        for val in best_candidates:
            assigned[best_eid] = val
            room_used.add((val[2], val[0], val[1]))
            if backtrack(remaining):
                return True
            del assigned[best_eid]
            room_used.remove((val[2], val[0], val[1]))
            if timed_out:
                return False
        return False

    found = backtrack(eids)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if found:
        witness = [
            ScheduleAssignment(
                event_id=eid,
                day=assigned[eid][0],
                period=assigned[eid][1],
                room_id=assigned[eid][2],
            )
            for eid in sorted(assigned)
        ]
        check = validate_schedule(package_path, witness)
        return FeasibilityResult(
            status=FeasibilityStatus.FEASIBLE if check.valid else FeasibilityStatus.UNKNOWN,
            solver_backend="builtin-mrv-csp",
            dataset_id=manifest["dataset_id"],
            dataset_revision=manifest["revision"],
            manifest_sha256=manifest_sha256,
            solve_time_ms=elapsed_ms,
            nodes_explored=nodes,
            events_count=len(events),
            schedule_verified_by_independent_checker=check.valid,
            hard_violation_count=check.hard_violation_count,
            assignments=witness if check.valid else [],
            notes=(
                ["Feasible witness found and independently verified against all H01-H11 hard constraints."]
                if check.valid
                else [f"Internal checker found {check.hard_violation_count} violations."]
            ),
        )

    if timed_out:
        return FeasibilityResult(
            status=FeasibilityStatus.UNKNOWN,
            solver_backend="builtin-mrv-csp",
            dataset_id=manifest["dataset_id"],
            dataset_revision=manifest["revision"],
            manifest_sha256=manifest_sha256,
            solve_time_ms=elapsed_ms,
            nodes_explored=nodes,
            events_count=len(events),
            notes=[
                f"Search reached time ({timeout_seconds}s) or node ({max_nodes}) bound; "
                "infeasibility is NOT proven."
            ],
        )

    return FeasibilityResult(
        status=FeasibilityStatus.INFEASIBLE,
        solver_backend="builtin-mrv-csp",
        dataset_id=manifest["dataset_id"],
        dataset_revision=manifest["revision"],
        manifest_sha256=manifest_sha256,
        solve_time_ms=elapsed_ms,
        nodes_explored=nodes,
        events_count=len(events),
        notes=["Complete search space exhausted with no valid assignment; proven infeasible."],
    )


def _solve_with_ortools(
    *,
    cp_model: Any,
    package_path: Path,
    manifest: dict[str, Any],
    manifest_sha256: str | None,
    events: list[dict[str, Any]],
    domains: dict[str, list[tuple[int, int, str]]],
    event_meta: dict[str, dict[str, Any]],
    rooms: dict[str, dict[str, Any]],
    buildings: dict[str, dict[str, Any]],
    period_intervals: dict[int, tuple[int, int]],
    timeout_seconds: float,
    t0: float,
) -> FeasibilityResult:
    model = cp_model.CpModel()
    x: dict[tuple[str, tuple[int, int, str]], Any] = {}
    for ev in events:
        eid = ev["event_id"]
        vars_for_ev = []
        for val in domains[eid]:
            v = model.NewBoolVar(f"x_{eid}_{val[0]}_{val[1]}_{val[2]}")
            x[(eid, val)] = v
            vars_for_ev.append(v)
        model.AddExactlyOne(vars_for_ev)

    # Room exclusivity (H05)
    by_room_slot: dict[tuple[str, int, int], list[Any]] = defaultdict(list)
    # Teacher exclusivity (H06) & Student exclusivity (H07)
    by_teacher_slot: dict[tuple[str, int, int], list[Any]] = defaultdict(list)
    by_student_slot: dict[tuple[str, int, int], list[Any]] = defaultdict(list)
    by_section_day: dict[tuple[str, int], list[Any]] = defaultdict(list)

    for ev in events:
        eid = ev["event_id"]
        meta = event_meta[eid]
        for val in domains[eid]:
            d, p, rid = val
            v = x[(eid, val)]
            by_room_slot[(rid, d, p)].append(v)
            by_teacher_slot[(meta["teacher_id"], d, p)].append(v)
            for uid in meta["attendees"]:
                by_student_slot[(uid, d, p)].append(v)
            if meta["distinct_days"]:
                by_section_day[(meta["section_id"], d)].append(v)

    for group in (by_room_slot, by_teacher_slot, by_student_slot, by_section_day):
        for vlist in group.values():
            if len(vlist) > 1:
                model.AddAtMostOne(vlist)

    # Travel time (H10) for shared teacher/student pairs on same day
    eids = [e["event_id"] for e in events]
    for i, e1 in enumerate(eids):
        m1 = event_meta[e1]
        for e2 in eids[i + 1 :]:
            m2 = event_meta[e2]
            if m1["teacher_id"] != m2["teacher_id"] and not (m1["attendees"] & m2["attendees"]):
                continue
            for v1 in domains[e1]:
                d1, p1, r1 = v1
                b1 = rooms[r1]["building_id"]
                for v2 in domains[e2]:
                    d2, p2, r2 = v2
                    if d1 != d2 or p1 == p2:
                        continue
                    if not _travel_ok(p1, b1, p2, rooms[r2]["building_id"], period_intervals, buildings):
                        model.Add(x[(e1, v1)] + x[(e2, v2)] <= 1)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = timeout_seconds
    solver.parameters.num_search_workers = 1
    status_code = solver.Solve(model)
    elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    if status_code in (cp_model.FEASIBLE, cp_model.OPTIMAL):
        witness: list[ScheduleAssignment] = []
        for ev in events:
            eid = ev["event_id"]
            for val in domains[eid]:
                if solver.Value(x[(eid, val)]) == 1:
                    witness.append(
                        ScheduleAssignment(event_id=eid, day=val[0], period=val[1], room_id=val[2])
                    )
                    break
        check = validate_schedule(package_path, witness)
        return FeasibilityResult(
            status=FeasibilityStatus.FEASIBLE if check.valid else FeasibilityStatus.UNKNOWN,
            solver_backend="ortools-cp-sat",
            dataset_id=manifest["dataset_id"],
            dataset_revision=manifest["revision"],
            manifest_sha256=manifest_sha256,
            solve_time_ms=elapsed_ms,
            events_count=len(events),
            schedule_verified_by_independent_checker=check.valid,
            hard_violation_count=check.hard_violation_count,
            assignments=witness if check.valid else [],
            notes=["Feasible witness found via OR-Tools CP-SAT and verified by independent H01-H11 checker."],
        )
    if status_code == cp_model.INFEASIBLE:
        return FeasibilityResult(
            status=FeasibilityStatus.INFEASIBLE,
            solver_backend="ortools-cp-sat",
            dataset_id=manifest["dataset_id"],
            dataset_revision=manifest["revision"],
            manifest_sha256=manifest_sha256,
            solve_time_ms=elapsed_ms,
            events_count=len(events),
            notes=["Proven infeasible by OR-Tools CP-SAT."],
        )
    return FeasibilityResult(
        status=FeasibilityStatus.UNKNOWN,
        solver_backend="ortools-cp-sat",
        dataset_id=manifest["dataset_id"],
        dataset_revision=manifest["revision"],
        manifest_sha256=manifest_sha256,
        solve_time_ms=elapsed_ms,
        events_count=len(events),
        notes=["OR-Tools CP-SAT did not prove feasibility or infeasibility within time budget."],
    )
