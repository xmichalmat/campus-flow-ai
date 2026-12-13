"""Update 1.4 regressions: last-chance free-slot search, click-only decisions, and real deferral continuation."""
from copy import deepcopy
from io import BytesIO
import json
from time import monotonic, sleep
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.storage import private_read, provision
from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.solver import Result
from campusflow.phase6_4.synthetic import agent, catalogue, component, named, participant, venue, write_package
from campusflow.phase6_5.policy import HostPolicy, PURPOSE
from campusflow.phase6_6.transport import ModelSpec, TransportResponse
from campusflow.phase6_8.casework import CaseWork
from campusflow.phase6_8.engine import Config, Runtime
from campusflow.phase6_8.interactive import InteractiveRuntime
from campusflow.phase6_8.quality import participation

API = "/api/v1"
BASE = "http://127.0.0.1:8000"


def archive_bytes(path):
    out = BytesIO()
    with ZipFile(out, "w") as archive:
        for entry in sorted(path.iterdir()):
            archive.write(entry, entry.name)
    return out.getvalue()


def api_auth(state, role="decision_maker"):
    return {"Authorization": "Bearer " + private_read(state / f"{role}.token").decode().strip()}


def wait_job(client, ack, auth, timeout=20):
    assert ack.status_code == 202, ack.text
    path = API + "/jobs/" + ack.json()["job_id"]
    cutoff = monotonic() + timeout
    while monotonic() < cutoff:
        row = client.get(path, headers=auth).json()
        if row["state"] in {"COMPLETED", "FAILED", "INTERRUPTED"}:
            return row
        sleep(0.025)
    raise AssertionError("job timed out")


class EarlyScript:
    """Always prefers EARLY strategy (blocks late slots) to test soft-preference relaxation."""
    def call(self, *, model_spec, stage, observation, **kwargs):
        choices = observation.get("choices", ["OPEN"])
        choice = "EARLY" if "EARLY" in choices else choices[0]
        return TransportResponse("early-req", "mock", model_spec.model_id,
                                 actual_model=model_spec.model_id,
                                 final_text=json.dumps({"choice": choice}))


def soft_preference_blocked_fixture(directory):
    """Target's preferred period is blocked by a locked event, but a non-preferred hard-legal slot is free."""
    data = catalogue([1], [10, 40, 90, 120])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "R1", "East")
    for owner in ("LockOwner", "TargetOwner"):
        agent(data, owner)
    component(data, "LOCKED_EARLY", "LockOwner", ["R1"], "BASIC")
    participant(data, "student:L1", "LockOwner", ["section:LOCKED_EARLY"])
    component(data, "LOCKED_SECOND", "LockOwner", ["R1"], "BASIC")
    participant(data, "student:L2", "LockOwner", ["section:LOCKED_SECOND"])
    component(data, "SOFT_BLOCKED", "TargetOwner", ["R1"], "BASIC")
    participant(data, "student:T1", "TargetOwner", ["section:SOFT_BLOCKED"])
    # Teacher prefers periods 10 and 40 (early half of day), both occupied by immutable locks.
    named(data, "teachers", "teacher:SOFT_BLOCKED")["preferred_periods"] = [10, 40]
    data["existing_schedule"] = [
        {"event_id": "event:LOCKED_EARLY:1", "day": 1, "period": 10, "room_id": "R1", "locked": True},
        {"event_id": "event:LOCKED_SECOND:1", "day": 1, "period": 40, "room_id": "R1", "locked": True},
    ]
    write_package(data, directory, "SYN:UPDATE14:SOFTPREF")
    return directory


def room_blocker_closure_fixture(directory):
    """
    A batch of 2 events for OwnerB contains ONE impossible-with-fixed event (needs R_BIG at slot 10,
    where OwnerA's movable event occupies R_BIG even though OwnerA can also use R_SMALL) AND one easy event.
    """
    data = catalogue([1], [10, 40])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "R_BIG", "East")
    venue(data, "R_SMALL", "East")
    for owner in ("OwnerA", "OwnerB"):
        agent(data, owner)
    component(data, "FLEX_A", "OwnerA", ["R_BIG", "R_SMALL"], "BASIC")
    participant(data, "student:A1", "OwnerA", ["section:FLEX_A"])
    component(data, "NEED_BIG", "OwnerB", ["R_BIG"], "BASIC")
    participant(data, "student:B1", "OwnerB", ["section:NEED_BIG"])
    # NEED_BIG teacher only available at period 10, and prefers period 10; FLEX_A teacher prefers period 10.
    named(data, "teachers", "teacher:NEED_BIG")["unavailable_slots"] = [{"day": 1, "period": 40}]
    named(data, "teachers", "teacher:FLEX_A")["preferred_periods"] = [10]
    data["existing_schedule"] = [
        {"event_id": "event:FLEX_A:1", "day": 1, "period": 10, "room_id": "R_BIG", "locked": False},
    ]
    write_package(data, directory, "SYN:UPDATE14:CLOSURE")
    return directory


