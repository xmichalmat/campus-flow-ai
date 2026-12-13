"""Integration boundaries for the separate Format Prepper process."""
import json
from pathlib import Path
import sys
import time

from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.storage import private_read, provision


ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "components/campusflow-data-prep"
DATASET = COMPONENT / "data/demo/output/campusflow_dataset_v1.zip"
BASE = "http://127.0.0.1:8000"
P = "/api/v1"


def client(tmp_path, program):
    state = provision(tmp_path / "state")
    cli = tmp_path / "test-preparer"
    cli.write_text(f"#!{sys.executable}\n{program}")
    cli.chmod(0o700)
    app = create_app(state, preparation=(COMPONENT, cli), inventory=lambda: {})
    def auth(role):
        return {"Authorization": "Bearer " + private_read(state / f"{role}.token").decode().strip()}
    return TestClient(app, base_url=BASE), auth


def until_done(c, path, headers):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        reply = c.get(path, headers=headers)
        assert reply.status_code == 200
        job = reply.json()
        if job["state"] in {"COMPLETED", "FAILED", "CANCELLED"}:
            return job
        time.sleep(0.03)
    raise AssertionError("Preparation job timed out")


def test_prepared_job_publishes_only_verified_import(tmp_path):
    metadata = dict(status="ACCEPTED", execution_mode="prepared_reused_predictions",
                    reused_checksums_verified=True, syllabi_inspected=25, manual_corrections_applied=[1, 2, 3])
    program = f"""import json, pathlib, shutil, sys
output = pathlib.Path(sys.argv[sys.argv.index('--output') + 1])
assert output.is_absolute()
assert pathlib.Path.cwd().name == 'campusflow-data-prep'
assert pathlib.Path(sys.argv[sys.argv.index('--corrections')+1]).is_file()
output.mkdir()
shutil.copyfile({str(DATASET)!r}, output / 'campusflow_dataset_v1.zip')
print({json.dumps(metadata)!r})
"""
    c, auth = client(tmp_path, program)
    with c:
        own = auth("decision_maker")
        assert c.post(P + "/preparation/jobs", json={"mode": "prepared"}).status_code == 401
        queued = c.post(P + "/preparation/jobs", headers=own, json={"mode": "prepared"})
        assert queued.status_code == 202
        job_path = P + "/preparation/jobs/" + queued.json()["job_id"]
        assert c.get(job_path, headers=auth("operator")).status_code == 404
        job = until_done(c, job_path, own)
        assert job["state"] == "COMPLETED"
        row = c.get(P + "/imports/" + job["import_id"], headers=own).json()
        assert row["import_status"] == "ACCEPTED"
        assert job["report"]["manifest_sha256"] == row["fingerprint"]


def test_preparation_cancellation_releases_the_single_inference_slot(tmp_path):
    c, auth = client(tmp_path, "import time\ntime.sleep(30)\n")
    with c:
        own = auth("decision_maker")
        start = c.post(P + "/preparation/jobs", headers=own, json={"mode": "live_sample"})
        assert start.status_code == 202
        body = {"request_id": "control", "dataset_fingerprint": "0"*64, "local_simulation": True}
        blocked = c.post(P + "/runs", headers=own, json=body)
        assert blocked.status_code == 409 and blocked.json()["code"] == "WORKER_BUSY"
        path = P + "/preparation/jobs/" + start.json()["job_id"]
        cancelled = c.post(path + "/cancel", headers=own)
        assert cancelled.status_code == 200 and cancelled.json()["state"] == "CANCELLED"
        missing = c.post(P + "/runs", headers=own, json=body)
        assert missing.status_code == 404 and missing.json()["code"] == "DATASET_NOT_FOUND"
