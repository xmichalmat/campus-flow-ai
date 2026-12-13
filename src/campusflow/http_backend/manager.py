"""One scheduling worker, immutable dataset registry, and signed read projections."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile
from threading import RLock
from time import monotonic
from uuid import uuid4
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

import httpx

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import ADAPTERS, Assignment
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.planning import fingerprint
from campusflow.phase6_4.service import Checkpoints, Principal, export
from campusflow.phase6_4.solver import Result
from campusflow.phase6_5.policy import PURPOSE, HostPolicy
from campusflow.phase6_6.transport import CampaignLedger, ModelSpec, Phase66Router
from campusflow.phase6_8.casework import CaseWorkError, case_pending, exhausted_handoff, members_for, rounds_for, same_board, visible_packet
from campusflow.phase6_8.engine import POLICY, Config
from campusflow.phase6_8.service import HybridBackend, NOTICE

from .bulk_archive import pdf_only_zip, supplementary_only_zip
from .settings import ROLES as MODEL_ROLES, Settings
from .contracts import SimulationReceipt
from .simulation_grants import SimulationGrants, candidate
from .statistics import compute_constraint_statistics
from .storage import Journal, fsync_directory, private_directory, private_read

ROOT = Path(__file__).resolve().parents[3]
MAX_UPLOAD = 16 * 1024 * 1024
TERMINAL = {"DONE", "CANCELLED", "SCOPED_REVIEW", "VALIDATED_EXISTING", "EXISTING_SCHEDULE_REQUIRED"}
LIFECYCLE = {"READY":"READY", "RUNNING":"RUNNING", "PAUSED_PENDING":"PAUSING", "CANCELLED_PENDING":"STOPPING",
             "PAUSED":"PAUSED", "CANCELLED":"STOPPED", "HUMAN_HANDOFF":"WAITING_FOR_HUMAN", "DONE":"FINISHED",
             "VALIDATED_EXISTING":"FINISHED", "EXISTING_SCHEDULE_REQUIRED":"FAILED",
             "INTERRUPTED":"INTERRUPTED", "SCOPED_REVIEW":"FINISHED", "FAILED":"FAILED"}


class APIError(Exception):
    def __init__(self, status, code, issues=None):
        self.status, self.code, self.issues = status, code, issues


def stable(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",",":")).encode()).hexdigest()


def validated_grants():
    """Import only already-authorized Phase 6.5 fingerprints, anchored to their frozen source."""
    receipt = json.loads(private_read(ROOT/".local/phase65/host-authorization.json"))
    plan = json.loads((ROOT/"report-evidence-phase6.5/experiment-registration.json").read_bytes())
    original = sha256((ROOT/"experimental/phase6.5/dataset.zip").read_bytes()).hexdigest()
    if (receipt.get("purpose") != PURPOSE or receipt.get("local_only") is not True
            or receipt.get("source_zip_sha256") != original or plan["source_zip_sha256"] != original):
        raise PermissionError("Existing MENDELU receipt does not match frozen local input")
    return set(receipt["fingerprints"]) & {plan["catalogs"][key]["fingerprint"] for key in ("C01","C02","C04")}


class Inventory:
    """The provider template and discovery both use loopback Ollama on port 11434."""
    def __init__(self):
        self.lock = RLock()
        self.expiry = 0.0
        self.cached = {}

    def __call__(self):
        with self.lock:
            if monotonic() >= self.expiry:
                try:
                    with httpx.Client(timeout=1.5, trust_env=False, follow_redirects=False) as client:
                        r = client.get("http://127.0.0.1:11434/api/tags")
                        r.raise_for_status()
                        self.cached = {m["name"]:m["digest"] for m in r.json()["models"] if isinstance(m.get("digest"),str) and not m.get("remote_host")
                                       and not m["name"].lower().endswith(":cloud")}
                except (httpx.HTTPError, ValueError, KeyError, TypeError):
                    self.cached = {}
                self.expiry = monotonic()+2
            return dict(self.cached)


class Manager:
    def __init__(self, state, *, model_assignments, private_grants=(), inventory=None, router=None, peer_preferences=None):
        self.state = private_directory(state)
        self.directory = private_directory(self.state/"datasets")
        key = private_read(self.state/"checkpoint.key")
        self.checkpoints = Checkpoints(self.state/"checkpoints", key)
        self.journal = Journal(state)
        try:
            self.settings = Settings(self.state, model_assignments, journal=self.journal, key=key)
        except BaseException:
            self.journal.close()
            raise
        self.simulation_grants = SimulationGrants(self.journal, key)
        self.lock = RLock()
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="campusflow-local")
        self.busy = None
        self.preparation_inference = False
        self.active_control = {}
        self.closing = False
        self.inventory = inventory or Inventory()
        self.injected_router = router is not None
        self.grants = frozenset(private_grants)
        # The injectable router is a code-only seam for documented scripted tests.
        self.router = router or Phase66Router(CampaignLedger(max_local_calls=2000,max_external_calls=0,
            max_tokens_per_provider=2_000_000,log_path=self.state/"provider-ledger.jsonl"),
            installed_ollama=set(),warm_local=True,experiment_label="http-backend",use_installed_local_models=True)
        self.problems={}
        peer_slots={fp:{event:tuple(slot) for event,slot in entries.items()}
                    for fp,entries in (peer_preferences or {}).items()}
        self.facade = HybridBackend(self.checkpoints,local_policies={},models={},router=self.router,
                                    peer_preferences=peer_slots)
        self.invalid_datasets = 0
        try:
            self.reload()
            self.recover()
        except BaseException:
            self.pool.shutdown()
            self.journal.close()
            raise

    def close(self):
        with self.lock:
            self.closing = True
            with self.facade.lock:
                for run in self.facade.active:
                    self.facade.controls[run] = "PAUSED"
        self.pool.shutdown(wait=True, cancel_futures=False)
        self.journal.close()

    def reload(self):
        for path in sorted(self.directory.iterdir()):
            if path.name.startswith(".stage-"):
                continue
            if len(path.name) != 64 or not path.is_dir() or path.is_symlink():
                self.invalid_datasets += 1
                continue
            try:
                private_directory(path)
                snapshot = validate(path,seconds=15,diagnose=False).snapshot
                if snapshot is None or snapshot.fingerprint != path.name:
                    raise ValueError("stored snapshot identity mismatch")
                self.register(snapshot)
            except (OSError,ValueError):
                self.invalid_datasets += 1

    def register(self,snapshot):
        p=load(snapshot,seconds=15)
        peer=self.facade.peer_preferences.get(snapshot.fingerprint,{})
        if any(e not in p.facts or (e in p.locks) or tuple(slot) not in p.slots for e,slot in peer.items()):
            raise ValueError("Invalid host-approved peer preference")
        with self.facade.lock:
            self.facade.datasets[snapshot.fingerprint] = snapshot
            self.problems[snapshot.fingerprint] = p
            self.local_allowed(snapshot)

    def local_allowed(self, snapshot):
        fingerprint = snapshot.fingerprint
        kind = snapshot.manifest.data_kind
        allowed = kind == "synthetic" or fingerprint in self.grants
        if not allowed and kind == "hybrid":
            allowed = self.simulation_grants.read(candidate(snapshot))[0] == "AUTHORIZED"
        with self.facade.lock:
            if allowed:
                self.facade.local_policies[fingerprint] = HostPolicy(fingerprint, PURPOSE, kind)
            else:
                self.facade.local_policies.pop(fingerprint, None)
        return allowed

    def import_status(self, import_id):
        with self.lock:
            data = self.journal.get_import(import_id)
            if data is None:
                raise APIError(404, "IMPORT_NOT_FOUND")
            fingerprint = data["fingerprint"]
            snapshot = self.facade.datasets.get(fingerprint)
            data["local_simulation_allowed"] = bool(snapshot and self.local_allowed(snapshot))
            if snapshot and snapshot.manifest.data_kind == "hybrid":
                expected = candidate(snapshot)
                status, claims = self.simulation_grants.read(expected)
                if status in {"EXPIRED", "REVOKED"} and claims["import_id"] != import_id and data.get("candidate"):
                    status, claims = self.simulation_grants.read(expected, import_id=import_id)
                data.update(candidate=expected, authorization_status=status,
                    simulation_receipt={key: claims[key] for key in SimulationReceipt.model_fields} if claims else None)
            return data

    def change_simulation_grant(self, principal, import_id, request, *, revoke=False):
        if principal.role != "decision_maker":
            raise APIError(403, "ROLE_FORBIDDEN")
        with self.lock:
            stored = self.journal.get_import(import_id)
            expected = stored.get("candidate") if stored else None
            if (not expected or stored["import_status"] != "ACCEPTED"
                    or expected["fingerprint"] != request.fingerprint):
                raise APIError(409, "SIMULATION_CANDIDATE_MISMATCH")
            if revoke:
                status, claims = self.simulation_grants.read(expected, import_id=import_id)
                current = self.simulation_grants.read(expected)[1]
                if claims is None or claims["grant_id"] != request.grant_id or current != claims:
                    raise APIError(409, "SIMULATION_RECEIPT_MISMATCH")
                if status != "REVOKED":
                    self.ensure_idle()
                    self.simulation_grants.revoke(claims)
                return self.import_status(import_id)
            if request.attested is not True:
                raise APIError(422, "SIMULATION_ATTESTATION_REQUIRED")
            status, claims = self.simulation_grants.read(expected, import_id=import_id)
            if status == "AUTHORIZED" and claims["authorized_by"] == principal.actor:
                return self.import_status(import_id)
            if (self.journal.latest_candidate(expected["dataset_id"]) != import_id
                    or self.journal.simulation_receipt(import_id=import_id) is not None):
                raise APIError(409, "SIMULATION_CANDIDATE_STALE")
            if self.simulation_grants.read(expected)[0] == "AUTHORIZED" or request.fingerprint in self.grants:
                raise APIError(409, "SIMULATION_ALREADY_AUTHORIZED")
            self.ensure_idle()
            path = self.directory / request.fingerprint
            snapshot = None if path.is_symlink() else validate(path, seconds=15).snapshot
            if (not snapshot or snapshot.manifest.data_kind != "hybrid" or candidate(snapshot) != expected
                    or dict(snapshot.files) != dict(self.problem(request.fingerprint).snapshot.files)):
                raise APIError(409, "SIMULATION_CANDIDATE_MISMATCH")
            self.simulation_grants.authorize(expected, import_id, principal)
            return self.import_status(import_id)

    def import_file(self,path):
        report = validate(path,seconds=15)
        import_id = uuid4().hex
        snapshot = report.snapshot
        with self.lock:
            if snapshot:
                target = self.directory/snapshot.fingerprint
                if target.exists() or target.is_symlink():
                    if target.is_symlink():
                        raise APIError(409,"DATASET_STORE_CONFLICT")
                    stored = validate(target,seconds=15,diagnose=False).snapshot
                    if not stored or dict(stored.files) != dict(snapshot.files):
                        raise APIError(409,"DATASET_STORE_CONFLICT")
                else:
                    # Stage in the same directory; no user-controlled paths enter this write.
                    with tempfile.TemporaryDirectory(prefix=".stage-",dir=self.directory) as work:
                        stage = private_directory(Path(work)/"snapshot")
                        for filename, raw in snapshot.files.items():
                            with (stage/filename).open("xb") as f:
                                f.write(raw)
                                f.flush()
                                os.fsync(f.fileno())
                        fsync_directory(stage)
                        stage.rename(target)
                        fsync_directory(self.directory)
                self.register(snapshot)
            data = report.as_dict()
            if snapshot is None and pdf_only_zip(path):
                data["issues"]=[{"gate":"G0","code":"SYLLABUS_ZIP_REQUIRES_PREPARATION",
                                 "file":None,"pointer":"","entity_id":None}]
            elif snapshot is None and supplementary_only_zip(path):
                data["issues"]=[{"gate":"G0","code":"SUPPLEMENTARY_ZIP_REQUIRES_PREPARATION",
                                 "file":None,"pointer":"","entity_id":None}]
            for issue in data["issues"]:
                # Preserve constraint reasons without disclosing supplied participant IDs.
                issue["entity_id"] = None
                if issue.get("file") not in ADAPTERS:
                    issue["file"] = None
            if snapshot and snapshot.manifest.data_kind == "hybrid":
                data["candidate"] = candidate(snapshot)
            data.update(import_id=import_id, local_simulation_allowed=False)
            self.journal.put_import(import_id,data)
            return self.import_status(import_id)

    def problem(self,fingerprint):
        try:
            return self.problems[fingerprint]
        except KeyError:
            raise APIError(404,"DATASET_NOT_FOUND") from None

    def read_run(self,run_id):
        entry=self.journal.run(run_id)
        if entry is None:
            raise APIError(404,"RUN_NOT_FOUND")
        try:
            row=self.facade._read(run_id)
        except (ValueError,OSError,KeyError):
            raise APIError(409,"CHECKPOINT_UNVERIFIED") from None
        if entry["captured"]["dataset"] != row["dataset"]:
            raise APIError(409,"CHECKPOINT_IDENTITY_MISMATCH")
        return row,entry

    def recover(self):
        for run_id in self.journal.run_ids(limit=None):
            try:
                row,_=self.read_run(run_id)
                if row["status"] in {"READY","RUNNING"}:
                    self.journal.set_run_recovery(run_id,"INTERRUPTED")
            except APIError:
                continue
        for job in self.journal.unfinished():
            body=json.loads(job["body"])
            rid=body.get("run_id")
            if body.get("kind") in {"APPROVE","EXCLUDE_FOR_MANUAL_WORK"} and body.get("child_run_id"):
                cid=body["child_run_id"]
                try:
                    child=self.facade._read(cid)
                    entry=self.journal.run(rid)
                    scoped=child.get("scope_review")
                    scoped_valid=(body.get("kind")=="EXCLUDE_FOR_MANUAL_WORK" and scoped
                                  and child["status"] in {"SCOPED_REVIEW","HUMAN_HANDOFF"}
                                  and scoped["authorization"]["request_id"]==job["request_id"])
                    if (entry and child["parent_run_id"]==rid and (child["valid"] or scoped_valid)
                            and child["dataset"]==entry["captured"]["dataset"]):
                        self.journal.settle(job["id"],"COMPLETED",body|{"outcome":"RECOVERED_CHILD"},
                                            child=(cid,entry["captured"]))
                        continue
                except (ValueError,OSError,KeyError):
                    pass
            if rid and self.journal.run(rid):
                try:
                    row,_=self.read_run(rid)
                    request=body.get("kind")
                    applied={"PAUSE":"PAUSED","CANCEL":"CANCELLED","DEFER":"PAUSED","ABORT":"CANCELLED"}
                    expected=applied.get(request)
                    if expected and row["status"]==expected:
                        self.journal.settle(job["id"],"COMPLETED",body|{"outcome":expected})
                        continue
                    if row["status"] in TERMINAL and request in {"START","RESUME","CASE_RESUME"}:
                        self.journal.settle(job["id"],"COMPLETED",body|{"outcome":row["status"]})
                        continue
                    if row["status"] in {"READY","RUNNING"}:
                        self.journal.set_run_recovery(rid,"INTERRUPTED")
                except APIError:
                    pass
            self.journal.settle(job["id"],"NOT_APPLIED" if body.get("kind") in {"PAUSE","CANCEL"} else "INTERRUPTED",
                                body|{"outcome":"RESTART_BEFORE_CONFIRMED_EFFECT"})

    @staticmethod
    def receipt(row):
        data=json.loads(row["body"])
        return {"job_id":row["id"],"request_id":row["request_id"],"state":row["state"],
                **{k:data.get(k) for k in ("run_id","outcome","child_run_id","result","accepted_config")}}

    def job(self,principal,job_id):
        row=self.journal.job(job_id)
        if row is None or row["actor"]!=principal.actor:
            raise APIError(404,"JOB_NOT_FOUND")
        return self.receipt(row)

    def duplicate(self, principal, route, req):
        sig=stable(req.model_dump())
        row=self.journal.prior(principal.actor,route,req.request_id)
        if row and row["sig"]!=sig:
            raise APIError(409,"IDEMPOTENCY_CONFLICT")
        return self.receipt(row) if row else None

    def admit(self,principal,route,req,body):
        identifier=uuid4().hex
        self.journal.create_job(identifier,principal.actor,route,req.request_id,stable(req.model_dump()),body)
        return identifier

    def ensure_idle(self):
        if self.closing or self.busy is not None or self.preparation_inference:
            raise APIError(409,"WORKER_BUSY")

    def reserve_preparation_inference(self):
        with self.lock:
            self.ensure_idle()
            self.preparation_inference=True

    def release_preparation_inference(self):
        with self.lock:
            self.preparation_inference=False

    def provider_settings(self):
        with self.lock:
            inventory=self.inventory() if self.settings.value.providers["ollama"].enabled else {}
            return self.settings.view(inventory)

    def update_provider_settings(self, body):
        with self.lock:
            self.ensure_idle()
            for fingerprint, overrides in body.owner_overrides.items():
                problem=self.problem(fingerprint)
                aliases={f"O{index}" for index in range(1,len(problem.entities["agents"])+1)}
                if not overrides.keys()<=aliases:
                    raise APIError(422,"INVALID_DATASET_OWNER_ALIAS")
            self.settings.update(body)
            return self.provider_settings()

    def check_provider(self, provider, principal=None, test=None):
        with self.lock:
            profile=self.settings.value.providers[provider]
            if provider!="ollama":
                if test and test.synthetic_inference:
                    self.ensure_idle()
                return self.settings.probe_external(provider, principal=principal, test=test)
            inventory=self.inventory() if profile.enabled else {}
            return self.settings.check(provider,inventory)

    def effective_models(self, fingerprint=None):
        roles={role:self.settings.effective(role) for role in MODEL_ROLES if role!="PDF_EXTRACTION"}
        if fingerprint is not None:
            problem=self.problem(fingerprint)
            scoped=self.settings.value.owner_overrides.get(fingerprint,{})
            for index, owner in enumerate(sorted(problem.entities["agents"]),1):
                override=scoped.get(f"O{index}") or self.settings.value.legacy_owners.get(owner)
                if override is not None:
                    roles[owner]=(override.provider,override.model or self.settings.value.providers[override.provider].model)
        return roles

    def model_readiness(self, selections):
        local = self.settings.value.providers["ollama"].enabled
        inventory=self.inventory() if local and any(p=="ollama" for p,_ in selections.values()) else {}
        checks={role:self.settings.check(provider,inventory,model=model).status
                for role,(provider,model) in selections.items()}
        return inventory,{role:code for role,code in checks.items() if code!="MODEL_AVAILABLE"}

    def get_models(self):
        with self.lock:
            selections=self.effective_models()
            visible,blocked=self.model_readiness(selections)
            provider, _ = selections["default"]
            return {"provider":provider,"available":sorted(visible),
                    "assignments":{role:model for role,(_,model) in selections.items()},
                    "requested_temperature":0.01,"local_only":self.settings.value.local_only,"ready":not blocked}

    def preparation_runtime(self, *, require_available=True):
        provider, model = self.settings.effective("PDF_EXTRACTION")
        profile=self.settings.value.providers[provider]
        if provider!="ollama" or not profile.enabled:
            raise APIError(503,"PDF_EXTRACTION_LOCAL_PROVIDER_REQUIRED")
        inventory=self.inventory() if require_available else {}
        if require_available and model not in inventory:
            raise APIError(503,"PDF_EXTRACTION_MODEL_UNAVAILABLE")
        return {"settings_revision":self.settings.value.revision,"provider":provider,"model":model,
                "model_digest":inventory.get(model),"base_url":"http://127.0.0.1:11434","temperature":0.01}

    def runtime_binding(self, fingerprint):
        models=self.effective_models(fingerprint)
        inventory,blocked=self.model_readiness(models)
        if blocked:
            code=next(iter(blocked.values()))
            raise APIError(503,"LOCAL_MODEL_UNAVAILABLE" if code in {"MODEL_UNAVAILABLE","PROVIDER_UNAVAILABLE"} else code)
        return {"settings_revision":self.settings.value.revision,"models":{role:list(pair) for role,pair in models.items()},
                "model_digests":{model:inventory[model] for _,model in models.values()}}

    def activate_runtime(self, capture):
        provider,transport=("mock","MOCK") if self.injected_router else ("ollama","AUTONOMOUS_HTTP")
        with self.facade.lock:
            self.facade.models={role:ModelSpec(provider,model,0.01,transport_mode=transport,max_output_tokens=96,context_size=2048)
                                for role,(_,model) in capture["models"].items()}
        if isinstance(self.router,Phase66Router):
            self.router.installed_ollama=set(capture["model_digests"])

    def captured(self,row, *, verify_models=True):
        capture=row["captured"]
        snapshot = self.problem(capture["dataset"]).snapshot
        if (capture["mode"] != "validate_existing" or snapshot.manifest.data_kind == "hybrid") and not self.local_allowed(snapshot):
            raise APIError(403, "LOCAL_SIMULATION_GRANT_REQUIRED")
        if capture["mode"]=="validate_existing":
            return capture
        if capture.get("settings_revision")!=self.settings.value.revision:
            raise APIError(409,"MODEL_CONFIGURATION_CHANGED")
        if verify_models:
            current=self.runtime_binding(capture["dataset"])
            if capture["models"]!=current["models"] or capture["model_digests"]!=current["model_digests"]:
                raise APIError(409,"MODEL_IDENTITY_CHANGED")
        return capture

    def _submit(self,identifier,body,callback):
        self.busy=identifier
        def work():
            rid=body["run_id"]
            case_cancelled=False
            try:
                self.journal.settle(identifier,"RUNNING",body)
                if body["kind"] not in {"DEFER","ABORT"} and body.get("requires_model",True):
                    capture=self.captured(self.journal.run(rid))
                    self.activate_runtime(capture)
                answer=callback()
                child=None
                case_cancelled=bool(answer.get("cancelled")) and bool(body.get("case_work"))
                if body.get("case_work") and answer.get("child_run_id"):
                    child=(answer["child_run_id"],self.journal.run(rid)["captured"])
                if body["kind"]=="APPROVE":
                    child=(answer["run_id"],self.journal.run(rid)["captured"])
                    answer={"run_id":answer["run_id"],"valid":answer["valid"],"parent_run_id":rid}
                if body["kind"]=="PREVIEW":
                    body_out=body|{"result":answer,"outcome":answer["status"]}
                elif body.get("case_work"):
                    body_out=body|{"result":answer,"outcome":answer["status"]}
                elif answer.get("status"):
                    body_out=body|{"outcome":answer["status"]}
                else:
                    body_out=body|{"result":answer,"outcome":"APPLIED" if child else "PREVIEW"}
                self.journal.settle(identifier,"COMPLETED",body_out,child=child)
            except Exception as exc:
                code=exc.code if isinstance(exc,(APIError,CaseWorkError)) else (
                    "COMMAND_FORBIDDEN" if isinstance(exc,PermissionError) else
                    "COMMAND_STALE_OR_INVALID" if isinstance(exc,ValueError) else "ENGINE_FAILURE")
                self.journal.settle(identifier,"FAILED",body|{"outcome":code})
                if body["kind"] in {"START","RESUME","CASE_RESUME"}:
                    self.journal.set_run_recovery(rid,"FAILED")
            finally:
                with self.lock:
                    ctl=self.active_control.pop(rid,None)
                    if ctl:
                        try:
                            actual=self.facade._read(rid)["status"]
                        except (OSError,ValueError):
                            actual="FAILED"
                        control_id, control_body=ctl
                        applied=case_cancelled or actual=={"PAUSE":"PAUSED","CANCEL":"CANCELLED"}[control_body["kind"]]
                        self.journal.settle(control_id,"COMPLETED" if applied else "NOT_APPLIED",
                                            control_body|{"outcome":"CASE_WORK_STOPPED" if case_cancelled else actual})
                    self.busy=None
        self.pool.submit(work)

    def preflight(self,fingerprint,mode,local_simulation):
        p=self.problem(fingerprint)
        if mode == "validate_existing":
            if p.snapshot.manifest.data_kind == "hybrid" and not self.local_allowed(p.snapshot):
                return [(403, "LOCAL_SIMULATION_GRANT_REQUIRED")]
            return [] if p.existing is not None else [(422,"EXISTING_SCHEDULE_REQUIRED")]
        if not local_simulation or not self.local_allowed(p.snapshot):
            return [(403,"LOCAL_SIMULATION_GRANT_REQUIRED")]
        if (mode=="fresh" and p.locks) or (mode=="replan" and p.existing is None):
            return [(422,"DATASET_MODE_INCOMPATIBLE")]
        try:
            self.runtime_binding(fingerprint)
        except APIError as error:
            return [(error.status,error.code)]
        return []

    def start(self,principal,req):
        route="runs:create"
        with self.lock:
            prior=self.duplicate(principal,route,req)
            if prior:
                return prior
            self.ensure_idle()
            problems=self.preflight(req.dataset_fingerprint,req.mode,req.local_simulation)
            if problems:
                raise APIError(*problems[0])
            requires=req.mode!="validate_existing"
            binding=self.runtime_binding(req.dataset_fingerprint) if requires else {}
            capture={"dataset":req.dataset_fingerprint,"mode":req.mode,**binding,
                     "local_simulation":requires,"options":req.options.model_dump()}
            body={"kind":"START","requires_model":requires,"accepted_config":req.options.model_dump()}
            identifier=self.admit(principal,route,req,body)
            try:
                rid=self.facade.prepare(principal,req.dataset_fingerprint,req.mode,
                                       config=Config(**req.options.model_dump()))
            except Exception:
                self.journal.settle(identifier,"FAILED",body|{"outcome":"PREPARE_FAILED"})
                raise
            self.journal.insert_run(rid,capture)
            body["run_id"]=rid
            self.journal.settle(identifier,"ACCEPTED",body)
            self._submit(identifier,body,lambda:self.facade.execute(principal,rid))
            return self.job(principal,identifier)

    @staticmethod
    def current_rows(row,p):
        runtime=row["runtime"] or {}
        feasibility=runtime.get("history",[])
        quality=runtime.get("quality",{}).get("history",[])
        if row["status"]!="RUNNING" and not row.get("case_work") and row["result"] is not None:
            values=row["result"]
        elif quality:
            values=quality[-1]["assignments"]
        elif feasibility:
            values=feasibility[-1]["assignments"]
        elif row.get("initial_assignments") is not None:
            values=row["initial_assignments"]
        else:
            values=[a.model_dump() for a in p.locks.values()] if row["mode"]!="validate_existing" else []
        return values,len(feasibility),len(quality)

    def project(self,rid,row,entry,p):
        s=row["runtime"] or {}
        rows,frev,qrev=self.current_rows(row,p)
        status=entry["recovery"] or row["status"]
        if rid in self.facade.active and rid in self.facade.controls:
            status=self.facade.controls[rid]+"_PENDING"
        checked=validate_schedule(p,tuple(Assignment.model_validate(a) for a in rows))
        participation=row.get("participation")
        if participation is not None:
            aliases={a:f"O{i}" for i,a in enumerate(sorted(p.by_owner),1)}
            coverage=participation.get("eligible_owner_coverage",{})
            participation={k:v for k,v in participation.items() if k not in {"eligible_owner_coverage","causal_replays"}} | {
                "eligible_owner_coverage":{aliases[a]:{"consumed":data["consumed"]} for a,data in coverage.items()}}
        return {"run_id":rid,"parent_run_id":row["parent_run_id"],"dataset_fingerprint":row["dataset"],
            "policy":POLICY,"mode":row["mode"],"raw_status":status,"lifecycle":LIFECYCLE.get(status,"FAILED"),
            "termination":row.get("termination"),"seq":len(s.get("events",[])),"revision":frev+qrev,
            "feasibility_revision":frev,"quality_revision":qrev,"assigned":len(rows),"total":len(p.facts),
            "complete":checked.complete,"valid":checked.valid,"partial":not checked.complete,
            "operations":s.get("operations",0)+s.get("quality",{}).get("operations",0),
            "inference_reservations":s.get("calls",0),"local_simulation":entry["captured"]["local_simulation"],
            "notice":NOTICE if entry["captured"]["local_simulation"] else None,"participation":participation,
            "configured_options":entry["captured"]["options"],"preference_result":row.get("preference_result"),
            "scope_review":self.public_scope(row.get("scope_review")),
            "deferred_events":list(row.get("deferred_events",[])),
            "active_child_run_id":row["scope_children"][-1]["run_id"] if row.get("scope_children") else None,
            "open_cases":[{"case_id":v["lineage"],"remaining":len(v["unassigned"]),
                           "failed_attempts":v["failed_attempts"]} for v in row.get("cases",[])]}

    def view(self,rid):
        row,entry=self.read_run(rid)
        return self.project(rid,row,entry,self.problem(row["dataset"]))

    def revision(self,rid,req):
        row,entry=self.read_run(rid)
        view=self.project(rid,row,entry,self.problem(row["dataset"]))
        if (view["seq"],view["revision"]) != (req.expected_seq,req.expected_revision):
            raise APIError(409,"STALE_RUN_REVISION")
        return row,entry,view

    def command(self,principal,rid,req):
        route=f"run:{rid}:command"
        with self.lock:
            prior=self.duplicate(principal,route,req)
            if prior:
                return prior
            row,entry,view=self.revision(rid,req)
            action=req.action
            body={"run_id":rid,"kind":action}
            if action in {"PAUSE","CANCEL"}:
                if rid not in self.facade.active or rid in self.active_control:
                    raise APIError(409,"RUN_NOT_ACTIVE_OR_COMMAND_PENDING")
                identifier=self.admit(principal,route,req,body)
                try:
                    fn=self.facade.pause if action=="PAUSE" else self.facade.cancel
                    fn(principal,rid,expected_seq=req.expected_seq)
                except ValueError:
                    self.journal.settle(identifier,"NOT_APPLIED",body|{"outcome":"STALE_RUN_REVISION"})
                    return self.job(principal,identifier)
                self.active_control[rid]=identifier,body
                self.journal.settle(identifier,"PENDING",body)
            else:
                self.ensure_idle()
                if row["mode"]=="validate_existing" or view["raw_status"] not in {"PAUSED","INTERRUPTED"}:
                    raise APIError(409,"RUN_NOT_RESUMABLE")
                if exhausted_handoff(row):
                    raise APIError(409,"RECOVERY_ROUND_AUTHORIZATION_REQUIRED")
                self.captured(entry)
                identifier=self.admit(principal,route,req,body)
                self.journal.set_run_recovery(rid,None)
                self._submit(identifier,body,lambda:self.facade.resume(principal,rid,expected_seq=req.expected_seq))
            return self.job(principal,identifier)

    @staticmethod
    def public_scope(scope):
        if scope is None:
            return None
        out = scope | {"authorization":{k:v for k,v in scope["authorization"].items() if k!="actor"}}
        if "deferral_history" in out:
            out["deferral_history"] = [
                step | {"authorization":{k:v for k,v in step["authorization"].items() if k!="actor"}}
                if isinstance(step.get("authorization"), dict) else step
                for step in out["deferral_history"]
            ]
        return out

    def case(self,rid,case_id):
        row,entry=self.read_run(rid)
        view=self.project(rid,row,entry,self.problem(row["dataset"]))
        case=next((x for x in row.get("cases",[]) if x["lineage"]==case_id),None)
        if not case:
            raise APIError(404,"CASE_NOT_FOUND")
        runtime=row["runtime"] or {}
        members=members_for(runtime,case_id)
        group=stable(members)
        past=rounds_for(runtime,members)
        packet=runtime.get("case_packets",{}).get(group)
        values,_,_=self.current_rows(row,self.problem(row["dataset"]))
        board_hash=fingerprint(tuple(Assignment.model_validate(a) for a in values))
        current=same_board(packet,view["revision"],board_hash) and packet.get("round_count")==len(past)
        panel=runtime.get("case_panels",{}).get(group)
        round_summary=[{k:v for k,v in item.items() if k not in {"requests","authorization"}} for item in past]
        current_round=next((v for v in reversed(round_summary) if v["status"]=="OPEN" and v["board_hash"]==board_hash),None)
        readonly=row["source"]!=self.facade.source or not case_pending(row)
        events=[{k:e.get(k) for k in ("seq","stage","status","scope_size","source","revision","native","wall_s","round_id")}
                for e in runtime.get("events",[]) if e.get("lineage") in members]
        termination=next((x.get("status") for x in reversed(events) if x["stage"]=="CASE_PENDING"),None)
        return {"reason":termination,"history":events[-30:],
                "remaining_operations":max(0,row["config"]["operations"]-runtime.get("operations",0)),
                "case_id":case_id,"run_id":rid,"seq":view["seq"],"revision":view["revision"],
                "unassigned_event_ids":case["unassigned"],"failed_attempts":case["failed_attempts"],
                "remaining_attempts":case["remaining_attempts"],"legal_actions":[] if readonly or row["status"]=="PAUSED" else ["DEFER","ABORT"],
                "advisory_only":True,"board_hash":board_hash,"recovery_group":list(members),"round_history":round_summary,
                "current_round":current_round,"evidence":visible_packet(packet) if current else None,
                "evidence_stale":bool(packet and not current),"panel":panel if current and panel and panel["packet_id"]==packet["packet_id"] else None,
                "global_budget":{"operations":max(0,row["config"]["operations"]-runtime.get("operations",0)),
                    "calls":max(0,row["config"]["calls"]-runtime.get("calls",0)),
                    "seconds":max(0,round(row["config"]["seconds"]-runtime.get("elapsed",0),2))},
                "work_status":row["case_work"]["action"] if row.get("case_work") and rid in self.facade.active else None,
                "read_only":readonly}

    def case_work(self, principal, rid, case_id, req):
        route=f"run:{rid}:case-work:{case_id}"
        with self.lock:
            prior=self.duplicate(principal,route,req)
            if prior:
                return prior
            self.ensure_idle()
            row,entry,view=self.revision(rid,req)
            detail=self.case(rid,case_id)
            if row["source"]!=self.facade.source:
                raise APIError(409,"LEGACY_CHECKPOINT_READ_ONLY")
            if not case_pending(row) or detail["board_hash"]!=req.board_hash:
                raise APIError(409,"STALE_CASE_EVIDENCE")
            capture=self.captured(entry,verify_models=req.action=="ADVISE")
            self.activate_runtime(capture)
            body={"kind":req.action,"run_id":rid,"case_id":case_id,"case_work":True,"requires_model":False}
            if req.action=="EXCLUDE_FOR_MANUAL_WORK":
                body["child_run_id"]=self.facade.scope_child_id(rid,req.request_id,principal.actor)
            key=self.admit(principal,route,req,body)
            self._submit(key,body,lambda:self.facade.case_work(principal,rid,case_id,req))
            return self.job(principal,key)

    def action(self,principal,rid,req,kind,case_id=None):
        route=f"run:{rid}:{kind}:{case_id or ''}"
        with self.lock:
            prior=self.duplicate(principal,route,req)
            if prior:
                return prior
            self.ensure_idle()
            row,entry,view=self.revision(rid,req)
            body={"run_id":rid,"kind":kind}
            if kind=="CASE":
                self.case(rid,case_id)
                if view["raw_status"]!="HUMAN_HANDOFF":
                    raise APIError(409,"CASE_NOT_PENDING")
                body["kind"]="CASE_RESUME" if req.action=="RESUME" else req.action
                body["case_id"]=case_id
                if row["source"]!=self.facade.source:
                    raise APIError(409,"LEGACY_CHECKPOINT_READ_ONLY")
                if req.action=="RESUME":
                    if exhausted_handoff(row):
                        raise APIError(409,"RECOVERY_ROUND_AUTHORIZATION_REQUIRED")
                    self.captured(entry)
                callback=lambda:self.facade.decision(principal,rid,case_id=case_id,action=req.action,
                                                      expected_seq=req.expected_seq)
            else:
                if view["raw_status"]!="DONE" or not view["valid"]:
                    raise APIError(409,"VALIDATED_FINAL_REQUIRED")
                if kind=="PREVIEW":
                    self.captured(entry)
                    callback=lambda:self.facade.preference_preview(principal,rid,req.text)
                else:
                    if req.proposal_id not in row["previews"] or req.proposal_id in row["approvals"]:
                        raise APIError(409,"STALE_OR_USED_PROPOSAL")
                    snapshot = self.problem(entry["captured"]["dataset"]).snapshot
                    if snapshot.manifest.data_kind == "hybrid" and not self.local_allowed(snapshot):
                        raise APIError(403, "LOCAL_SIMULATION_GRANT_REQUIRED")
                    body["child_run_id"]=sha256((rid+req.proposal_id).encode()).hexdigest()[:32]
                    body["requires_model"]=False
                    callback=lambda:self.facade.preference_approve(principal,rid,req.proposal_id,expected_seq=req.expected_seq)
            identifier=self.admit(principal,route,req,body)
            self._submit(identifier,body,callback)
            return self.job(principal,identifier)

    def events(self,rid,after,limit):
        row,_=self.read_run(rid)
        p=self.problem(row["dataset"])
        aliases={owner:f"O{i}" for i,owner in enumerate(sorted(p.by_owner),1)}
        rows=(row["runtime"] or {}).get("events",[])
        if after>len(rows):
            raise APIError(409,"CURSOR_AHEAD")
        # Only structured fields are transported. No reasoning, prompts or raw actor identities.
        allow={"status","request_id","choice","provider","model","wall_s","input_tokens","output_tokens","lineage","scope_size",
               "remaining","failures","native","consumed","operator","assigned","total","offer","before_count",
               "round_id","request_signature","candidate_id","panel_role","alternatives",
               "phase","solver_status","newly_assigned","preference_deviations","relocated_events",
               "child_run_id","parent_run_id","deferred_count","remaining_active"}
        peer_allow={"choice","source","status","request_id","actual_model","native","offer","restriction","wall_s"}
        events=[]
        for e in rows[after:after+limit]:
            data={k:e[k] for k in allow if k in e}
            if e["stage"]=="SEMANTIC_COALITION":
                data["negotiation"]=[{k:op[k] for k in peer_allow if k in op} for op in e.get("negotiation",[])]
            events.append({"run_id":rid,"seq":e["seq"],"stage":e["stage"],"source":e["source"],
                "revision":e["revision"]+e.get("quality_revision",0),"quality_revision":e.get("quality_revision"),
                "actor":aliases.get(e.get("actor")),"data":data})
        return {"events":events,"next_cursor":after+len(events),"last_seq":len(rows)}

    def schedule(self,rid):
        row,entry=self.read_run(rid)
        p=self.problem(row["dataset"])
        view=self.project(rid,row,entry,p)
        values,_,_=self.current_rows(row,p)
        return {k:view[k] for k in ("run_id","seq","revision","complete","valid","partial")} | {
            "assignments":values,"publishes_result":view["valid"] and row["status"]=="DONE"}

    def payload(self,rid):
        row,entry=self.read_run(rid)
        p=self.problem(row["dataset"])
        view=self.project(rid,row,entry,p)
        if row["result"] is None or row["status"]=="RUNNING":
            raise APIError(409,"RESULT_NOT_AVAILABLE")
        schedule=tuple(Assignment.model_validate(a) for a in row["result"])
        check=validate_schedule(p,schedule)
        result=Result(row.get("termination") or row["status"],schedule,check=check)
        files=export(p,result,row["mode"],rid)
        if scope:=self.public_scope(row.get("scope_review")):
            deferred_set=set(scope.get("events",[]))
            retained_check=validate_schedule(p,schedule,partial=True)
            missing_active=sorted(set(retained_check.missing)-deferred_set)
            retained_validation={
                "valid":(not retained_check.violations) and (not missing_active),
                "complete_in_adjusted_scope":not missing_active,
                "hard_violations":[{"rule":v.rule,"events":list(v.events),"detail":v.detail} for v in retained_check.violations],
                "missing_active_events":missing_active,
                "deferred_events":sorted(deferred_set),
                "original_total":len(p.facts),
                "adjusted_total":len(p.facts)-len(deferred_set),
                "assigned":len(schedule),
            }
            for name in ("validation-report.json","result_manifest.json"):
                document=json.loads(files[name])
                document.update(scope_review=scope,retained_scope_validation=retained_validation,
                                deferred_events=sorted(deferred_set),original_complete=False,complete=False,valid=False)
                files[name]=(json.dumps(document,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
            files["deferred-events.json"]=(json.dumps({
                "dataset_fingerprint":row["dataset"],
                "parent_run_id":row["parent_run_id"],
                "root_run_id":scope.get("root_run_id",row["parent_run_id"]),
                "scope_fingerprint":scope.get("scope_fingerprint"),
                "original_total":len(p.facts),
                "adjusted_total":len(p.facts)-len(deferred_set),
                "deferred_count":len(deferred_set),
                "deferred_events":sorted(deferred_set),
                "deferral_history":scope.get("deferral_history",[]),
            },ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
            files.pop("quality-report.json",None)
        constraint_stats=compute_constraint_statistics(p,schedule,run_id=rid,scope_review=scope)
        files["constraint-statistics.json"]=(json.dumps(constraint_stats,ensure_ascii=False,sort_keys=True,indent=2)+"\n").encode()
        data={"run":view,"validation":json.loads(files["validation-report.json"]),
              "quality":json.loads(files["quality-report.json"]) if "quality-report.json" in files else None,
              "constraint_statistics":constraint_stats,
              "export_available":True,"files":[{"name":k,"sha256":sha256(v).hexdigest(),"bytes":len(v)}
                                              for k,v in sorted(files.items())]}
        return data,files

    @staticmethod
    def bundled(files):
        buf=BytesIO()
        with ZipFile(buf,"w",compression=ZIP_DEFLATED) as z:
            for name,data in sorted(files.items()):
                z.writestr(ZipInfo(name),data,compress_type=ZIP_DEFLATED)
        return buf.getvalue()

    def dataset(self,p,*,detail=False):
        sid=p.snapshot.fingerprint
        manifest=p.snapshot.manifest
        summary={"snapshot_id":sid,"dataset_id":manifest.dataset_id,"name":manifest.name,"data_kind":manifest.data_kind,
                 "dataset_revision":manifest.revision,"counts":{k:len(v) for k,v in p.entities.items()},
                 "local_simulation_allowed":self.local_allowed(p.snapshot)}
        if not detail:
            return summary
        entities=p.entities
        teachers={teacher:f"T{i}" for i,teacher in enumerate(sorted(entities["teachers"]),1)}
        owners={owner:f"O{i}" for i,owner in enumerate(sorted(entities["agents"]),1)}
        cohorts=Counter(s.group_id for s in entities["students"].values())
        enrolled=Counter(section for s in entities["students"].values() for section in s.enrolled_section_ids)
        component_memberships={course:[] for course in entities["courses"]}
        for a in entities["agents"].values():
            for m in a.memberships:
                component_memberships[m.course_id].append({"group_id":a.group_id,"priority":m.priority})
        existing=None if p.existing is None else {
            "assignments":[a.model_dump() | {"locked":a.event_id in p.locks} for a in p.existing],
            "unassigned_event_ids":sorted(set(p.facts)-{a.event_id for a in p.existing})}
        return summary | {"days":list(p.days),"periods":[x.model_dump() for x in p.chronology],
            "format_version":manifest.format_version,"academic_period":manifest.academic_period,"existing_schedule":existing,
            "timetable_entities":{"events":{e:{"course_id":f.course.course_id,"course":f.course.name,
                "section_id":f.section.section_id,"group_ids":list(f.section.group_ids),"teacher_ids":[teachers[f.course.teacher_id]]}
                for e,f in p.facts.items()},
                "rooms":{rid:{"building_id":room.building_id,"room_type":room.room_type,"capacity":room.capacity}
                         for rid,room in entities["rooms"].items()},
                "groups":{gid:{"name":group.name,"student_count":cohorts[gid]} for gid,group in entities["groups"].items()},
                "buildings":{bid:{"name":bid} for bid in entities["buildings"]},
                "teachers":{alias:{"name":alias} for alias in teachers.values()},
                "agents":{owners[a]:{"group_id":v.group_id,"topic":v.theme,"role":"planner"} for a,v in entities["agents"].items()},
                "sections":{s:{"course_id":v.course_id,"allowed_room_ids":list(v.allowed_room_ids),"enrolled":enrolled[s]}
                            for s,v in entities["sections"].items()},
                "courses":{c:{"name":v.name,"parent_course_id":v.parent_course_id,"activity":v.activity_type,
                    "teacher_ids":[teachers[v.teacher_id]],"owner_agent_id":owners[v.owner_agent_id],"memberships":component_memberships[c]}
                    for c,v in entities["courses"].items()}},
            "has_existing":p.existing is not None,"immutable_locks":len(p.locks)}
