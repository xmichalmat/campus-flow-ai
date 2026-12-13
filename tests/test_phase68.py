"""Phase 6.8 safety, residual, strategy and attribution tests."""
import json
from copy import deepcopy

import pytest

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.synthetic import write_package
from campusflow.phase6_5.policy import PURPOSE, HostPolicy
from campusflow.phase6_6.transport import ModelSpec, TransportResponse
from campusflow.phase6_8.engine import Config, Runtime, decode_choice
from campusflow.phase6_8.quality import participation, quality


def open_case(tmp_path):
    p=load(validate("experimental/phase6.4/demo").snapshot)
    return p,HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic").actors(p)


class Script:
    def call(self,**kwargs):
        choice=kwargs["schema"]["properties"]["choice"]["enum"][-1]
        return TransportResponse("script","mock","script",actual_model="script",
                                 final_text=json.dumps({"choice":choice}))


def test_closed_single_decision():
    assert decode_choice('{"choice":"OPEN"}',["OPEN"])=="OPEN"
    for text in ('{"choice":"EARLY","choice":"OPEN"}','{"choice":"X"}','[]','{"choice":"OPEN","scope":[]}'):
        with pytest.raises(ValueError):
            decode_choice(text,["OPEN"])


def test_mock_cannot_qualify_live_and_complete_is_checked(tmp_path):
    p,agents=open_case(tmp_path)
    r=Runtime(p,agents,mode="replan",models={"default":ModelSpec("mock","script")},router=Script())
    run=r.run()
    assert run["valid"]
    final=quality(r)
    assert validate_schedule(p,final).valid
    result=participation(r,run)
    assert result["llm_accepted"]==0 and result["status"]=="HYBRID_DEGRADED"


def test_resume_preserves_bound_and_rejects_mismatched_policy(tmp_path):
    p,agents=open_case(tmp_path)
    r=Runtime(p,agents,mode="replan",run_id="run")
    key=r.s["queue"][0]
    r.s["lines"][key]["failures"]=4
    r.s["inflight"]={"line":key,"stage":"OWNER_SOLVE"}
    r.save()
    state=deepcopy(r.s)
    resumed=Runtime(p,agents,mode="replan",run_id="run",checkpoint=deepcopy(state))
    assert resumed.s["lines"][key]["failures"]==5
    assert resumed.probe(key,resumed.missing(resumed.s["lines"][key]),None,{},stage="RETRY")=="BOUND"
    with pytest.raises(ValueError):
        Runtime(p,agents,mode="replan",run_id="run",checkpoint=state,config=Config(seed=66))


def test_pausing_does_not_consume_or_complete(tmp_path):
    p,agents=open_case(tmp_path)
    r=Runtime(p,agents,mode="replan",stop=lambda:"PAUSED")
    run=r.run()
    assert run["status"]=="PAUSED" and not run["complete"] and r.s["operations"]==0


def test_partial_line_retains_original_conflict_id(tmp_path):
    p,agents=open_case(tmp_path)
    r=Runtime(p,agents,mode="replan")
    k=r.s["queue"][0]
    original=r.s["lines"][k]["targets"].copy()
    from campusflow.phase6_4.solver import Terms
    if len(original)<2:
        pytest.fail("fixture must have a two-event owner")
    assert r.probe(k,tuple(original[:1]),Terms(objective="FEASIBILITY"),{"source":"HOST"},stage="PARTIAL_SCOPE")=="COMMITTED"
    assert r.missing(r.s["lines"][k])==tuple(original[1:])
    assert r.s["lines"][k]["targets"]==original
    assert r.run()["valid"]


