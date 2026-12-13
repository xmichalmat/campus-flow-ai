"""Aggregate catalog difficulty with no witness input."""
from collections import Counter, defaultdict
from itertools import combinations
from statistics import median

from campusflow.phase6_4.solver import Domains


def distribution(values):
    seq = sorted(values)
    if not seq:
        return {"n": 0}
    return {"n": len(seq), "min": seq[0], "median": median(seq), "p95": seq[(95 * len(seq) + 99) // 100 - 1], "max": seq[-1]}


def characterize(problem):
    rooms = problem.entities["rooms"]
    domains = Domains(problem)
    choices = {e: domains.get(e) for e in problem.facts}
    room_slots = defaultdict(set)
    events_by_kind = Counter()
    placements = 0
    for e, values in choices.items():
        kind = problem.facts[e].course.room_type
        events_by_kind[kind] += 1
        placements += len(values)
        room_slots[kind].update((a.room_id, a.day, a.period) for a in values)
    people = defaultdict(list)
    for signature, identities in problem.signatures.items():
        for role, _ in identities:
            people[role].append(len(signature))
    # Cap distinct edges and pair work rather than allocating a full adjacency matrix.
    limit = 250_000
    edges = set()
    work = 0
    exact = True
    for signature in problem.signatures:
        for a, b in combinations(signature, 2):
            work += 1
            if len(edges) >= limit or work >= limit * 4:
                exact = False
                break
            edges.add((a, b))
        if not exact:
            break
    nodes = set(problem.facts)
    cross_owner = sum(problem.facts[a].course.owner_agent_id != problem.facts[b].course.owner_agent_id for a, b in edges)
    graph = defaultdict(set)
    for a, b in edges:
        graph[a].add(b)
        graph[b].add(a)
    components = []
    while nodes:
        queue = [nodes.pop()]
        count = 0
        while queue:
            node = queue.pop()
            count += 1
            neighbors = graph[node] & nodes
            nodes.difference_update(neighbors)
            queue.extend(neighbors)
        components.append(count)
    travel = problem.travel
    counts = {name: len(rows) for name, rows in problem.entities.items()}
    edge_denominator = counts["events"] * (counts["events"] - 1) // 2
    slot_minutes = [b.start_minute - a.end_minute for a, b in zip(problem.chronology, problem.chronology[1:])]
    avail = sum(len(problem.slots) - len(problem.room_unavailable[r]) for r in rooms)
    return {"counts": counts, "slots": len(problem.slots), "days": len(problem.days), "periods": len(problem.periods),
        "room_types": dict(Counter(r.room_type for r in rooms.values())), "placements": placements,
        "domain_sizes": distribution(map(len, choices.values())), "empty_domains": sum(not v for v in choices.values()),
        "eligible_rooms": distribution(len(f.section.allowed_room_ids) for f in problem.facts.values()),
        "attendance": distribution(len(f.students) for f in problem.facts.values()),
        "activity_per_person": {role: distribution(v) for role, v in people.items()},
        "owned_events": distribution(len(v) for v in problem.by_owner.values()),
        "attendance_signatures": len(problem.signatures), "shared_events": sum(len(f.subscribers)>1 for f in problem.facts.values()),
        "distinct_days_sections": sum(problem.entities["courses"][s.course_id].distinct_days for s in problem.entities["sections"].values()),
        "locked": len(problem.locks), "existing": None if problem.existing is None else len(problem.existing),
        "travel_asymmetric_arcs": sum(travel[a][b] != travel[b][a] for a in travel for b in travel),
        "travel_directed_max_minutes": max((x for row in travel.values() for x in row.values()), default=0),
        "travel_arcs_exceeding_any_adjacent_gap": sum(v > min(slot_minutes,default=1440) for row in travel.values() for v in row.values()),
        "travel_triangle_violations": sum(travel[a][c] > travel[a][b] + travel[b][c] for a in travel for b in travel for c in travel),
        "available_room_slot_ratio": avail / max(1, len(rooms) * len(problem.slots)),
        "equipment_and_room_slot_pressure": {k: {"events": n, "eligible_placement_cells": len(room_slots[k]),
                                                  "ratio": n / max(1, len(room_slots[k]))} for k, n in events_by_kind.items()},
        "overlap": {"edges": len(edges), "cross_owner_edges": cross_owner, "exact": exact,
                    "density": len(edges) / max(1,edge_denominator), "components": distribution(components) if exact else None}}