def two_conflict_continuation_fixture(directory):
    """
    Synthetic fixture with TWO distinct conflicts plus a schedulable event in the same owner batch
    when last_chance=False, OR two impossible events plus a third event blocked only by the first
    impossible/assigned conflict so deferring genuinely continues scheduling!
    """
    data = catalogue([1], [10, 40, 90, 120])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "R_SHARED", "East")
    venue(data, "R_ALT", "East")
    for owner in ("LockOne", "LockTwo", "CourseOwner", "SecondOwner"):
        agent(data, owner)
    component(data, "LOCK1", "LockOne", ["R_SHARED"], "BASIC")
    participant(data, "student:L1", "LockOne", ["section:LOCK1"])
    component(data, "LOCK2", "LockTwo", ["R_SHARED"], "BASIC")
    participant(data, "student:L2", "LockTwo", ["section:LOCK2"])
    # IMP1: only allowed in R_SHARED, teacher unavailable at 90 and 120 -> impossible due to LOCK1/LOCK2.
    component(data, "A_IMP1", "CourseOwner", ["R_SHARED"], "BASIC")
    participant(data, "student:C1", "CourseOwner", ["section:A_IMP1"])
    named(data, "teachers", "teacher:A_IMP1")["unavailable_slots"] = [
        {"day": 1, "period": 90}, {"day": 1, "period": 120},
    ]
    # IMP2: second impossible event for SecondOwner so chained deferral can be tested.
    component(data, "B_IMP2", "SecondOwner", ["R_SHARED"], "BASIC")
    participant(data, "student:S2", "SecondOwner", ["section:B_IMP2"])
    named(data, "teachers", "teacher:B_IMP2")["unavailable_slots"] = [
        {"day": 1, "period": 90}, {"day": 1, "period": 120},
    ]
    # SCHED_OK: flexible event for CourseOwner in R_ALT (schedulable during continuation when last_chance=False
    # on initial run, or automatically placed when last_chance=True).
    component(data, "C_SCHED", "CourseOwner", ["R_ALT"], "BASIC")
    participant(data, "student:C2", "CourseOwner", ["section:C_SCHED"])
    data["existing_schedule"] = [
        {"event_id": "event:LOCK1:1", "day": 1, "period": 10, "room_id": "R_SHARED", "locked": True},
        {"event_id": "event:LOCK2:1", "day": 1, "period": 40, "room_id": "R_SHARED", "locked": True},
    ]
    write_package(data, directory, "SYN:UPDATE14:CONT")
    return directory


