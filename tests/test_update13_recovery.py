"""Synthetic physical case fixture and recovery, export, policy and vote regressions."""
from copy import deepcopy
from io import BytesIO
import json
from pathlib import Path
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
from campusflow.phase6_6.transport import TransportResponse
from campusflow.phase6_8.casework import CaseWork
from campusflow.phase6_8.engine import Config
from campusflow.phase6_8.interactive import InteractiveRuntime
from campusflow.phase6_8.panel import consensus, strict_json


API = "/api/v1"
BASE = "http://127.0.0.1:8000"


def physical_fixture(directory):
    """Two unrelated locks prevent IMP; FLEX still has distinct lawful placements."""
    data = catalogue([1], [10, 40, 90, 120, 160])
    data["buildings"] = [{"building_id":"East","dominant_type":"BASIC","travel_minutes":{"East":0}}]
    for room in ("shared", "wing-a", "wing-b"):
        venue(data,room,"East")
    for owner in ("Target","LockOne","LockTwo","Independent"):
        agent(data,owner)
    for code,owner,rooms in (("IMP","Target",["shared"]),("FLEX","Target",["wing-a","wing-b"]),
                            ("LOCKONE","LockOne",["shared"]),("LOCKTWO","LockTwo",["shared"]),
                            ("OTHER","Independent",["wing-a","wing-b"])):
        component(data,code,owner,rooms,"BASIC")
        participant(data,f"student:{code}",owner,[f"section:{code}"])
    named(data,"teachers","teacher:IMP")["unavailable_slots"]=[{"day":1,"period":period} for period in (90,120,160)]
    data["existing_schedule"]=[{"event_id":f"event:{code}:1","day":1,"period":period,"room_id":"shared","locked":True}
                               for code,period in (("LOCKONE",10),("LOCKTWO",40))]
    # The only legal FLEX variants are explored by the human recovery worker. The
    # lexical owner schedule tries IMP first when the full Target batch fails.
    data["courses"] = [row for row in data["courses"]]
    for collection in ("courses","sections","events","agents","teachers","students"):
        def rename(value):
            if isinstance(value,str):
                return value.replace("IMP","AIMP").replace("FLEX","BFLEX")
            if isinstance(value,list):
                return [rename(v) for v in value]
            if isinstance(value,dict):
                return {k:rename(v) for k,v in value.items()}
            return value
        data[collection]=rename(data[collection])
    write_package(data,directory,"SYN:UPDATE13:RECOVERY")
    return directory


def archive_bytes(path):
    out=BytesIO()
    with ZipFile(out,"w") as archive:
        for entry in path.iterdir():
            archive.write(entry,entry.name)
    return out.getvalue()


class Script:
    def call(self, *, model_spec, stage, observation, **kwargs):
        assert kwargs["allow_external_synthetic"] is False
        if stage=="ADVISORY_PANEL":
            candidate=observation["choices"][0]
            ref=next(key for key,fact in observation["facts"].items() if fact["candidate"]==candidate)
            value={"candidate_id":candidate,"reason_code":"VERIFIED_TRADEOFF","supporting_fact_ids":[ref],"opposing_fact_ids":[]}
        else:
            value={"choice":"OPEN"}
        return TransportResponse("fixture", "mock", model_spec.model_id,actual_model=model_spec.model_id,
                                 final_text=json.dumps(value))


def api_auth(state, role="decision_maker"):
    return {"Authorization":"Bearer "+private_read(state/f"{role}.token").decode().strip()}


def job(c, ack, auth):
    from time import monotonic,sleep
    assert ack.status_code==202,ack.text
    path=API+"/jobs/"+ack.json()["job_id"]
    cutoff=monotonic()+15
    while monotonic()<cutoff:
        value=c.get(path,headers=auth).json()
        if value["state"] in {"COMPLETED","FAILED","INTERRUPTED"}:
            return value
        sleep(.025)
    raise AssertionError("case job timeout")


