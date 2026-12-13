"""Loopback HTTP boundary for the CampusFlow H68 facade."""
import asyncio
from contextlib import asynccontextmanager
import hmac
from hashlib import sha256
import json
from pathlib import Path
import tempfile
from time import monotonic
from typing import Annotated
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, FastAPI, Query, Request, Response, Security
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from starlette.middleware.cors import CORSMiddleware
from starlette.datastructures import UploadFile

from campusflow.phase6_4.service import Principal
from campusflow.phase6_8.engine import POLICY
from campusflow.phase6_8.service import VERSION, NOTICE

from .bulk import Bulk, BulkBuild, BulkControl, BulkReview, BulkTableRemove
from .bulk_archive import MAX_DOCUMENTS, MAX_TABLE_FILE, TABLES, TABLE_SET, BulkArchiveError
from .editor import DatasetEditor, DraftMutateRequest, DraftSaveRequest
from .contracts import (
    Approve, Capabilities, Case, CaseWorkRequest, Command, DatasetDetail, DatasetSummary, Decision, Error, EventPage, Fingerprint,
    Health, Id, ImportResult, Job, ModelSettings, Preview, Readiness, RequestId, ResultView, RunCreate, RunView, Schedule,
    RunPreflight, RunPreflightResult, SimulationConsent, SimulationRevocation,
)
from .preparation import Preparation, PreparationJob, PreparationRequest
from .manager import APIError, MAX_UPLOAD, Manager
from .settings import Provider, ProviderCheck, ProviderTestRequest, SettingsError, SettingsUpdate, SettingsView
from .storage import ROLES, private_read

PAGE = 100
STREAM_COUNT = 4
BODY_JSON_MAX = 24 * 1024
OPEN = {"/api/v1/health","/api/v1/ready","/api/v1/openapi.json"}
security = HTTPBearer(auto_error=False)


class LocalBoundary:
    """Check Host and Origin before buffering bounded request bodies."""
    def __init__(self, app, *, hosts, origins, tokens):
        self.app,self.hosts,self.origins,self.tokens=app,set(hosts),set(origins),tokens
        self.uploads=0

    async def __call__(self,scope,receive,send):
        if scope["type"]!="http":
            return await self.app(scope,receive,send)
        headers={}
        single={"host","origin","authorization","content-length"}
        for k,v in scope["headers"]:
            if k in headers and k.decode(errors="replace") in single:
                return await JSONResponse({"code":"DUPLICATE_HEADER"},status_code=400)(scope,receive,send)
            headers[k]=v
        host=headers.get(b"host",b"").decode("latin-1").lower()
        origin=headers.get(b"origin")
        origin_txt=origin.decode("latin-1") if origin is not None else None
        if host not in self.hosts or (origin_txt is not None and origin_txt not in self.origins):
            return await JSONResponse({"code":"UNTRUSTED_ORIGIN_OR_HOST"},status_code=403)(scope,receive,send)
        async def reply(status,code,extra=None):
            safe=dict(extra or {})
            if origin_txt in self.origins:
                safe.update({"Access-Control-Allow-Origin":origin_txt,"Vary":"Origin"})
            return await JSONResponse({"code":code},status_code=status,headers=safe)(scope,receive,send)

        async def private_send(message):
            if message["type"]=="http.response.start":
                fields=message.setdefault("headers",[])
                if not any(k==b"cache-control" for k,_ in fields):
                    fields.append((b"cache-control",b"no-store"))
            await send(message)

        verb=scope["method"]
        if verb!="OPTIONS" and scope["path"] not in OPEN:
            raw=headers.get(b"authorization",b"")
            scheme,sep,token=raw.partition(b" ")
            principal=None
            if sep and scheme.lower()==b"bearer":
                for role,value in self.tokens.items():
                    if hmac.compare_digest(token,value):
                        principal=Principal(f"local-{role}",role)
            if principal is None:
                return await reply(401,"AUTHENTICATION_REQUIRED",{"WWW-Authenticate":"Bearer"})
            scope["campusflow_principal"]=principal
        if verb!="POST":
            return await self.app(scope,receive,private_send)
        path=scope["path"]
        bulk_upload=path=="/api/v1/preparation/bulk" or (path.startswith("/api/v1/preparation/bulk/") and path.endswith("/tables"))
        upload=bulk_upload or path=="/api/v1/datasets/import"
        editor_body=path.startswith("/api/v1/datasets/drafts/")
        limit=MAX_UPLOAD+64*1024 if upload else (256*1024 if editor_body else BODY_JSON_MAX)
        declared=headers.get(b"content-length")
        if declared is not None and (len(declared)>10 or not declared.isdigit() or int(declared)>limit):
            return await reply(413,"BODY_TOO_LARGE")
        if upload:
            if self.uploads>=2:
                return await reply(429,"IMPORT_CONCURRENCY_LIMIT")
            self.uploads+=1
        try:
            if bulk_upload:
                left=limit
                deadline=monotonic()+30
                async def bounded_upload():
                    nonlocal left
                    try:
                        async with asyncio.timeout(max(0,deadline-monotonic())):
                            message=await receive()
                    except TimeoutError:
                        raise APIError(408,"UPLOAD_TIMEOUT") from None
                    left-=len(message.get("body",b""))
                    if left<0:
                        raise APIError(413,"BODY_TOO_LARGE")
                    return message
                return await self.app(scope,bounded_upload,private_send)
            return await self.buffered(scope,receive,private_send,reply,limit)
        finally:
            if upload:
                self.uploads-=1

    async def buffered(self,scope,receive,send,reply,limit):
        buf=bytearray()
        try:
            async with asyncio.timeout(12):
                while True:
                    message=await receive()
                    if message["type"]=="http.disconnect":
                        return
                    chunk=message.get("body",b"")
                    if len(buf)+len(chunk)>limit:
                        return await reply(413,"BODY_TOO_LARGE")
                    buf.extend(chunk)
                    if not message.get("more_body"):
                        break
        except TimeoutError:
            return await reply(408,"UPLOAD_TIMEOUT")
        first=True
        async def bounded_receive():
            nonlocal first
            if first:
                first=False
                return {"type":"http.request","body":bytes(buf),"more_body":False}
            return await receive()
        return await self.app(scope,bounded_receive,send)


