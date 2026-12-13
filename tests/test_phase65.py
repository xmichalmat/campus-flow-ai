"""Phase 6.5 contract, coalition, policy and quality controls."""
from itertools import product
from pathlib import Path
from zipfile import ZipFile

import pytest

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.planning import Board, coordinate
from campusflow.phase6_4.service import export
from campusflow.phase6_4.solver import Options, solve
from campusflow.phase6_4.synthetic import (agent, catalogue, component, improvement, named, participant,
                                          travel_fixture, venue, write_package)
from campusflow.phase6_5.intake import Bundle, CORE, IntakeError, encode, parity, target_files
from campusflow.phase6_5.planning import RecoveryLimits, feasible, optimize
from campusflow.phase6_5.policy import HostPolicy, PURPOSE
from campusflow.phase6_5.quality import FairBoard, QualityProfile


def open_problem(tmp_path, data, slug="scenario"):
    path = tmp_path/slug
    write_package(data,path,"SYN:"+slug)
    result = validate(path)
    assert result.snapshot,result.as_dict()
    return load(result.snapshot)


def make_blocker():
    data = catalogue([6],[10,40])
    data["buildings"] = [{"building_id":"East","dominant_type":"BASIC","travel_minutes":{"East":0}}]
    venue(data,"shared","East")
    for actor in ("A","B","subscriber"):
        agent(data,actor)
    for actor in ("A","B"):
        component(data,actor,actor,["shared"],"BASIC")
        participant(data,"student:"+actor,actor,["section:"+actor])
    participant(data,"shared-person","subscriber",["section:A","section:B"])
    named(data,"teachers","teacher:A")["preferred_periods"] = [10]
    named(data,"teachers","teacher:B")["unavailable_slots"] = [{"day":6,"period":40}]
    return data


def policy(problem, veto=()):
    return HostPolicy(problem.snapshot.fingerprint,PURPOSE,problem.snapshot.manifest.data_kind,
                      veto=frozenset(veto)).actors(problem)


def wire(*placements):
    return tuple(Assignment(event_id=e,day=6,period=p,room_id=r) for e,p,r in placements)


def test_coalition_recovers_and_order_is_an_explicit_diagnostic(tmp_path):
    p = open_problem(tmp_path,make_blocker())
    actors = policy(p)
    oracle = []
    for a,b in product((10,40),repeat=2):
        candidate = wire(("event:A:1",a,"shared"),("event:B:1",b,"shared"))
        if validate_schedule(p,candidate).valid:
            oracle.append(candidate)
    assert len(oracle)==1
    assert solve(p,mode="fresh").assignments==oracle[0]
    baseline,_ = coordinate(p,mode="fresh",agents=actors)
    assert not baseline.valid and baseline.assignments[0].period==10
    improved = feasible(p,mode="fresh",agents=actors)
    assert improved.valid and improved.assignments==oracle[0]
    assert [r["stage"] for r in improved.metrics["operations"]]==["OWNER","OWNER","COALITION"]
    commit = improved.metrics["revisions"][-1]
    assert "owner:subscriber" in commit["final_consents"]
    assert set(commit["changed"])=={"event:A:1","event:B:1"}
    assert not feasible(p,mode="fresh",agents=actors,recovery=RecoveryLimits(extras=0)).valid
    assert feasible(p,mode="fresh",agents=actors,reverse=True).valid
    assert feasible(p,mode="fresh",agents=actors,options=Options(operations=2)).status=="OPERATION_LIMIT"


def test_veto_and_stale_offer_preserve_board(tmp_path):
    p = open_problem(tmp_path,make_blocker())
    denied = feasible(p,mode="fresh",agents=policy(p,["owner:subscriber"]))
    assert denied.status=="CONSENT_DENIED" and not denied.assignments
    denied = feasible(p,mode="fresh",agents=policy(p,["owner:B"]))
    assert denied.status=="SCOPE_DENIED" and len(denied.assignments)==1
    board = Board(p,())
    candidate = wire(("event:A:1",10,"shared"))
    offer = board.offer("owner:A",("event:A:1",),candidate)
    actors = policy(p)
    assert board.commit(offer,{"owner:A":offer.offer_id},scoped_consents={"owner:A":{"event:A:1"}})=="CONSENT_DENIED"
    assert board.commit(offer,{a:actors[a].approve(offer,board) for a in board.affected(offer.scope)},
                        scoped_consents={"owner:A":{"event:A:1"}})=="COMMITTED"
    other = board.offer("owner:B",("event:B:1",),candidate)
    assert actors["owner:A"].approve(other,board) is None
    assert actors["owner:A"].approve(offer,board) is None


def test_locks_bridge_and_cancellation(tmp_path):
    data = make_blocker()
    data["existing_schedule"] = [{"event_id":"event:A:1","day":6,"period":10,"room_id":"shared","locked":True}]
    p = open_problem(tmp_path,data,"locked")
    assert solve(p,mode="replan").status=="INFEASIBLE"
    r = feasible(p,mode="replan",agents=policy(p))
    assert not r.valid and r.assignments==tuple(p.locks.values())
    bridge,_ = travel_fixture()
    p = open_problem(tmp_path,bridge,"bridge")
    assert feasible(p,mode="replan",agents=policy(p)).valid
    assert feasible(p,mode="replan",agents=policy(p),cancelled=lambda:True).status=="CANCELLED"


