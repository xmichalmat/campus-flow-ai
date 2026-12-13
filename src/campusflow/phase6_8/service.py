"""Versioned in-process facade for the single local hybrid product policy."""
from copy import deepcopy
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
from campusflow.phase6_4.planning import Board, fingerprint
from campusflow.phase6_4.service import Backend, VERSION as CHECKPOINT_ENVELOPE, export
from campusflow.phase6_4.solver import Result, solve
from campusflow.phase6_5.policy import PURPOSE

from .casework import CaseWork, CaseWorkError, authorization, case_pending, case_rows, exhausted_handoff
from .engine import POLICY, Config, assignments, digest
from .panel import run_panel
from .interactive import InteractiveRuntime
from .quality import participation, quality
from .semantics import INJECTION_PATTERNS, Preference, apply_gap, preview_gap

VERSION="campusflow-ui/1.1-local-hybrid"
LEGACY_READ_SOURCES={"a65dff27d153edb4cb75db3c062273cc61df21ff1ccf9dba81e69f30dda8cfd3",
                     "5fcbc0e20ba2f5ea339bc3abdd45e0cd2a7130ef2dc11e9f36ed29026ba9bd9a",
                     "2b650c32dde294c83c7301423ca62e4f4fcbb812007d371ea135de21a32cf8f3"}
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
                "preferences":["MINIMIZE_GROUP_GAP"],"human_actions":["DEFER","ABORT","RESUME","DIAGNOSE","ADVISE",
                    "START_NEW_ROUND","CONTINUE_ROUND","APPLY_CANDIDATE","EXCLUDE_FOR_MANUAL_WORK"],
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
        if (row.get("facade")!=VERSION or row.get("policy")!=POLICY or row.get("source") not in LEGACY_READ_SOURCES | {self.source}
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

    def _runtime_for(self, row, p, *, write, stop):
        deferred=tuple(row.get("deferred_events",()))
        initial=assignments(row["initial_assignments"]) if row.get("initial_assignments") is not None else None
        return InteractiveRuntime(p,self._agents(p),peer_preferences=self.peer_preferences.get(row["dataset"]),
            config=Config(**row["config"]),mode=row["mode"],router=self.router,run_id=row["run_id"],
            models=self.models,checkpoint=row["runtime"],write=write,stop=stop,
            excluded_events=deferred,initial_assignments=initial)

    @staticmethod
    def _retained_validation(p, schedule, deferred_events):
        deferred_set=set(deferred_events)
        checked=validate_schedule(p,schedule,partial=True)
        missing_active=sorted(set(checked.missing)-deferred_set)
        return {
            "valid":(not checked.violations) and (not missing_active),
            "complete_in_adjusted_scope":not missing_active,
            "hard_violations":[{"rule":v.rule,"events":list(v.events),"detail":v.detail} for v in checked.violations],
            "missing_active_events":missing_active,
            "deferred_events":sorted(deferred_set),
            "original_total":len(p.facts),
            "adjusted_total":len(p.facts)-len(deferred_set),
            "assigned":len(schedule),
        }

    def _execute_run(self,principal,run_id):
        with self.lock:
            r=self._read(run_id)
            if r["source"]!=self.source:
                raise ValueError("execution of legacy checkpoint requires its original application version")
            if run_id in self.active or r["status"] not in {"READY","RUNNING","PAUSED","HUMAN_HANDOFF"}:
                raise ValueError("run not executable")
            if exhausted_handoff(r):
                raise CaseWorkError("RECOVERY_ROUND_AUTHORIZATION_REQUIRED")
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
            runtime=self._runtime_for(r,p,write=persist,stop=lambda:self.controls.get(run_id))
            f=runtime.run()
            deferred=tuple(r.get("deferred_events",()))
            if deferred:
                schedule=runtime.board.state
                rv=self._retained_validation(p,schedule,deferred)
                reason=self.controls.get(run_id) or ("SCOPED_REVIEW" if rv["valid"] else "HUMAN_HANDOFF")
                if r.get("scope_review"):
                    r["scope_review"]=r["scope_review"]|{
                        "assigned":len(schedule),"remaining_active":rv["missing_active_events"],
                        "active_valid":rv["valid"],"active_complete":rv["complete_in_adjusted_scope"],
                        "original_complete":False,"retained_validation":rv,
                    }
                r["cases"]=[] if rv["valid"] else f["cases"]
                r["termination"]="SCOPED_COMPLETE" if rv["valid"] else f["status"]
            else:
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

    def case_work(self, principal, run_id, case_id, request):
        self._authorize(principal,{"decision_maker"})
        with self._execution_lock(run_id):
            return self._case_work(principal,run_id,case_id,request)

    def _case_work(self, principal, run_id, case_id, request):
        with self.lock:
            row = self._read(run_id)
            if row["source"]!=self.source:
                raise CaseWorkError("LEGACY_CHECKPOINT_READ_ONLY")
            if (not case_pending(row) or run_id in self.active or
                    case_id not in {c["lineage"] for c in row.get("cases",[])}):
                raise CaseWorkError("CASE_NOT_PENDING")
            p = self._problem(row["dataset"])
            state = row["runtime"]
            base_initial = assignments(row["initial_assignments"]) if row.get("initial_assignments") is not None else tuple(p.locks.values())
            board_hash = state["history"][-1]["hash"] if state["history"] else fingerprint(base_initial)
            if (request.expected_seq, request.expected_revision, request.board_hash)!=(len(state["events"]),len(state["history"]),board_hash):
                raise CaseWorkError("STALE_CASE_EVIDENCE")
            self.active.add(run_id)
            self.controls.pop(run_id,None)
        try:
            # Keep the on-disk main run at HUMAN_HANDOFF while this single worker
            # performs bounded case work. Every reservation is separately signed.
            row["case_work"]={"action":request.action,"request_id":request.request_id}
            self.checkpoints.write(row)
            def persist(value):
                row["runtime"]=value
                self.checkpoints.write(row)
            runtime=self._runtime_for(row,p,write=persist,stop=lambda:self.controls.get(run_id))
            work=CaseWork(runtime,case_id)
            reason_code=getattr(request,"reason_code",None)
            if request.action=="EXCLUDE_FOR_MANUAL_WORK" and not reason_code:
                reason_code="HUMAN_DEFER_UNRESOLVED_EVENT"
            receipt=authorization(principal,request_id=request.request_id,case_id=case_id,seq=request.expected_seq,
                revision=request.expected_revision,board_hash=board_hash,action=request.action,reference=request.reference_id,
                reason=request.reason,reason_code=reason_code)
            if request.action=="DIAGNOSE":
                packet=work.diagnose()
                answer={"status":packet["status"],"packet_id":packet["packet_id"]}
            elif request.action=="ADVISE":
                panel=run_panel(work)
                answer={"status":panel["status"],"packet_id":panel["packet_id"]}
            elif request.action in {"START_NEW_ROUND","CONTINUE_ROUND"}:
                answer=work.round(request.reference_id,receipt,continuation=request.action=="CONTINUE_ROUND")
            elif request.action=="APPLY_CANDIDATE":
                row.setdefault("case_authorizations",[]).append(receipt)
                answer=work.apply(request.reference_id)
            else:
                scoped,retained=work.approve_exclusion(request.reference_id,request.event_ids)
                child_id=self.scope_child_id(run_id,request.request_id,principal.actor)
                prior_deferred=tuple(row.get("deferred_events",()))
                cumulative_deferred=tuple(sorted(set(prior_deferred)|set(scoped["events"])))
                prior_history=list((row.get("scope_review") or {}).get("deferral_history",[]))
                root_run_id=row.get("root_run_id") or run_id
                step_record={"step":len(prior_history)+1,"parent_run_id":run_id,"source_board_hash":board_hash,
                             "source_revision":request.expected_revision,"section":scoped["section"],"name":scoped["name"],
                             "events":list(scoped["events"]),"assigned_events":list(scoped["assigned_events"]),
                             "reason_code":receipt["reason_code"],"reason":receipt["reason"],
                             "authorization":receipt,"offer":scoped["offer"],"approvals":scoped["approvals"]}
                deferral_history=[*prior_history,step_record]
                scoped_fingerprint=digest([row["dataset"],board_hash,list(cumulative_deferred)])
                retained_list=[a.model_dump() for a in retained]
                remaining_active=scoped["remaining_active"]
                child=deepcopy(row)
                child.update(run_id=child_id,parent_run_id=run_id,root_run_id=root_run_id,
                             deferred_events=list(cumulative_deferred),initial_assignments=retained_list,
                             cases=[],previews={},approvals=[],scope_children=[],case_work=None)
                if remaining_active:
                    # Continue legitimate scheduling on remaining active events from preserved valid assignments,
                    # carrying cumulative parent budgets (no budget reset loophole).
                    child["runtime"]=None
                    child["status"]="RUNNING"
                    child["termination"]="SCOPED_CONTINUATION"
                    self.checkpoints.write(child)
                    def persist_child(value):
                        child["runtime"]=value
                        self.checkpoints.write(child)
                    child_runtime=InteractiveRuntime(p,self._agents(p),peer_preferences=self.peer_preferences.get(row["dataset"]),
                        config=Config(**row["config"]),mode=row["mode"],router=self.router,run_id=child_id,models=self.models,
                        write=persist_child,stop=lambda:self.controls.get(run_id) or self.controls.get(child_id),
                        excluded_events=cumulative_deferred,initial_assignments=retained,
                        initial_operations=runtime.s["operations"],initial_calls=runtime.s["calls"],
                        initial_elapsed=runtime.s["elapsed"])
                    child_runtime.event("SCOPED_CONTINUATION_START",source="HUMAN",lineage=case_id,status="RUNNING",
                                        parent_run_id=run_id,deferred_count=len(cumulative_deferred),
                                        remaining_active=len(remaining_active))
                    child_runtime.save()
                    cont=child_runtime.run()
                    final_schedule=child_runtime.board.state
                    rv=self._retained_validation(p,final_schedule,cumulative_deferred)
                    child_status=self.controls.get(run_id) or self.controls.get(child_id) or (
                        "SCOPED_REVIEW" if rv["valid"] else "HUMAN_HANDOFF")
                    newly_scheduled=max(0,len(final_schedule)-len(retained))
                    proof=scoped|{
                        "events":list(cumulative_deferred),"step_events":list(scoped["events"]),
                        "deferral_history":deferral_history,"authorization":receipt,
                        "scope_fingerprint":scoped_fingerprint,"dataset_fingerprint":row["dataset"],
                        "parent_run_id":run_id,"root_run_id":root_run_id,
                        "disposition":"DEFERRED_FOR_MANUAL_SCHEDULING","original_complete":False,
                        "original_total":len(p.facts),"active_total":len(p.facts)-len(cumulative_deferred),
                        "assigned":len(final_schedule),"remaining_active":rv["missing_active_events"],
                        "required_manual":len(cumulative_deferred),"active_valid":rv["valid"],
                        "active_complete":rv["complete_in_adjusted_scope"],"continued_scheduling":True,
                        "newly_scheduled_after_deferral":newly_scheduled,"retained_validation":rv,
                    }
                    child["scope_review"]=proof
                    child["cases"]=[] if rv["valid"] else case_rows(child_runtime)
                    child["termination"]="SCOPED_COMPLETE" if rv["valid"] else cont["status"]
                    self._finish(child,final_schedule,child_status,participation(child_runtime,cont),p)
                else:
                    rv=self._retained_validation(p,retained,cumulative_deferred)
                    proof=scoped|{
                        "events":list(cumulative_deferred),"step_events":list(scoped["events"]),
                        "deferral_history":deferral_history,"authorization":receipt,
                        "scope_fingerprint":scoped_fingerprint,"dataset_fingerprint":row["dataset"],
                        "parent_run_id":run_id,"root_run_id":root_run_id,
                        "disposition":"DEFERRED_FOR_MANUAL_SCHEDULING","original_complete":False,
                        "original_total":len(p.facts),"active_total":len(p.facts)-len(cumulative_deferred),
                        "assigned":len(retained),"remaining_active":[],"required_manual":len(cumulative_deferred),
                        "active_valid":rv["valid"],"active_complete":True,"continued_scheduling":False,
                        "newly_scheduled_after_deferral":0,"retained_validation":rv,
                    }
                    child["scope_review"]=proof
                    child["termination"]="SCOPED_REVIEW"
                    self._finish(child,retained,"SCOPED_REVIEW",row.get("participation"),p)
                    child_status="SCOPED_REVIEW"
                row.setdefault("scope_children",[]).append({"run_id":child_id,"receipt":receipt,
                    "scope":proof["scope_fingerprint"],"child_status":child_status})
                runtime.event("MANUAL_SCOPE_DEFERRED",source="HUMAN",lineage=case_id,status=child_status,
                              request_id=request.request_id,scope_size=len(scoped["events"]),child_run_id=child_id)
                runtime.save()
                answer={"status":child_status,"child_run_id":child_id,
                        "continued_scheduling":proof["continued_scheduling"],
                        "newly_scheduled_after_deferral":proof["newly_scheduled_after_deferral"],
                        "active_valid":proof["active_valid"],"remaining_active":len(proof["remaining_active"])}
            row["cases"]=case_rows(runtime)
            row["case_work"]=None
            deferred=tuple(row.get("deferred_events",()))
            if deferred:
                rv=self._retained_validation(p,runtime.board.state,deferred)
                state="SCOPED_REVIEW" if rv["valid"] else "HUMAN_HANDOFF"
                if row.get("scope_review"):
                    row["scope_review"]=row["scope_review"]|{
                        "assigned":len(runtime.board.state),"remaining_active":rv["missing_active_events"],
                        "active_valid":rv["valid"],"active_complete":rv["complete_in_adjusted_scope"],
                        "original_complete":False,"retained_validation":rv,
                    }
                row["termination"]="SCOPED_COMPLETE" if rv["valid"] else row.get("termination")
                if rv["valid"]:
                    row["cases"]=[]
                self._finish(row,runtime.board.state,state,participation(runtime,{"valid":False,"cases":row["cases"]}),p)
            else:
                final=validate_schedule(p,runtime.board.state)
                state="DONE" if final.valid else "HUMAN_HANDOFF"
                row["termination"]="FEASIBLE" if final.valid else row.get("termination")
                self._finish(row,runtime.board.state,state,participation(runtime,{"valid":final.valid,"cases":row["cases"]}),p)
            return answer | {"cancelled":bool(runtime.stop()),"run_status":state}
        except CaseWorkError:
            row["case_work"]=None
            self.checkpoints.write(row)
            raise
        finally:
            with self.lock:
                self.active.discard(run_id)
                self.controls.pop(run_id,None)

    @staticmethod
    def scope_child_id(run_id, request_id, actor):
        return digest(["manual-review", run_id, actor, request_id])[:32]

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
            if row["source"]!=self.source:
                raise CaseWorkError("LEGACY_CHECKPOINT_READ_ONLY")
            if action not in {"DEFER","ABORT","RESUME"}:
                raise ValueError("unsupported human decision")
            if action=="RESUME" and exhausted_handoff(row):
                raise CaseWorkError("RECOVERY_ROUND_AUTHORIZATION_REQUIRED")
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