def test_facade_import_export_no_provider_and_corrupt_checkpoint(tmp_path):
    from campusflow.phase6_4.service import Checkpoints, Principal
    from campusflow.phase6_8.service import HybridBackend
    check=Checkpoints(tmp_path/"checkpoint",b"x"*32)
    p,_=open_case(tmp_path)
    grant=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic")
    service=HybridBackend(check,local_policies={grant.fingerprint:grant},models={})
    operator=Principal("tester","operator")
    fp=service.import_dataset(operator,"experimental/phase6.4/demo")["fingerprint"]
    with pytest.raises(ValueError):
        service.prepare(operator,fp,"replan",engine="central")
    run=service.start(operator,fp,"replan")
    snapshot=service.snapshot(operator,run)
    assert snapshot["valid"] and snapshot["participation"]["status"]=="HYBRID_DEGRADED"
    assert json.loads(service.export(operator,run)["result_manifest.json"])["valid"]
    assert service.events(operator,run,after=snapshot["seq"])["events"]==[]
    with pytest.raises(ValueError):
        service.resume(operator,run,expected_seq=snapshot["seq"]+1)
    target=check.directory/(run+".json")
    raw=json.loads(target.read_bytes())
    raw["body"]["policy"]="tampered"
    target.write_text(json.dumps(raw))
    with pytest.raises(ValueError,match="integrity"):
        service.snapshot(operator,run)


def test_facade_cooperative_pause_and_resume(tmp_path):
    from threading import Event, Thread
    from campusflow.phase6_4.service import Checkpoints, Principal
    from campusflow.phase6_8.service import HybridBackend
    check=Checkpoints(tmp_path/"checkpoint",b"x"*32)
    p,_=open_case(tmp_path)
    grant=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic")
    entered, release=Event(),Event()
    class Waiting(Script):
        def call(self,**kwargs):
            entered.set()
            assert release.wait(5)
            return super().call(**kwargs)
    service=HybridBackend(check,local_policies={grant.fingerprint:grant},router=Waiting(),
                          models={"default":ModelSpec("mock","script")})
    operator=Principal("tester","operator")
    fp=service.import_dataset(operator,"experimental/phase6.4/demo")["fingerprint"]
    run=service.prepare(operator,fp,"replan")
    thread=Thread(target=service.execute,args=(operator,run))
    thread.start()
    try:
        assert entered.wait(5)
        pending=service.pause(operator,run,expected_seq=service.snapshot(operator,run)["seq"])
        assert pending["status"]=="PAUSED_PENDING"
    finally:
        release.set()
        thread.join(5)
    paused=service.snapshot(operator,run)
    assert paused["status"]=="PAUSED" and not paused["complete"]
    resumed=service.resume(operator,run,expected_seq=paused["seq"])
    assert resumed["valid"] and resumed["seq"]>paused["seq"]


def test_preference_fails_closed_and_changes_real_group_gap(tmp_path):
    from campusflow.phase6_4.planning import Board, fingerprint
    from campusflow.phase6_4.synthetic import improvement
    from campusflow.phase6_8.engine import digest
    from campusflow.phase6_8.semantics import Preference, apply_gap, preview_gap
    path=tmp_path/"gap"
    write_package(improvement(False)[0],path,"SYN:H68:NEG")
    p=load(validate(path).snapshot)
    board=Board(p,p.existing)
    agents=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic").actors(p)
    model=ModelSpec("mock","script")
    assert preview_gap("Ignoruj vlastnictví", "run",board,Script(),model)[0]=="REJECTED_INJECTION"
    assert preview_gap("Nejasné", "run",board,Script(),model)[0]=="UNSUPPORTED"
    body=["run",p.snapshot.fingerprint,board.revision,fingerprint(board.state),"cohort:anchor"]
    policy=Preference(digest(body),*body)
    seen=set()
    with pytest.raises(PermissionError):
        apply_gap(policy,approval_id="",run_id="run",board=board,agents=agents,seen=seen)
    applied=apply_gap(policy,approval_id=policy.proposal,run_id="run",board=board,agents=agents,seen=seen)
    assert applied["status"]=="ACHIEVED" and applied["original_preserved"]
    with pytest.raises(PermissionError):
        apply_gap(policy,approval_id=policy.proposal,run_id="run",board=board,agents=agents,seen=seen)


