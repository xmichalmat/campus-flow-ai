"""Private, restartable extraction jobs. The parser runs in its independent environment."""
import asyncio
from hashlib import sha256
import json
import shutil
from pathlib import Path
import tempfile
from time import monotonic, time
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, StringConstraints

from .bulk_archive import TABLES, TABLE_SET, extract_pdfs, extract_tables, inspect_table_directory, inspect_table_file
from .contracts import Strict
from .manager import APIError
from .preparation import DATASET, PreparationError
from .settings import write_private_json
from .storage import private_directory, private_read

RETRY_LIMIT = 2
DOCUMENT_SECONDS = 240
MAX_JOB_SECONDS = 8 * 60 * 60
MAX_JOBS = 24


class Document(Strict):
    number: int
    name: str
    filename: str = Field(exclude=True)
    sha256: str
    bytes: int
    state: str
    duplicate_of: int | None = None
    attempts: int = 0
    run: str | None = None
    problem: str | None = None
    seconds: float = 0.0


class BulkJob(Strict):
    job_id: str
    owner: str
    archive_sha256: str
    created_at: float
    state: str = "INVENTORIED"
    documents: list[Document]
    runtime: dict | None = None
    table_generation: str | None = None
    missing_tables: list[str] = Field(default_factory=lambda: list(TABLES))
    uploaded_tables: list[dict] = Field(default_factory=list)
    table_issues: list[dict] = Field(default_factory=list)
    output_generation: str | None = None
    import_id: str | None = None
    fingerprint: str | None = None
    archive_hash: str | None = None
    table_sha256: str | None = None
    supplement: dict | None = None
    feasibility: dict | None = None
    issues: list[dict] = Field(default_factory=list)
    started_at: float | None = None
    elapsed_seconds: float = 0.0

    def public(self):
        data = self.model_dump(exclude={"owner","table_generation","output_generation","started_at"})
        if self.started_at is not None:
            data["elapsed_seconds"] += max(0, time()-self.started_at)
        states = [doc.state for doc in self.documents]
        data["counts"] = {
            "discovered": len(states),
            "processed": sum(s in {"ACCEPTED","REVIEW","FAILED","NEEDS_OCR"} for s in states),
            "accepted": states.count("ACCEPTED"), "review": states.count("REVIEW"),
            "failed": sum(states.count(s) for s in ("FAILED","NEEDS_OCR","INVALID_PDF")),
            "duplicates": states.count("DUPLICATE"),
        }
        return data


class AutomaticSupplement(Strict):
    approved: bool
    synthetic_sources_attested: bool = False
    profile: Annotated[dict[str, int], Field(max_length=9)]


class BulkBuild(Strict):
    automatic: AutomaticSupplement | None = None


class BulkTableRemove(Strict):
    names: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=64)]], Field(max_length=16)] = Field(default_factory=list)


class BulkControl(Strict):
    action: Literal["START","PAUSE","RESUME","CANCEL","RETRY"]


class BulkReview(Strict):
    document_number: Annotated[int, Field(ge=1, le=256)]
    draft_id: Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9._:-]{1,160}$")]
    reason: Annotated[str, StringConstraints(min_length=1,max_length=500)]
    edits: Annotated[list[dict], Field(max_length=32)] = Field(default_factory=list)
    decision: Literal["approve","needs_review","reject"] | None = None