def start(c, fixture, auth, key):
    incoming=c.post(API+"/datasets/import",headers=auth,files={"file":("case.zip",archive_bytes(fixture))}).json()
    # Disable automatic last-chance search on this Update 1.3 fixture so BFLEX stays
    # unassigned for testing human-worker candidates, advisory panel, and recovery rounds.
    request={"request_id":key,"dataset_fingerprint":incoming["fingerprint"],"mode":"replan","local_simulation":True,
             "options":{"last_chance":False}}
    accepted=c.post(API+"/runs",headers=auth,json=request)
    assert job(c,accepted,auth)["outcome"]=="HUMAN_HANDOFF"
    run=API+"/runs/"+accepted.json()["run_id"]
    info=c.get(run,headers=auth).json()
    path=run+"/cases/"+info["open_cases"][0]["case_id"]
    return run,path


def work(c, path, auth, action, key, **extra):
    current=c.get(path,headers=auth).json()
    body={"request_id":key,"action":action,"expected_seq":current["seq"],"expected_revision":current["revision"],
          "board_hash":current["board_hash"],**extra}
    return c.post(path+"/work",headers=auth,json=body),body


def test_real_solver_case_panel_manual_scope_and_idempotency(tmp_path):
    fixture=physical_fixture(tmp_path/"catalog")
    problem=load(validate(fixture).snapshot)
    state=provision(tmp_path/"state")
    auth=api_auth(state)
    factory=lambda:create_app(state,inventory=lambda:{"qwen3.5:4b":"fixture"},router=Script())
    with TestClient(factory(),base_url=BASE) as c:
        run,path=start(c,fixture,auth,"first")
        before=c.get(run+"/schedule",headers=auth).json()
        ask,body=work(c,path,auth,"DIAGNOSE","diagnosis")
        assert job(c,ask,auth)["outcome"]=="READY"
        assert c.post(path+"/work",headers=api_auth(state,"operator"),json=body).status_code==403
        stale=c.post(path+"/work",headers=auth,json=body|{"request_id":"stale","board_hash":"0"*64})
        assert stale.status_code==409
        data=c.get(path,headers=auth).json(); packet=data["evidence"]
        assert packet and len(packet["parties"])>=3
        assert len({candidate["assignment_hash"] for candidate in packet["candidates"]})>=2
        assert all(candidate["kind"]=="VERIFIED_PARTIAL" and candidate["hard_violations"]==0 for candidate in packet["candidates"])
        assert c.get(run+"/schedule",headers=auth).json()["assignments"]==before["assignments"]
        assert job(c,work(c,path,auth,"ADVISE","panel")[0],auth)["outcome"]=="UNANIMOUS"
        panel=c.get(path,headers=auth).json()["panel"]
        assert len(panel["votes"])==3 and all(v["source"]=="TEST" for v in panel["votes"])
        disabled=next(x for x in packet["exclusions"] if 'event:LOCKONE:1' in x["events"])
        attempt,_=work(c,path,auth,"EXCLUDE_FOR_MANUAL_WORK","protected",reference_id=disabled["proposal_id"],
                       event_ids=disabled["events"],reason="Scoped test",confirmed=True)
        assert job(c,attempt,auth)["outcome"]=="EXCLUSION_NOT_ELIGIBLE"
        assigned = next(x for x in packet["exclusions"] if x["eligible"] and x["assigned_events"])
        assigned_edit,_=work(c,path,auth,"EXCLUDE_FOR_MANUAL_WORK","assigned-flexible",reference_id=assigned["proposal_id"],
                            event_ids=assigned["events"],reason="Independent test of assigned flexible activity",confirmed=True)
        assigned_receipt=job(c,assigned_edit,auth)
        assert assigned_receipt["outcome"] in {"SCOPED_REVIEW","HUMAN_HANDOFF"}
        exported=c.get(API+"/runs/"+assigned_receipt["child_run_id"]+"/result",headers=auth).json()
        assert not exported["validation"]["complete"]
        assert set(assigned["assigned_events"])<=set(exported["validation"]["missing"])
        assert c.get(run+"/schedule",headers=auth).json()["assignments"]==before["assignments"]
        candidate=packet["candidates"][0]
        approved,body=work(c,path,auth,"APPLY_CANDIDATE","apply",reference_id=candidate["candidate_id"],confirmed=True)
        expected=job(c,approved,auth); assert expected["outcome"]=="COMMITTED"
        assert c.post(path+"/work",headers=auth,json=body).json()==expected
        assert c.post(path+"/work",headers=auth,json=body|{"request_id":"stale-approval"}).status_code==409
        current=c.get(run+"/schedule",headers=auth).json()
        assert len(current["assignments"])==len(before["assignments"])+1
        assert not validate_schedule(problem,[Assignment.model_validate(a) for a in current["assignments"]],partial=True).violations
        assert job(c,work(c,path,auth,"DIAGNOSE","fresh-board")[0],auth)["outcome"]=="READY"
        data=c.get(path,headers=auth).json()["evidence"]
        unassigned=next(x for x in data["exclusions"] if x["events"]==["event:AIMP:1"])
        assert unassigned["active_valid"]
        approved,body=work(c,path,auth,"EXCLUDE_FOR_MANUAL_WORK","scope",reference_id=unassigned["proposal_id"],
                          event_ids=unassigned["events"],reason="Manual test disposition",confirmed=True)
        receipt=job(c,approved,auth); assert receipt["outcome"]=="SCOPED_REVIEW"
        child=API+"/runs/"+receipt["child_run_id"]
    with TestClient(factory(),base_url=BASE) as c:
        assert c.post(path+"/work",headers=auth,json=body).json()==receipt
        assert c.get(run+"/schedule",headers=auth).json()["assignments"]==current["assignments"]
        report=c.get(child+"/result",headers=auth).json()
        assert not report["validation"]["valid"] and not report["validation"]["complete"]
        assert report["validation"]["scope_review"]["active_valid"] and report["run"]["total"]==5
        response=c.get(child+"/export",headers=auth)
        with ZipFile(BytesIO(response.content)) as archive:
            assert archive.testzip() is None
            manifest=json.loads(archive.read("result_manifest.json"))
            assert not manifest["complete"] and manifest["scope_review"]["original_total"]==5
            assert manifest["scope_review"]["active_total"]==4


