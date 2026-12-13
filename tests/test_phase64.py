"""Public contract, exact travel and transactional regression tests."""
from dataclasses import replace
from itertools import product
import json
from pathlib import Path
from zipfile import ZipFile

import pytest

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import ADAPTERS,Assignment,public_schema
from campusflow.phase6_4.importer import load,validate
from campusflow.phase6_4.planning import Board,QualityPolicy,coordinate,measure
from campusflow.phase6_4.service import Backend,Checkpoints,Principal
from campusflow.phase6_4.solver import Domains,Options,Terms,solve,solve_scope
from campusflow.phase6_4.synthetic import improvement,named,scale,travel_fixture,write_package,write_zip

DEMO=Path("experimental/phase6.4/demo")


def prepared(tmp_path,data,name="dataset"):
    path=tmp_path/name
    write_package(data,path,"SYN:"+name)
    report=validate(path)
    assert report.snapshot,report.as_dict()
    return load(report.snapshot),path


def wire(rows):
    return tuple(Assignment.model_validate({k:v for k,v in x.items() if k!="locked"}) for x in rows)


def test_reference_example_and_thirteen_schemas(tmp_path):
    z=tmp_path/"demo.zip"
    write_zip(z,DEMO)
    a,b=validate(DEMO),validate(z)
    assert a.snapshot.fingerprint==b.snapshot.fingerprint
    assert len(ADAPTERS)==13
    for name in ADAPTERS:
        stored=json.loads((DEMO.parent/"schemas"/name).read_bytes())
        assert stored==public_schema(name)
    p=load(a.snapshot)
    assert solve(p,mode="fresh").status=="FRESH_BLOCKED_BY_LOCKS"
    assert solve(p,mode="validate_existing").status is None
    result=solve(p,mode="replan")
    assert result.valid and all(x in result.assignments for x in p.locks.values())
    with pytest.raises(AttributeError):
        p.locks={}


@pytest.mark.parametrize("kind",["extra","hash","dupe-key","unknown-field","bool-as-int","null","dangling",
                                 "wrong-group","wrong-count","wrong-matrix","bad-period","owner","reciprocal"])
def test_import_rejections(tmp_path,kind):
    data,_=improvement(True)
    d=tmp_path/"input"
    if kind=="unknown-field":
        data["rooms"][0]["unapproved"]=True
    if kind=="bool-as-int":
        data["calendar"]["days"]=[False]
    if kind=="null":
        data["courses"][0]["activity_type"]=None
    if kind=="dangling":
        data["sections"][0]["allowed_room_ids"]=["unknown"]
    if kind=="wrong-group":
        data["sections"][1]["group_ids"]=["cohort:left"]
    if kind=="wrong-count":
        data["events"][0]["ordinal"]=3
    if kind=="wrong-matrix":
        data["buildings"][0]["travel_minutes"]["East"]=1
    if kind=="bad-period":
        data["calendar"]["periods"][0]["end_minute"]=540
    if kind=="owner":
        data["courses"][0]["owner_agent_id"]="owner:right"
    if kind=="reciprocal":
        data["teachers"][0]["course_ids"]=[]
    write_package(data,d,"SYN")
    if kind=="extra":
        (d/"extra.json").write_text("{}")
    if kind=="hash":
        (d/"groups.json").write_text("[]")
    if kind=="dupe-key":
        raw=(d/"catalog_manifest.json").read_text()
        (d/"catalog_manifest.json").write_text(raw.replace('"revision":1','"revision":1,"revision":2'))
    r=validate(d)
    assert r.import_status=="REJECTED" and not r.snapshot and r.issues[0].gate in ("G0","G1","G2","G3","G4")


def test_transport_rejects_non_root_and_symlinks(tmp_path):
    archive=tmp_path/"extra.zip"
    with ZipFile(archive,"w") as z:
        z.writestr("unexpected/group.json","[]")
    assert validate(archive).issues[0].gate=="G0"
    data,_=improvement(True)
    _,path=prepared(tmp_path,data)
    f=path/"groups.json"
    backup=tmp_path/"same-bytes.json"
    backup.write_bytes(f.read_bytes())
    f.unlink()
    f.symlink_to(backup)
    assert validate(path).import_status=="REJECTED"


@pytest.mark.parametrize("student_only",[False,True])
def test_directed_nonmetric_travel_matches_complete_oracle(tmp_path,student_only):
    data,_=travel_fixture(only_student=student_only)
    p,_=prepared(tmp_path,data)
    assert solve(p,mode="replan").valid  # locked endpoints are bridged by the movable middle meeting
    assert coordinate(p,allow_synthetic_consent=True,mode="replan")[0].valid
    scope=tuple(p.facts)
    physical=Domains(p)
    for combination in product(*(physical.get(e) for e in scope)):
        # Evaluate exact immutable locks on every candidate, including explicit slot equality.
        fixed=tuple(a for a in combination if a.event_id not in p.locks)
        merged=tuple(p.locks.values())+fixed
        check=validate_schedule(p,merged)
        result=solve_scope(p,(),merged,options=Options(seconds=1))
        assert result.valid==check.valid
    for index,(reverse,feasible) in enumerate(((False,False),(True,True))):
        source,rows=travel_fixture(direct=False,reverse=reverse,only_student=student_only)
        p,_=prepared(tmp_path,source,str(index))
        checked=validate_schedule(p,wire(rows))
        rs=solve(p,mode="replan")
        assert checked.valid==rs.valid==feasible
        if not feasible:
            assert rs.status=="LOCK_CONFLICT"
            assert any(v.rule=="H10" for v in checked.violations)


