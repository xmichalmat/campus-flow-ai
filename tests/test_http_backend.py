"""HTTP contract tests. Mock transport is deliberately separate from real smoke evidence."""
from hashlib import sha256
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from zipfile import ZipFile
from io import BytesIO
import json

import pytest
from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.storage import private_read, provision
from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.synthetic import improvement, write_package
from campusflow.phase6_6.transport import TransportResponse

BASE="http://127.0.0.1:8000"
P="/api/v1"


class Script:
    """Transport seam never available via launch options or HTTP configuration."""
    def __init__(self,block=False):
        self.entered=Event()
        self.release=Event()
        if not block:
            self.release.set()
        self.calls=0

    def call(self,**params):
        self.calls+=1
        self.entered.set()
        assert self.release.wait(6)
        choices=params["schema"]["properties"]["choice"]["enum"]
        choice=next((x for x in ("GROUP_GAP","G1","OPEN","RANKED") if x in choices),choices[0])
        return TransportResponse(str(self.calls),"mock",params["model_spec"].model_id,
                                 actual_model="scripted",final_text=json.dumps({"choice":choice}))


def headers(directory,role="decision_maker"):
    return {"Authorization":"Bearer "+private_read(directory/f"{role}.token").decode().strip()}


def package(path):
    out=BytesIO()
    with ZipFile(out,"w") as archive:
        for p in sorted(Path(path).iterdir()):
            archive.write(p,p.name)
    return out.getvalue()


def import_result(client,path,auth):
    return client.post(P+"/datasets/import",headers=auth,files={"file":("catalog.zip",package(path),"application/zip")})


def poll(client,path,auth,when=lambda r:r.get("state") in {"COMPLETED","FAILED"},seconds=8):
    cutoff=monotonic()+seconds
    while monotonic()<cutoff:
        row=client.get(path,headers=auth)
        assert row.status_code==200,row.text
        if when(row.json()):
            return row.json()
        sleep(.025)
    pytest.fail("timed out: "+path)


@pytest.fixture
def local(tmp_path):
    state=provision(tmp_path/"local")
    fixture=tmp_path/"catalog"
    write_package(improvement(False)[0],fixture,"SYN:HTTP:LOCAL")
    script=Script()
    app=create_app(state,inventory=lambda:{"qwen3.5:4b":"scripted-digest"},router=script)
    return state,fixture,app,script


def test_transport_and_invalid_zip_are_fail_closed(local):
    state,data,app,_=local
    with TestClient(app,base_url=BASE) as c:
        auth=headers(state)
        assert c.get(P+"/health").status_code==200
        assert c.get(P+"/capabilities").status_code==401
        assert c.get(P+"/capabilities",headers=auth|{"Host":"evil.example"}).status_code==403
        assert c.get(P+"/capabilities",headers=auth|{"Origin":"https://evil.example"}).status_code==403
        assert c.get(P+"/openapi.json").json()["paths"][P+"/runs"]["post"]["security"]
        assert c.post(P+"/datasets/import",headers=auth|{"Content-Length":"200000000"}).status_code==413
        bad=BytesIO()
        with ZipFile(bad,"w") as arc:
            arc.writestr("../escape","bad")
        rejected=c.post(P+"/datasets/import",headers=auth,files={"file":("bad.zip",bad.getvalue())})
        assert rejected.json()["import_status"]=="REJECTED"
        imp=import_result(c,data,auth).json()
        assert imp["local_simulation_allowed"] and c.get(P+"/imports/"+imp["import_id"],headers=auth).json()==imp
        viewer=headers(state,"observer")
        assert c.get(P+"/datasets",headers=viewer).status_code==200
        assert c.get(P+"/datasets/"+imp["fingerprint"],headers=viewer).status_code==403
        assert c.post(P+"/runs",headers=viewer,json={"request_id":"observer","dataset_fingerprint":imp["fingerprint"]}).status_code==403
        assert c.post(P+"/runs",headers=auth,json={"request_id":"remote","dataset_fingerprint":imp["fingerprint"],
                                                  "policy":"D67_PORTFOLIO"}).status_code==422
        assert c.post(P+"/runs",headers=auth,json={"request_id":"missing-mode-consent",
                  "dataset_fingerprint":imp["fingerprint"],"mode":"replan"}).status_code==403