def test_exact_approved_round_does_new_work_and_survives_restart(tmp_path):
    fixture=physical_fixture(tmp_path/"catalog")
    state=provision(tmp_path/"state")
    factory=lambda:create_app(state,inventory=lambda:{"qwen3.5:4b":"fixture"},router=Script())
    auth=api_auth(state)
    with TestClient(factory(),base_url=BASE) as c:
        run,path=start(c,fixture,auth,"round-case")
        assert job(c,work(c,path,auth,"DIAGNOSE","diagnosis")[0],auth)["outcome"]=="READY"
        before=c.get(path,headers=auth).json()
        packet=before["evidence"]
        plan=packet["next_round"]
        assert plan and 0<len(plan["scopes"])<=5
        response,body=work(c,path,auth,"START_NEW_ROUND","new-round",reference_id=plan["plan_id"],confirmed=True)
        applied=job(c,response,auth)
        assert applied["outcome"] in {"COMMITTED","INFEASIBLE","NO_NEW_LEGAL_STRATEGY","NO_PROGRESS"}
        after=c.get(path,headers=auth).json()
        assert len(after["round_history"])==1 and after["round_history"][0]["allowance"]==5
        assert after["remaining_operations"]<before["remaining_operations"]
        assert after["failed_attempts"]>=before["failed_attempts"]
    with TestClient(factory(),base_url=BASE) as c:
        assert c.post(path+"/work",headers=auth,json=body).json()==applied
        assert c.get(path,headers=auth).json()["round_history"]==after["round_history"]