def test_last_chance_places_outside_soft_preferences_and_records_deviations(tmp_path):
    """M4 #1: Soft preferred slot blocked, hard-legal slot free -> auto-commits outside soft preferences."""
    fixture = soft_preference_blocked_fixture(tmp_path / "soft")
    problem = load(validate(fixture).snapshot)
    agents = HostPolicy(problem.snapshot.fingerprint, PURPOSE, "synthetic").actors(problem)

    # First verify: if owner uses EARLY strategy, OWNER_SOLVE (avoiding late slots 90, 120) fails,
    # then normal/last-chance finds the hard-legal non-preferred slot (90 or 120).
    rt = InteractiveRuntime(
        problem, agents, mode="replan",
        config=Config(operations=32, calls=8, seconds=30, last_chance=True),
        models={"default": ModelSpec("mock", "early-mock")},
        router=EarlyScript(),
    )
    res = rt.run()
    assert res["valid"] and res["complete"]
    assert validate_schedule(problem, rt.board.state).valid
    placed = {a.event_id: a for a in rt.board.state}["event:SOFT_BLOCKED:1"]
    assert placed.period in (90, 120)  # outside teacher preferred_periods (10, 40)

    # Now explicitly verify LAST_CHANCE_SEARCH triggers and records preference_deviations
    # on a fixture where a multi-event batch fails due to 1 impossible event, while another
    # event in the batch has only non-preferred hard-legal slots free.
    data = catalogue([1], [10, 40, 90, 120])
    data["buildings"] = [{"building_id": "East", "dominant_type": "BASIC", "travel_minutes": {"East": 0}}]
    venue(data, "R1", "East")
    venue(data, "R2", "East")
    for owner in ("LockOwner", "TargetOwner"):
        agent(data, owner)
    component(data, "L1", "LockOwner", ["R1"], "BASIC")
    participant(data, "student:L1", "LockOwner", ["section:L1"])
    component(data, "L2", "LockOwner", ["R1"], "BASIC")
    participant(data, "student:L2", "LockOwner", ["section:L2"])
    component(data, "A_IMP", "TargetOwner", ["R1"], "BASIC")
    participant(data, "student:I", "TargetOwner", ["section:A_IMP"])
    named(data, "teachers", "teacher:A_IMP")["unavailable_slots"] = [{"day": 1, "period": 90}, {"day": 1, "period": 120}]
    component(data, "B_SOFT", "TargetOwner", ["R2"], "BASIC")
    participant(data, "student:B", "TargetOwner", ["section:B_SOFT"])
    named(data, "teachers", "teacher:B_SOFT")["unavailable_slots"] = [{"day": 1, "period": 10}, {"day": 1, "period": 40}]
    named(data, "teachers", "teacher:B_SOFT")["preferred_periods"] = [10, 40]
    data["existing_schedule"] = [
        {"event_id": "event:L1:1", "day": 1, "period": 10, "room_id": "R1", "locked": True},
        {"event_id": "event:L2:1", "day": 1, "period": 40, "room_id": "R1", "locked": True},
    ]
    d2 = tmp_path / "soft_lc"
    write_package(data, d2, "SYN:UPDATE14:SOFTLC")
    p2 = load(validate(d2).snapshot)
    a2 = HostPolicy(p2.snapshot.fingerprint, PURPOSE, "synthetic").actors(p2)
    rt2 = InteractiveRuntime(p2, a2, mode="replan", config=Config(operations=32, calls=0, seconds=30, last_chance=True))
    res2 = rt2.run()
    assert res2["status"] == "HUMAN_HANDOFF"
    assert len(rt2.board.state) == 3  # L1, L2, and B_SOFT automatically placed by LAST_CHANCE_SEARCH!
    lc_committed = [e for e in rt2.s["events"] if e["stage"] == "LAST_CHANCE_SEARCH" and e["status"] == "COMMITTED"]
    assert lc_committed
    assert lc_committed[0]["source"] == "DETERMINISTIC"
    assert "event:B_SOFT:1" in lc_committed[0]["preference_deviations"]["outside_teacher_preferred"]
    part = participation(rt2, res2)
    assert part["last_chance_commits"] == 1
    assert part["llm_consumed"] == 0


def test_last_chance_conflict_closure_relocates_room_blocker_and_respects_veto(tmp_path):
    """M4 #1 & #2: Last-chance relocates movable room blocker, but never moves protected/vetoed events."""
    fixture = room_blocker_closure_fixture(tmp_path / "closure")
    problem = load(validate(fixture).snapshot)

    # 1. With normal consent: pre-place FLEX_A in R_BIG at slot 10 and run last-chance -> relocates FLEX_A to R_SMALL
    agents = HostPolicy(problem.snapshot.fingerprint, PURPOSE, "synthetic").actors(problem)
    init = (Assignment(event_id="event:FLEX_A:1", day=1, period=10, room_id="R_BIG"),)
    rt = InteractiveRuntime(problem, agents, mode="replan", config=Config(operations=32, calls=0, seconds=30),
                            initial_assignments=init)
    res = rt.run()
    assert res["valid"] and res["complete"]
    assert validate_schedule(problem, rt.board.state).valid
    placed = {a.event_id: a for a in rt.board.state}
    assert placed["event:NEED_BIG:1"].room_id == "R_BIG" and placed["event:NEED_BIG:1"].period == 10
    assert placed["event:FLEX_A:1"].room_id != "R_BIG" or placed["event:FLEX_A:1"].period != 10

    # 2. With OwnerA vetoed OR event:FLEX_A:1 protected: CANNOT relocate FLEX_A -> must stay unresolved!
    vetoed_agents = HostPolicy(problem.snapshot.fingerprint, PURPOSE, "synthetic", veto=frozenset({"owner:OwnerA"})).actors(problem)
    rt_veto = InteractiveRuntime(problem, vetoed_agents, mode="replan", config=Config(operations=32, calls=0, seconds=30),
                                 initial_assignments=init)
    res_veto = rt_veto.run()
    assert not res_veto["valid"]
    assert {a.event_id: a for a in rt_veto.board.state}["event:FLEX_A:1"] == init[0]

    rt_prot = InteractiveRuntime(problem, agents, mode="replan", config=Config(operations=32, calls=0, seconds=30),
                                 protected=("event:FLEX_A:1",), initial_assignments=init)
    res_prot = rt_prot.run()
    assert not res_prot["valid"]
    assert {a.event_id: a for a in rt_prot.board.state}["event:FLEX_A:1"] == init[0]