class Bulk:
    def __init__(self, preparation):
        self.preparation = preparation
        self.manager = preparation.manager
        self.root = private_directory(preparation.state / "bulk-jobs")
        self.active = None
        self.task = None
        self.shutting_down = False
        for directory in self.root.iterdir():
            if len(directory.name)!=32 or any(ch not in "0123456789abcdef" for ch in directory.name):
                continue
            try:
                job = self.load(directory.name)
            except APIError:
                continue
            if job.state in {"RUNNING","PAUSE_PENDING","BUILDING","APPLYING_REVIEW"}:
                self.interrupt(job)

    def home(self, job):
        return self.root / job.job_id

    def save(self, job, directory=None):
        data = job.model_dump()
        for row, doc in zip(data["documents"],job.documents,strict=True):
            row["filename"] = doc.filename
        # The persisted form includes the safe internal file alias, unlike the public projection.
        class Envelope(Strict):
            job: dict
        write_private_json((directory or self.home(job)) / "job.json", Envelope(job=data))

    def load(self, identifier):
        try:
            directory = private_directory(self.root / identifier) if (self.root / identifier).is_dir() else None
            if directory is not None:
                job = BulkJob.model_validate(json.loads(private_read(directory / "job.json"))["job"])
                if job.table_generation and not job.uploaded_tables:
                    tdir = directory / job.table_generation
                    if tdir.is_dir() and not tdir.is_symlink():
                        job.uploaded_tables, job.table_issues = inspect_table_directory(tdir)
                return job
        except (FileNotFoundError, PermissionError, ValueError, KeyError):
            pass
        raise APIError(404,"PREPARATION_JOB_NOT_FOUND")

    def get(self, owner, identifier):
        job = self.active if self.active and self.active.job_id == identifier else self.load(identifier)
        if job.owner != owner:
            raise APIError(404,"PREPARATION_JOB_NOT_FOUND")
        return job

    def list(self, owner):
        jobs = []
        for directory in self.root.iterdir():
            if len(directory.name) != 32 or any(ch not in "0123456789abcdef" for ch in directory.name):
                continue
            try:
                job = self.get(owner,directory.name)
            except APIError:
                continue
            row = job.public()
            row.pop("documents")
            jobs.append(row)
        return sorted(jobs,key=lambda row:row["created_at"],reverse=True)

    def create(self, owner, request_id, path):
        digest = sha256(path.read_bytes()).hexdigest()
        identifier = sha256((owner+"\0"+request_id).encode()).hexdigest()[:32]
        destination = self.root / identifier
        if destination.exists():
            existing = self.get(owner,identifier)
            if existing.archive_sha256!=digest:
                raise APIError(409,"PREPARATION_REQUEST_CHANGED")
            return existing
        if not self.preparation.available:
            raise APIError(503,"PREPARATION_CLI_UNAVAILABLE")
        if sum(1 for child in self.root.iterdir() if len(child.name)==32) >= MAX_JOBS:
            raise APIError(429,"PREPARATION_STORAGE_LIMIT")
        with tempfile.TemporaryDirectory(dir=self.root,prefix=".upload-") as staging:
            job_root = private_directory(Path(staging)/"job")
            documents = extract_pdfs(path,private_directory(job_root/"pdfs"))
            job = BulkJob(job_id=identifier,owner=owner,created_at=time(),archive_sha256=digest,
                          documents=[Document(**row) for row in documents])
            self.save(job,job_root)
            job_root.rename(destination)
        return job

    def model_binding(self):
        runtime = self.manager.preparation_runtime()
        root = self.preparation.root
        parser = root / "src/campusflow_prep"
        files = [root/"pyproject.toml", root/"config/default.yaml",
                 *sorted((root/"prompts").glob("*.md")), *sorted((root/"schemas").glob("*.json")),
                 *sorted(path for directory in ("extractors", "pipeline", "models", "llm")
                         for path in (parser/directory).glob("*.py"))]
        resources = {str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest() for path in files}
        runtime["resources_sha256"] = sha256(json.dumps(resources, sort_keys=True).encode()).hexdigest()
        return runtime

    def invalidate(self, job):
        job.output_generation = job.import_id = job.fingerprint = job.archive_hash = None
        job.table_sha256 = job.supplement = job.feasibility = None
        job.issues = []

    def _commit_tables(self, job, incoming_dir, *, replace=False):
        root = self.home(job)
        incoming_entries, incoming_issues = inspect_table_directory(incoming_dir)
        if not incoming_entries:
            raise APIError(422, "ARCHIVE_NO_FILES")
        if incoming_issues:
            raise APIError(422, "INVALID_SUPPLEMENTARY_TABLE", issues=incoming_issues[:50])
        with tempfile.TemporaryDirectory(dir=root, prefix=".tables-merge-") as staging:
            generation = uuid4().hex
            target = private_directory(Path(staging) / "tables")
            if not replace and job.table_generation:
                existing_dir = root / job.table_generation
                if existing_dir.is_dir() and not existing_dir.is_symlink():
                    for name in TABLES:
                        src = existing_dir / name
                        if src.is_file() and not src.is_symlink():
                            shutil.copyfile(src, target / name)
            for meta in incoming_entries:
                shutil.copyfile(incoming_dir / meta["name"], target / meta["name"])
            entries, issues = inspect_table_directory(target)
            missing = [name for name in TABLES if not (target / name).is_file()]
            target.rename(root / generation)
        self.invalidate(job)
        job.table_generation = generation
        job.missing_tables = missing
        job.uploaded_tables = entries
        job.table_issues = issues
        if job.state == "DATASET_READY":
            job.state = "REVIEW"
        self.save(job)

    def store_tables(self, job, path, *, replace=False):
        self.require_idle_job(job)
        root = self.home(job)
        with tempfile.TemporaryDirectory(dir=root, prefix=".tables-in-") as incoming:
            incoming_dir = private_directory(Path(incoming) / "tables")
            extract_tables(path, incoming_dir)
            self._commit_tables(job, incoming_dir, replace=replace)

    def store_table_files(self, job, files_map, *, replace=False):
        self.require_idle_job(job)
        root = self.home(job)
        with tempfile.TemporaryDirectory(dir=root, prefix=".tables-in-") as incoming:
            incoming_dir = private_directory(Path(incoming) / "tables")
            for name, raw in files_map.items():
                if name not in TABLE_SET:
                    raise APIError(422, "UNEXPECTED_ARCHIVE_ENTRY")
                with (incoming_dir / name).open("xb") as output:
                    output.write(raw)
            self._commit_tables(job, incoming_dir, replace=replace)

    def remove_tables(self, job, names=None):
        self.require_idle_job(job)
        root = self.home(job)
        remove_set = set(names or ())
        if remove_set - TABLE_SET:
            raise APIError(404, "PREPARATION_TABLE_NOT_FOUND")
        self.invalidate(job)
        if not remove_set or not job.table_generation:
            job.table_generation = None
            job.missing_tables = list(TABLES)
            job.uploaded_tables = []
            job.table_issues = []
        else:
            existing_dir = root / job.table_generation
            kept = [
                name for name in TABLES
                if name not in remove_set and (existing_dir / name).is_file() and not (existing_dir / name).is_symlink()
            ]
            if not kept:
                job.table_generation = None
                job.missing_tables = list(TABLES)
                job.uploaded_tables = []
                job.table_issues = []
            else:
                with tempfile.TemporaryDirectory(dir=root, prefix=".tables-rm-") as staging:
                    generation = uuid4().hex
                    target = private_directory(Path(staging) / "tables")
                    for name in kept:
                        shutil.copyfile(existing_dir / name, target / name)
                    entries, issues = inspect_table_directory(target)
                    missing = [name for name in TABLES if not (target / name).is_file()]
                    target.rename(root / generation)
                job.table_generation = generation
                job.missing_tables = missing
                job.uploaded_tables = entries
                job.table_issues = issues
        if job.state == "DATASET_READY":
            job.state = "REVIEW"
        self.save(job)

    @staticmethod
    def require_idle_job(job):
        if job.state in {"RUNNING","PAUSE_PENDING","BUILDING","APPLYING_REVIEW"}:
            raise APIError(409,"PREPARATION_JOB_ACTIVE")

    def finish_timer(self, job):
        if job.started_at is not None:
            job.elapsed_seconds += max(0,time()-job.started_at)
            job.started_at = None

    def interrupt(self, job, state="INTERRUPTED"):
        self.finish_timer(job)
        for doc in job.documents:
            if doc.state=="RUNNING":
                doc.state="INTERRUPTED"
        job.state=state
        self.save(job)

    async def control(self, job, action):
        active=self.active is job and self.task and not self.task.done()
        if action=="PAUSE" and active and job.state=="RUNNING":
            job.state="PAUSE_PENDING"
            self.save(job)
            return
        if action=="CANCEL" and active:
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)
            if job.state!="CANCELLED":
                self.interrupt(job,"CANCELLED")
            return
        states={"START":{"INVENTORIED"},"RESUME":{"PAUSED","INTERRUPTED","CANCELLED"},"RETRY":{"REVIEW","FAILED"}}
        if action not in states or job.state not in states[action] or self.task and not self.task.done():
            raise APIError(409,"PREPARATION_ACTION_NOT_AVAILABLE")
        bindings = self.model_binding()
        if job.runtime is not None and bindings != job.runtime:
            raise APIError(409,"PREPARATION_CONFIGURATION_CHANGED")
        pending=[doc for doc in job.documents if doc.state in (
            {"FAILED"} if action=="RETRY" else {"PENDING","INTERRUPTED"}) and doc.attempts<RETRY_LIMIT]
        if not pending:
            raise APIError(409,"NO_RETRYABLE_DOCUMENTS")
        self.manager.reserve_preparation_inference()
        try:
            for doc in pending:
                doc.state="PENDING"
            self.invalidate(job)
            job.runtime=bindings
            job.state="RUNNING"
            job.started_at=time()
            self.save(job)
            self.active=job
            self.task=asyncio.create_task(self.run(job))
        except BaseException:
            self.manager.release_preparation_inference()
            raise
        self.task.add_done_callback(lambda _:self.manager.release_preparation_inference())

    async def run(self, job):
        root = self.home(job)
        try:
            for doc in job.documents:
                if job.state=="PAUSE_PENDING":
                    job.state="PAUSED"
                    break
                if doc.state!="PENDING":
                    continue
                remaining = min(MAX_JOB_SECONDS,len(job.documents)*DOCUMENT_SECONDS*RETRY_LIMIT)
                remaining -= job.elapsed_seconds + time()-job.started_at
                if remaining <= 1:
                    job.issues=[{"code":"PREPARATION_JOB_BUDGET"}]
                    job.state="FAILED"
                    break
                file = root/"pdfs"/str(doc.number)/doc.filename
                if file.is_symlink() or sha256(file.read_bytes()).hexdigest()!=doc.sha256:
                    doc.problem,doc.state="INPUT_HASH_CHANGED","FAILED"
                    self.save(job)
                    continue
                doc.attempts+=1
                doc.run=f"doc-{doc.number}-{doc.attempts}"
                doc.state="RUNNING"
                start=monotonic()
                self.save(job)
                try:
                    result = await self.preparation.invoke(root, [
                        "--runs-dir",str(root/"runs"),"parse",str(file),"--run-id",doc.run,
                        "--provider",job.runtime["provider"],"--model",job.runtime["model"],
                        "--temperature",str(job.runtime["temperature"]),
                    ],min(DOCUMENT_SECONDS,remaining),allow_rejected=True)
                    if (result.get("provider_name")!=job.runtime["provider"] or
                            result.get("model_id")!=job.runtime["model"] or
                            set(result.get("input_hashes",{}).values())!={doc.sha256}):
                        raise PreparationError("EXTRACTION_IDENTITY_MISMATCH")
                    if result.get("documents_needs_ocr"):
                        doc.problem,doc.state="NEEDS_OCR","NEEDS_OCR"
                    elif result.get("documents_succeeded")!=1 or not result.get("drafts_total"):
                        doc.problem,doc.state="DOCUMENT_EXTRACTION_FAILED","FAILED"
                    else:
                        doc.problem=None
                        doc.state="REVIEW" if result.get("drafts_requiring_review") else "ACCEPTED"
                except TimeoutError:
                    doc.problem,doc.state="DOCUMENT_TIMEOUT","FAILED"
                except (PreparationError,ValueError,OSError) as exc:
                    doc.problem,doc.state=(str(exc) if isinstance(exc,PreparationError) else "DOCUMENT_EXTRACTION_FAILED"),"FAILED"
                doc.seconds+=monotonic()-start
                self.save(job)
            if job.state in {"RUNNING","PAUSE_PENDING"}:
                job.state="REVIEW"
            self.finish_timer(job)
            self.save(job)
        except asyncio.CancelledError:
            self.interrupt(job,"INTERRUPTED" if self.shutting_down else "CANCELLED")
            raise
        except Exception:
            self.interrupt(job,"FAILED")
            job.issues=[{"code":"PREPARATION_FAILED"}]
            self.save(job)

    async def close(self):
        self.shutting_down=True
        if self.task and not self.task.done():
            self.task.cancel()
            await asyncio.gather(self.task,return_exceptions=True)

    def document(self, job, number):
        if not 1<=number<=len(job.documents):
            raise APIError(404,"PREPARATION_DOCUMENT_NOT_FOUND")
        doc = job.documents[number-1]
        if doc.state not in {"ACCEPTED","REVIEW"} or doc.run is None:
            raise APIError(409,"EXTRACTION_RESULT_UNAVAILABLE")
        directory = self.home(job)/"runs"/doc.run
        return doc,directory

    def review_data(self, job, number):
        doc, directory=self.document(job,number)
        def rows(folder,pattern):
            return [json.loads(p.read_bytes()) for p in sorted((directory/folder).glob(pattern))
                    if not p.is_symlink() and p.stat().st_size<=1024*1024]
        return {"sha256":doc.sha256,"drafts":rows("drafts","*.json"),"validation":rows("validations","*.json")}

    async def review(self, job, body):
        self.require_idle_job(job)
        doc,_ = self.document(job,body.document_number)
        if not any(row["draft_id"]==body.draft_id for row in self.review_data(job,body.document_number)["drafts"]):
            raise APIError(422,"INVALID_OR_STALE_CORRECTION")
        previous=job.state
        job.state="APPLYING_REVIEW"
        self.save(job)
        root=self.home(job)
        try:
            with tempfile.TemporaryDirectory(dir=root,prefix=".review-") as staging:
                request=Path(staging)/"review.json"
                request.write_text(json.dumps(body.model_dump()|{"expected_source_sha256":doc.sha256}))
                result=await self.preparation.invoke(root, [
                    "--runs-dir",str(root/"runs"),"bulk-review","--run-id",doc.run,
                    "--review-file",str(request),
                ],30,allow_rejected=True)
                if result.get("status")=="REJECTED":
                    raise APIError(422,"INVALID_OR_STALE_CORRECTION")
            self.invalidate(job)
            validators=self.review_data(job,body.document_number)["validation"]
            doc.state="ACCEPTED" if validators and all(
                row.get("validation_status") not in {"invalid","INVALID"}
                and not row.get("requires_manual_review") for row in validators) else "REVIEW"
            previous="REVIEW"
            return result
        finally:
            job.state=previous
            self.save(job)

    async def build(self, job, automatic=None):
        self.require_idle_job(job)
        if automatic is not None and not automatic.approved:
            raise APIError(422, "SYNTHETIC_SUPPLEMENTATION_APPROVAL_REQUIRED")
        if automatic is None and (job.missing_tables or job.table_generation is None):
            raise APIError(422,"MISSING_SUPPLEMENTARY_TABLES")
        if not any(d.state in {"ACCEPTED","REVIEW"} for d in job.documents) or any(
                d.state not in {"ACCEPTED","REVIEW","DUPLICATE"} for d in job.documents):
            raise APIError(409,"EXTRACTION_INCOMPLETE")
        self.invalidate(job)
        job.state="BUILDING"
        self.save(job)
        root=self.home(job)
        try:
            with tempfile.TemporaryDirectory(dir=root,prefix=".build-") as staging:
                request=Path(staging)/"records.json"
                request.write_text(json.dumps([{"run_id":doc.run,"sha256":doc.sha256} for doc in job.documents if doc.run]))
                output=Path(staging)/"output"
                arguments = ["--runs-dir", str(root/"runs"), "bulk-build", "--records", str(request),
                             "--output", str(output)]
                if job.table_generation is not None:
                    arguments += ["--tables", str(root/job.table_generation)]
                if automatic is not None:
                    profile = Path(staging)/"profile.json"
                    profile.write_text(automatic.model_dump_json())
                    arguments += ["--auto-profile", str(profile)]
                reply = await self.preparation.invoke(root, arguments, 120, allow_rejected=True)
                if reply.get("status")!="ACCEPTED":
                    job.issues=reply.get("issues",[])[:100]
                    return
                archive=output/DATASET
                if not archive.is_file() or archive.is_symlink() or archive.stat().st_size>16*1024*1024:
                    raise APIError(422,"INVALID_GENERATED_DATASET")
                digest=sha256(archive.read_bytes()).hexdigest()
                if digest!=reply.get("sha256"):
                    raise APIError(422,"GENERATED_DATASET_CHECKSUM_MISMATCH")
                accepted=await asyncio.to_thread(self.manager.import_file,archive)
                if accepted["import_status"]!="ACCEPTED":
                    job.issues=accepted["issues"][:100]
                    return
                if automatic is not None or reply.get("table_sha256"):
                    table_zip = output/"campusflow_supplementary.zip"
                    if (not table_zip.is_file() or table_zip.is_symlink() or table_zip.stat().st_size>16*1024*1024
                            or sha256(table_zip.read_bytes()).hexdigest() != reply.get("table_sha256")
                            or not reply.get("supplement") or not reply.get("feasibility")):
                        raise APIError(422, "GENERATED_TABLES_UNVERIFIED")
                name=uuid4().hex
                output.rename(root/name)
                job.table_sha256 = reply.get("table_sha256")
                job.supplement = reply.get("supplement")
                job.feasibility = reply.get("feasibility")
                job.output_generation=name
                job.fingerprint=accepted["fingerprint"]
                job.import_id=accepted["import_id"]
                job.archive_hash=digest
                job.state="DATASET_READY"
        finally:
            if job.state=="BUILDING":
                job.state="REVIEW"
            self.save(job)

    def delete(self,job):
        self.require_idle_job(job)
        directory=private_directory(self.home(job))
        if directory.parent!=self.root or directory.is_symlink():
            raise APIError(409,"PREPARATION_JOB_PATH_INVALID")
        shutil.rmtree(directory)
        if self.active is job:
            self.active=None

    def artifact(self,job):
        if job.state!="DATASET_READY" or job.output_generation is None:
            raise APIError(409,"CURRENT_DATASET_UNAVAILABLE")
        p=self.home(job)/job.output_generation/DATASET
        if not p.is_file() or p.is_symlink() or sha256(p.read_bytes()).hexdigest()!=job.archive_hash:
            raise APIError(409,"GENERATED_DATASET_CHECKSUM_MISMATCH")
        return p

    def supplementary_artifact(self, job):
        location = self.artifact(job).parent / "campusflow_supplementary.zip"
        if (job.table_sha256 is None or not location.is_file() or location.is_symlink()
                or sha256(location.read_bytes()).hexdigest() != job.table_sha256):
            raise APIError(409, "GENERATED_TABLES_UNAVAILABLE")
        return location

    def table_preview(self, job, name):
        from zipfile import ZipFile
        if name not in TABLES:
            raise APIError(404, "PREPARATION_TABLE_NOT_FOUND")
        if job.state == "DATASET_READY" and job.table_sha256 is not None:
            with ZipFile(self.supplementary_artifact(job)) as archive, archive.open(name) as stream:
                prefix = stream.read(16385)
        elif job.table_generation is not None:
            path = self.home(job) / job.table_generation / name
            if not path.is_file() or path.is_symlink():
                raise APIError(404, "PREPARATION_TABLE_NOT_FOUND")
            with path.open("rb") as stream:
                prefix = stream.read(16385)
        else:
            raise APIError(409, "GENERATED_TABLES_UNAVAILABLE")
        truncated = len(prefix) > 16384
        return {"name": name, "text": prefix[:16384].decode("utf-8", errors="replace"), "truncated": truncated}