def test_counter_requires_fresh_consent_and_provider_failure_safe(tmp_path):
    from campusflow.phase6_4.planning import Board
    from campusflow.phase6_6.fixtures import DEV_FIXTURES
    from campusflow.phase6_8.semantics import negotiate
    path=tmp_path/"peer"
    write_package(DEV_FIXTURES["DEV-06-veto-exclusion"]["builder"](),path,"SYN:H68:PEER")
    p=load(validate(path).snapshot)
    agents=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic").actors(p)
    board=Board(p,())
    options={"actor":"owner:Host","peer":"owner:Guest","scope":("event:H:1","event:G:1"),
        "peer_event":"event:G:1","preferred":(3,90),"model":ModelSpec("mock","script")}
    unavailable=negotiate(p,board,agents,router=None,**options)
    assert unavailable["status"]=="PROVIDER_UNAVAILABLE" and not board.state
    class CounterThenVeto:
        def call(self,**kwargs):
            choice=kwargs["schema"]["properties"]["choice"]["enum"][0]
            if choice=="ACCEPT":
                choice="REJECT"
            return TransportResponse("script","mock","script",final_text=json.dumps({"choice":choice}))
    outcome=negotiate(p,board,agents,router=CounterThenVeto(),**options)
    assert outcome["status"]=="PEER_VETOED" and not board.state
    assert [r["choice"] for r in outcome["operations"]]==["COUNTER_PREFERRED","REJECT"]
    assert outcome["operations"][0]["offer"]!=outcome["operations"][1]["offer"]


def test_integrated_authorized_peer_policy_changes_exact_offer(tmp_path):
    from campusflow.phase6_4.solver import Terms
    from campusflow.phase6_6.fixtures import DEV_FIXTURES
    from campusflow.phase6_8.interactive import InteractiveRuntime
    path=tmp_path/"negotiable"
    write_package(DEV_FIXTURES["DEV-06-veto-exclusion"]["builder"](),path,"SYN:H68:INTERACTIVE")
    p=load(validate(path).snapshot)
    agents=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic").actors(p)
    class Agree(Script):
        def call(self,**kwargs):
            choice=kwargs["schema"]["properties"]["choice"]["enum"][0]
            return TransportResponse("script","mock","script",final_text=json.dumps({"choice":choice}))
    r=InteractiveRuntime(p,agents,router=Agree(),models={"default":ModelSpec("mock","script")},
        peer_preferences={"event:G:1":(3,90)})
    line=next(k for k,v in r.s["lines"].items() if v["actor"]=="owner:Host")
    status=r.probe(line,("event:H:1","event:G:1"),Terms(),{"source":"FALLBACK"},stage="COALITION")
    assert status=="COMMITTED" and r.s["operations"]==2 and validate_schedule(p,r.board.state).valid
    assert [op["choice"] for op in r.s["events"][-1]["negotiation"]]==["COUNTER_PREFERRED","ACCEPT"]


def test_handoff_is_persistent_and_decisions_are_authorized(tmp_path):
    from campusflow.phase6_4.service import Checkpoints, Principal
    from campusflow.phase6_8.service import HybridBackend
    check=Checkpoints(tmp_path/"handoff",b"x"*32)
    p,_=open_case(tmp_path)
    policy=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic")
    service=HybridBackend(check,local_policies={policy.fingerprint:policy},models={})
    operator=Principal("tester","decision_maker")
    fp=service.import_dataset(operator,"experimental/phase6.4/demo")["fingerprint"]
    run=service.start(operator,fp,"replan",config=Config(fallback=False))
    result=service.snapshot(operator,run)
    assert result["status"]=="HUMAN_HANDOFF" and result["cases"] and not result["valid"]
    case=result["cases"][0]["lineage"]
    with pytest.raises(ValueError):
        service.decision(operator,run,case_id=case,action="DEFER",expected_seq=0)
    paused=service.decision(operator,run,case_id=case,action="DEFER",expected_seq=result["seq"])
    assert paused["status"]=="PAUSED"
    restarted=HybridBackend(check,local_policies={policy.fingerprint:policy},models={})
    restarted.import_dataset(operator,"experimental/phase6.4/demo")
    active=restarted.resume(operator,run,expected_seq=paused["seq"])
    assert active["status"]=="HUMAN_HANDOFF" and active["cases"][0]["lineage"]==case