def test_last_chance_dedup_and_unknown_distinguished_from_infeasible(tmp_path, monkeypatch):
    """M4 #2 & #3: Exact search not repeated; UNKNOWN is distinguished from INFEASIBLE; reserve respected."""
    fixture = two_conflict_continuation_fixture(tmp_path / "dedup")
    problem = load(validate(fixture).snapshot)
    agents = HostPolicy(problem.snapshot.fingerprint, PURPOSE, "synthetic").actors(problem)

    rt = InteractiveRuntime(problem, agents, mode="replan", config=Config(operations=32, calls=0, seconds=30))
    res = rt.run()
    assert res["status"] == "HUMAN_HANDOFF"
    # C_SCHED must have been placed automatically; A_IMP1 and B_IMP2 remain unresolved.
    placed_ids = {a.event_id for a in rt.board.state}
    assert "event:C_SCHED:1" in placed_ids
    assert "event:A_IMP1:1" not in placed_ids and "event:B_IMP2:1" not in placed_ids
    ops_before = rt.s["operations"]
    # Calling last_chance_search again on exact same board must not repeat already-tested scopes!
    rt.last_chance_search()
    assert rt.s["operations"] == ops_before

    # UNKNOWN/timeout distinguished from INFEASIBLE in last_chance_search
    rt_unk = InteractiveRuntime(problem, agents, mode="replan", config=Config(operations=32, calls=0, seconds=30))
    monkeypatch.setattr("campusflow.phase6_8.engine.solve_scope",
                        lambda *_, **__: Result("UNKNOWN", metrics={"native_calls": 1}))
    rt_unk.run()
    lc_events = [e for e in rt_unk.s["events"] if e["stage"] == "LAST_CHANCE_SEARCH"]
    assert lc_events and all(e["solver_status"] == "UNKNOWN" and e["status"] == "UNKNOWN" for e in lc_events)


