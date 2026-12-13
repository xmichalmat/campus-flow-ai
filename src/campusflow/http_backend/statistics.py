"""Truthful backend constraint statistics derived from immutable input, final schedule, and independent checker."""
from __future__ import annotations

from collections import defaultdict

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.planning import fingerprint, measure

STATISTICS_VERSION = "1.0"

RULE_LABELS = {
    "H01": "Úplnost a platnost přiřazení",
    "H02": "Způsobilost učebny a typ učebny",
    "H03": "Kapacita učebny",
    "H04": "Vybavení učebny",
    "H05": "Kolize učebny ve stejném čase",
    "H06": "Kolize vyučujícího ve stejném čase",
    "H07": "Kolize studenta ve stejném čase",
    "H08": "Časová nedostupnost učebny, vyučujícího nebo studenta",
    "H09": "Výuka paralelky v různé dny",
    "H10": "Čas přesunu mezi budovami",
    "H11": "Neměnné zamčené rezervace",
}
RULES = tuple(RULE_LABELS.keys())


def truthful_percentage(satisfied: int, evaluated: int, violations: int) -> float | None:
    """Compute a percentage rounded to 1 decimal that NEVER masks a violation as 100.0%."""
    if evaluated <= 0:
        return None
    if violations == 0 and satisfied == evaluated:
        return 100.0
    raw = (100.0 * max(0, min(satisfied, evaluated))) / evaluated
    rounded = round(raw, 1)
    if violations > 0 and rounded >= 100.0:
        return 99.9
    return rounded


