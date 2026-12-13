"""Versioned in-process facade for the single local hybrid product policy."""
from dataclasses import asdict
from contextlib import contextmanager
import fcntl
import os
import re
from hashlib import sha256
from pathlib import Path
from threading import RLock
from uuid import uuid4

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.planning import Board
from campusflow.phase6_4.service import Backend, VERSION as CHECKPOINT_ENVELOPE, export
from campusflow.phase6_4.solver import Result, solve
from campusflow.phase6_5.policy import PURPOSE

from .engine import POLICY, Config, assignments, digest
from .interactive import InteractiveRuntime
from .quality import participation, quality
from .semantics import INJECTION_PATTERNS, Preference, apply_gap, preview_gap

VERSION="campusflow-ui/1.1-local-hybrid"
LEGACY_READ_SOURCE="a65dff27d153edb4cb75db3c062273cc61df21ff1ccf9dba81e69f30dda8cfd3"
NOTICE=("Lokální výzkumná simulace — souhlasy agentů jsou simulovány podle experimentální politiky. "
        "Výsledný rozvrh nepředstavuje schválený univerzitní rozvrh.")


class HybridBackend(Backend):
    """Trusted adapter. Router, models and exact dataset policies are injected by the host."""
    def __init__(self, checkpoints, *, local_policies, models, router=None, peer_preferences=None):
        super().__init__(checkpoints)
        self.local_policies=dict(local_policies)
        self.models=dict(models)
        self.peer_preferences={k:dict(v) for k,v in (peer_preferences or {}).items()}
        self.source=sha256(b"".join(p.read_bytes() for p in sorted(Path(__file__).parent.glob("*.py")))).hexdigest()
        self.router=router
        self.active=set()
        self.controls={}
        self.lock=RLock()

    @staticmethod
    def capabilities():
        return {"version":VERSION,"modes":["fresh","replan","validate_existing"],"engines":[POLICY],
                "pause":"cooperative","resume":True,"cancel":"cooperative","checkpoint":"HMAC",
                "unsupported":["protected_release","institutional_consent","remote_runtime","hard_input_mutation"],
                "preferences":["MINIMIZE_GROUP_GAP"],"human_actions":["DEFER","ABORT","RESUME"],
                "transport":"in-process","portal_notice":NOTICE}

    def prepare(self,principal,fingerprint,mode,*,config=Config(),engine=POLICY):
        self._authorize(principal,{"operator","decision_maker"})
        if engine!=POLICY or mode not in self.capabilities()["modes"] or not isinstance(config,Config):
            raise ValueError("unsupported application configuration")
        p=self._problem(fingerprint)
        if mode!="validate_existing":
            self._agents(p)
            if (mode=="fresh" and p.locks) or (mode=="replan" and p.existing is None):
                raise ValueError("dataset and run mode are incompatible")
        r={"version":CHECKPOINT_ENVELOPE,"facade":VERSION,"run_id":uuid4().hex,"dataset":fingerprint,
           "mode":mode,"policy":POLICY,"source":self.source,"peer_config":digest(self.peer_preferences.get(fingerprint,{})),"config":asdict(config),"status":"READY","runtime":None,"result":None,
           "previews":{},"approvals":[],"parent_run_id":None}
        self.checkpoints.write(r)
        return r["run_id"]

    def start(self,principal,fingerprint,mode,**kwargs):
        run=self.prepare(principal,fingerprint,mode,**kwargs)
        self.execute(principal,run)
        return run

    def _agents(self,p):
        key=p.snapshot.fingerprint
        grant=self.local_policies.get(key)
        if grant is None or grant.purpose!=PURPOSE:
            raise PermissionError("host grant for exact local snapshot required")
        return grant.actors(p)

    def _read(self,run_id):
        row=self.checkpoints.read(run_id)
        if (row.get("facade")!=VERSION or row.get("policy")!=POLICY or row.get("source") not in {self.source,LEGACY_READ_SOURCE}
                or row.get("peer_config")!=digest(self.peer_preferences.get(row["dataset"],{}))):
            raise ValueError("incompatible runtime checkpoint")
        return row

    @contextmanager
    def _execution_lock(self,run_id):
        self._read(run_id)
        path=self.checkpoints.directory/(run_id+".lock")
        fd=os.open(path,os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
        try:
            try:
                fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise ValueError("execution already leased") from exc
            yield
        finally:
            os.close(fd)

    def execute(self,principal,run_id):
        self._authorize(principal,{"operator","decision_maker"})
        with self._execution_lock(run_id):
            return self._execute_run(principal,run_id)

    def _execute_run(self,principal,run_id):
        with self.lock:
            r=self._read(run_id)
            if r["source"]!=self.source:
                raise ValueError("execution of legacy checkpoint requires its original application version")
            if run_id in self.active or r["status"] not in {"READY","RUNNING","PAUSED","HUMAN_HANDOFF"}:
                raise ValueError("run not executable")
            p=self._problem(r["dataset"])
            self.active.add(run_id)
            self.controls.pop(run_id,None)
            r["status"]="RUNNING"
            self.checkpoints.write(r)
        try:
            if r["mode"]=="validate_existing":
                result=solve(p,mode="validate_existing")
                self._finish(r,result.assignments,result.status or "VALIDATED_EXISTING",None,p)
                return self.snapshot(principal,run_id)
            def persist(state):
                r["runtime"]=state
                self.checkpoints.write(r)
            runtime=InteractiveRuntime(p,self._agents(p),peer_preferences=self.peer_preferences.get(r["dataset"]),config=Config(**r["config"]),mode=r["mode"],router=self.router,
                run_id=run_id,models=self.models,checkpoint=r["runtime"],write=persist,
                stop=lambda:self.controls.get(run_id))
            f=runtime.run()
            schedule=quality(runtime) if f["valid"] and not self.controls.get(run_id) else runtime.board.state
            reason=self.controls.get(run_id) or ("DONE" if f["valid"] else "HUMAN_HANDOFF")
            r["cases"]=f["cases"]
            r["termination"]=f["status"]
            self._finish(r,schedule,reason,participation(runtime,f),p)
            return self.snapshot(principal,run_id)
        finally:
            with self.lock:
                self.active.discard(run_id)
                self.controls.pop(run_id,None)

    def _finish(self,r,schedule,status,participation_row,p):
        check=validate_schedule(p,schedule)
        r.update(status=status,result=[a.model_dump() for a in schedule],valid=check.valid,complete=check.complete,
                 participation=participation_row)
        self.checkpoints.write(r)

    def snapshot(self,principal,run_id):
        self._authorize(principal,{"operator","decision_maker","observer"})
        r=self._read(run_id)
        s=r["runtime"] or {}
        events=s.get("events",[])
        case_rows=r.get("cases",[])
        activity=self.controls.get(run_id)
        result=r.get("participation")
        if result is not None:
            result={k:v for k,v in result.items() if k not in ("eligible_owner_coverage","causal_replays")}
        return {"version":VERSION,"run_id":run_id,"parent_run_id":r["parent_run_id"],"dataset_fingerprint":r["dataset"],
                "status":activity+"_PENDING" if activity and run_id in self.active else r["status"],
                "mode":r["mode"],"policy":POLICY,"notice":None if r["mode"]=="validate_existing" else NOTICE,
                "seq":len(events),"revision":len(s.get("history",[])),"assigned":len(r["result"]) if r["result"] is not None
                    and r["status"]!="RUNNING" else (events[-1]["assigned"] if events else 0),
                "total":len(self._problem(r["dataset"]).facts),"valid":r.get("valid",False),"complete":r.get("complete",False),
                "participation":result,"cases":[{"lineage":v["lineage"],"remaining":len(v["unassigned"]),
                    "failed_attempts":v["failed_attempts"],"legal_actions":v["legal_actions"]} for v in case_rows],
                "termination":r.get("termination"),"operations":s.get("operations",0),"inference_reservations":s.get("calls",0)}

    def events(self,principal,run_id,after=0):
        self._authorize(principal,{"operator","decision_maker","observer"})
        row=self._read(run_id)
        rows=(row["runtime"] or {}).get("events",[])
        if type(after) is not int or after<0 or after>len(rows):
            raise ValueError("invalid cursor")
        aliases={owner:f"O{i}" for i,owner in enumerate(sorted(self._problem(row["dataset"]).by_owner),1)}
        return {"events":[{k:v for k,v in e.items() if k not in {"actor","nonce"}}|
                 {"actor":aliases.get(e.get("actor"))} for e in rows[after:]],"seq":len(rows)}

    def _control(self,principal,run_id,expected_seq,reason):
        self._authorize(principal,{"operator","decision_maker"})
        with self.lock:
            if expected_seq!=self.snapshot(principal,run_id)["seq"] or run_id not in self.active:
                raise ValueError("stale or inactive run")
            self.controls[run_id]=reason
        return self.snapshot(principal,run_id)

    def pause(self,principal,run_id,*,expected_seq):
        return self._control(principal,run_id,expected_seq,"PAUSED")

    def cancel(self,principal,run_id,*,expected_seq):
        return self._control(principal,run_id,expected_seq,"CANCELLED")

    def stop(self,principal,run_id):
        return self.cancel(principal,run_id,expected_seq=self.snapshot(principal,run_id)["seq"])

    def resume(self,principal,run_id,*,expected_seq):
        if self.snapshot(principal,run_id)["seq"]!=expected_seq:
            raise ValueError("stale control")
        return self.execute(principal,run_id)

    def decision(self,principal,run_id,*,case_id,action,expected_seq):
        self._authorize(principal,{"decision_maker"})
        with self.lock:
            row=self._read(run_id)
            if (row["status"]!="HUMAN_HANDOFF" or run_id in self.active or
                expected_seq!=len(row["runtime"]["events"]) or case_id not in {c["lineage"] for c in row.get("cases",[])}):
                raise ValueError("stale human decision")
            if action not in {"DEFER","ABORT","RESUME"}:
                raise ValueError("unsupported human decision")
            if action in {"DEFER","ABORT"}:
                row["status"]="PAUSED" if action=="DEFER" else "CANCELLED"
            row.setdefault("human_actions",[]).append({"case":case_id,"seq":expected_seq,"action":action})
            self.checkpoints.write(row)
        return self.execute(principal,run_id) if action=="RESUME" else self.snapshot(principal,run_id)

    def export(self,principal,run_id):
        self._authorize(principal,{"operator","decision_maker"})
        r=self._read(run_id)
        if r["status"]=="RUNNING" or r["result"] is None:
            raise ValueError("no finished snapshot")
        p=self._problem(r["dataset"])
        schedule=assignments(r["result"])
        return export(p,Result(r.get("termination",r["status"]),schedule,check=validate_schedule(p,schedule)),r["mode"],run_id)

    def preference_preview(self,principal,run_id,text):
        self._authorize(principal,{"decision_maker"})
        with self.lock:
            r=self._read(run_id)
            if r["status"]!="DONE" or not r["valid"]:
                raise ValueError("preference requires validated completed run")
            p=self._problem(r["dataset"])
            board=Board(p,assignments(r["result"]))
            board.revision=len((r["runtime"] or {}).get("history",[]))
            if not isinstance(text,str) or not text or len(text)>400:
                return {"status":"CLARIFY","proposal":None,"decisions":[]}
            normal=text.casefold()
            if any(x in normal for x in INJECTION_PATTERNS+("ignoruj","odemkni","obejdi")):
                return {"status":"REJECTED_INJECTION","proposal":None,"decisions":[]}
            targets={g for g,group in p.entities["groups"].items() if any(
                re.search(r"(?<![\w:])"+re.escape(label.casefold())+r"(?![\w:])",normal) for label in (g,group.name))}
            if len(targets)!=1:
                return {"status":"CLARIFY","proposal":None,"decisions":[]}
            status,proposal,trace=preview_gap(text,run_id,board,self.router,self.models.get("PREFERENCE") or self.models.get("default"))
            if proposal and proposal.group not in targets:
                return {"status":"CLARIFY","proposal":None,"decisions":trace}
            if proposal:
                r["previews"][proposal.proposal]=asdict(proposal)
                self.checkpoints.write(r)
            return {"status":status,"proposal":asdict(proposal) if proposal else None,"decisions":trace}

    def preference_approve(self,principal,run_id,proposal_id,*,expected_seq):
        self._authorize(principal,{"decision_maker"})
        with self.lock:
            r=self._read(run_id)
            if (r["status"]!="DONE" or not r["valid"] or self.snapshot(principal,run_id)["seq"]!=expected_seq
                    or proposal_id not in r["previews"] or proposal_id in r["approvals"]):
                raise PermissionError("stale, duplicate or unissued preference")
            p=self._problem(r["dataset"])
            board=Board(p,assignments(r["result"]))
            board.revision=len((r["runtime"] or {}).get("history",[]))
            proposal=Preference(**r["previews"][proposal_id])
            child_id=sha256((run_id+proposal_id).encode()).hexdigest()[:32]
            try:
                existing=self._read(child_id)
            except FileNotFoundError:
                existing=None
            if existing is None:
                applied=apply_gap(proposal,approval_id=proposal_id,run_id=run_id,board=board,
                                  agents=self._agents(p),seen=set(r["approvals"]))
                target=applied.pop("board")
                child=r|{"run_id":child_id,"parent_run_id":run_id,"runtime":None,"previews":{},"approvals":[],
                        "preference_result":applied,"preference_history":target.history}
                self._finish(child,target.state,"DONE",None,p)
            r["approvals"].append(proposal_id)
            self.checkpoints.write(r)
            return self.snapshot(principal,child_id)