def test_pause_resume_idempotency_replay_and_independent_export(local):
    state,data,app,script=local
    script.release.clear()
    with TestClient(app,base_url=BASE) as c:
        auth=headers(state)
        try:
            imp=import_result(c,data,auth).json()
            body={"request_id":"first","mode":"replan","dataset_fingerprint":imp["fingerprint"],"local_simulation":True}
            first=c.post(P+"/runs",headers=auth,json=body)
            assert first.status_code==202,first.text
            rid=first.json()["run_id"]
            assert script.entered.wait(5)
            path=P+"/runs/"+rid
            snap=c.get(path,headers=auth).json()
            assert snap["raw_status"]=="RUNNING"
            assert c.get(path+"/schedule",headers=auth).json()["partial"]
            assert c.post(P+"/runs",headers=auth,json=body).json()["job_id"]==first.json()["job_id"]
            assert c.post(P+"/runs",headers=auth,json=body|{"mode":"fresh"}).status_code==409
            assert c.post(P+"/runs",headers=auth,json=body|{"request_id":"other"}).json()["code"]=="WORKER_BUSY"
            req={"action":"PAUSE","request_id":"pause","expected_seq":snap["seq"],"expected_revision":snap["revision"]}
            stale=c.post(path+"/commands",headers=auth,json=req|{"expected_seq":snap["seq"]+1})
            assert stale.status_code==409
            command=c.post(path+"/commands",headers=auth,json=req)
            assert command.status_code==202,command.text
            pending=command.json()
            assert c.post(path+"/commands",headers=auth,json=req).json()["job_id"]==pending["job_id"]
        finally:
            script.release.set()
        settled=poll(c,P+"/jobs/"+pending["job_id"],auth)
        assert settled["state"]=="COMPLETED" and settled["outcome"]=="PAUSED"
        snap=c.get(path,headers=auth).json()
        assert snap["raw_status"]=="PAUSED" and snap["inference_reservations"]>=1
        req={"action":"RESUME","request_id":"resume","expected_seq":snap["seq"],"expected_revision":snap["revision"]}
        resumed=c.post(path+"/commands",headers=auth,json=req)
        assert resumed.status_code==202,resumed.text
        assert poll(c,P+"/jobs/"+resumed.json()["job_id"],auth)["state"]=="COMPLETED"
        snap=c.get(path,headers=auth).json()
        assert snap["complete"] and snap["valid"]
        assert snap["participation"]["status"]=="HYBRID_DEGRADED"
        events=c.get(path+"/events",headers=auth).json()
        assert [x["seq"] for x in events["events"]]==list(range(1,events["last_seq"]+1))
        assert c.get(path+"/events",params={"after":events["last_seq"]},headers=auth).json()["events"]==[]
        output=c.get(path+"/export",headers=auth)
        assert sha256(output.content).hexdigest()==output.headers["X-Content-SHA256"]
        with ZipFile(BytesIO(output.content)) as z:
            p=load(validate(data).snapshot)
            schedule=[Assignment.model_validate(a) for a in json.loads(z.read("schedule.json"))]
            assert validate_schedule(p,schedule).valid
        frozen=output.content
    with TestClient(app,base_url=BASE) as c:
        assert c.get(path,headers=auth).json()["seq"]==snap["seq"]
        assert c.get(path+"/export",headers=auth).content==frozen
        assert c.post(P+"/runs",headers=auth,json=body).json()["job_id"]==first.json()["job_id"]
        assert c.post(path+"/commands",headers=auth,json=req|{"request_id":"resume-terminal",
                   "expected_seq":snap["seq"],"expected_revision":snap["revision"]}).status_code==409


def test_unavailable_model_returns_503_except_validation_only(tmp_path):
    state=provision(tmp_path/"local")
    app=create_app(state,inventory=lambda:{})
    with TestClient(app,base_url=BASE) as c:
        auth=headers(state)
        imp=import_result(c,"experimental/phase6.4/demo",auth).json()
        req={"request_id":"no-model","dataset_fingerprint":imp["fingerprint"],"local_simulation":True,"mode":"replan"}
        response=c.post(P+"/runs",headers=auth,json=req)
        assert response.status_code==503 and response.json()["code"]=="LOCAL_MODEL_UNAVAILABLE"
        checked=c.post(P+"/runs",headers=auth,json=req|{"mode":"validate_existing","request_id":"validate"})
        assert checked.status_code==202
        after=poll(c,P+"/jobs/"+checked.json()["job_id"],auth)
        assert after["state"]=="COMPLETED"
        snap=c.get(P+"/runs/"+after["run_id"],headers=auth).json()
        assert snap["participation"] is None and not snap["local_simulation"]