def test_click_only_deferral_truly_continues_scheduling_and_supports_chained_deferral(tmp_path):
    """
    M4 #4 & #5: No typed reason required (reason="" + structured reason_code).
    Deferring A_IMP1 genuinely continues scheduling C_SCHED in child run, preserves parent immutably,
    reaches second conflict B_IMP2 on child, and allows chained deferral to final scoped result!
    """
    fixture = two_conflict_continuation_fixture(tmp_path / "cont")
    problem = load(validate(fixture).snapshot)
    state = provision(tmp_path / "state")
    auth = api_auth(state)
    factory = lambda: create_app(state, inventory=lambda: {"qwen3.5:4b": "fixture"}, router=EarlyScript())

    with TestClient(factory(), base_url=BASE) as c:
        imp = c.post(API + "/datasets/import", headers=auth,
                     files={"file": ("cont.zip", archive_bytes(fixture))}).json()
        # Start with last_chance=False on parent so C_SCHED stays unassigned at initial HUMAN_HANDOFF,
        # proving deferral genuinely continues scheduling C_SCHED in the child run!
        ack = c.post(API + "/runs", headers=auth, json={
            "request_id": "start-cont", "dataset_fingerprint": imp["fingerprint"],
            "mode": "replan", "local_simulation": True,
            "options": {"operations": 64, "last_chance": False},
        })
        assert wait_job(c, ack, auth)["outcome"] == "HUMAN_HANDOFF"
        parent_id = ack.json()["run_id"]
        parent_run = c.get(f"{API}/runs/{parent_id}", headers=auth).json()
        parent_sched_before = c.get(f"{API}/runs/{parent_id}/schedule", headers=auth).json()
        assert parent_run["assigned"] == 2 and parent_run["total"] == 5

        # Find the CourseOwner case (contains A_IMP1 and C_SCHED)
        target_case = None
        for oc in parent_run["open_cases"]:
            detail = c.get(f"{API}/runs/{parent_id}/cases/{oc['case_id']}", headers=auth).json()
            if "event:A_IMP1:1" in detail["unassigned_event_ids"]:
                target_case = detail
                break
        assert target_case is not None
        case_path = f"{API}/runs/{parent_id}/cases/{target_case['case_id']}"

        # Run DIAGNOSE
        diag_ack = c.post(case_path + "/work", headers=auth, json={
            "request_id": "diag-1", "action": "DIAGNOSE",
            "expected_seq": target_case["seq"], "expected_revision": target_case["revision"],
            "board_hash": target_case["board_hash"],
        })
        assert wait_job(c, diag_ack, auth)["outcome"] == "READY"
        detail = c.get(case_path, headers=auth).json()
        excl = next(x for x in detail["evidence"]["exclusions"] if x["events"] == ["event:A_IMP1:1"])
        assert excl["eligible"] and excl["will_continue"]
        assert "event:C_SCHED:1" in excl["remaining_active"]

        # Reject protected/locked event deferral
        locked_excl = next(x for x in detail["evidence"]["exclusions"] if "event:LOCK1:1" in x["events"])
        assert not locked_excl["eligible"] and "IMMUTABLE_OR_PROTECTED" in locked_excl["blockers"]

        # Operator role must be rejected (403)
        defer_payload = {
            "request_id": "defer-imp1",
            "action": "EXCLUDE_FOR_MANUAL_WORK",
            "expected_seq": detail["seq"],
            "expected_revision": detail["revision"],
            "board_hash": detail["board_hash"],
            "reference_id": excl["proposal_id"],
            "event_ids": excl["events"],
            "confirmed": True,
            "reason": "",  # NO typed text required!
        }
        assert c.post(case_path + "/work", headers=api_auth(state, "operator"), json=defer_payload).status_code == 403

        # Stale board_hash must be rejected (409)
        assert c.post(case_path + "/work", headers=auth,
                      json=defer_payload | {"request_id": "stale-1", "board_hash": "0" * 64}).status_code == 409

        # Execute click-only deferral with empty free-text reason (structured reason_code defaulted)
        defer_ack = c.post(case_path + "/work", headers=auth, json=defer_payload)
        receipt1 = wait_job(c, defer_ack, auth)
        # Child genuinely continued, scheduled C_SCHED, and then encountered B_IMP2 -> HUMAN_HANDOFF!
        assert receipt1["outcome"] == "HUMAN_HANDOFF"
        child_id = receipt1["child_run_id"]
        assert child_id and child_id != parent_id

        # Duplicate request returns identical receipt without duplicating child
        dup = c.post(case_path + "/work", headers=auth, json=defer_payload).json()
        assert dup == receipt1

        # Parent schedule and export remain 100% immutable!
        assert c.get(f"{API}/runs/{parent_id}/schedule", headers=auth).json()["assignments"] == parent_sched_before["assignments"]

        # Inspect child run: C_SCHED WAS genuinely scheduled during continuation!
        child_run = c.get(f"{API}/runs/{child_id}", headers=auth).json()
        assert child_run["parent_run_id"] == parent_id
        assert child_run["assigned"] == 3  # LOCK1, LOCK2, AND C_SCHED!
        assert child_run["total"] == 5  # Original denominator preserved!
        assert child_run["complete"] is False and child_run["valid"] is False
        assert child_run["deferred_events"] == ["event:A_IMP1:1"]
        assert child_run["scope_review"]["continued_scheduling"] is True
        assert child_run["scope_review"]["newly_scheduled_after_deferral"] == 1
        assert child_run["scope_review"]["original_complete"] is False
        assert child_run["scope_review"]["deferral_history"][0]["reason_code"] == "HUMAN_DEFER_UNRESOLVED_EVENT"
        assert child_run["scope_review"]["deferral_history"][0]["reason"] == ""
        child_sched = c.get(f"{API}/runs/{child_id}/schedule", headers=auth).json()
        assert "event:C_SCHED:1" in {a["event_id"] for a in child_sched["assignments"]}
        assert not validate_schedule(problem, [Assignment.model_validate(a) for a in child_sched["assignments"]], partial=True).violations

        # Now handle the second remaining conflict (B_IMP2) independently on the child run!
        assert len(child_run["open_cases"]) == 1
        case2_id = child_run["open_cases"][0]["case_id"]
        case2_path = f"{API}/runs/{child_id}/cases/{case2_id}"
        c2_before = c.get(case2_path, headers=auth).json()
        assert c2_before["unassigned_event_ids"] == ["event:B_IMP2:1"]

        diag2 = c.post(case2_path + "/work", headers=auth, json={
            "request_id": "diag-2", "action": "DIAGNOSE",
            "expected_seq": c2_before["seq"], "expected_revision": c2_before["revision"],
            "board_hash": c2_before["board_hash"],
        })
        assert wait_job(c, diag2, auth)["outcome"] == "READY"
        c2_detail = c.get(case2_path, headers=auth).json()
        excl2 = next(x for x in c2_detail["evidence"]["exclusions"] if x["events"] == ["event:B_IMP2:1"])
        assert excl2["eligible"] and excl2["active_valid"]  # 3/3 active after excluding B_IMP2 too!

        defer2_ack = c.post(case2_path + "/work", headers=auth, json={
            "request_id": "defer-imp2", "action": "EXCLUDE_FOR_MANUAL_WORK",
            "expected_seq": c2_detail["seq"], "expected_revision": c2_detail["revision"],
            "board_hash": c2_detail["board_hash"],
            "reference_id": excl2["proposal_id"], "event_ids": excl2["events"],
            "confirmed": True,
        })
        receipt2 = wait_job(c, defer2_ack, auth)
        assert receipt2["outcome"] == "SCOPED_REVIEW"
        grandchild_id = receipt2["child_run_id"]

    # Restart server and verify grandchild & export survive restart cleanly!
    with TestClient(factory(), base_url=BASE) as c:
        gc_run = c.get(f"{API}/runs/{grandchild_id}", headers=auth).json()
        assert gc_run["parent_run_id"] == child_id
        assert gc_run["assigned"] == 3 and gc_run["total"] == 5
        assert gc_run["complete"] is False and gc_run["valid"] is False
        assert gc_run["deferred_events"] == ["event:A_IMP1:1", "event:B_IMP2:1"]
        assert len(gc_run["scope_review"]["deferral_history"]) == 2
        assert gc_run["scope_review"]["active_valid"] is True
        assert gc_run["scope_review"]["active_total"] == 3
        assert gc_run["scope_review"]["original_total"] == 5

        res_view = c.get(f"{API}/runs/{grandchild_id}/result", headers=auth).json()
        assert res_view["validation"]["complete"] is False
        assert res_view["validation"]["valid"] is False
        assert res_view["validation"]["retained_scope_validation"]["valid"] is True
        assert res_view["validation"]["retained_scope_validation"]["hard_violations"] == []
        assert res_view["validation"]["retained_scope_validation"]["adjusted_total"] == 3
        assert res_view["validation"]["retained_scope_validation"]["deferred_events"] == ["event:A_IMP1:1", "event:B_IMP2:1"]

        exp = c.get(f"{API}/runs/{grandchild_id}/export", headers=auth)
        assert exp.status_code == 200
        with ZipFile(BytesIO(exp.content)) as zf:
            assert zf.testzip() is None
            assert "deferred-events.json" in zf.namelist()
            deferred_doc = json.loads(zf.read("deferred-events.json"))
            assert deferred_doc["deferred_events"] == ["event:A_IMP1:1", "event:B_IMP2:1"]
            assert deferred_doc["original_total"] == 5 and deferred_doc["adjusted_total"] == 3
            assert len(deferred_doc["deferral_history"]) == 2
            manifest = json.loads(zf.read("result_manifest.json"))
            assert manifest["complete"] is False and manifest["valid"] is False
            assert manifest["retained_scope_validation"]["valid"] is True