def create_app(state, *, port=8000, origins=("http://127.0.0.1:5173","http://localhost:5173"),
               models=None, private_grants=(), inventory=None, router=None, peer_preferences=None, preparation=None):
    state=Path(state)
    tokens={role:private_read(state / f"{role}.token").strip() for role in ROLES}
    if any(len(x)<43 for x in tokens.values()) or len(set(tokens.values()))!=3:
        raise PermissionError("Invalid host token provisioning")
    assignments=models or {"default":"qwen3.5:4b"}

    @asynccontextmanager
    async def lifespan(app):
        app.state.manager=Manager(state,model_assignments=assignments,private_grants=private_grants,
                                  inventory=inventory,router=router,peer_preferences=peer_preferences)
        app.state.editor=DatasetEditor(app.state.manager)
        app.state.streams=asyncio.Semaphore(STREAM_COUNT)
        app.state.preparation=Preparation(state,*preparation,app.state.manager) if preparation else None
        app.state.bulk=Bulk(app.state.preparation) if app.state.preparation else None
        try:
            yield
        finally:
            if app.state.bulk:
                await app.state.bulk.close()
            if app.state.preparation:
                await app.state.preparation.close()
            await asyncio.to_thread(app.state.manager.close)

    app=FastAPI(title="CampusFlow local HTTP API",version="1.4",openapi_url="/api/v1/openapi.json",
                docs_url=None,redoc_url=None,lifespan=lifespan)
    # The outer boundary also validates Host/Origin on preflight and early errors.
    cors=CORSMiddleware
    app.add_middleware(cors,allow_origins=list(origins),allow_methods=["GET","POST"],allow_headers=["Authorization","Content-Type","Last-Event-ID"],
                       expose_headers=["Content-Disposition","X-Content-SHA256"],allow_credentials=False)
    app.add_middleware(LocalBoundary,hosts=(f"127.0.0.1:{port}",f"localhost:{port}"),origins=origins,tokens=tokens)

    @app.exception_handler(APIError)
    @app.exception_handler(SettingsError)
    def api_error(req,err):
        body={"code":err.code}
        if getattr(err,"issues",None):
            body["issues"]=err.issues
        return JSONResponse(body,status_code=err.status)

    @app.exception_handler(RequestValidationError)
    def validation_error(req,err):
        return JSONResponse({"code":"INVALID_REQUEST_SCHEMA"},status_code=422)

    @app.exception_handler(Exception)
    def generic_error(req,err):
        return JSONResponse({"code":"BACKEND_FAILURE"},status_code=500)

    def manager(req):
        return req.app.state.manager

    def actor(req,*roles):
        identity=req.scope["campusflow_principal"]
        if roles and identity.role not in roles:
            raise APIError(403,"ROLE_FORBIDDEN")
        return identity

    protected=APIRouter(prefix="/api/v1",dependencies=[Security(security)],
                       responses={401:{"model":Error},403:{"model":Error},409:{"model":Error},422:{"model":Error}})
    writers=("operator","decision_maker")

    @app.get("/api/v1/health",response_model=Health)
    def health():
        return {"status":"ok"}

    @app.get("/api/v1/ready",response_model=Readiness)
    def ready(req: Request,res: Response):
        m=manager(req)
        config=m.get_models()
        missing=sorted(set(config["assignments"].values())-set(config["available"]))
        available=config["ready"] and not m.invalid_datasets
        if not available:
            res.status_code=503
        blocker=None
        if not req.app.state.preparation or not req.app.state.preparation.available:
            blocker="PREPARATION_CLI_UNAVAILABLE"
        else:
            try:
                m.preparation_runtime()
            except APIError as error:
                blocker=error.code
        return {"ready":available,"storage":"DEGRADED" if m.invalid_datasets else "READY",
                "runtime":POLICY,"model_ready":config["ready"],"unavailable_models":missing,
                "planning_ready":available,"extraction_ready":blocker is None,"extraction_blocker":blocker}

    @protected.get("/capabilities",response_model=Capabilities)
    def capabilities(req: Request):
        m=manager(req)
        return {"api_version":"1.0","facade_version":VERSION,"facade_source":m.facade.source,"policy":POLICY,
                "modes":["fresh","replan","validate_existing"],"notice":NOTICE,"active_workloads":1,"event_page_limit":PAGE,
                "upload_max_bytes":MAX_UPLOAD,"commands":["PAUSE","RESUME","CANCEL"],
                "human_actions":m.facade.capabilities()["human_actions"],"preferences":["MINIMIZE_GROUP_GAP"],
                "unsupported":["protected_release","institutional_consent","remote_runtime","hard_input_mutation","multi_host_controls"],
                "models":m.get_models()}

    @protected.post("/datasets/import",response_model=ImportResult,openapi_extra={"requestBody":{"required":True,
        "content":{"multipart/form-data":{"schema":{"type":"object","properties":{"file":{"type":"string","format":"binary"}},
                                                      "required":["file"]}}}}})
    async def import_dataset(req: Request):
        actor(req,*writers)
        if not req.headers.get("content-type","").lower().startswith("multipart/form-data;"):
            raise APIError(422,"ZIP_MULTIPART_REQUIRED")
        m=manager(req)
        try:
            async with req.form(max_files=1,max_fields=0,max_part_size=MAX_UPLOAD) as form:
                files=form.getlist("file")
                if len(files)!=1 or not isinstance(files[0],UploadFile):
                    raise APIError(422,"ZIP_MULTIPART_REQUIRED")
                upload=files[0]
                with tempfile.NamedTemporaryFile(dir=m.state,suffix=".zip") as f:
                    count=0
                    while data:=await upload.read(256*1024):
                        count+=len(data)
                        if count>MAX_UPLOAD:
                            raise APIError(413,"DATASET_TOO_LARGE")
                        f.write(data)
                    f.flush()
                    return await asyncio.to_thread(m.import_file,Path(f.name))
        except APIError:
            raise
        except Exception as exc:
            from starlette.exceptions import HTTPException
            if isinstance(exc,HTTPException):
                raise APIError(422,"MALFORMED_MULTIPART") from None
            raise

    @protected.get("/imports/{import_id}",response_model=ImportResult)
    def import_status(req: Request, import_id: Id):
        actor(req,*writers)
        return manager(req).import_status(import_id)

    @protected.post("/imports/{import_id}/local-simulation-grant", response_model=ImportResult)
    def grant_local_simulation(req: Request, import_id: Id, body: SimulationConsent):
        principal = actor(req, "decision_maker")
        return manager(req).change_simulation_grant(principal, import_id, body)

    @protected.post("/imports/{import_id}/local-simulation-grant/revoke", response_model=ImportResult)
    def revoke_local_simulation(req: Request, import_id: Id, body: SimulationRevocation):
        principal = actor(req, "decision_maker")
        return manager(req).change_simulation_grant(principal, import_id, body, revoke=True)

    @protected.get("/datasets",response_model=list[DatasetSummary])
    def datasets(req: Request):
        m=manager(req)
        return [m.dataset(m.problem(k)) for k in sorted(m.facade.datasets)]

    @protected.get("/datasets/drafts")
    def list_dataset_drafts(req: Request):
        principal = actor(req, "decision_maker")
        return req.app.state.editor.list_drafts(principal.actor)

    @protected.get("/datasets/drafts/{draft_id}")
    def get_dataset_draft(req: Request, draft_id: Id):
        principal = actor(req, "decision_maker")
        return req.app.state.editor.get_draft(principal.actor, draft_id)

    @protected.post("/datasets/drafts/{draft_id}/mutate")
    def mutate_dataset_draft(req: Request, draft_id: Id, body: DraftMutateRequest):
        principal = actor(req, "decision_maker")
        return req.app.state.editor.mutate(principal.actor, draft_id, body)

    @protected.post("/datasets/drafts/{draft_id}/save")
    def save_dataset_draft(req: Request, draft_id: Id, body: DraftSaveRequest):
        principal = actor(req, "decision_maker")
        return req.app.state.editor.save_revision(principal.actor, draft_id, body)

    @protected.post("/datasets/drafts/{draft_id}/discard", status_code=204)
    def discard_dataset_draft(req: Request, draft_id: Id):
        principal = actor(req, "decision_maker")
        req.app.state.editor.discard_draft(principal.actor, draft_id)
        return Response(status_code=204)

    @protected.post("/datasets/{snapshot_id}/drafts", status_code=201)
    def create_dataset_draft(req: Request, snapshot_id: Fingerprint):
        principal = actor(req, "decision_maker")
        return req.app.state.editor.create_draft(principal.actor, snapshot_id)

    @protected.get("/datasets/{snapshot_id}/export")
    def export_dataset_snapshot(req: Request, snapshot_id: Fingerprint):
        actor(req, *writers)
        payload, digest = req.app.state.editor.export_snapshot_zip(snapshot_id)
        return Response(payload, media_type="application/zip", headers={
            "Content-Disposition": f"attachment; filename=campusflow_dataset_{snapshot_id[:12]}.zip",
            "X-Content-SHA256": digest,
        })

    @protected.get("/datasets/{snapshot_id}/competencies")
    def export_dataset_competencies(req: Request, snapshot_id: Fingerprint):
        actor(req, "decision_maker")
        return req.app.state.editor.export_competencies(snapshot_id)

    @protected.get("/datasets/{snapshot_id}",response_model=DatasetDetail)
    def dataset(req: Request,snapshot_id: Fingerprint):
        actor(req,*writers)
        m=manager(req)
        return m.dataset(m.problem(snapshot_id),detail=True)

    @protected.post("/datasets/{snapshot_id}/check-run",response_model=RunPreflightResult)
    def check_run(req: Request,snapshot_id: Fingerprint,body: RunPreflight):
        actor(req,*writers)
        issues=manager(req).preflight(snapshot_id,body.mode,body.local_simulation)
        return {"g6":"FAILED" if issues else "PASSED","blocking":[{"code":code} for _,code in issues]}

    @protected.post("/runs",status_code=202,response_model=Job)
    def start_run(req: Request,body: RunCreate):
        return manager(req).start(actor(req,*writers),body)

    @protected.get("/runs",response_model=list[RunView])
    def runs(req: Request):
        m=manager(req)
        rows=[]
        for rid in m.journal.run_ids():
            try:
                rows.append(m.view(rid))
            except APIError as error:
                if error.code not in {"CHECKPOINT_UNVERIFIED","DATASET_NOT_FOUND"}:
                    raise
        return rows

    @protected.get("/runs/{run_id}",response_model=RunView)
    def get_run(req: Request,run_id: Id):
        return manager(req).view(run_id)

    @protected.get("/jobs/{job_id}",response_model=Job)
    def get_job(req: Request,job_id: Id):
        return manager(req).job(actor(req),job_id)

    @protected.get("/runs/{run_id}/events",response_model=EventPage)
    def events(req: Request,run_id: Id,after: Annotated[int,Query(ge=0)]=0,
               limit: Annotated[int,Query(ge=1,le=PAGE)]=PAGE):
        return manager(req).events(run_id,after,limit)

    @protected.get("/runs/{run_id}/events/stream")
    async def sse(req: Request,run_id: Id,after: Annotated[int,Query(ge=0)]=0):
        m=manager(req)
        last_id=req.headers.get("last-event-id")
        if last_id is not None:
            if len(last_id)>12 or not last_id.isascii() or not last_id.isdecimal():
                raise APIError(422,"INVALID_EVENT_CURSOR")
            after=max(after,int(last_id))
        slots=req.app.state.streams
        if slots.locked():
            raise APIError(429,"STREAM_LIMIT")
        await asyncio.to_thread(m.events,run_id,after,PAGE)
        if slots.locked():
            raise APIError(429,"STREAM_LIMIT")
        await slots.acquire()

        async def feed():
            cursor=after
            ping=monotonic()
            expires=ping+30
            try:
                # A non-event frame allows the browser to establish the connection immediately.
                yield ": connected\n\n"
                while not m.closing and monotonic()<expires and not await req.is_disconnected():
                    page=await asyncio.to_thread(m.events,run_id,cursor,PAGE)
                    for e in page["events"]:
                        cursor=e["seq"]
                        yield f"id: {cursor}\nevent: decision\ndata: {json.dumps(e,separators=(',',':'))}\n\n"
                    if page["events"]:
                        continue
                    if monotonic()-ping>=5:
                        yield ": keepalive\n\n"
                        ping=monotonic()
                    await asyncio.sleep(.2)
            finally:
                slots.release()
        return StreamingResponse(feed(),media_type="text/event-stream",
                                 headers={"Cache-Control":"no-store","X-Accel-Buffering":"no"})

    @protected.get("/runs/{run_id}/schedule",response_model=Schedule)
    def get_schedule(req: Request,run_id: Id):
        actor(req,*writers)
        return manager(req).schedule(run_id)

    @protected.post("/runs/{run_id}/commands",status_code=202,response_model=Job)
    def commands(req: Request,run_id: Id,body: Command):
        return manager(req).command(actor(req,*writers),run_id,body)

    @protected.get("/runs/{run_id}/cases/{case_id}",response_model=Case)
    def get_case(req: Request,run_id: Id,case_id: str):
        actor(req,*writers)
        return manager(req).case(run_id,case_id)

    @protected.post("/runs/{run_id}/cases/{case_id}/decision",status_code=202,response_model=Job)
    def decide(req: Request,run_id: Id,case_id:str,body: Decision):
        return manager(req).action(actor(req,"decision_maker"),run_id,body,"CASE",case_id)

    @protected.post("/runs/{run_id}/cases/{case_id}/work",status_code=202,response_model=Job)
    def case_work(req: Request,run_id: Id,case_id: str,body: CaseWorkRequest):
        return manager(req).case_work(actor(req,"decision_maker"),run_id,case_id,body)

    @protected.post("/runs/{run_id}/feedback/preview",status_code=202,response_model=Job)
    def preview(req: Request,run_id: Id,body: Preview):
        return manager(req).action(actor(req,"decision_maker"),run_id,body,"PREVIEW")

    @protected.post("/runs/{run_id}/feedback/approve",status_code=202,response_model=Job)
    def approve(req: Request,run_id: Id,body: Approve):
        return manager(req).action(actor(req,"decision_maker"),run_id,body,"APPROVE")

    @protected.get("/runs/{run_id}/result",response_model=ResultView)
    def result(req: Request,run_id: Id):
        actor(req,*writers)
        return manager(req).payload(run_id)[0]

    @protected.get("/runs/{run_id}/export",responses={200:{"content":{"application/zip":{}}}})
    def download(req: Request,run_id: Id):
        actor(req,*writers)
        m=manager(req)
        binary=m.bundled(m.payload(run_id)[1])
        return Response(binary,media_type="application/zip",headers={"Content-Disposition":"attachment; filename=campusflow-result.zip",
                        "X-Content-SHA256":sha256(binary).hexdigest(),"Cache-Control":"no-store"})

    @protected.get("/settings/providers",response_model=ModelSettings)
    @protected.get("/settings/models",response_model=ModelSettings)
    def settings(req:Request):
        return manager(req).get_models()

    @protected.get("/settings/config",response_model=SettingsView)
    def get_provider_config(req: Request):
        actor(req,*writers)
        return manager(req).provider_settings()

    @protected.post("/settings/config",response_model=SettingsView)
    def save_provider_config(req: Request, body: SettingsUpdate):
        actor(req,"decision_maker")
        return manager(req).update_provider_settings(body)

    @protected.post("/settings/providers/{provider}/test",response_model=ProviderCheck)
    def test_provider(req: Request, provider: Provider, body: ProviderTestRequest | None = None):
        principal = actor(req, "decision_maker")
        return manager(req).check_provider(provider, principal, body)

    def preparation_service(req):
        actor(req,*writers)
        service=req.app.state.preparation
        if not service or not service.available:
            raise APIError(503,"PREPARATION_CLI_UNAVAILABLE")
        return service

    @protected.post("/preparation/jobs",status_code=202,response_model=PreparationJob)
    async def start_preparation(req: Request, body: PreparationRequest):
        service=preparation_service(req)
        job=service.start(actor(req).actor,body.mode)
        if job is None:
            raise APIError(409,"PREPARATION_JOB_ACTIVE")
        return job

    @protected.get("/preparation/jobs/{job_id}",response_model=PreparationJob)
    async def get_preparation(req: Request, job_id: Id):
        job=preparation_service(req).get(actor(req).actor,job_id)
        if job is None:
            raise APIError(404,"PREPARATION_JOB_NOT_FOUND")
        return job

    @protected.post("/preparation/jobs/{job_id}/cancel",response_model=PreparationJob)
    async def cancel_preparation(req: Request, job_id: Id):
        job=await get_preparation(req,job_id)
        await preparation_service(req).cancel(job)
        return job

    def bulk_service(req):
        identity=actor(req,*writers)
        service=req.app.state.bulk
        if service is None:
            raise APIError(503,"PREPARATION_CLI_UNAVAILABLE")
        return service,identity.actor

    async def receive_zip(req, callback, *, allow_pdfs=False):
        from starlette.exceptions import HTTPException
        if not req.headers.get("content-type","").lower().startswith("multipart/form-data;"):
            raise APIError(422,"ZIP_MULTIPART_REQUIRED")
        try:
            async with req.form(max_files=MAX_DOCUMENTS if allow_pdfs else 1, max_fields=0, max_part_size=MAX_UPLOAD) as form:
                files = form.getlist("file")
                if not files or len(files) != len(form.multi_items()) or not all(isinstance(item, UploadFile) for item in files):
                    raise APIError(422, "ZIP_MULTIPART_REQUIRED")
                names = [item.filename or "" for item in files]
                pdfs = allow_pdfs and all(name.lower().endswith(".pdf") for name in names)
                if pdfs and any("/" in name or chr(92) in name or chr(0) in name for name in names):
                    raise APIError(422, "UNSAFE_ARCHIVE_PATH")
                if not pdfs and len(files) != 1:
                    raise APIError(422, "ZIP_MULTIPART_REQUIRED")
                with tempfile.NamedTemporaryFile(dir=manager(req).state,suffix=".zip") as archive:
                    count = 0
                    async def copy(source, output):
                        nonlocal count
                        while chunk := await source.read(64 * 1024):
                            count += len(chunk)
                            if count > MAX_UPLOAD:
                                raise APIError(413, "DATASET_TOO_LARGE")
                            output.write(chunk)
                    if pdfs:
                        if len({name.casefold() for name in names}) != len(names):
                            raise APIError(422, "ARCHIVE_PATH_COLLISION")
                        with ZipFile(archive, "w", compression=ZIP_DEFLATED) as bundled:
                            from zipfile import ZipInfo
                            for item, name in zip(files, names, strict=True):
                                info = ZipInfo(name, date_time=(1980, 1, 1, 0, 0, 0))
                                info.compress_type = ZIP_DEFLATED
                                with bundled.open(info, "w") as entry:
                                    await copy(item, entry)
                    else:
                        await copy(files[0], archive)
                    archive.flush()
                    return callback(Path(archive.name))
        except HTTPException:
            raise APIError(422,"MALFORMED_MULTIPART") from None
        except BulkArchiveError as error:
            raise APIError(422,str(error)) from None

    @protected.post("/preparation/bulk", status_code=201, openapi_extra={"requestBody": {
        "required": True, "content": {"multipart/form-data": {"schema": {"type": "object", "required": ["file"],
            "properties": {"file": {"type": "array", "minItems": 1, "maxItems": MAX_DOCUMENTS,
                "items": {"type": "string", "format": "binary"}, "description": "One ZIP or individual PDF files."}}}}}}})
    async def bulk_upload(req: Request, request_id: RequestId):
        service,owner=bulk_service(req)
        return await receive_zip(req, lambda file: service.create(owner, request_id, file).public(), allow_pdfs=True)

    @protected.get("/preparation/bulk")
    def bulk_list(req: Request):
        service,owner=bulk_service(req)
        return service.list(owner)

    @protected.get("/preparation/bulk/templates")
    def bulk_templates(req: Request):
        from io import BytesIO
        from zipfile import ZIP_DEFLATED, ZipFile
        from .bulk_archive import TABLES
        service,_=bulk_service(req)
        examples=service.preparation.root/"data/demo/input"
        memory=BytesIO()
        with ZipFile(memory,"w",compression=ZIP_DEFLATED) as archive:
            for name in TABLES:
                if name.endswith(".csv"):
                    header=(examples/name).read_text().splitlines()[0]
                    archive.writestr(name,header+"\n")
                elif name=="dataset_meta.json":
                    archive.writestr(name,json.dumps({"dataset_id":"","name":"","academic_period":"",
                                     "revision":1,"data_kind":"real","provenance_notes":[]},indent=2))
                else:
                    archive.writestr(name,json.dumps({"days":[],"periods":[]},indent=2))
        return Response(memory.getvalue(),media_type="application/zip",
                        headers={"Content-Disposition":"attachment; filename=campusflow-table-templates.zip"})

    @protected.get("/preparation/bulk/{job_id}")
    def bulk_status(req: Request, job_id: Id):
        service,owner=bulk_service(req)
        return service.get(owner,job_id).public()

    @protected.post("/preparation/bulk/{job_id}/control")
    async def bulk_control(req: Request, job_id: Id, body: BulkControl):
        service,owner=bulk_service(req)
        job=service.get(owner,job_id)
        await service.control(job,body.action)
        return job.public()

    @protected.post("/preparation/bulk/{job_id}/tables")
    async def bulk_tables(req: Request, job_id: Id, replace: bool = False):
        from starlette.exceptions import HTTPException
        service, owner = bulk_service(req)
        if not req.headers.get("content-type", "").lower().startswith("multipart/form-data;"):
            raise APIError(422, "ZIP_MULTIPART_REQUIRED")
        try:
            async with req.form(max_files=len(TABLES), max_fields=0, max_part_size=MAX_UPLOAD) as form:
                files = form.getlist("file")
                if not files or len(files) != len(form.multi_items()) or not all(isinstance(item, UploadFile) for item in files):
                    raise APIError(422, "ZIP_MULTIPART_REQUIRED")
                names = [item.filename or "" for item in files]
                if len(files) == 1 and names[0].lower().endswith(".zip"):
                    with tempfile.NamedTemporaryFile(dir=manager(req).state, suffix=".zip") as archive:
                        count = 0
                        while chunk := await files[0].read(64 * 1024):
                            count += len(chunk)
                            if count > MAX_UPLOAD:
                                raise APIError(413, "DATASET_TOO_LARGE")
                            archive.write(chunk)
                        archive.flush()
                        job = service.get(owner, job_id)
                        service.store_tables(job, Path(archive.name), replace=replace)
                        return job.public()
                if any("/" in name or chr(92) in name or chr(0) in name for name in names):
                    raise APIError(422, "UNSAFE_ARCHIVE_PATH")
                if len({name.casefold() for name in names}) != len(names):
                    raise APIError(422, "ARCHIVE_PATH_COLLISION")
                if any(name not in TABLE_SET for name in names):
                    raise APIError(422, "UNEXPECTED_ARCHIVE_ENTRY")
                total = 0
                payloads = {}
                for item, name in zip(files, names, strict=True):
                    buf = bytearray()
                    while chunk := await item.read(64 * 1024):
                        total += len(chunk)
                        if total > MAX_UPLOAD or len(buf) + len(chunk) > MAX_TABLE_FILE:
                            raise APIError(413, "DATASET_TOO_LARGE")
                        buf.extend(chunk)
                    payloads[name] = bytes(buf)
                job = service.get(owner, job_id)
                service.store_table_files(job, payloads, replace=replace)
                return job.public()
        except HTTPException:
            raise APIError(422, "MALFORMED_MULTIPART") from None
        except BulkArchiveError as error:
            raise APIError(422, str(error)) from None

    @protected.post("/preparation/bulk/{job_id}/tables/remove")
    def bulk_tables_remove(req: Request, job_id: Id, body: BulkTableRemove):
        service, owner = bulk_service(req)
        job = service.get(owner, job_id)
        service.remove_tables(job, body.names)
        return job.public()

    @protected.get("/preparation/bulk/{job_id}/documents/{number}")
    def bulk_document(req: Request, job_id: Id, number: int):
        service,owner=bulk_service(req)
        return service.review_data(service.get(owner,job_id),number)

    @protected.post("/preparation/bulk/{job_id}/review")
    async def bulk_review(req: Request, job_id: Id, body: BulkReview):
        service,owner=bulk_service(req)
        job=service.get(owner,job_id)
        await service.review(job,body)
        return job.public()

    @protected.post("/preparation/bulk/{job_id}/build")
    async def bulk_build(req: Request, job_id: Id, body: BulkBuild | None = None):
        service,owner=bulk_service(req)
        job=service.get(owner,job_id)
        await service.build(job, body.automatic if body else None)
        return job.public()

    @protected.get("/preparation/bulk/{job_id}/supplementary")
    def bulk_supplement_download(req: Request, job_id: Id):
        service, owner = bulk_service(req)
        job = service.get(owner, job_id)
        return FileResponse(service.supplementary_artifact(job), media_type="application/zip",
                            filename="campusflow_supplementary.zip", headers={"X-Content-SHA256": job.table_sha256})

    @protected.get("/preparation/bulk/{job_id}/supplementary/{name}")
    def bulk_supplement_preview(req: Request, job_id: Id, name: str):
        service, owner = bulk_service(req)
        return service.table_preview(service.get(owner, job_id), name)

    @protected.get("/preparation/bulk/{job_id}/dataset")
    def bulk_dataset(req: Request, job_id: Id):
        service,owner=bulk_service(req)
        job=service.get(owner,job_id)
        return FileResponse(service.artifact(job),media_type="application/zip",filename="campusflow_dataset_v1.zip",
                            headers={"X-Content-SHA256":job.archive_hash})

    @protected.post("/preparation/bulk/{job_id}/use")
    def bulk_use(req: Request, job_id: Id):
        service,owner=bulk_service(req)
        job=service.get(owner,job_id)
        service.artifact(job)
        return {"import_id":job.import_id,"fingerprint":job.fingerprint}

    @protected.post("/preparation/bulk/{job_id}/delete",status_code=204)
    def bulk_delete(req: Request, job_id: Id):
        service,owner=bulk_service(req)
        service.delete(service.get(owner,job_id))
        return Response(status_code=204)

    app.include_router(protected)
    return app