def test_one_minute_below_threshold_and_overnight(tmp_path):
    data,rows=travel_fixture()
    data["buildings"][0]["travel_minutes"]["Middle"]=21
    p,_=prepared(tmp_path,data,"below")
    assert any(v.rule=="H10" for v in validate_schedule(p,wire(rows)).violations)
    assert not solve(p,mode="replan").valid
    data,_=travel_fixture(direct=False)
    data["calendar"]["days"]=[5,6]
    data["existing_schedule"][-1]["day"]=5
    p,_=prepared(tmp_path,data,"overnight")
    assert solve(p,mode="replan").valid


def test_native_travel_matches_numeric_oracle_across_movable_domains(tmp_path):
    for inbound,outbound,direct in product((19,20,21),(19,20,21),(89,90,91)):
        data,_=travel_fixture()
        named(data,"buildings","East")["travel_minutes"].update(Middle=inbound,West=direct)
        named(data,"buildings","Middle")["travel_minutes"]["West"]=outbound
        p,_=prepared(tmp_path,data,f"travel-{inbound}-{outbound}-{direct}")
        # Locked endpoints permit exactly one intervening same-day placement. The
        # initial period spacing leaves 20 minutes for each consecutive leg.
        expected=inbound<=20 and outbound<=20
        assert solve(p,mode="replan").valid==expected


def test_equipment_capacity_allowed_rooms_and_lock_independent(tmp_path):
    data,rows=improvement(False)
    data["rooms"][0]["room_type"]="ELECTRO"
    data["rooms"][0]["capacity"]=1
    for c in data["courses"]:
        c["room_type"]="ELECTRO"
    p,path=prepared(tmp_path,data)
    check=validate_schedule(p,wire(rows))
    assert {"H03","H04"}<=set(v.rule for v in check.violations)
    assert validate(path).feasibility_status=="INFEASIBLE"
    assert solve(p,mode="replan").status=="LOCK_CONFLICT"


@pytest.mark.parametrize("joint",[True,False])
def test_quality_commit_consent_and_retention(tmp_path,joint):
    p,_=prepared(tmp_path,improvement(joint)[0])
    result,board=coordinate(p,allow_synthetic_consent=True,mode="replan",quality=QualityPolicy(),initial=p.existing)
    assert result.valid and board.revision==1
    assert measure(p,result.assignments)["potential"][0]==20
    assert all(a in result.assignments for a in p.locks.values())
    if joint:
        assert set(board.history[0]["final_consents"])=={"owner:anchor","owner:left","owner:right"}
    denied,_=coordinate(p,allow_synthetic_consent=True,mode="replan",quality=QualityPolicy(proportional_permille=0),initial=p.existing)
    assert denied.assignments==p.existing
    stopped,_=coordinate(p,allow_synthetic_consent=True,mode="replan",quality=QualityPolicy(),initial=p.existing,cancelled=lambda:True)
    assert stopped.status=="CANCELLED" and stopped.valid


def test_transaction_denial_stale_and_replay(tmp_path):
    p,_=prepared(tmp_path,improvement(False)[0])
    b=Board(p,p.existing,quality=QualityPolicy())
    new=tuple(a.model_copy(update={"period":40}) if a.event_id=="event:left:1" else a for a in b.state)
    scope={"event:left:1"}
    offer=b.offer("owner:left",scope,new)
    permissions={"owner:left":scope}
    approvals={a:offer.offer_id for a in b.affected(scope)}
    assert b.commit(offer,{},scoped_consents=permissions)=="CONSENT_DENIED"
    assert b.commit(replace(offer,revision=6),approvals,scoped_consents=permissions)=="STALE_OR_INVALID_OFFER"
    assert b.commit(offer,approvals,scoped_consents=permissions,cancelled=lambda:True)=="CANCELLED"
    assert b.revision==0
    assert b.commit(offer,approvals,scoped_consents=permissions)=="COMMITTED"
    assert b.commit(offer,approvals,scoped_consents=permissions)=="COMMITTED" and b.revision==1


def test_caps_and_zero_native_calls(tmp_path):
    p,_=prepared(tmp_path,scale(132,True)[0])
    r=solve(p,mode="fresh",options=Options(max_placements=5))
    assert r.status=="RESOURCE_LIMIT" and r.metrics["native_calls"]==0
    r=solve(p,mode="fresh",options=Options(max_constraints=5))
    assert r.status=="MODEL_BUILD_LIMIT" and r.metrics["native_calls"]==0
    r=solve(p,mode="fresh",cancelled=lambda:True)
    assert r.status=="CANCELLED" and r.metrics["native_calls"]==0
    slow,fast=Domains(p,False),Domains(p,True)
    assert all(slow.get(e)==fast.get(e)==fast.get(e) for e in p.facts)
    assert fast.hits==len(p.facts)