def test_exact_hybrid_snapshot_requires_trusted_host_grant(local):
    state,data,app,_=local
    manifest=data/"catalog_manifest.json"
    changed=json.loads(manifest.read_bytes())
    changed["data_kind"]="hybrid"
    manifest.write_text(json.dumps(changed))
    with TestClient(app,base_url=BASE) as c:
        auth=headers(state)
        imp=import_result(c,data,auth).json()
        assert imp["import_status"]=="ACCEPTED" and not imp["local_simulation_allowed"]
        resp=c.post(P+"/runs",headers=auth,json={"request_id":"unsafe-grant","dataset_fingerprint":imp["fingerprint"],
                                                   "mode":"replan","local_simulation":True})
        assert resp.status_code==403


def test_recovery_marks_accepted_pause_not_applied_and_guards_corruption(local):
    from campusflow.phase6_4.service import Principal
    state,data,app,_=local
    auth=headers(state)
    with TestClient(app,base_url=BASE) as c:
        report=import_result(c,data,auth).json()
        manager=app.state.manager
        host=Principal("local-decision_maker","decision_maker")
        rid=manager.facade.prepare(host,report["fingerprint"],"replan")
        manager.journal.insert_run(rid,{"dataset":report["fingerprint"],"mode":"replan",
            **manager.runtime_binding(report["fingerprint"]),"options":{},"local_simulation":True})
        row=manager.facade._read(rid)
        row["status"]="RUNNING"
        manager.checkpoints.write(row)
        manager.journal.create_job("0"*32,host.actor,f"run:{rid}:command","pause-unapplied","test",
                                  {"kind":"PAUSE","run_id":rid})
    with TestClient(app,base_url=BASE) as c:
        assert c.get(P+"/runs/"+rid,headers=auth).json()["raw_status"]=="INTERRUPTED"
        job=c.get(P+"/jobs/"+"0"*32,headers=auth).json()
        assert job["state"]=="NOT_APPLIED"
        # Bad signatures are rejected for both projection and export.
        checkpoint=state/"checkpoints"/(rid+".json")
        old=json.loads(checkpoint.read_bytes())
        old["body"]["status"]="DONE"
        checkpoint.write_text(json.dumps(old))
        assert c.get(P+"/runs/"+rid,headers=auth).json()["code"]=="CHECKPOINT_UNVERIFIED"
        assert c.get(P+"/runs/"+rid+"/export",headers=auth).status_code==409


def test_job_reconciles_exact_preference_child_without_repeating_effect(local):
    state,data,app,_=local
    auth=headers(state)
    with TestClient(app,base_url=BASE) as c:
        imp=import_result(c,data,auth).json()
        req={"request_id":"base","mode":"replan","local_simulation":True,"dataset_fingerprint":imp["fingerprint"]}
        first=c.post(P+"/runs",headers=auth,json=req).json()
        assert poll(c,P+"/jobs/"+first["job_id"],auth)["state"]=="COMPLETED"
        rid=first["run_id"]; path=P+"/runs/"+rid
        snap=c.get(path,headers=auth).json()
        rev={"expected_seq":snap["seq"],"expected_revision":snap["revision"]}
        preview=c.post(path+"/feedback/preview",headers=auth,
                       json=rev|{"request_id":"preview","text":"Prefer shorter gaps for group cohort:anchor."}).json()
        proposed=poll(c,P+"/jobs/"+preview["job_id"],auth)["result"]["proposal"]
        approval_body=rev|{"request_id":"approval","proposal_id":proposed["proposal"]}
        approval=c.post(path+"/feedback/approve",headers=auth,json=approval_body).json()
        applied=poll(c,P+"/jobs/"+approval["job_id"],auth)
        assert applied["result"]["valid"]
        child=applied["child_run_id"]
        frozen=c.get(P+"/runs/"+child+"/export",headers=auth).content
        # Fault injection after signed child creation before journal settlement.
        journal=app.state.manager.journal
        row=journal.job(approval["job_id"])
        journal.settle(row["id"],"ACCEPTED",json.loads(row["body"]))
    with TestClient(app,base_url=BASE) as c:
        result=c.post(path+"/feedback/approve",headers=auth,json=approval_body).json()
        assert result["outcome"]=="RECOVERED_CHILD" and result["child_run_id"]==child
        assert c.get(P+"/runs/"+child+"/export",headers=auth).content==frozen


