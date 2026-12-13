"""In-process UI adapter with authenticated checkpoint handoff and explicit child runs."""
from collections import deque
from copy import deepcopy
from dataclasses import asdict,dataclass,field
from datetime import datetime,timezone
from hashlib import sha256
import hmac
import json
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from threading import Event,RLock
import time
from uuid import uuid4

from .checker import validate_schedule
from .domain import Assignment,FORMAT
from .importer import load,validate
from .planning import coordinate,measure,schedule_bytes
from .solver import Options,solve

VERSION="campusflow-ui/1.0"
READY={"WAITING_FOR_HUMAN","FINISHED","STOPPED"}


@dataclass(frozen=True)
class Principal:
    """Trusted adapter identity. Network adapters must authenticate before mapping roles."""
    actor:str
    role:str


@dataclass
class Run:
    id:str
    fingerprint:str
    mode:str
    parent:str|None=None
    state:str="RUNNING"
    revision:int=0
    seq:int=0
    events:deque=field(default_factory=lambda:deque(maxlen=256))
    cancelled:Event=field(default_factory=Event)
    result:object=None
    dossier:dict|None=None
    receipts:dict=field(default_factory=dict)
    failures:int=0
    compute_seconds:float=0.
    started_at:float=field(default_factory=time.monotonic)
    settings:dict=field(default_factory=dict)


def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()


