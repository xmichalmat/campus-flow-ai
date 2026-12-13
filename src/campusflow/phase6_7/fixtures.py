"""Phase 6.7 synthetic challenge fixtures (chain-distractor, history-veto, 3-event quality cycle) & R66/R67 qualification bank."""
from campusflow.phase6_4.synthetic import (
    agent,
    assignment,
    catalogue,
    component,
    named,
    participant,
    venue,
    write_package,
)
from campusflow.phase6_6.fixtures import DEV_FIXTURES as P66_DEV, HELDOUT_FIXTURES as P66_HOLD


def p67_chain_distractor():
    """
    4-owner chain with 2 distractors!
    - Slot 10 (r1): occupied by owner:C1 (only moves to slot 40 in r1).
    - Slot 40 (r1): occupied by owner:C2 (only moves to slot 90 in r1).
    - owner:C3 (target) can ONLY take slot 10 in r1!
    - owner:Dist1 and owner:Dist2 share students with C3 on day 1 (high heuristic score distractors in r2/r3!)
      but CANNOT free slot 10 in r1!
    - Requires a 3-event chain coalition {C3, C1, C2} (simple 1-peer coalition {C3, C1} fails because C2 blocks 40!).
    """
    data = catalogue([1], [10, 40, 90])
    data["buildings"] = [{"building_id": "Hub", "dominant_type": "BASIC", "travel_minutes": {"Hub": 0}}]
    venue(data, "r1", "Hub")
    venue(data, "r2", "Hub")
    venue(data, "r3", "Hub")
    for name in ("C1", "C2", "C3", "Dist1", "Dist2"):
        agent(data, name)
        named(data, "agents", "owner:" + name)["home_building_id"] = "Hub"
    component(data, "C1", "C1", ["r1"], "BASIC")
    component(data, "C2", "C2", ["r1"], "BASIC")
    component(data, "C3", "C3", ["r1"], "BASIC")
    component(data, "Dist1", "Dist1", ["r2"], "BASIC")
    component(data, "Dist2", "Dist2", ["r3"], "BASIC")
    participant(data, "s-c1", "C1", ["section:C1"])
    participant(data, "s-c2", "C2", ["section:C2"])
    participant(data, "s-c3", "C3", ["section:C3"])
    participant(data, "s-d1", "Dist1", ["section:Dist1", "section:C3"])
    participant(data, "s-d2", "Dist2", ["section:Dist2", "section:C3"])
    # C1 prefers 10, unavailable at 90 (so domain = {10, 40})
    named(data, "teachers", "teacher:C1")["preferred_periods"] = [10]
    named(data, "teachers", "teacher:C1")["unavailable_slots"] = [{"day": 1, "period": 90}]
    # C2 prefers 40, unavailable at 10 (so domain = {40, 90})
    named(data, "teachers", "teacher:C2")["preferred_periods"] = [40]
    named(data, "teachers", "teacher:C2")["unavailable_slots"] = [{"day": 1, "period": 10}]
    # C3 ONLY has slot 10 (unavailable at 40, 90)!
    named(data, "teachers", "teacher:C3")["unavailable_slots"] = [{"day": 1, "period": 40}, {"day": 1, "period": 90}]
    # Distractors prefer 90 & 40 in r2/r3 (they do NOT conflict with C3 at slot 10!)
    named(data, "teachers", "teacher:Dist1")["preferred_periods"] = [90]
    named(data, "teachers", "teacher:Dist2")["preferred_periods"] = [40]
    return data


def p67_history_veto():
    """
    History-sensitive veto & alternative peer fixture:
    - Target owner:Need has domain {(2,10,rA), (2,40,rB)}.
    - owner:VetoPeer occupies (2,10,rA) and WILL VETO any scope request via HostPolicy(veto={'owner:VetoPeer'}).
    - owner:FlexPeer occupies (2,40,rB) and WILL CONSENT (can move to (2,90,rB)).
    - Tests episodic memory recording SCOPE_DENIED on VetoPeer and switching to FlexPeer!
    """
    data = catalogue([2], [10, 40, 90])
    data["buildings"] = [{"building_id": "Campus", "dominant_type": "BASIC", "travel_minutes": {"Campus": 0}}]
    venue(data, "rA", "Campus")
    venue(data, "rB", "Campus")
    for name in ("VetoPeer", "FlexPeer", "Need"):
        agent(data, name)
        named(data, "agents", "owner:" + name)["home_building_id"] = "Campus"
    component(data, "Veto", "VetoPeer", ["rA"], "BASIC")
    component(data, "Flex", "FlexPeer", ["rB"], "BASIC")
    component(data, "Need", "Need", ["rA", "rB"], "BASIC")
    participant(data, "sv", "VetoPeer", ["section:Veto"])
    participant(data, "sf", "FlexPeer", ["section:Flex"])
    participant(data, "sn", "Need", ["section:Need"])
    named(data, "teachers", "teacher:Veto")["preferred_periods"] = [10]
    named(data, "teachers", "teacher:Flex")["preferred_periods"] = [40]
    named(data, "teachers", "teacher:Flex")["unavailable_slots"] = [{"day": 2, "period": 10}]
    named(data, "teachers", "teacher:Need")["unavailable_slots"] = [{"day": 2, "period": 90}]
    return data