def test_exact_one_service_may_lease_a_state_directory(tmp_path):
    from campusflow.http_backend.storage import Journal
    state=provision(tmp_path/"local")
    first=Journal(state)
    try:
        with pytest.raises(BlockingIOError):
            Journal(state)
    finally:
        first.close()
    second=Journal(state)
    second.close()


def test_handoff_requires_decision_maker_and_partial_export_is_honest(tmp_path):
    class Unavailable:
        def call(self, **params):
            return TransportResponse("scripted-outage", "mock", params["model_spec"].model_id,
                                     error_category="timeout")

    state=provision(tmp_path/"local")
    app=create_app(state,inventory=lambda:{"qwen3.5:4b":"scripted-digest"},router=Unavailable())
    with TestClient(app,base_url=BASE) as c:
        auth=headers(state)
        imp=import_result(c,"experimental/phase6.4/demo",auth).json()
        ack=c.post(P+"/runs",headers=auth,json={"request_id":"handoff","dataset_fingerprint":imp["fingerprint"],
                   "mode":"replan","local_simulation":True,"options":{"fallback":False}}).json()
        assert poll(c,P+"/jobs/"+ack["job_id"],auth)["outcome"]=="HUMAN_HANDOFF"
        path=P+"/runs/"+ack["run_id"]
        view=c.get(path,headers=auth).json()
        assert view["partial"] and not view["complete"] and not view["valid"]
        assert view["open_cases"]
        case=path+"/cases/"+view["open_cases"][0]["case_id"]
        dossier=c.get(case,headers=auth).json()
        assert dossier["advisory_only"] and "DEFER" in dossier["legal_actions"]
        assert dossier["failed_attempts"]+dossier["remaining_attempts"]==5
        assert not c.get(path+"/schedule",headers=auth).json()["publishes_result"]
        download=c.get(path+"/export",headers=auth)
        assert download.status_code==200
        with ZipFile(BytesIO(download.content)) as archive:
            report=json.loads(archive.read("validation-report.json"))
            assert not report["valid"] and not report["complete"]
        command={"action":"DEFER","request_id":"defer","expected_seq":view["seq"],
                 "expected_revision":view["revision"]}
        assert c.post(case+"/decision",headers=headers(state,"operator"),json=command).status_code==403
        assert c.post(case+"/decision",headers=auth,json=command|{"action":"RELEASE"}).status_code==422
        allowed=c.post(case+"/decision",headers=auth,json=command)
        assert allowed.status_code==202,allowed.text
        job=poll(c,P+"/jobs/"+allowed.json()["job_id"],auth)
        assert job["outcome"]=="PAUSED"
        assert c.post(case+"/decision",headers=auth,json=command).json()==job


def test_host_toml_peer_slots_and_sanitized_negotiation_events(tmp_path):
    fixture=Path("tests/fixtures/semantic")
    fp=validate(fixture).snapshot.fingerprint
    state=provision(tmp_path/"local")
    app=create_app(state,inventory=lambda:{"qwen3.5:4b":"scripted-digest"},router=Script(),
                   peer_preferences={fp:{"event:G:1":[3,90]}})
    with TestClient(app,base_url=BASE) as c:
        auth=headers(state)
        assert import_result(c,fixture,auth).json()["fingerprint"]==fp
        ack=c.post(P+"/runs",headers=auth,json={"request_id":"peer","dataset_fingerprint":fp,
                   "local_simulation":True}).json()
        assert poll(c,P+"/jobs/"+ack["job_id"],auth)["outcome"]=="DONE"
        path=P+"/runs/"+ack["run_id"]
        rows=c.get(path+"/events",headers=auth).json()["events"]
        event=next(e for e in rows if e["stage"]=="SEMANTIC_COALITION")
        rounds=event["data"]["negotiation"]
        assert event["data"]["status"]=="COMMITTED"
        assert [x["choice"] for x in rounds]==["COUNTER_PREFERRED","ACCEPT"]
        assert all(r["source"]=="MOCK" and "slot" not in r for r in rounds)
        assert c.get(path+"/result",headers=auth).json()["validation"]["valid"]


