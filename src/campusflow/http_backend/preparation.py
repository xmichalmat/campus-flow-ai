"""Run the bundled standalone preparation CLI in isolated local jobs."""
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import tempfile
from typing import Literal
from uuid import uuid4
from zipfile import ZipFile

from .contracts import Strict

RUN = "demo_seed42_matched_25pdf_v1"
DATASET = "campusflow_dataset_v1.zip"
MANIFEST_HASH = "5b3b4b3abf1a33d5163fe5b4b1c351f96a746acc70750afd11703c15f9756f10"
OUTPUT_LIMIT = 1024 * 1024


class PreparationError(Exception):
    pass


class PreparationRequest(Strict):
    mode: Literal["prepared", "live_sample"]


class PreparationJob(Strict):
    job_id: str
    mode: Literal["prepared", "live_sample"]
    state: Literal["QUEUED", "RUNNING", "VALIDATING", "COMPLETED", "FAILED", "CANCELLED"]
    outcome: str | None = None
    import_id: str | None = None
    report: dict | None = None


class Preparation:
    def __init__(self, state, root, cli, manager):
        self.state = state.resolve()
        self.root = root.resolve()
        self.cli = cli.absolute()
        self.manager = manager
        self.jobs = {}
        self.task = None
        self.active_id = None

    @property
    def available(self):
        return self.cli.is_file() and os.access(self.cli, os.X_OK) and (self.root / "pyproject.toml").is_file()

    def start(self, owner, mode):
        if not self.available or (self.task and not self.task.done()):
            return None
        if mode == "live_sample":
            self.manager.reserve_preparation_inference()
        job_id = uuid4().hex
        job = PreparationJob(job_id=job_id, mode=mode, state="QUEUED")
        self.jobs[job_id] = (owner, job)
        if len(self.jobs) > 32:
            self.jobs.pop(next(iter(self.jobs)))
        self.active_id = job_id
        self.task = asyncio.create_task(self.run(job))
        if mode == "live_sample":
            self.task.add_done_callback(lambda _: self.manager.release_preparation_inference())
        return job

    def get(self, owner, job_id):
        row = self.jobs.get(job_id)
        return row[1] if row and row[0] == owner else None

    async def cancel(self, job):
        if job.job_id == self.active_id and self.task and not self.task.done():
            if job.state != "VALIDATING":
                self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            if job.state in {"QUEUED", "RUNNING"}:
                job.state, job.outcome = "CANCELLED", "CANCELLED_BY_OPERATOR"

    async def close(self):
        if self.active_id is not None:
            await self.cancel(self.jobs[self.active_id][1])

    async def stop_process(self, process):
        if process.returncode is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), 4)
        except TimeoutError:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            await process.wait()

    async def invoke(self, job_dir, arguments, timeout, *, allow_rejected=False):
        environment = {
            "PATH": os.defpath,
            "HOME": str(job_dir),
            "TMPDIR": str(job_dir),
            "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1",
            "LANG": "en_US.UTF-8",
        }
        launch = asyncio.create_task(asyncio.create_subprocess_exec(
            str(self.cli), *arguments, cwd=self.root, env=environment,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,
        ))
        try:
            process = await asyncio.shield(launch)
        except asyncio.CancelledError:
            try:
                process = await launch
            except OSError:
                raise
            await self.stop_process(process)
            raise
        try:
            async with asyncio.timeout(timeout):
                parts = bytearray()
                while chunk := await process.stdout.read(65536):
                    parts.extend(chunk)
                    if len(parts) > OUTPUT_LIMIT:
                        raise PreparationError("PREPARATION_OUTPUT_TOO_LARGE")
                code = await process.wait()
            if code and not (code == 1 and allow_rejected):
                raise PreparationError({1: "PREPARATION_REJECTED", 2: "PREPARATION_USAGE_OR_SECURITY_ERROR"}.get(
                    code, "PREPARATION_PROCESS_FAILED"))
            data = json.loads(parts)
            if not isinstance(data, dict):
                raise PreparationError("INVALID_PREPARATION_OUTPUT")
            return data
        finally:
            await self.stop_process(process)

    def verify_prepared(self, path):
        if not path.is_file() or path.is_symlink() or path.stat().st_size > OUTPUT_LIMIT:
            raise PreparationError("INVALID_PREPARED_ARTIFACT")
        with ZipFile(path) as archive:
            entries = archive.infolist()
            if len(entries) != 12 or sum(e.file_size for e in entries) > OUTPUT_LIMIT:
                raise PreparationError("INVALID_PREPARED_ARTIFACT")
            if sha256(archive.read("catalog_manifest.json")).hexdigest() != MANIFEST_HASH:
                raise PreparationError("PREPARED_MANIFEST_MISMATCH")
        # The canonical importer verifies the manifest, every member and scheduling semantics.
        report = self.manager.import_file(path)
        if report["import_status"] != "ACCEPTED" or report["fingerprint"] != MANIFEST_HASH:
            raise PreparationError("PREPARED_IMPORT_REJECTED")
        return report["import_id"]

    async def run(self, job):
        job.state = "RUNNING"
        try:
            with tempfile.TemporaryDirectory(prefix="prep-", dir=self.state) as directory:
                work = Path(directory).resolve()
                runs = work / "runs"
                demo = self.root / "data/demo/input"
                if job.mode == "prepared":
                    job_input = work / "input"
                    shutil.copytree(demo, job_input)
                    shutil.copytree(self.root / "data/output/runs" / RUN, runs / RUN)
                    output = work / "output"
                    report = await self.invoke(work, [
                        "--runs-dir", str(runs), "demo", "--input", str(job_input),
                        "--output", str(output), "--reuse-run-id", RUN,
                        "--corrections", str(job_input / "manual_corrections.json"),
                    ], 90)
                    if (report.get("status"), report.get("execution_mode"), report.get("reused_checksums_verified")) != (
                        "ACCEPTED", "prepared_reused_predictions", True,
                    ):
                        raise PreparationError("PREPARED_REUSE_NOT_VERIFIED")
                    job.state = "VALIDATING"
                    job.import_id = await asyncio.to_thread(self.verify_prepared, output / DATASET)
                    job.report = {"syllabi": report["syllabi_inspected"],
                                  "corrections": len(report["manual_corrections_applied"]),
                                  "manifest_sha256": MANIFEST_HASH}
                    job.outcome = "PREPARED_DATASET_IMPORTED"
                else:
                    sample = work / "sample.pdf"
                    shutil.copyfile(demo / "syllabi/MOCK-122105.pdf", sample)
                    runtime = self.manager.preparation_runtime(require_available=False)
                    report = await self.invoke(work, [
                        "--runs-dir", str(runs), "live-demo", str(sample), "--run-id", job.job_id,
                        "--provider", runtime["provider"], "--model", runtime["model"],
                        "--temperature", str(runtime["temperature"]),
                    ], 240)
                    job.report = {key: report[key] for key in (
                        "documents_total", "documents_succeeded", "documents_failed", "model", "requested_temperature",
                    ) if key in report}
                    job.outcome = "EXTRACTION_REVIEW_REQUIRED"
            job.state = "COMPLETED"
        except asyncio.CancelledError:
            job.state, job.outcome = "CANCELLED", "CANCELLED_BY_OPERATOR"
            raise
        except TimeoutError:
            job.state, job.outcome = "FAILED", "PREPARATION_TIMEOUT"
        except PreparationError as error:
            job.state, job.outcome = "FAILED", str(error)
        except (ValueError, KeyError):
            job.state, job.outcome = "FAILED", "INVALID_PREPARATION_OUTPUT"
        except Exception:
            job.state, job.outcome = "FAILED", "PREPARATION_FAILED"
