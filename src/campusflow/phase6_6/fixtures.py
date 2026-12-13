"""Frozen Phase 6.6 synthetic development qualification & held-out evaluation fixtures."""
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.synthetic import (
    agent,
    assignment,
    catalogue,
    component,
    improvement,
    named,
    participant,
    travel_fixture,
    venue,
    write_package,
)


def dev_01_easy_owner():
    """DEV-01: Straightforward two-owner independent placement (each owner succeeds solo)."""
    data = catalogue([1], [10, 40])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "room-1", "East")
    venue(data, "room-2", "East")
    for actor in ("Alpha", "Beta"):
        agent(data, actor)
        component(data, actor, actor, ["room-1", "room-2"], "BASIC")
        participant(data, f"stu-{actor}", actor, [f"section:{actor}"])
    named(data, "teachers", "teacher:Alpha")["preferred_periods"] = [10]
    named(data, "teachers", "teacher:Beta")["preferred_periods"] = [40]
    return data


def dev_02_coalition_blocker():
    """DEV-02: Classic two-owner blocker (owner:A takes period 10, blocking owner:B whose only slot is 10)."""
    data = catalogue([6], [10, 40])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "shared", "East")
    for actor in ("A", "B", "subscriber"):
        agent(data, actor)
    for actor in ("A", "B"):
        component(data, actor, actor, ["shared"], "BASIC")
        participant(data, f"student:{actor}", actor, [f"section:{actor}"])
    participant(data, "shared-person", "subscriber", ["section:A", "section:B"])
    named(data, "teachers", "teacher:A")["preferred_periods"] = [10]
    named(data, "teachers", "teacher:B")["unavailable_slots"] = [{"day": 6, "period": 40}]
    return data


def dev_03_terms_constraints():
    """DEV-03: Controlled terms fixture with two rooms and three slots for avoid_slots/required_room/protect tests."""
    data = catalogue([2], [10, 40, 90])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "hall-a", "East")
    venue(data, "hall-b", "East")
    agent(data, "Lead")
    agent(data, "Peer")
    component(data, "L1", "Lead", ["hall-a", "hall-b"], "BASIC")
    component(data, "L2", "Lead", ["hall-a", "hall-b"], "BASIC")
    component(data, "P1", "Peer", ["hall-a"], "BASIC")
    participant(data, "stu-shared", "Lead", ["section:L1", "section:L2", "section:P1"])
    participant(data, "stu-peer", "Peer", ["section:P1"])
    named(data, "teachers", "teacher:L1")["preferred_periods"] = [10]
    named(data, "teachers", "teacher:L2")["preferred_periods"] = [40]
    return data


def dev_04_quality_swap():
    """DEV-04: Three-owner shared-room quality snapshot where joint 2-event swap reduces student idle 160->20."""
    data, _ = improvement(True)
    return data


def dev_05_locked_impossible():
    """DEV-05: Negative control where locked event occupies the sole slot of owner:B (globally infeasible)."""
    data = dev_02_coalition_blocker()
    data["existing_schedule"] = [{"event_id": "event:A:1", "day": 6, "period": 10, "room_id": "shared", "locked": True}]
    return data


def dev_06_veto_exclusion():
    """DEV-06: Offer exclusion & alternative-search fixture (multiple valid placements in two slots/rooms)."""
    data = catalogue([3], [10, 40, 90])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "r1", "East")
    venue(data, "r2", "East")
    agent(data, "Host")
    agent(data, "Guest")
    component(data, "H", "Host", ["r1", "r2"], "BASIC")
    component(data, "G", "Guest", ["r1", "r2"], "BASIC")
    participant(data, "s1", "Host", ["section:H", "section:G"])
    participant(data, "s2", "Guest", ["section:G"])
    named(data, "teachers", "teacher:H")["preferred_periods"] = [10]
    named(data, "teachers", "teacher:G")["preferred_periods"] = [40]
    return data


# === HELD-OUT EVALUATION FIXTURES (distinct IDs, altered topology, competing alternatives) ===