def test_scoped_simulation_consent_survives_reload_and_can_be_revoked(local):
    state, data, app, script = local
    manifest = data / "catalog_manifest.json"
    changed = json.loads(manifest.read_bytes()) | {"data_kind": "hybrid"}
    manifest.write_text(json.dumps(changed))
    auth = headers(state)
    operator = headers(state, "operator")
    with TestClient(app, base_url=BASE) as c:
        obsolete = import_result(c, data, operator).json()
        current = import_result(c, data, operator).json()
        fingerprint = current["fingerprint"]
        path = f'{P}/imports/{current["import_id"]}/local-simulation-grant'
        consent = {"fingerprint": fingerprint, "attested": True}
        assert c.post(path, headers=operator, json=consent).json()["code"] == "ROLE_FORBIDDEN"
        assert c.post(path, headers=auth, json=consent | {"attested": 1}).status_code == 422
        assert c.post(path, headers=auth, json=consent | {"attested": False}).json()["code"] == "SIMULATION_ATTESTATION_REQUIRED"
        old = f'{P}/imports/{obsolete["import_id"]}/local-simulation-grant'
        assert c.post(old, headers=auth, json=consent).json()["code"] == "SIMULATION_CANDIDATE_STALE"
        assert c.post(path, headers=auth, json=consent | {"fingerprint": "0" * 64}).json()["code"] == "SIMULATION_CANDIDATE_MISMATCH"
        response = c.post(path, headers=auth, json=consent)
        assert response.status_code == 200
        receipt = response.json()["simulation_receipt"]
        assert response.json()["candidate"]["scope"] == "local-only"
        assert c.post(path, headers=auth, json=consent).json()["simulation_receipt"] == receipt
    with TestClient(app, base_url=BASE) as c:
        assert c.get(P + "/datasets/" + fingerprint, headers=operator).json()["local_simulation_allowed"]
        revoke = {"fingerprint": fingerprint, "grant_id": receipt["grant_id"]}
        assert c.post(path + "/revoke", headers=auth, json=revoke).json()["authorization_status"] == "REVOKED"
        assert c.post(path + "/revoke", headers=auth, json=revoke).json()["authorization_status"] == "REVOKED"
        assert c.post(path, headers=auth, json=consent).json()["code"] == "SIMULATION_CANDIDATE_STALE"
        new = import_result(c, data, operator).json()
        assert new["authorization_status"] == "REQUIRED"
        assert not new["local_simulation_allowed"]
        assert c.post(f'{P}/imports/{new["import_id"]}/local-simulation-grant', headers=auth, json=consent).status_code == 200
    assert script.calls == 0


def test_consent_expiry_and_staged_snapshot_validation(local, monkeypatch):
    from datetime import timedelta
    from campusflow.http_backend import simulation_grants

    state, data, app, script = local
    manifest = data / "catalog_manifest.json"
    manifest.write_text(json.dumps(json.loads(manifest.read_bytes()) | {"data_kind": "hybrid"}))
    with TestClient(app, base_url=BASE) as c:
        auth = headers(state)
        imported = import_result(c, data, auth).json()
        fingerprint = imported["fingerprint"]
        path = f'{P}/imports/{imported["import_id"]}/local-simulation-grant'
        consent = {"fingerprint": fingerprint, "attested": True}
        candidate_manifest = state / "datasets" / fingerprint / "catalog_manifest.json"
        exact = candidate_manifest.read_bytes()
        candidate_manifest.write_bytes(exact + b" ")
        assert c.post(path, headers=auth, json=consent).json()["code"] == "SIMULATION_CANDIDATE_MISMATCH"
        candidate_manifest.write_bytes(exact)
        assert c.post(path, headers=auth, json=consent).status_code == 200
        expired = simulation_grants.now() + timedelta(days=2)
        monkeypatch.setattr(simulation_grants, "now", lambda: expired)
        assert c.get(path.rsplit("/", 1)[0], headers=auth).json()["authorization_status"] == "EXPIRED"
        assert c.post(path, headers=auth, json=consent).json()["code"] == "SIMULATION_CANDIDATE_STALE"
        check = c.post(P + "/datasets/" + fingerprint + "/check-run", headers=auth,
                       json={"mode": "replan", "local_simulation": True})
        assert check.json()["blocking"][0]["code"] == "LOCAL_SIMULATION_GRANT_REQUIRED"
    assert script.calls == 0
