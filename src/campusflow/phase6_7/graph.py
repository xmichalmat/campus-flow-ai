"""P1-C Part 1: Revision-bound conflict evidence graph and bounded read-only counterfactual diagnostic probes."""
from collections import Counter, defaultdict

from campusflow.phase6_4.planning import fingerprint
from campusflow.phase6_4.solver import Domains, Options, Terms, solve_scope
from campusflow.phase6_5.planning import dependencies


def _conditional_feasible_count(problem, event_id: str, domains: Domains, fixed_by_event: dict, people_peers: set) -> int:
    """
    Count placements of event_id not directly colliding with currently fixed events (room-slot,
    participant same-slot, distinct-day). Explicitly conservative on partial nonmetric travel!
    """
    f = problem.facts[event_id]
    occ_room_slot = {(a.room_id, a.day, a.period) for e, a in fixed_by_event.items() if e != event_id}
    occ_person_slot = {fixed_by_event[o].key for o in people_peers if o in fixed_by_event and o != event_id}
    occ_section_days = (
        {
            a.day
            for e, a in fixed_by_event.items()
            if e != event_id and problem.facts[e].section.section_id == f.section.section_id
        }
        if f.course.distinct_days
        else set()
    )
    count = 0
    for a in domains.get(event_id):
        if (a.room_id, a.day, a.period) in occ_room_slot:
            continue
        if a.key in occ_person_slot:
            continue
        if a.day in occ_section_days:
            continue
        count += 1
    return count