def test_checkpoint_new_child_and_guardrails(tmp_path):
    c=Checkpoints(tmp_path/"private",b"x"*32)
    service=Backend(c)
    owner=Principal("operator","operator")
    decider=Principal("decision","decision_maker")
    observer=Principal("reader","observer")
    snapshot=service.import_dataset(owner,DEMO)["fingerprint"]
    r=service.start(owner,snapshot,"replan",options=Options(max_placements=1))
    view=service.snapshot(observer,r)
    assert view["state"]=="WAITING_FOR_HUMAN"
    case=view["dossier"]["case_id"]
    cmd={"request_id":"one","expected_revision":view["board_revision"],"case_id":case,
         "action":"REQUEST_ALTERNATIVE","options":Options()}
    with pytest.raises(PermissionError):
        service.decision(observer,r,**cmd)
    with pytest.raises(ValueError):
        service.decision(decider,r,**{**cmd,"expected_revision":500})
    with pytest.raises(ValueError):
        service.decision(decider,r,**{**cmd,"action":"DEFER"})
    restarted=Backend(c)
    assert restarted.import_dataset(owner,DEMO)["fingerprint"]==snapshot
    answer=restarted.decision(decider,r,**cmd)
    assert restarted.decision(decider,r,**cmd)==answer
    child=answer["child_run_id"]
    assert restarted.snapshot(observer,child)["valid"]
    package=restarted.export(observer,child)
    assert json.loads(package["result_manifest.json"])["valid"]
    assert "quality-report.json" in package
    assert c.read(r)["last_valid"] is False
    path=c.directory/(r+".json")
    envelope=json.loads(path.read_bytes())
    envelope["body"]["revision"]=18
    path.write_text(json.dumps(envelope))
    with pytest.raises(ValueError):
        c.read(r)


def test_ui_prepare_stop_and_revision_event_isolation(tmp_path):
    service=Backend(Checkpoints(tmp_path/"private",b"x"*32),allow_synthetic_consent=True)
    operator=Principal("Operator","operator")
    key=service.import_dataset(operator,DEMO)["fingerprint"]
    pending=service.prepare(operator,key,"replan",engine="deterministic")
    assert service.snapshot(operator,pending)["state"]=="READY_TO_RUN"
    assert service.stop(operator,pending)["state"]=="STOPPED"
    with pytest.raises(ValueError):
        service.execute(operator,pending)
    done=service.start(operator,key,"replan",engine="deterministic")
    feed=service.events(operator,done)["events"]
    committed=[x for x in feed if x["type"]=="BOARD_COMMITTED"]
    assert committed and service.snapshot(operator,done)["valid"]
    assert [x["seq"] for x in feed]==list(range(1,len(feed)+1))
    committed[0]["payload"]["event_ids"].clear()
    fresh=service.events(operator,done,after=committed[0]["seq"]-1)["events"]
    assert fresh[0]["payload"]["event_ids"]


def test_synthetic_consent_is_opt_in_and_cannot_authorize_real_catalog(tmp_path):
    p=load(validate(DEMO).snapshot)
    denied,board=coordinate(p,mode="replan")
    assert denied.status=="CONSENT_POLICY_REQUIRED" and board is None
    data,_=improvement(False)
    _,path=prepared(tmp_path,data,"consent")
    manifest_path=path/"catalog_manifest.json"
    manifest=json.loads(manifest_path.read_bytes())
    manifest["data_kind"]="real"
    manifest_path.write_text(json.dumps(manifest))
    p=load(validate(path).snapshot)
    denied,board=coordinate(p,mode="replan",allow_synthetic_consent=True)
    assert denied.status=="CONSENT_POLICY_REQUIRED" and board is None


def test_deterministic_handoff_carries_only_verified_partial_assignments(tmp_path):
    p,directory=prepared(tmp_path,improvement(True)[0])
    c=Checkpoints(tmp_path/"private",b"x"*32)
    service=Backend(c,allow_synthetic_consent=True)
    actor=Principal("Planner","decision_maker")
    key=service.import_dataset(actor,directory)["fingerprint"]
    parent=service.start(actor,key,"replan",engine="deterministic",options=Options(operations=1))
    suspended=service.snapshot(actor,parent)
    assert suspended["state"]=="WAITING_FOR_HUMAN" and suspended["assigned"]==2
    receipt=service.decision(actor,parent,request_id="carry",expected_revision=suspended["board_revision"],
        case_id=suspended["dossier"]["case_id"],action="REQUEST_ALTERNATIVE",options=Options())
    assert receipt["start_basis"]=="VERIFIED_CHECKPOINT_ASSIGNMENTS"
    child=receipt["child_run_id"]
    assert service.snapshot(actor,child)["valid"]
    final=wire(json.loads(service.export(actor,child)["schedule.json"]))
    assert all(Assignment.model_validate(a) in final for a in c.read(parent)["assignments"])
    assert validate_schedule(p,final).valid