def compute_constraint_statistics(problem, schedule, *, run_id: str, scope_review: dict | None = None) -> dict:
    """Compute hard constraint compliance, soft preference satisfaction, and original/retained completeness.

    Derived exclusively from:
    - immutable `problem` (snapshot input)
    - final committed `schedule`
    - independent H01–H11 checker (`validate_schedule`)
    - canonical quality measurement (`planning.measure`)
    - explicit `scope_review` (when events were deferred)
    """
    data = tuple(schedule)
    deferred_events = sorted(set(scope_review.get("events", []))) if scope_review else []
    deferred_set = set(deferred_events)
    has_deferred = len(deferred_set) > 0

    full_check = validate_schedule(problem, data, partial=False)
    partial_check = validate_schedule(problem, data, partial=True)
    active_violations = partial_check.violations if has_deferred else full_check.violations

    rooms = problem.entities["rooms"]
    teachers = problem.entities["teachers"]
    teacher_aliases = {tid: f"T{i}" for i, tid in enumerate(sorted(teachers), 1)}

    # Partition valid unique assignments vs duplicates/unknowns (exact mirror of checker.py)
    known: dict[str, Assignment] = {}
    duplicate_or_invalid_count = 0
    for row in data:
        if not isinstance(row, Assignment):
            duplicate_or_invalid_count += 1
            continue
        e = row.event_id
        if e in known or e not in problem.facts or row.room_id not in rooms or row.day not in problem.days or row.period not in problem.periods:
            duplicate_or_invalid_count += 1
            continue
        known[e] = row

    # Completeness: strictly separate original catalog vs retained active scope
    original_total = len(problem.facts)
    original_assigned = len(known)
    original_complete = (original_assigned == original_total and duplicate_or_invalid_count == 0)
    original_pct = truthful_percentage(
        original_assigned,
        original_total,
        0 if original_complete else max(1, original_total - original_assigned + duplicate_or_invalid_count),
    )

    retained_total = original_total - len(deferred_set)
    retained_assigned = sum(1 for e in known if e not in deferred_set)
    unscheduled_active_events = sorted((set(problem.facts) - deferred_set) - set(known))
    unscheduled_active_count = len(unscheduled_active_events)
    retained_complete = (
        retained_assigned == retained_total
        and unscheduled_active_count == 0
        and duplicate_or_invalid_count == 0
    )
    retained_pct = truthful_percentage(
        retained_assigned,
        retained_total,
        0 if retained_complete else max(1, unscheduled_active_count + duplicate_or_invalid_count),
    )
    retained_scope_valid = retained_complete and len(partial_check.violations) == 0

    # Per-rule evaluated denominators mirroring checker.py exact buckets
    by_room = defaultdict(list)
    teacher_buckets = defaultdict(list)
    student_buckets = defaultdict(list)
    distinct_section_days = defaultdict(list)
    attendance_day = defaultdict(list)

    for e, row in known.items():
        facts = problem.facts[e]
        course = facts.course
        by_room[row.room_id, row.key].append(e)
        teacher_buckets[course.teacher_id, row.key].append(e)
        attendance_day["H06", course.teacher_id, row.day].append(row)
        for s in facts.students:
            student_buckets[s, row.key].append(e)
            attendance_day["H07", s, row.day].append(row)
        if course.distinct_days:
            distinct_section_days[facts.section.section_id, row.day].append(e)

    # Count H10 consecutive same-day transition pairs (exact mirror of checker.py lines 78-93)
    h10_evaluated = 0
    h10_violated_pairs = 0
    for (_, _, _), rows in attendance_day.items():
        rows.sort(key=lambda a: (problem.periods[a.period].start_minute, a.event_id))
        for left, right in zip(rows, rows[1:]):
            if left.period == right.period:
                continue
            h10_evaluated += 1
            available = problem.periods[right.period].start_minute - problem.periods[left.period].end_minute
            required = problem.travel[rooms[left.room_id].building_id][rooms[right.room_id].building_id]
            if available < required:
                h10_violated_pairs += 1

    # Group independent checker violations by rule (on active scope)
    violations_by_rule: dict[str, list] = defaultdict(list)
    for v in active_violations:
        violations_by_rule[v.rule].append(v)

    full_violations_by_rule: dict[str, list] = defaultdict(list)
    for v in full_check.violations:
        full_violations_by_rule[v.rule].append(v)

    evaluated_counts = {
        "H01": (retained_total if has_deferred else original_total) + duplicate_or_invalid_count,
        "H02": len(known),
        "H03": len(known),
        "H04": len(known),
        "H05": len(by_room),
        "H06": len(teacher_buckets),
        "H07": len(student_buckets),
        "H08": len(known),
        "H09": len(distinct_section_days),
        "H10": h10_evaluated,
        "H11": len(problem.locks),
    }

    per_rule = []
    total_evaluated_hard = 0
    total_violated_hard = 0
    for rule in RULES:
        ev_count = evaluated_counts[rule]
        checker_v = violations_by_rule.get(rule, [])
        if rule == "H01":
            viol_inst = unscheduled_active_count + duplicate_or_invalid_count
        elif rule == "H10":
            viol_inst = h10_violated_pairs
        else:
            viol_inst = len(checker_v)
        sat_inst = max(0, ev_count - viol_inst) if ev_count > 0 else 0
        pct = truthful_percentage(sat_inst, ev_count, max(viol_inst, len(checker_v)))
        total_evaluated_hard += ev_count
        total_violated_hard += viol_inst
        per_rule.append({
            "rule": rule,
            "label": RULE_LABELS[rule],
            "evaluated_instances": ev_count,
            "satisfied_instances": sat_inst,
            "violated_instances": viol_inst,
            "checker_violations": len(checker_v),
            "full_catalog_checker_violations": len(full_violations_by_rule.get(rule, [])),
            "compliance_percentage": pct,
            "applicable": ev_count > 0,
            "violations": [
                {"events": list(v.events), "detail": v.detail}
                for v in checker_v[:50]
            ],
        })

    # Total active hard checker violations (also counts unscheduled active events if any!)
    active_checker_violation_count = len(active_violations) + (1 if has_deferred and unscheduled_active_count > 0 else 0)
    hard_compliance_pct = truthful_percentage(
        max(0, total_evaluated_hard - total_violated_hard),
        total_evaluated_hard,
        max(total_violated_hard, active_checker_violation_count),
    )

    # Soft preferences: exact Teacher.preferred_periods on FINAL committed schedule
    satisfied_pref = 0
    violated_pref = 0
    not_applicable_pref = 0
    not_evaluated_deferred = 0
    not_evaluated_unscheduled = 0
    violated_events = []
    per_teacher_stats: dict[str, dict] = {
        tid: {
            "teacher_id": tid,
            "teacher_alias": teacher_aliases[tid],
            "preferred_periods": list(t.preferred_periods),
            "evaluated": 0,
            "satisfied": 0,
            "violated": 0,
            "not_applicable": 0,
            "not_evaluated_missing": 0,
        }
        for tid, t in sorted(teachers.items())
    }

    for e in sorted(problem.facts):
        facts = problem.facts[e]
        course = facts.course
        tid = course.teacher_id
        teacher = teachers[tid]
        t_stat = per_teacher_stats[tid]
        assignment = known.get(e)
        if assignment is None:
            t_stat["not_evaluated_missing"] += 1
            if e in deferred_set:
                not_evaluated_deferred += 1
            else:
                not_evaluated_unscheduled += 1
            continue
        if not teacher.preferred_periods:
            not_applicable_pref += 1
            t_stat["not_applicable"] += 1
            continue
        t_stat["evaluated"] += 1
        if assignment.period in teacher.preferred_periods:
            satisfied_pref += 1
            t_stat["satisfied"] += 1
        else:
            violated_pref += 1
            t_stat["violated"] += 1
            violated_events.append({
                "event_id": e,
                "course_id": course.course_id,
                "course_name": course.name,
                "section_id": facts.section.section_id,
                "teacher_id": tid,
                "teacher_alias": teacher_aliases[tid],
                "day": assignment.day,
                "period": assignment.period,
                "room_id": assignment.room_id,
                "preferred_periods": list(teacher.preferred_periods),
            })

    evaluated_pref = satisfied_pref + violated_pref
    soft_pct = truthful_percentage(satisfied_pref, evaluated_pref, violated_pref)

    by_teacher_list = []
    for tid in sorted(per_teacher_stats):
        row = per_teacher_stats[tid]
        row["satisfaction_percentage"] = truthful_percentage(row["satisfied"], row["evaluated"], row["violated"])
        by_teacher_list.append(row)

    # Cross-check with canonical planning.measure() on the exact same scheduled assignments
    measured = measure(problem, tuple(known.values()))
    if measured["potential"][3] != violated_pref:
        raise RuntimeError(
            f"Soft preference violation count mismatch: statistics={violated_pref} vs measure={measured['potential'][3]}"
        )

    return {
        "statistics_version": STATISTICS_VERSION,
        "run_id": run_id,
        "dataset_fingerprint": problem.snapshot.fingerprint,
        "dataset_revision": problem.snapshot.manifest.revision,
        "scope_fingerprint": scope_review.get("scope_fingerprint") if scope_review else None,
        "schedule_digest": fingerprint(data),
        "completeness": {
            "original_total": original_total,
            "original_assigned": original_assigned,
            "original_complete": original_complete,
            "original_percentage": original_pct,
            "retained_total": retained_total,
            "retained_assigned": retained_assigned,
            "retained_complete": retained_complete,
            "retained_percentage": retained_pct,
            "retained_scope_valid": retained_scope_valid,
            "deferred_count": len(deferred_set),
            "deferred_events": deferred_events,
            "unscheduled_active_count": unscheduled_active_count,
            "unscheduled_active_events": unscheduled_active_events,
            "duplicate_or_invalid_count": duplicate_or_invalid_count,
            "has_deferred": has_deferred,
        },
        "hard_constraints": {
            "scope": "retained_scope" if has_deferred else "full_catalog",
            "independent_checker_valid": retained_scope_valid if has_deferred else full_check.valid,
            "full_catalog_valid": full_check.valid,
            "active_checker_violations": active_checker_violation_count,
            "retained_scope_checker_violations": len(partial_check.violations),
            "full_catalog_checker_violations": len(full_check.violations),
            "evaluated_instances": total_evaluated_hard,
            "satisfied_instances": max(0, total_evaluated_hard - total_violated_hard),
            "violated_instances": total_violated_hard,
            "compliance_percentage": hard_compliance_pct,
            "by_rule": per_rule,
        },
        "soft_preferences": {
            "definition": "Teacher.preferred_periods evaluated per scheduled event on final committed schedule",
            "applicable": evaluated_pref > 0,
            "evaluated_instances": evaluated_pref,
            "satisfied_instances": satisfied_pref,
            "violated_instances": violated_pref,
            "not_applicable_events": not_applicable_pref,
            "not_evaluated_missing": not_evaluated_deferred + not_evaluated_unscheduled,
            "not_evaluated_deferred": not_evaluated_deferred,
            "not_evaluated_unscheduled_active": not_evaluated_unscheduled,
            "satisfaction_percentage": soft_pct,
            "measure_potential_preference_violations": measured["potential"][3],
            "by_teacher": by_teacher_list,
            "violated_events": violated_events,
        },
        "objective_metrics": {
            "student_idle_minutes": {"value": measured["potential"][0], "unit": "min"},
            "teacher_idle_minutes": {"value": measured["potential"][1], "unit": "min"},
            "total_travel_minutes": {"value": measured["potential"][2], "unit": "min"},
            "teacher_preference_violations": {"value": measured["potential"][3], "unit": "events"},
            "unused_booked_seats": {"value": measured["unused_booked_seats"], "unit": "seats"},
        },
    }