def build_conflict_evidence_graph(
    problem,
    board,
    actor: str,
    focus_events: tuple[str, ...],
    domains: Domains,
    *,
    indexes=None,
    confirmed_failed_scopes: list[tuple[str, ...]] | None = None,
    max_nodes: int = 18,
    max_depth: int = 2,
) -> dict:
    """
    Build a compact revision-bound conflict evidence graph via indexed public joins (no all-pairs explosion).
    Distinguishes EXACT_OBSERVED_COLLISION, POTENTIAL_DEPENDENCY, HEURISTIC_HINT, and SOLVER_CONFIRMED_SCOPED_FAILURE.
    Includes immutable locks & protected reservations as read-only evidence (selectable=False).
    """
    people, rooms, sections = indexes or dependencies(problem)
    fixed = {a.event_id: a for a in board.state}
    locks = set(problem.locks)
    protected = set(board.protected)
    focus_set = set(focus_events)

    edge_records = []
    neighbor_score = Counter()
    neighbor_depth = {}

    def inspect_layer(seeds: set[str], depth: int):
        next_seeds = set()
        for e in sorted(seeds):
            f = problem.facts[e]
            avail = domains.get(e)
            occ_cells = {(a.room_id, a.day, a.period) for a in avail}
            slots = {a.key for a in avail}
            days = {a.day for a in avail}
            room_peers = set().union(*(rooms[r] for r in f.section.allowed_room_ids))
            part_peers = people[e]
            sect_peers = sections[f.section.section_id] if f.course.distinct_days else set()
            teacher_id = f.course.teacher_id
            candidates = (room_peers | part_peers | sect_peers) - {e}
            for other in sorted(candidates):
                prev = fixed.get(other)
                is_lock = other in locks
                is_prot = other in protected
                added = False
                if prev is not None:
                    if other in room_peers and (prev.room_id, prev.day, prev.period) in occ_cells:
                        etype = "LOCK_BARRIER" if is_lock else ("PROTECTED_BARRIER" if is_prot else "ROOM_SLOT_COLLISION")
                        w = 6 if depth == 1 else 2
                        edge_records.append((e, other, etype, "EXACT_OBSERVED_COLLISION", w))
                        neighbor_score[other] += w
                        added = True
                    if other in part_peers and prev.day in days:
                        same_teacher = problem.facts[other].course.teacher_id == teacher_id
                        if prev.key in slots:
                            etype = "TEACHER_OVERLAP" if same_teacher else "PARTICIPANT_OVERLAP"
                            eclass = "EXACT_OBSERVED_COLLISION"
                            w = 8 if depth == 1 else 3
                        else:
                            etype = "TRAVEL_BRIDGE"
                            eclass = "POTENTIAL_DEPENDENCY"
                            w = 3 if depth == 1 else 1
                        edge_records.append((e, other, etype, eclass, w))
                        neighbor_score[other] += w
                        added = True
                    if other in sect_peers and prev.day in days:
                        w = 5 if depth == 1 else 2
                        edge_records.append((e, other, "DISTINCT_DAY", "EXACT_OBSERVED_COLLISION", w))
                        neighbor_score[other] += w
                        added = True
                elif other in part_peers and depth == 1:
                    edge_records.append((e, other, "PARTICIPANT_OVERLAP", "POTENTIAL_DEPENDENCY", 1))
                    neighbor_score[other] += 1
                    added = True
                if added and other not in focus_set:
                    if other not in neighbor_depth:
                        neighbor_depth[other] = depth
                    if depth < max_depth and not is_lock and not is_prot:
                        next_seeds.add(other)
        return next_seeds

    layer2_seeds = inspect_layer(focus_set, depth=1)
    if max_depth >= 2 and layer2_seeds:
        # Bound depth-2 fanout to top-4 highest-scoring depth-1 neighbors so large catalogs stay fast!
        top_l1 = set(sorted(layer2_seeds, key=lambda x: (-neighbor_score[x], x))[:4])
        inspect_layer(top_l1, depth=2)

    all_neighbors = sorted(neighbor_score.keys() - focus_set, key=lambda x: (-neighbor_score[x], neighbor_depth.get(x, 9), x))
    room_for_neighbors = max(0, max_nodes - len(focus_set))
    selected_neighbors = all_neighbors[:room_for_neighbors]
    dropped = max(0, len(all_neighbors) - len(selected_neighbors))

    kept_events = sorted(focus_set | set(selected_neighbors))
    kept_set = set(kept_events)

    nodes = []
    lock_idx = 0
    for eid in kept_events:
        f = problem.facts[eid]
        is_lock = eid in locks
        is_prot = eid in protected
        if eid in focus_set:
            role = "FOCUS_OWNED"
        elif is_lock:
            role = "IMMUTABLE_LOCK"
        elif is_prot:
            role = "PROTECTED_RESERVATION"
        else:
            role = "MOVABLE_PEER"
        selectable = not is_lock and not is_prot
        opaque_ref = f"LOCK{lock_idx + 1}" if not selectable else eid
        if not selectable:
            lock_idx += 1
        cond_feas = _conditional_feasible_count(problem, eid, domains, fixed, people[eid])
        nodes.append(
            {
                "event_id": eid,
                "opaque_ref": opaque_ref,
                "role": role,
                "selectable": selectable,
                "owner_agent_id": f.course.owner_agent_id,
                "priority": f.priority,
                "student_impact": len(f.students),
                "scheduled": eid in fixed,
                "domain_total": len(domains.get(eid)),
                "conditional_feasible_count": cond_feas,
                "depth": 0 if eid in focus_set else neighbor_depth.get(eid, 1),
                "blocker_score": neighbor_score.get(eid, 0),
            }
        )

    # Deduplicate edges among kept nodes and assign stable evidence IDs EV1..EVm
    opaque_lookup = {n["event_id"]: n["opaque_ref"] for n in nodes}
    unique_edges = {}
    for src, dst, etype, eclass, w in edge_records:
        if src not in kept_set or dst not in kept_set:
            continue
        key = (src, dst, etype, eclass)
        if key not in unique_edges or w > unique_edges[key]:
            unique_edges[key] = w

    edges = []
    ranked_edges = sorted(unique_edges.items(), key=lambda kv: (-kv[1], kv[0]))[:32]
    for idx, ((src, dst, etype, eclass), w) in enumerate(ranked_edges, 1):
        edges.append(
            {
                "evidence_id": f"EV{idx}",
                "src_event_id": src,
                "dst_event_id": dst,
                "src_opaque": opaque_lookup[src],
                "dst_opaque": opaque_lookup[dst],
                "edge_type": etype,
                "evidence_class": eclass,
                "weight": w,
            }
        )

    # Add solver-confirmed scoped failure evidence nodes/records if supplied
    if confirmed_failed_scopes:
        for f_idx, f_scope in enumerate(confirmed_failed_scopes[-3:], 1):
            valid_members = [e for e in f_scope if e in kept_set]
            if valid_members:
                edges.append(
                    {
                        "evidence_id": f"EVF{f_idx}",
                        "src_event_id": valid_members[0],
                        "dst_event_id": valid_members[-1],
                        "src_opaque": opaque_lookup[valid_members[0]],
                        "dst_opaque": opaque_lookup[valid_members[-1]],
                        "edge_type": "SCOPED_SOLVER_INFEASIBLE",
                        "evidence_class": "SOLVER_CONFIRMED_SCOPED_FAILURE",
                        "weight": 10,
                    }
                )

    return {
        "revision": board.revision,
        "state_hash": fingerprint(board.state),
        "actor": actor,
        "nodes": nodes,
        "edges": edges,
        "dropped_neighbors": dropped,
        "truncated": dropped > 0,
        "assumption_note": "conditional_feasible_count treats outside-scope board assignments as fixed; partial nonmetric travel may become feasible once an intervening bridge event is scheduled.",
    }


def diagnostic_probe(
    problem,
    board,
    scope: tuple[str, ...],
    domains: Domains,
    *,
    options: Options = Options(seconds=2.0, seed=67),
    terms: Terms = Terms(objective="FEASIBILITY"),
) -> dict:
    """
    Bounded read-only counterfactual diagnostic probe on an isolated immutable snapshot.
    Never writes to board; returns verified scoped status (explicitly NOT global proof).
    """
    scope = tuple(sorted(scope))
    fixed = tuple(a for a in board.state if a.event_id not in scope)
    res = solve_scope(
        problem,
        scope,
        fixed,
        options=options,
        domains=domains,
        terms=terms,
        reference=board.state,
    )
    return {
        "probe_scope": list(scope),
        "revision": board.revision,
        "state_hash": fingerprint(board.state),
        "scoped_status": res.status,
        "has_solution": bool(res.assignments),
        "native_calls": res.metrics.get("native_calls", 0),
        "wall_s": res.metrics.get("wall_s", 0.0),
        "not_global_proof": True,
        "note": "Read-only scoped counterfactual probe; INFEASIBLE proves only this fixed-outside scope.",
    }