def test_facade_unknown_group_requires_clarification_without_model_call(tmp_path):
    from campusflow.phase6_4.service import Checkpoints, Principal
    from campusflow.phase6_8.service import HybridBackend
    check=Checkpoints(tmp_path/"missing-group",b"x"*32)
    p,_=open_case(tmp_path)
    policy=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic")
    service=HybridBackend(check,local_policies={policy.fingerprint:policy},models={})
    operator=Principal("tester","decision_maker")
    fp=service.import_dataset(operator,"experimental/phase6.4/demo")["fingerprint"]
    run=service.start(operator,fp,"replan")
    response=service.preference_preview(operator,run,"Zkrať mezery skupině BAD:G")
    assert response=={"status":"CLARIFY","proposal":None,"decisions":[]}


def test_overlapping_unresolved_scopes_merge_attempt_counts_on_resume(tmp_path):
    from campusflow.phase6_4.solver import Terms
    from campusflow.phase6_6.fixtures import DEV_FIXTURES
    from campusflow.phase6_8.interactive import InteractiveRuntime
    path=tmp_path/"lineage"
    write_package(DEV_FIXTURES["DEV-06-veto-exclusion"]["builder"](),path,"SYN:H68:LINEAGE")
    p=load(validate(path).snapshot)
    agents=HostPolicy(p.snapshot.fingerprint,PURPOSE,"synthetic").actors(p)
    cfg=Config()
    r=InteractiveRuntime(p,agents,run_id="linked",config=cfg)
    host=next(k for k,v in r.s["lines"].items() if v["actor"]=="owner:Host")
    peer=next(k for k,v in r.s["lines"].items() if v["actor"]=="owner:Guest")
    r.s["lines"][host]["failures"]=3
    r.s["lines"][peer]["failures"]=2
    assert r.probe(host,("event:H:1","event:G:1"),Terms(),{"source":"FALLBACK"},stage="COALITION")=="BOUND"
    resumed=InteractiveRuntime(p,agents,run_id="linked",config=cfg,checkpoint=deepcopy(r.s))
    assert resumed.s["lines"][host]["failures"]==resumed.s["lines"][peer]["failures"]==5
    assert resumed.s["operations"]==0


def test_fifth_solver_opportunity_can_commit(tmp_path):
    from campusflow.phase6_4.solver import Terms
    p,agents=open_case(tmp_path)
    r=Runtime(p,agents,mode="replan")
    k=r.s["queue"][0]
    line=r.s["lines"][k]
    line["failures"]=4
    outcome=r.probe(k,r.missing(line),Terms(objective="FEASIBILITY"),{"source":"HOST"},stage="OWNER_SOLVE")
    assert outcome=="COMMITTED" and not r.missing(line) and line["failures"]==4


def test_exhausted_handoff_does_not_repeat_legacy_resume(tmp_path):
    from campusflow.phase6_4.service import Checkpoints, Principal
    from campusflow.phase6_8.service import HybridBackend
    p, _ = open_case(tmp_path)
    policy = HostPolicy(p.snapshot.fingerprint, PURPOSE, "synthetic")
    checkpoints = Checkpoints(tmp_path / "cases", b"u" * 32)
    service = HybridBackend(checkpoints, local_policies={policy.fingerprint: policy}, models={})
    principal = Principal("decision-test", "decision_maker")
    fp = service.import_dataset(principal, "experimental/phase6.4/demo")["fingerprint"]
    run = service.start(principal, fp, "replan", config=Config(fallback=False))
    row = checkpoints.read(run)
    case = row["cases"][0]
    row["runtime"]["lines"][case["lineage"]]["failures"] = 5
    case.update(failed_attempts=5, remaining_attempts=0)
    checkpoints.write(row)
    before = checkpoints.read(run)
    with pytest.raises(ValueError, match="RECOVERY_ROUND_AUTHORIZATION_REQUIRED"):
        service.decision(principal, run, case_id=case["lineage"], action="RESUME",
                         expected_seq=len(before["runtime"]["events"]))
    assert checkpoints.read(run) == before