def test_unknown_budget_and_signed_reservation_are_distinct(tmp_path, monkeypatch):
    problem=load(validate(physical_fixture(tmp_path/"catalog")).snapshot)
    actors=HostPolicy(problem.snapshot.fingerprint,PURPOSE,"synthetic").actors(problem)
    cfg=Config(seconds=120,operations=24)
    rt=InteractiveRuntime(problem,actors,config=cfg,mode="replan",run_id="test")
    key=next(key for key,line in rt.s["lines"].items() if line["actor"]=="owner:Target")
    monkeypatch.setattr("campusflow.phase6_8.casework.solve_scope",lambda *_,**__:Result("UNKNOWN",metrics={"native_calls":1}))
    work_case=CaseWork(rt,key)
    packet=work_case.diagnose()
    assert packet["attempts"] and all(item["status"]=="UNKNOWN" for item in packet["attempts"])
    assert not packet["candidates"]
    previous=deepcopy(rt.s)
    request=next(iter(previous["case_probes"]))
    previous["case_probes"][request]["status"]="RESERVED"
    previous["inflight"]={"stage":"CASE_SOLVE","case_probe":request,"seconds":4.0}
    resumed=InteractiveRuntime(problem,actors,config=cfg,mode="replan",run_id="test",checkpoint=previous)
    assert resumed.s["case_probes"][request]["status"]=="INTERRUPTED" and resumed.s["inflight"] is None
    assert resumed.s["operations"]==rt.s["operations"]
    assert resumed.s["elapsed"]>=rt.s["elapsed"]+4


def test_panel_vote_majority_dissent_duplicate_and_stale():
    def vote(role,choice,status="VALID"):
        return {"role":role,"candidate_id":choice,"status":status}
    allowed={"a","b","c"}
    assert consensus([vote("ACADEMIC","a"),vote("IMPACT","a"),vote("FAIRNESS","b")],allowed)["status"]=="MAJORITY"
    assert consensus([vote("ACADEMIC","a"),vote("IMPACT","a"),vote("FAIRNESS","ABSTAIN","ABSTAIN")],allowed)["recommendation"]=="a"
    assert consensus([vote("ACADEMIC","a"),vote("IMPACT","b"),vote("FAIRNESS","c")],allowed)["status"]=="NO_CONSENSUS"
    assert consensus([vote("ACADEMIC","a"),vote("ACADEMIC","a"),vote("IMPACT","stale")],allowed)["status"]=="NO_CONSENSUS"
    with pytest.raises(ValueError):
        strict_json('{"candidate_id":"a","candidate_id":"b"}')


def test_scope_veto_and_round_restart_share_the_signed_allowance(tmp_path):
    p=load(validate(physical_fixture(tmp_path/"catalog")).snapshot)
    agents=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic",veto=frozenset({"owner:Target"})).actors(p)
    cfg=Config(seconds=120,operations=24)
    vetoed=InteractiveRuntime(p,agents,config=cfg,mode="replan",run_id="vetoed")
    line=next(key for key,entry in vetoed.s["lines"].items() if entry["actor"]=="owner:Target")
    assert "SCOPE_DENIED" in CaseWork(vetoed,line).exclusion("event:AIMP:1")["blockers"]
    assert "IMMUTABLE_OR_PROTECTED" in CaseWork(vetoed,line).exclusion("event:LOCKONE:1")["blockers"]

    allowed=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic").actors(p)
    rt=InteractiveRuntime(p,allowed,config=cfg,mode="replan",run_id="approval")
    rt.s["lines"][line]["failures"]=5
    work_case=CaseWork(rt,line)
    packet=work_case.diagnose()
    plan=packet["next_round"]
    assert plan
    # Cooperative stop exactly after the signed grant, before its first native reservation.
    rt.stop=lambda:"PAUSED" if rt.s["recovery_rounds"] else None
    outcome=work_case.round(plan["plan_id"],{"request_id":"first","actor":"local-decision_maker"})
    assert outcome["status"]=="PAUSED"
    prior=rt.s["operations"]
    active=rt.s["recovery_rounds"][0]
    assert active["failures"]==0 and active["status"]=="OPEN"
    resumed=InteractiveRuntime(p,allowed,config=cfg,mode="replan",run_id="approval",checkpoint=deepcopy(rt.s))
    assert resumed.s["operations"]==prior
    answer=CaseWork(resumed,line).round(active["round_id"],{"request_id":"resume","actor":"local-decision_maker"},continuation=True)
    assert answer["round_id"]==active["round_id"] and len(resumed.s["recovery_rounds"])==1
    assert resumed.s["lines"][line]["failures"]==5 and resumed.s["operations"]>prior