def test_real_or_hybrid_consent_is_bound_to_trusted_fingerprint(tmp_path):
    data = make_blocker()
    directory = tmp_path/"real"
    write_package(data,directory,"case")
    manifest = directory/"catalog_manifest.json"
    import json
    manifest.write_bytes(encode(json.loads(manifest.read_bytes())|{"data_kind":"hybrid"}))
    p = load(validate(directory).snapshot)
    denied = feasible(p,mode="fresh")
    assert denied.status=="BLOCKED_CONSENT_POLICY"
    with pytest.raises(PermissionError):
        HostPolicy("x",PURPOSE,"hybrid").actors(p)
    with pytest.raises(PermissionError):
        HostPolicy(p.snapshot.fingerprint,"untrusted","hybrid").actors(p)
    assert feasible(p,mode="fresh",agents=policy(p)).valid


@pytest.mark.parametrize("name",["../catalog_manifest.json","/catalog_manifest.json","C:/catalog_manifest.json","a\\evil.json","nested.zip"])
def test_unsafe_bundle_paths(tmp_path,name):
    archive = tmp_path/"unsafe.zip"
    with ZipFile(archive,"w") as stream:
        stream.writestr(name,"{}")
    with pytest.raises(IntakeError):
        Bundle(archive)


def test_migration_city_bound_and_bytes_preserved(tmp_path):
    data = make_blocker()
    data["buildings"][0]["travel_minutes"]["West"]=10
    data["buildings"].append({"building_id":"West","dominant_type":"BASIC","travel_minutes":{"East":10,"West":0}})
    venue(data,"wrong-city","West")
    crosswalk = {"building_cities":{"East":"one","West":"two"},
                 "section_cities":{"section:A":"one","section:B":"one"}}
    original = {f:encode(data[f.removesuffix(".json")]) for f in CORE}
    migrated,source = target_files(original,crosswalk,"legacy-k","example")
    assert migrated["students.json"]==original["students.json"]
    assert migrated["events.json"]==original["events.json"]
    assert "existing_schedule.json" not in migrated and "reference_schedule.json" not in migrated
    for name,payload in migrated.items():
        (tmp_path/name).write_bytes(payload)
    p=load(validate(tmp_path).snapshot)
    assert all(f.section.allowed_room_ids==("shared",) for f in p.facts.values())
    assert parity(p,source,crosswalk)["all_domains_equal"]
    with pytest.raises(IntakeError):
        target_files(original,crosswalk|{"section_cities":{"section:A":"one"}},"legacy-k","example")


def test_quality_budget_and_travel_tradeoff(tmp_path):
    data,_ = improvement(False)
    data["buildings"][0]["travel_minutes"]["West"]=10
    data["buildings"].append({"building_id":"West","dominant_type":"BASIC","travel_minutes":{"East":10,"West":0}})
    venue(data,"west","West")
    named(data,"sections","section:left")["allowed_room_ids"].append("west")
    p=open_problem(tmp_path,data)
    actor="owner:left"
    target="event:left:1"
    moved=tuple(a.model_copy(update={"room_id":"west"}) if a.event_id==target else a for a in p.existing)
    assert validate_schedule(p,moved).valid
    for mode,cap,expected in (("lex",None,"COMMITTED"),("lex",0,"INDIVIDUAL_TRAVEL_FAIRNESS"),("pareto",None,"NO_QUALITY_GAIN")):
        b=FairBoard(p,p.existing,QualityProfile(objective=mode,travel_harm=cap))
        o=b.offer(actor,(target,),moved)
        assert b.commit(o,{a:o.offer_id for a in b.affected(o.scope)},scoped_consents={actor:{target}})==expected
    r=optimize(p,p.existing,agents=policy(p),profile=QualityProfile())
    assert r.valid and r.metrics["revisions"]
    p1000=type("Layout",(),{"facts":range(1000),"by_owner":{"A":range(1000)}})()
    adaptive,owners=QualityProfile().effective(p1000)
    assert (adaptive.distinct,adaptive.cumulative,adaptive.mandatory,owners["A"])==(10,20,0,8)
    legacy,_=QualityProfile(budget="absolute_only").effective(p1000)
    assert (legacy.distinct,legacy.cumulative)==(8,12)


def test_export_partial_is_not_published(tmp_path):
    import json
    from hashlib import sha256
    p=open_problem(tmp_path,make_blocker())
    r=feasible(p,mode="fresh",agents=policy(p),options=Options(operations=1))
    out=export(p,r,"fresh","partial")
    m=json.loads(out["result_manifest.json"])
    assert not m["complete"] and not m["valid"]
    assert m["schedule_sha256"]==sha256(out["schedule.json"]).hexdigest()
    assert len(json.loads(out["schedule.json"]))==1