class Checkpoints:
    def __init__(self,directory,key):
        if not isinstance(key,bytes) or len(key)<32:
            raise ValueError("private checkpoint signing key required")
        self.directory=Path(directory)
        self.directory.mkdir(mode=0o700,exist_ok=True)
        status=self.directory.lstat()
        if not stat.S_ISDIR(status.st_mode) or status.st_uid!=os.getuid() or status.st_mode&0o077:
            raise ValueError("checkpoint directory must be private")
        self.key=key

    def write(self,record):
        raw=encode(record)
        signed={"body":record,"mac":hmac.digest(self.key,raw,"sha256").hex()}
        with NamedTemporaryFile(dir=self.directory,delete=False) as stream:
            tmp=Path(stream.name)
            try:
                stream.write(encode(signed))
                stream.flush()
                os.fsync(stream.fileno())
                os.replace(tmp,self.directory/(record["run_id"]+".json"))
                fd=os.open(self.directory,os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            finally:
                tmp.unlink(missing_ok=True)

    def read(self,run_id):
        if len(run_id)!=32 or any(ch not in "0123456789abcdef" for ch in run_id):
            raise ValueError("invalid run ID")
        fd=os.open(self.directory/(run_id+".json"),os.O_RDONLY|os.O_NOFOLLOW)
        with os.fdopen(fd,"rb") as stream:
            data=stream.read(16_000_001)
        if len(data)>16_000_000:
            raise ValueError("checkpoint too large")
        try:
            signed=json.loads(data)
            body=signed["body"]
            if not hmac.compare_digest(signed["mac"],hmac.digest(self.key,encode(body),"sha256").hex()):
                raise ValueError("checkpoint integrity failure")
            if body["version"]!=VERSION or body["run_id"]!=run_id:
                raise ValueError("checkpoint version or ID mismatch")
            return body
        except (KeyError,TypeError,json.JSONDecodeError) as error:
            raise ValueError("invalid checkpoint envelope") from error


class Backend:
    def __init__(self,checkpoints,*,consent_policies=None,allow_synthetic_consent=False):
        self.checkpoints=checkpoints
        self.consent_policies={key:dict(policies) for key,policies in (consent_policies or {}).items()}
        self.allow_synthetic_consent=allow_synthetic_consent
        self.datasets={}
        self.runs={}
        self.lock=RLock()

    @staticmethod
    def capabilities():
        return {"version":VERSION,"modes":["fresh","replan","validate_existing"],"engines":["central","deterministic"],
                "stop":True,"pause":False,"automatic_resume":False,"explicit_child_run":True,
                "transport":"in-process","prepared_start":True,"deterministic_requires_consent_policy":True,
                "student_details":False,"protected_release":False,"live_llm":False}

    def import_dataset(self,principal,package):
        self._authorize(principal,{"operator","decision_maker"})
        report=validate(package)
        if report.snapshot:
            with self.lock:
                self.datasets[report.snapshot.fingerprint]=report.snapshot
        return report.as_dict()

    def dataset(self,principal,fingerprint):
        self._authorize(principal,{"operator","decision_maker","observer"})
        p=self._problem(fingerprint)
        m=p.snapshot.manifest
        return {"dataset_id":m.dataset_id,"revision":m.revision,"name":m.name,"academic_period":m.academic_period,
                "data_kind":m.data_kind,"input_manifest_sha256":fingerprint,"days":p.days,
                "periods":[x.model_dump() for x in p.chronology],"counts":{k:len(v) for k,v in p.entities.items()},
                "existing":None if p.existing is None else {"assigned":len(p.existing),"locked":len(p.locks),
                                                            "unassigned":len(p.facts)-len(p.existing)}}

    def start(self,principal,fingerprint,mode,*,engine="central",options=Options()):
        run_id=self.prepare(principal,fingerprint,mode,engine=engine,options=options)
        self.execute(principal,run_id)
        return run_id

    def prepare(self,principal,fingerprint,mode,*,engine="central",options=Options()):
        self._authorize(principal,{"operator","decision_maker"})
        if engine not in ("central","deterministic") or mode not in ("fresh","replan","validate_existing"):
            raise ValueError("unsupported configuration")
        with self.lock:
            if fingerprint not in self.datasets:
                raise ValueError("unknown dataset")
            run=Run(uuid4().hex,fingerprint,mode,state="READY_TO_RUN")
            run.settings={"engine":engine,"options":asdict(options)}
            self.runs[run.id]=run
            self._event(run,"RUN_PREPARED",{"engine":engine})
        return run.id

    def execute(self,principal,run_id):
        self._authorize(principal,{"operator","decision_maker"})
        with self.lock:
            run=self.runs[run_id]
            if run.state!="READY_TO_RUN":
                raise ValueError("run has already started or stopped")
            run.state="RUNNING"
        return self._execute(run,self._problem(run.fingerprint),run.settings["engine"],Options(**run.settings["options"]))

    def _execute(self,run,p,engine,options,*,initial=None):
        if engine not in ("central","deterministic"):
            raise ValueError("unsupported planner")
        start_basis="VERIFIED_CHECKPOINT_ASSIGNMENTS" if initial is not None else "CATALOG"
        run.settings={"engine":engine,"options":asdict(options),"start_basis":start_basis}
        with self.lock:
            self.runs[run.id]=run
            self._event(run,"RUN_STARTED",{"engine":engine,"start_basis":start_basis,"start_assigned":len(initial or ())})
        start=time.monotonic()
        result=(solve(p,mode=run.mode,options=options,cancelled=run.cancelled.is_set)
                if engine=="central" or run.mode=="validate_existing" else
                coordinate(p,mode=run.mode,options=options,cancelled=run.cancelled.is_set,
                           initial=initial,agents=self.consent_policies.get(run.fingerprint),
                           allow_synthetic_consent=self.allow_synthetic_consent)[0])
        with self.lock:
            run.result=result
            run.compute_seconds=time.monotonic()-start
            for commit in result.metrics.get("revisions",[]):
                run.revision=commit["revision"]
                self._event(run,"BOARD_COMMITTED",{"offer_id":commit["offer"],"event_ids":commit["changed"]})
            run.state="STOPPED" if run.cancelled.is_set() else "FINISHED"
            if not result.valid and result.status in ("LOCAL_STAGNATION","OPERATION_LIMIT","WALL_LIMIT","RESOURCE_LIMIT",
                                                       "MODEL_BUILD_LIMIT","UNKNOWN"):
                run.state="WAITING_FOR_HUMAN"
                reason=result.status
                case=sha256(encode([run.fingerprint,run.mode,"await_alternative"])).hexdigest()[:20]
                run.dossier={"case_id":case,"reason":reason,"attempt_failures":run.failures,"allowed":["REQUEST_ALTERNATIVE","DEFER"],
                             "native_calls":result.metrics.get("native_calls",0),"policy":"explicit child budget"}
            self._event(run,"RUN_BOUNDARY",{"status":result.status,"valid":result.valid,"state":run.state})
            self._checkpoint(run)
        return run.id

    def stop(self,principal,run_id):
        self._authorize(principal,{"operator","decision_maker"})
        with self.lock:
            run=self.runs[run_id]
            if run.state=="RUNNING" and not run.cancelled.is_set():
                run.cancelled.set()
                self._event(run,"STOP_REQUESTED",{})
            elif run.state=="READY_TO_RUN":
                run.cancelled.set()
                run.state="STOPPED"
                self._event(run,"RUN_STOPPED",{})
            return self._view(run)

    def snapshot(self,principal,run_id):
        self._authorize(principal,{"operator","decision_maker","observer"})
        with self.lock:
            return self._view(self.runs[run_id])

    def events(self,principal,run_id,after=0):
        self._authorize(principal,{"operator","decision_maker","observer"})
        with self.lock:
            r=self.runs[run_id]
            if type(after) is not int or after<0 or after>r.seq:
                raise ValueError("invalid event cursor")
            earliest=r.events[0]["seq"] if r.events else r.seq+1
            return {"snapshot_required":after+1<earliest,"seq":r.seq,"events":deepcopy([x for x in r.events if x["seq"]>after])}

    def decision(self,principal,run_id,*,request_id,expected_revision,case_id,action,options=None):
        self._authorize(principal,{"decision_maker"})
        if not isinstance(request_id,str) or not 1<=len(request_id)<=128 or action not in ("REQUEST_ALTERNATIVE","DEFER"):
            raise ValueError("invalid feedback")
        if action=="DEFER" and options is not None:
            raise ValueError("defer does not authorize a new budget")
        if action=="REQUEST_ALTERNATIVE" and not isinstance(options,Options):
            raise ValueError("new authorized child budget required")
        with self.lock:
            saved=self.checkpoints.read(run_id)
            signature=sha256(encode([principal.actor,expected_revision,case_id,action,asdict(options) if options else None])).hexdigest()
            if request_id in saved["receipts"]:
                receipt=saved["receipts"][request_id]
                if receipt["signature"]!=signature:
                    raise ValueError("idempotency mismatch")
                return dict(receipt["result"])
            if saved["revision"]!=expected_revision or saved["state"]!="WAITING_FOR_HUMAN" or saved["dossier"]["case_id"]!=case_id:
                raise ValueError("stale run, revision or case")
            p=self._problem(saved["dataset"])
            prior=tuple(Assignment.model_validate(a) for a in saved["assignments"])
            if validate_schedule(p,prior).valid != saved["last_valid"]:
                raise ValueError("checkpoint result mismatch")
            engine=saved["settings"]["engine"]
            preserve=(bool(prior) and engine=="deterministic" and saved["mode"]=="replan"
                      and not validate_schedule(p,prior,partial=True).violations)
            child=Run(uuid4().hex,saved["dataset"],saved["mode"],parent=run_id,failures=saved["attempt_failures"]) if options else None
            start_basis=("VERIFIED_CHECKPOINT_ASSIGNMENTS" if preserve else "CATALOG") if child else None
            receipt={"action":action,"run_id":run_id,"case_id":case_id,"child_run_id":child.id if child else None,
                     "start_basis":start_basis}
            saved["receipts"][request_id]={"signature":signature,"result":receipt}
            self.checkpoints.write(saved)
            if r:=self.runs.get(run_id):
                r.receipts=dict(saved["receipts"])
        if child:
            # Explicit new service run. No pending offers, grants or consent tickets survive.
            self._execute(child,p,engine,options,initial=prior if preserve else None)
        return receipt

    def export(self,principal,run_id):
        self._authorize(principal,{"operator","decision_maker","observer"})
        with self.lock:
            r=self.runs[run_id]
            if r.state not in READY or r.result is None:
                raise ValueError("result unavailable")
            return export(self._problem(r.fingerprint),r.result,r.mode,run_id)

    def _checkpoint(self,r):
        self.checkpoints.write({"version":VERSION,"run_id":r.id,"dataset":r.fingerprint,"mode":r.mode,"state":r.state,
            "revision":r.revision,"seq":r.seq,"parent":r.parent,"settings":r.settings,"dossier":r.dossier,
            "assignments":[a.model_dump() for a in r.result.assignments],"last_valid":r.result.valid,
            "attempt_failures":r.failures,"compute_seconds":r.compute_seconds,"receipts":r.receipts,
            "pending_grants":[],"pending_consents":[],"automatic_resume":False})

    def _event(self,r,kind,payload):
        r.seq+=1
        r.events.append({"schema_version":"ui-events/1.0","run_id":r.id,"dataset":r.fingerprint,"seq":r.seq,
            "timestamp":datetime.now(timezone.utc).isoformat(),"type":kind,"board_revision":r.revision,
            "actor_id":"runtime","decision_source":"DETERMINISTIC","correlation_id":r.id,"payload":payload})

    def _problem(self,key):
        with self.lock:
            return load(self.datasets[key])

    @staticmethod
    def _authorize(principal,roles):
        if not isinstance(principal,Principal) or not principal.actor or principal.role not in roles:
            raise PermissionError("operation denied")

    @staticmethod
    def _view(r):
        return {"run_id":r.id,"dataset":r.fingerprint,"parent_run_id":r.parent,"state":r.state,"seq":r.seq,
                "board_revision":r.revision,"dossier":deepcopy(r.dossier),
                "elapsed_seconds":r.compute_seconds if r.result is not None else time.monotonic()-r.started_at,
                "assigned":len(r.result.assignments) if r.result else 0,"valid":bool(r.result and r.result.valid),
                "solver_status":r.result.status if r.result else None}


def export(problem,result,mode,run_id):
    check=validate_schedule(problem,result.assignments)
    validation={"complete":check.complete,"valid":check.valid,"missing":list(check.missing),
                "violations":[asdict(v) for v in check.violations]}
    payload={"validation-report.json":encode(validation)}
    if mode=="validate_existing":
        return payload
    schedule=schedule_bytes(result.assignments)
    m=problem.snapshot.manifest
    summary={"format_version":FORMAT,"dataset_id":m.dataset_id,"dataset_revision":m.revision,
             "input_manifest_sha256":problem.snapshot.fingerprint,"mode":mode,"run_id":run_id,"solver_status":result.status,
             "complete":check.complete,"hard_violation_count":len(check.violations),
             "schedule_sha256":sha256(schedule).hexdigest(),"valid":check.valid}
    if check.valid:
        quality=measure(problem,result.assignments)
        quality.pop("individual")
        payload["quality-report.json"]=encode(quality)
    return {**payload,"schedule.json":schedule,"result_manifest.json":encode(summary)}
