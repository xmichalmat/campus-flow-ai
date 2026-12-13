"""Real, reproducible HTTP smoke using a separately started local backend and Ollama."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4
from zipfile import ZipFile

import httpx

from campusflow.http_backend.storage import private_read, provision
from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.synthetic import component, named, participant, venue, write_package
from campusflow.phase6_6.fixtures import dev_06_veto_exclusion

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/"report-evidence-backend-integration"
P="/api/v1"


def save(name,value):
    p=OUT/name
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2,sort_keys=True)+"\n")


def zip_package(directory):
    data=BytesIO()
    with ZipFile(data,"w") as archive:
        for path in sorted(directory.iterdir()):
            archive.write(path,path.name)
    return data.getvalue()


class Smoke:
    def __init__(self,state,port,evidence_file="live-http.json"):
        self.state=provision(state)
        self.port=port
        self.url=f"http://127.0.0.1:{port}"
        self.token=private_read(self.state/"decision_maker.token").decode().strip()
        self.header={"Authorization":"Bearer "+self.token}
        self.client=httpx.Client(base_url=self.url,headers=self.header,timeout=12,trust_env=False)
        self.evidence={"base_url":self.url+P,"http":[],"processes":[]}
        self.evidence_file=evidence_file

    def report(self):
        save(self.evidence_file,self.evidence)

    @contextmanager
    def server(self,mendelu,config=None):
        with socket.socket() as test:
            test.setsockopt(socket.SOL_SOCKET,socket.SO_REUSEADDR,1)
            test.bind(("127.0.0.1",self.port))
        args=[sys.executable,"-m","campusflow.http_backend","serve","--state",str(self.state),"--port",str(self.port)]
        if mendelu:
            args.append("--mendelu-grant")
        if config is not None:
            args.extend(["--config",str(config)])
        with (OUT/"server-live.log").open("a") as log:
            server=subprocess.Popen(args,cwd=ROOT,stdout=log,stderr=log)
            process={"pid":server.pid,"state":"STARTING"}
            self.evidence["processes"].append(process)
            try:
                deadline=monotonic()+15
                while monotonic()<deadline and server.poll() is None:
                    try:
                        if self.client.get(P+"/health",timeout=1).status_code==200:
                            break
                    except httpx.HTTPError:
                        pass
                    sleep(.15)
                else:
                    raise RuntimeError("separate server failed to become live")
                process["state"]="RUNNING"
                self.report()
                yield
            finally:
                if server.poll() is None:
                    server.terminate()
                    try:
                        server.wait(45)
                    except subprocess.TimeoutExpired:
                        server.kill()
                        server.wait(5)
                        process["forced_stop"]=True
                process.update(state="STOPPED",exit_code=server.returncode)
                self.report()

    def call(self,method,path,expected=200,**kwargs):
        start=monotonic()
        result=self.client.request(method,P+path,**kwargs)
        self.evidence["http"].append({"method":method,"route":path.split("?")[0],
            "status":result.status_code,"latency_ms":round((monotonic()-start)*1000,1)})
        if result.status_code!=expected:
            self.report()
        assert result.status_code==expected,(path,result.status_code,result.text[:180])
        return result

    def wait(self,path,until,deadline=180):
        end=monotonic()+deadline
        while monotonic()<end:
            row=self.call("GET",path).json()
            if until(row):
                return row
            sleep(.12)
        raise TimeoutError(path)

    def job(self,ack):
        row=self.wait("/jobs/"+ack["job_id"],lambda j:j["state"] not in {"ACCEPTED","RUNNING","PENDING"})
        assert row["state"]=="COMPLETED",row
        return row

    def upload(self,path):
        report=self.call("POST","/datasets/import",files={"file":("catalog.zip",zip_package(path),"application/zip")}).json()
        assert report["import_status"]=="ACCEPTED" and report["local_simulation_allowed"]
        assert self.call("GET","/imports/"+report["import_id"]).json()==report
        detail=self.call("GET","/datasets/"+report["fingerprint"]).json()
        return report,detail

    def send_run(self,fp,mode,seconds=120):
        req={"request_id":uuid4().hex,"dataset_fingerprint":fp,"mode":mode,"local_simulation":True,
             "options":{"seconds":seconds,"operations":64,"quality_ops":24,"calls":28,"quality_seconds":30.0}}
        return self.call("POST","/runs",202,json=req).json(),req

    def verify(self,key,directory,ack):
        rid=ack["run_id"]
        snapshot=self.call("GET","/runs/"+rid).json()
        events=[]; cursor=0
        while True:
            page=self.call("GET",f"/runs/{rid}/events?after={cursor}&limit=7").json()
            events.extend(page["events"])
            cursor=page["next_cursor"]
            if cursor==page["last_seq"]:
                break
        assert [x["seq"] for x in events]==list(range(1,snapshot["seq"]+1))
        schedule=self.call("GET","/runs/"+rid+"/schedule").json()
        result=self.call("GET","/runs/"+rid+"/result").json()
        payload=self.call("GET","/runs/"+rid+"/export")
        assert payload.headers["X-Content-SHA256"]==sha256(payload.content).hexdigest()
        assert result["validation"]["valid"] and result["quality"] is not None
        with ZipFile(BytesIO(payload.content)) as archive:
            assert archive.testzip() is None
            raw=archive.read("schedule.json")
            manifest=json.loads(archive.read("result_manifest.json"))
            rows=json.loads(raw)
            p=load(validate(directory,seconds=15).snapshot,seconds=15)
            assert sha256(raw).hexdigest()==manifest["schedule_sha256"]
            assert validate_schedule(p,tuple(Assignment.model_validate(a) for a in rows)).valid
            assert rows==schedule["assignments"]
        decisions=[e for e in events if e["source"]=="MODEL" and e["data"].get("consumed")]
        summary={"run_id":rid,"assigned":snapshot["assigned"],"complete":snapshot["complete"],"valid":snapshot["valid"],
                 "participation":snapshot["participation"],"seq":snapshot["seq"],"schedule_sha256":manifest["schedule_sha256"],
                 "export_sha256":sha256(payload.content).hexdigest(),"independently_valid":True,"consumed_model_events":len(decisions),
                 "stages":sorted({e["stage"] for e in decisions})}
        if key!="child":
            assert decisions and snapshot["participation"]["llm_consumed"]>0
        if key in {"synthetic","child","synthetic-final","semantic"}:
            save(key+"-events.json",events)
            # Synthetic exports are intentionally shareable. Private catalog exports never enter this directory.
            (OUT/(key+"-export.zip")).write_bytes(payload.content)
        self.evidence[key]=summary
        self.report()
        return snapshot

    def stream(self,rid):
        with httpx.Client(base_url=self.url,headers=self.header,timeout=12,trust_env=False) as client:
            with client.stream("GET",P+f"/runs/{rid}/events/stream",headers={"Last-Event-ID":"0"}) as r:
                assert r.status_code==200
                for text in r.iter_lines():
                    if text.startswith("data: "):
                        event=json.loads(text[6:])
                        self.evidence["sse"]={"seq":event["seq"],"stage":event["stage"],
                                             "from_cursor":0,"authenticated":True}
                        break
                else:
                    raise RuntimeError("SSE finished without a decision event")

    def control(self,ack,action,request_id):
        rid=ack["run_id"]
        path="/runs/"+rid
        end=monotonic()+15
        while monotonic()<end:
            view=self.call("GET",path).json()
            if view["raw_status"]=="RUNNING" and view["inference_reservations"]>0:
                command={"action":action,"request_id":request_id,"expected_seq":view["seq"],"expected_revision":view["revision"]}
                r=self.client.post(P+path+"/commands",json=command)
                self.evidence["http"].append({"route":path+"/commands","method":"POST","status":r.status_code})
                if r.status_code==202:
                    body=r.json()
                    if body["state"]!="NOT_APPLIED":
                        assert self.call("POST",path+"/commands",202,json=command).json()["job_id"]==body["job_id"]
                        settled=self.job(body)
                        return settled,command
                elif r.status_code!=409:
                    raise AssertionError((r.status_code,r.text))
            sleep(.035)
        raise RuntimeError("live control window closed before command applied")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--state",type=Path,required=True)
    parser.add_argument("--port",type=int,default=8000)
    parser.add_argument("--mendelu",action="store_true")
    parser.add_argument("--c02",action="store_true")
    parser.add_argument("--continue-restart",action="store_true")
    parser.add_argument("--verify-final",action="store_true",
                        help="verify the final API against an existing completed smoke state")
    parser.add_argument("--verify-semantic",action="store_true",
                        help="run a separate synthetic peer-counteroffer case")
    args=parser.parse_args()
    OUT.mkdir(exist_ok=True)
    if args.verify_semantic:
        smoke=Smoke(args.state,args.port,"semantic-http.json")
        try:
            verify_semantic(smoke)
        finally:
            smoke.report()
            smoke.client.close()
        return
    smoke=Smoke(args.state,args.port)
    fixture=ROOT/"tests/fixtures/peer"
    if args.continue_restart or args.verify_final:
        try:
            if args.verify_final:
                verify_final(smoke,args,fixture)
            else:
                recover_smoke(smoke,args,fixture)
        finally:
            smoke.report()
            smoke.client.close()
        return
    try:
        with smoke.server(args.mendelu):
            smoke.evidence["readiness"]=smoke.call("GET","/ready").json()
            capabilities=smoke.call("GET","/capabilities").json()
            assert capabilities["policy"]=="H68_ACTIVE"
            models=smoke.call("GET","/settings/models").json()
            assert "qwen3.5:4b" in models["available"] and models["ready"]
            smoke.evidence["models"]=models
            schema=smoke.call("GET","/openapi.json").json()
            save("openapi-live.json",schema)
            report,detail=smoke.upload(fixture)
            smoke.evidence["synthetic_import"]=report
            ack,body=smoke.send_run(report["fingerprint"],"fresh")
            failures=[]
            def subscribe():
                try:
                    smoke.stream(ack["run_id"])
                except Exception as e:
                    failures.append(type(e).__name__)
            stream=Thread(target=subscribe)
            stream.start()
            during=smoke.wait("/runs/"+ack["run_id"],lambda v:v["raw_status"]=="RUNNING")
            current=smoke.call("GET","/runs/"+ack["run_id"]+"/schedule").json()
            smoke.evidence["responsive_during_run"]={"raw_status":during["raw_status"],"current_assigned":len(current["assignments"])}
            smoke.job(ack)
            stream.join(timeout=16)
            assert not stream.is_alive() and not failures and smoke.evidence.get("sse")
            mainrun=smoke.verify("synthetic",fixture,ack)
            rid=ack["run_id"]
            rev={"expected_seq":mainrun["seq"],"expected_revision":mainrun["revision"]}
            group=sorted(detail["timetable_entities"]["groups"])[0]
            prev=smoke.call("POST",f"/runs/{rid}/feedback/preview",202,
                            json=rev|{"request_id":uuid4().hex,"text":f"Please minimize idle gaps for group {group}."}).json()
            preview=smoke.job(prev)["result"]
            assert preview["status"]=="PREVIEW_READY" and preview["proposal"]
            assert any(r.get("source")=="MODEL" for r in preview["decisions"])
            approval_body=rev|{"request_id":uuid4().hex,"proposal_id":preview["proposal"]["proposal"]}
            approval=smoke.call("POST",f"/runs/{rid}/feedback/approve",202,json=approval_body).json()
            child=smoke.job(approval)
            assert child["child_run_id"] and child["result"]["parent_run_id"]==rid
            assert smoke.call("POST",f"/runs/{rid}/feedback/approve",202,json=approval_body).json()["job_id"]==approval["job_id"]
            smoke.verify("child",fixture,{"run_id":child["child_run_id"]})
            smoke.evidence["feedback"]={"preview_status":preview["status"],"live_stages":len(preview["decisions"]),
                "parent_preserved":smoke.call("GET",f"/runs/{rid}/export").headers["X-Content-SHA256"]==smoke.evidence["synthetic"]["export_sha256"],
                "duplicate_approval_same_job":True}
            assert smoke.evidence["feedback"]["parent_preserved"]
            cancelled,_=smoke.send_run(report["fingerprint"],"fresh")
            cancelled_receipt,_=smoke.control(cancelled,"CANCEL",uuid4().hex)
            assert cancelled_receipt["outcome"]=="CANCELLED"
            child_status=smoke.call("GET","/runs/"+cancelled["run_id"]).json()
            smoke.evidence["cancel"]={"outcome":child_status["raw_status"],"complete":child_status["complete"]}
            paused,_=smoke.send_run(report["fingerprint"],"fresh")
            pause_receipt,pause_req=smoke.control(paused,"PAUSE",uuid4().hex)
            assert pause_receipt["outcome"]=="PAUSED"
            before_restart=smoke.call("GET","/runs/"+paused["run_id"]).json()
            smoke.evidence["pause"]={"status":before_restart["raw_status"],"seq":before_restart["seq"],
                "inference_reservations":before_restart["inference_reservations"]}
            smoke.report()
        with smoke.server(args.mendelu):
            assert report["fingerprint"] in {x["snapshot_id"] for x in smoke.call("GET","/datasets").json()}
            previous=smoke.call("GET",f"/runs/{rid}").json()
            assert previous["seq"]==mainrun["seq"] and previous["revision"]==mainrun["revision"]
            assert smoke.call("POST","/runs",202,json=body).json()["job_id"]==ack["job_id"]
            assert smoke.call("GET",f"/runs/{rid}/export").headers["X-Content-SHA256"]==smoke.evidence["synthetic"]["export_sha256"]
            path="/runs/"+paused["run_id"]
            assert smoke.call("POST",path+"/commands",202,json=pause_req).json()["job_id"]==pause_receipt["job_id"]
            frozen=smoke.call("GET",path).json()
            assert frozen["seq"]==before_restart["seq"] and frozen["inference_reservations"]==before_restart["inference_reservations"]
            resume=smoke.call("POST",path+"/commands",202,json={"action":"RESUME","request_id":uuid4().hex,
                             "expected_seq":frozen["seq"],"expected_revision":frozen["revision"]}).json()
            smoke.job(resume)
            resumed=smoke.call("GET",path).json()
            assert resumed["valid"] and resumed["seq"]>frozen["seq"]
            smoke.evidence["restart"]={"dataset_reloaded":True,"event_cursor_preserved":True,
                "same_export_digest":True,"receipts_preserved":True,"resume_valid":True,
                "inference_before":frozen["inference_reservations"],"inference_after":resumed["inference_reservations"]}
            smoke.report()
            if args.mendelu:
                for catalog in ["C04","C02"] if args.c02 else ["C04"]:
                    directory=ROOT/".local/phase65/prepared"/catalog
                    imported,_=smoke.upload(directory)
                    job,_=smoke.send_run(imported["fingerprint"],"fresh",seconds=180)
                    smoke.job(job)
                    smoke.verify(catalog,directory,job)
    finally:
        smoke.report()
        smoke.client.close()


def recover_smoke(smoke,args,fixture):
    """Continue an interrupted verification with exact frozen receipt identities."""
    smoke.evidence=json.loads((OUT/"live-http.json").read_bytes())
    original=smoke.evidence["synthetic"]
    rid=original["run_id"]
    fp=smoke.evidence["synthetic_import"]["fingerprint"]
    with sqlite3.connect(smoke.state/"journal.sqlite3") as db:
        initial=next((key,request,json.loads(data)) for key,request,data in
                     db.execute("SELECT id, request_id, body FROM jobs WHERE route='runs:create'")
                     if json.loads(data).get("run_id")==rid)
        pause_id,pause_request,pause_out=next((key,request,json.loads(data)) for key,request,data in
                     db.execute("SELECT id, request_id, body FROM jobs WHERE route LIKE '%:command'")
                     if json.loads(data).get("kind")=="PAUSE")
        paused=pause_out["run_id"]
        options=json.loads(db.execute("SELECT captured FROM runs WHERE id=?",(rid,)).fetchone()[0])["options"]
    with smoke.server(args.mendelu):
        assert fp in {x["snapshot_id"] for x in smoke.call("GET","/datasets").json()}
        before=smoke.call("GET",f"/runs/{rid}").json()
        assert before["seq"]==original["seq"]
        assert smoke.call("GET",f"/runs/{rid}/export").headers["X-Content-SHA256"]==original["export_sha256"]
        ack=smoke.call("POST","/runs",202,json={"request_id":initial[1],"dataset_fingerprint":fp,
            "mode":"fresh","local_simulation":True,"options":options}).json()
        assert ack["job_id"]==initial[0]
        path="/runs/"+paused
        snap=smoke.call("GET",path).json()
        assert snap["raw_status"]=="PAUSED" and snap["seq"]==smoke.evidence["pause"]["seq"]
        assert snap["inference_reservations"]==smoke.evidence["pause"]["inference_reservations"]
        restored=smoke.call("GET","/jobs/"+pause_id).json()
        assert restored["request_id"]==pause_request and restored["outcome"]=="PAUSED"
        # This controlled fixture paused before the first prepared owner response.
        replayed=smoke.call("POST",path+"/commands",202,json={"action":"PAUSE","request_id":pause_request,
                    "expected_seq":0,"expected_revision":0}).json()
        assert replayed["job_id"]==pause_id
        resumed=smoke.call("POST",path+"/commands",202,json={"action":"RESUME","request_id":uuid4().hex,
                        "expected_seq":snap["seq"],"expected_revision":snap["revision"]}).json()
        smoke.job(resumed)
        after=smoke.call("GET",path).json()
        assert after["valid"] and after["seq"]>snap["seq"]
        smoke.evidence["restart"]={"dataset_reloaded":True,"event_cursor_preserved":True,
            "same_export_digest":True,"receipts_preserved":True,"resume_valid":True,
            "inference_before":snap["inference_reservations"],"inference_after":after["inference_reservations"]}
        smoke.report()
        if args.mendelu:
            for catalog in ["C04","C02"] if args.c02 else ["C04"]:
                if catalog in smoke.evidence:
                    continue
                directory=ROOT/".local/phase65/prepared"/catalog
                imported,_=smoke.upload(directory)
                job,_=smoke.send_run(imported["fingerprint"],"fresh",seconds=180)
                smoke.job(job)
                smoke.verify(catalog,directory,job)


def verify_final(smoke,args,fixture):
    smoke.evidence=json.loads((OUT/"live-http.json").read_bytes())
    with smoke.server(args.mendelu):
        readiness=smoke.call("GET","/ready").json()
        assert readiness["ready"] and readiness["model_ready"]
        schema=smoke.call("GET","/openapi.json").json()
        assert "/api/v1/datasets/{snapshot_id}/check-run" in schema["paths"]
        save("openapi-live.json",schema)
        fp=smoke.evidence["synthetic_import"]["fingerprint"]
        path="/datasets/"+fp
        detail=smoke.call("GET",path).json()
        assert detail["format_version"]=="campusflowai/1.0"
        assert detail["timetable_entities"]["events"] and detail["timetable_entities"]["sections"]
        allowed=smoke.call("POST",path+"/check-run",json={"local_simulation":True}).json()
        refused=smoke.call("POST",path+"/check-run",json={"local_simulation":False}).json()
        assert allowed["g6"]=="PASSED" and refused["g6"]=="FAILED"
        restored={}
        for key in ("synthetic","child","C04","C02"):
            if key not in smoke.evidence:
                continue
            row=smoke.evidence[key]
            view=smoke.call("GET","/runs/"+row["run_id"]).json()
            export=smoke.call("GET","/runs/"+row["run_id"]+"/export")
            assert export.headers["X-Content-SHA256"]==row["export_sha256"]==sha256(export.content).hexdigest()
            assert view["complete"] and view["valid"] and view["seq"]==row["seq"]
            restored[key]={"cursor":view["seq"],"export_sha256":row["export_sha256"]}
        with httpx.Client(base_url=smoke.url,timeout=6,trust_env=False) as anonymous:
            assert anonymous.get(P+"/health").status_code==200
            assert anonymous.get(P+"/datasets").status_code==401
            assert anonymous.get(P+"/health",headers={"Host":"remote.example"}).status_code==403
            assert anonymous.get(P+"/health",headers={"Origin":"http://remote.example"}).status_code==403
        cors=smoke.call("GET",path,headers={"Origin":"http://127.0.0.1:5173"})
        assert cors.headers["Access-Control-Allow-Origin"]=="http://127.0.0.1:5173"
        assert cors.headers["Cache-Control"]=="no-store"
        smoke.evidence["final_adapter"]={"readiness":readiness,"g6_permitted":allowed,"g6_denied":refused,
            "restored":restored,"cors":True,"unauthenticated_denied":True,"untrusted_host_and_origin_denied":True}
        ack,_=smoke.send_run(fp,"fresh")
        smoke.job(ack)
        smoke.verify("synthetic-final",fixture,ack)


def verify_semantic(smoke):
    """Constrain Host to period 10 and require a revision-bound move on Guest's offer."""
    data=dev_06_veto_exclusion()
    named(data,"teachers","teacher:H")["unavailable_slots"]=[{"day":3,"period":p} for p in (40,90)]
    named(data,"sections","section:G")["allowed_room_ids"]=["r1"]
    venue(data,"r3","East")
    named(data,"sections","section:H")["allowed_room_ids"].append("r3")
    component(data,"Aux","Guest",["r2"],"BASIC")
    participant(data,"aux-student","Guest",["section:Aux"])
    named(data,"teachers","teacher:Aux")["unavailable_slots"]=[{"day":3,"period":p} for p in (10,90)]
    fixture=OUT/"semantic-fixture"
    fp=write_package(data,fixture,"SYN:HTTP:COALITION")
    config=OUT/"semantic-config.toml"
    config.write_text(f'[peer_preferences."{fp}"]\n"event:G:1" = [3, 90]\n')
    with smoke.server(False,config):
        assert smoke.call("GET","/ready").json()["ready"]
        report,_=smoke.upload(fixture)
        assert report["fingerprint"]==fp
        ack,_=smoke.send_run(fp,"fresh")
        smoke.job(ack)
        rid=ack["run_id"]
        path="/runs/"+rid
        view=smoke.call("GET",path).json()
        events=smoke.call("GET",path+"/events").json()["events"]
        negotiation=[e for e in events if e["stage"]=="SEMANTIC_COALITION"]
        smoke.evidence["outcome"]={"run_id":rid,"assigned":view["assigned"],"total":view["total"],
            "valid":view["valid"],"raw_status":view["raw_status"],"participation":view["participation"],
            "negotiation":negotiation}
        save("semantic-attempt-events.json",events)
        if view["valid"]:
            smoke.verify("semantic",fixture,ack)
        rounds=[n for e in negotiation for n in e["data"]["negotiation"] if n.get("choice")]
        counter=any(a.get("choice")=="COUNTER_PREFERRED" and b.get("choice")=="ACCEPT"
            and a.get("source")==b.get("source")=="MODEL" and a.get("offer")!=b.get("offer")
            for a,b in zip(rounds,rounds[1:]))
        smoke.evidence["counter_and_accept_verified"]=bool(counter and view["valid"])


if __name__=="__main__":
    main()