def hold_01_easy_multiroom():
    """HOLD-01: Held-out easy multi-owner, multi-room placement (3 owners, 4 events, 2 buildings)."""
    data = catalogue([1, 4], [10, 40, 90])
    data["buildings"] = [
        {"building_id": "North", "dominant_type": "BASIC", "travel_minutes": {"North": 0, "South": 15}},
        {"building_id": "South", "dominant_type": "COMPUTER", "travel_minutes": {"North": 15, "South": 0}},
    ]
    venue(data, "N-101", "North", "BASIC")
    venue(data, "S-201", "South", "COMPUTER")
    for name in ("DeptX", "DeptY", "DeptZ"):
        agent(data, name)
        named(data, "agents", "owner:" + name)["home_building_id"] = "North"
    component(data, "X1", "DeptX", ["N-101"], "BASIC", count=2, distinct=True)
    component(data, "Y1", "DeptY", ["S-201"], "COMPUTER")
    component(data, "Z1", "DeptZ", ["N-101"], "BASIC")
    participant(data, "cohort-s1", "DeptX", ["section:X1", "section:Y1"])
    participant(data, "cohort-sy", "DeptY", ["section:Y1"])
    participant(data, "cohort-s2", "DeptZ", ["section:Z1"])
    named(data, "teachers", "teacher:Y1")["preferred_periods"] = [40]
    return data


def hold_02_coalition_chain():
    """
    HOLD-02: Held-out 3-owner coalition with competing peer distractor!
    - owner:D1 prefers slot (2, 10) in lab-main (blocks D3 which ONLY has (2, 10)).
    - owner:D2 is a distractor peer sharing student overlap on day 2 slot (2, 90) (does NOT unlock D3).
    - owner:D3 has ONLY slot (2, 10) in lab-main -> owner-only fails, MUST form coalition with D1 (not just D2)!
    """
    data = catalogue([2], [10, 40, 90])
    data["buildings"] = [{"building_id": "Core", "dominant_type": "BASIC", "travel_minutes": {"Core": 0}}]
    venue(data, "lab-main", "Core")
    venue(data, "lab-side", "Core")
    for name in ("D1", "D2", "D3", "Observer"):
        agent(data, name)
        named(data, "agents", "owner:" + name)["home_building_id"] = "Core"
    component(data, "C1", "D1", ["lab-main"], "BASIC")
    component(data, "C2", "D2", ["lab-side"], "BASIC")
    component(data, "C3", "D3", ["lab-main"], "BASIC")
    participant(data, "stu-d1", "D1", ["section:C1"])
    participant(data, "stu-d2", "D2", ["section:C2"])
    participant(data, "stu-d3", "D3", ["section:C3"])
    participant(data, "stu-bridge", "Observer", ["section:C1", "section:C2", "section:C3"])
    named(data, "teachers", "teacher:C1")["preferred_periods"] = [10]
    named(data, "teachers", "teacher:C2")["preferred_periods"] = [90]
    named(data, "teachers", "teacher:C3")["unavailable_slots"] = [{"day": 2, "period": 40}, {"day": 2, "period": 90}]
    named(data, "teachers", "teacher:C1")["unavailable_slots"] = [{"day": 2, "period": 90}]
    return data


def hold_03_asymmetric_bridge():
    """HOLD-03: Held-out nonmetric/asymmetric travel bridge (Middle must bridge East->West)."""
    data, _ = travel_fixture(direct=True, reverse=False, only_student=False)
    return data