def p67_cycle3_quality():
    """
    3-event quality cycle where NO 2-event swap improves student idle, ONLY a 3-event rotation/LNS scope does!
    - Room M1 on day 4 with periods 10 (480-530), 40 (550-600), 90 (620-670), 170 (690-740).
    - Anchor locked at period 10 in M1.
    - Students s1 attend Anchor(10) + E3(170) -> initial gap = 160 min!
    - E1 currently at 40 (allowed: {40, 90}), E2 currently at 90 (allowed: {90, 170}), E3 currently at 170 (allowed: {40, 170}).
    - Any 2-event subset CANNOT move E3 to 40:
        * {E3, E1}: E1 cannot go to 170 (domain={40,90}) and 90 is occupied by E2!
        * {E3, E2}: 40 is occupied by E1!
    - ONLY the 3-event cycle {E1, E2, E3} rotates E1:40->90, E2:90->170, E3:170->40,
      cutting student s1 idle from 160 -> 20 min with ZERO travel harm!
    """
    data = catalogue([4], [10, 40, 90, 170])
    data["buildings"] = [{"building_id": "Hall", "dominant_type": "BASIC", "travel_minutes": {"Hall": 0}}]
    venue(data, "M1", "Hall")
    for name in ("Anchor", "E1", "E2", "E3"):
        agent(data, name)
        named(data, "agents", "owner:" + name)["home_building_id"] = "Hall"
    component(data, "Anchor", "Anchor", ["M1"], "BASIC")
    component(data, "E1", "E1", ["M1"], "BASIC")
    component(data, "E2", "E2", ["M1"], "BASIC")
    component(data, "E3", "E3", ["M1"], "BASIC")
    participant(data, "s-cycle", "Anchor", ["section:Anchor", "section:E3"])
    participant(data, "s-e1", "E1", ["section:E1"])
    participant(data, "s-e2", "E2", ["section:E2"])
    participant(data, "s-e3", "E3", ["section:E3"])
    named(data, "teachers", "teacher:Anchor")["unavailable_slots"] = [{"day": 4, "period": p} for p in (40, 90, 170)]
    named(data, "teachers", "teacher:E1")["unavailable_slots"] = [{"day": 4, "period": p} for p in (10, 170)]
    named(data, "teachers", "teacher:E2")["unavailable_slots"] = [{"day": 4, "period": p} for p in (10, 40)]
    named(data, "teachers", "teacher:E3")["unavailable_slots"] = [{"day": 4, "period": p} for p in (10, 90)]
    rows = [
        assignment("event:Anchor:1", 4, 10, "M1"),
        assignment("event:E1:1", 4, 40, "M1"),
        assignment("event:E2:1", 4, 90, "M1"),
        assignment("event:E3:1", 4, 170, "M1"),
    ]
    data["existing_schedule"] = [{**a, "locked": a["event_id"] == "event:Anchor:1"} for a in rows]
    return data


P67_EXTRA_FIXTURES = {
    "P67-CHAIN-DISTRACTOR": {
        "builder": p67_chain_distractor,
        "mode": "fresh",
        "kind": "feasibility",
        "expect_feasible": True,
        "veto_actors": [],
        "split": "heldout",
    },
    "P67-HISTORY-VETO": {
        "builder": p67_history_veto,
        "mode": "fresh",
        "kind": "feasibility",
        "expect_feasible": True,
        "veto_actors": ["owner:VetoPeer"],
        "split": "heldout",
    },
    "P67-CYCLE3-QUALITY": {
        "builder": p67_cycle3_quality,
        "mode": "replan",
        "kind": "quality",
        "expect_feasible": True,
        "veto_actors": [],
        "split": "heldout",
    },
}


def materialize_p67_fixtures(base_dir):
    """Materialize all Phase 6.7 synthetic fixtures (reused 6.6 + new 6.7 challenges) and return fingerprints."""
    out = {"dev": {}, "heldout": {}}
    for slug, meta in P66_DEV.items():
        fp = write_package(meta["builder"](), base_dir / "dev" / slug, f"SYN:phase67:{slug}")
        out["dev"][slug] = {"fingerprint": fp, "mode": meta["mode"], "kind": meta["kind"], "expect_feasible": meta["expect_feasible"], "veto_actors": []}
    for slug, meta in P66_HOLD.items():
        fp = write_package(meta["builder"](), base_dir / "heldout" / slug, f"SYN:phase67:{slug}")
        out["heldout"][slug] = {"fingerprint": fp, "mode": meta["mode"], "kind": meta["kind"], "expect_feasible": meta["expect_feasible"], "veto_actors": []}
    for slug, meta in P67_EXTRA_FIXTURES.items():
        sp = meta["split"]
        fp = write_package(meta["builder"](), base_dir / sp / slug, f"SYN:phase67:{slug}")
        out[sp][slug] = {
            "fingerprint": fp,
            "mode": meta["mode"],
            "kind": meta["kind"],
            "expect_feasible": meta["expect_feasible"],
            "veto_actors": meta["veto_actors"],
        }
    return out