def hold_04_quality_fairness():
    """
    HOLD-04: Held-out quality snapshot with competing move where one room causes travel harm (rejected by travel_harm=0)
    and a joint swap with peer genuinely cuts student idle with zero travel harm.
    """
    data = catalogue([5], [10, 40, 90, 170])
    data["buildings"] = [
        {"building_id": "Main", "dominant_type": "BASIC", "travel_minutes": {"Main": 0, "Annex": 20}},
        {"building_id": "Annex", "dominant_type": "BASIC", "travel_minutes": {"Main": 20, "Annex": 0}},
    ]
    venue(data, "M1", "Main")
    venue(data, "A1", "Annex")
    for name in ("Anchor", "Mover", "Partner"):
        agent(data, name)
        named(data, "agents", "owner:" + name)["home_building_id"] = "Main"
    component(data, "Anc", "Anchor", ["M1"], "BASIC")
    component(data, "Mov", "Mover", ["M1", "A1"], "BASIC")
    component(data, "Par", "Partner", ["M1"], "BASIC")
    participant(data, "stu-am", "Anchor", ["section:Anc", "section:Mov"])
    participant(data, "stu-m", "Mover", ["section:Mov"])
    participant(data, "stu-p", "Partner", ["section:Par"])
    # Anchor locked at 10 in M1; Partner at 40 in M1; Mover at 170 in M1.
    # Moving Mover to A1 at 40 would reduce idle but adds 20 min travel -> rejected by travel_harm=0!
    # Swapping Mover <-> Partner in M1 (Mover->40, Partner->170) reduces student idle 160 -> 20 with 0 travel harm!
    named(data, "teachers", "teacher:Anc")["unavailable_slots"] = [{"day": 5, "period": p} for p in (40, 90, 170)]
    named(data, "teachers", "teacher:Mov")["unavailable_slots"] = [{"day": 5, "period": p} for p in (10, 90)]
    named(data, "teachers", "teacher:Par")["unavailable_slots"] = [{"day": 5, "period": p} for p in (10, 90)]
    rows = [
        assignment("event:Anc:1", 5, 10, "M1"),
        assignment("event:Mov:1", 5, 170, "M1"),
        assignment("event:Par:1", 5, 40, "M1"),
    ]
    data["existing_schedule"] = [{**a, "locked": a["event_id"] == "event:Anc:1"} for a in rows]
    return data


def hold_05_immutable_veto():
    """HOLD-05: Held-out negative control (locked blocker -> no valid complete schedule possible)."""
    data = hold_02_coalition_chain()
    data["existing_schedule"] = [{"event_id": "event:C1:1", "day": 2, "period": 10, "room_id": "lab-main", "locked": True}]
    return data


DEV_FIXTURES = {
    "DEV-01-easy-owner": {"builder": dev_01_easy_owner, "mode": "fresh", "kind": "feasibility", "expect_feasible": True},
    "DEV-02-coalition-blocker": {"builder": dev_02_coalition_blocker, "mode": "fresh", "kind": "feasibility", "expect_feasible": True},
    "DEV-03-terms-constraints": {"builder": dev_03_terms_constraints, "mode": "fresh", "kind": "feasibility", "expect_feasible": True},
    "DEV-04-quality-swap": {"builder": dev_04_quality_swap, "mode": "replan", "kind": "quality", "expect_feasible": True},
    "DEV-05-locked-impossible": {"builder": dev_05_locked_impossible, "mode": "replan", "kind": "feasibility", "expect_feasible": False},
    "DEV-06-veto-exclusion": {"builder": dev_06_veto_exclusion, "mode": "fresh", "kind": "feasibility", "expect_feasible": True},
}

HELDOUT_FIXTURES = {
    "HOLD-01-easy-multiroom": {"builder": hold_01_easy_multiroom, "mode": "fresh", "kind": "feasibility", "expect_feasible": True},
    "HOLD-02-coalition-chain": {"builder": hold_02_coalition_chain, "mode": "fresh", "kind": "feasibility", "expect_feasible": True},
    "HOLD-03-asymmetric-bridge": {"builder": hold_03_asymmetric_bridge, "mode": "replan", "kind": "feasibility", "expect_feasible": True},
    "HOLD-04-quality-fairness": {"builder": hold_04_quality_fairness, "mode": "replan", "kind": "quality", "expect_feasible": True},
    "HOLD-05-immutable-veto": {"builder": hold_05_immutable_veto, "mode": "replan", "kind": "feasibility", "expect_feasible": False},
}


def materialize_fixtures(base_dir):
    """Write all frozen dev and held-out synthetic fixtures and return their manifest fingerprints."""
    fingerprints = {"dev": {}, "heldout": {}}
    for split, mapping in (("dev", DEV_FIXTURES), ("heldout", HELDOUT_FIXTURES)):
        for slug, meta in mapping.items():
            fp = write_package(meta["builder"](), base_dir / split / slug, f"SYN:phase66:{slug}")
            fingerprints[split][slug] = {
                "fingerprint": fp,
                "mode": meta["mode"],
                "kind": meta["kind"],
                "expect_feasible": meta["expect_feasible"],
            }
    return fingerprints
