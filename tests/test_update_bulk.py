"""Private ZIP handling, actual endpoint boundaries and durable recovery with a test CLI."""
from io import BytesIO
from pathlib import Path
import stat
import sys
import time
from zipfile import ZipFile, ZipInfo

from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.storage import private_read, provision

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "components/campusflow-data-prep"
BASE = "http://127.0.0.1:8000"
P = "/api/v1/preparation/bulk"


def zip_bytes(entries):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, value in entries:
            archive.writestr(name, value)
    return stream.getvalue()


def auth(state, role="decision_maker"):
    return {"Authorization": "Bearer " + private_read(state / f"{role}.token").decode().strip()}


def attempt(c, request_id, raw, headers):
    return c.post(P, params={"request_id": request_id}, files={"file": ("sample.zip", raw)}, headers=headers)


def test_bulk_upload_archives_have_isolated_auth_and_strict_inventory(tmp_path):
    state = provision(tmp_path / "state")
    app = create_app(state, preparation=(COMPONENT, Path(sys.executable)), inventory=lambda: {})
    with TestClient(app, base_url=BASE) as c:
        key = auth(state)
        entries = [(f"nested/sample-{i}.pdf", f"%PDF-1.4 example fixture {i}".encode()) for i in range(113)]
        raw = zip_bytes(entries)
        assert attempt(c, "own", raw, {}).status_code == 401
        r = attempt(c, "own", raw, key)
        assert r.status_code == 201
        job = r.json()
        assert job["counts"]["discovered"] == 113 and job["counts"]["failed"] == 0
        assert attempt(c, "own", raw, key).json()["job_id"] == job["job_id"]
        url = f"{P}/{job['job_id']}"
        assert c.get(url, headers=auth(state, "operator")).status_code == 404
        assert "filename" not in job["documents"][0]
        assert c.post(url + "/build", headers=key).json()["code"] == "MISSING_SUPPLEMENTARY_TABLES"
        assert attempt(c, "own", zip_bytes(entries[:1]), key).status_code == 409
        unsafe = attempt(c, "unsafe", zip_bytes([("../x.pdf", b"%PDF-")]), key)
        assert unsafe.status_code == 422 and unsafe.json()["code"] == "UNSAFE_ARCHIVE_PATH"
        collision = attempt(c, "duplicate-names", zip_bytes([("A.pdf", b"%PDF-"), ("a.pdf", b"%PDF-")]), key)
        assert collision.status_code == 422 and collision.json()["code"] == "ARCHIVE_PATH_COLLISION"
        link = ZipInfo("link.pdf")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        assert attempt(c, "symlink", zip_bytes([(link, b"%PDF-")]), key).status_code == 422
        malformed = attempt(c, "bad-pdf", zip_bytes([("x.pdf", b"no header")]), key).json()
        assert malformed["documents"][0]["state"] == "INVALID_PDF"
        classified = c.post("/api/v1/datasets/import", files={"file": ("sample.zip", raw)}, headers=key)
        assert classified.json()["issues"][0]["code"] == "SYLLABUS_ZIP_REQUIRES_PREPARATION"
        assert c.post(url + "/delete", headers=key).status_code == 204
        assert c.get(url, headers=key).status_code == 404
        pdfs = [("file", ("a.pdf", b"%PDF-1.4 fixture A", "application/pdf")),
                ("file", ("b.pdf", b"%PDF-1.4 fixture B", "application/pdf"))]
        multi = c.post(P, params={"request_id":"direct-pdfs"}, headers=key, files=pdfs)
        assert multi.status_code == 201 and multi.json()["counts"]["discovered"] == 2
        same = c.post(P, params={"request_id":"direct-pdfs"}, headers=key, files=pdfs)
        assert same.json()["job_id"] == multi.json()["job_id"]
        duplicate = c.post(P, params={"request_id":"duplicate-pdfs"}, headers=key, files=pdfs[:1]*2)
        assert duplicate.json()["code"] == "ARCHIVE_PATH_COLLISION"


def wait_state(c, url, key, predicate):
    until = time.monotonic() + 10
    while time.monotonic() < until:
        result = c.get(url, headers=key)
        assert result.status_code == 200
        job = result.json()
        if predicate(job):
            return job
        time.sleep(0.035)
    raise AssertionError("Bulk job did not reach expected state")


def test_bulk_pause_and_restart_skip_already_completed_document(tmp_path):
    state = provision(tmp_path / "state")
    cli = tmp_path / "extraction-test-cli"
    cli.write_text(f"""#!{sys.executable}
import hashlib,json,pathlib,sys,time
doc=pathlib.Path(sys.argv[sys.argv.index("parse")+1])
time.sleep(0.4 if doc.name == 'a.pdf' else 1.0)
print(json.dumps({{"provider_name":"ollama","model_id":"qwen3.5:9b",
 "input_hashes":{{doc.name:hashlib.sha256(doc.read_bytes()).hexdigest()}},
 "documents_succeeded":1,"drafts_total":1,"drafts_requiring_review":0}}))
""")
    cli.chmod(0o700)
    def app():
        return create_app(state, preparation=(COMPONENT, cli), inventory=lambda: {"qwen3.5:9b": "test-digest"})

    key = auth(state)
    items = [("a.pdf", b"%PDF-1.4 example A"), ("b.pdf", b"%PDF-1.4 example B")]
    with TestClient(app(), base_url=BASE) as c:
        job = attempt(c, "resume", zip_bytes(items), key).json()
        url = P + "/" + job["job_id"]
        assert c.post(url + "/control", headers=key, json={"action": "START"}).status_code == 200
        wait_state(c, url, key, lambda job: job["documents"][0]["state"] == "RUNNING")
        assert c.post(url + "/control", headers=key, json={"action": "PAUSE"}).status_code == 200
        paused = wait_state(c, url, key, lambda job: job["state"] == "PAUSED")
        assert paused["counts"]["accepted"] == 1
        assert paused["documents"][0]["attempts"] == 1
    with TestClient(app(), base_url=BASE) as c:
        assert c.get(url, headers=key).json()["state"] == "PAUSED"
        assert c.post(url + "/control", headers=key, json={"action": "RESUME"}).status_code == 200
        done = wait_state(c, url, key, lambda job: job["state"] == "REVIEW")
        assert done["counts"]["accepted"] == 2
        assert [doc["attempts"] for doc in done["documents"]] == [1, 1]


def test_bulk_cancel_preserves_completed_documents_and_retry_is_bounded(tmp_path):
    state = provision(tmp_path / "state")
    cli = tmp_path / "extraction-retry-test-cli"
    cli.write_text(f"""#!{sys.executable}
import hashlib,json,pathlib,sys,time
doc=pathlib.Path(sys.argv[sys.argv.index("parse")+1])
run=sys.argv[sys.argv.index("--run-id")+1]
if doc.name == 'b.pdf' and run.endswith('-1'):
    time.sleep(20)
success=doc.name=='a.pdf'
print(json.dumps({{"provider_name":"ollama","model_id":"qwen3.5:9b",
 "input_hashes":{{doc.name:hashlib.sha256(doc.read_bytes()).hexdigest()}},
 "documents_succeeded":int(success),"drafts_total":int(success),"drafts_requiring_review":0}}))
sys.exit(0 if success else 1)
""")
    cli.chmod(0o700)
    app = create_app(state, preparation=(COMPONENT, cli), inventory=lambda: {"qwen3.5:9b": "test-digest"})
    key = auth(state)
    items = [("a.pdf", b"%PDF-1.4 example A"), ("b.pdf", b"%PDF-1.4 example B")]
    with TestClient(app, base_url=BASE) as c:
        job = attempt(c, "cancel", zip_bytes(items), key).json()
        url = P + "/" + job["job_id"]
        assert c.post(url + "/control", headers=key, json={"action": "START"}).status_code == 200
        wait_state(c, url, key, lambda job: job["documents"][1]["state"] == "RUNNING")
        cancelled = c.post(url + "/control", headers=key, json={"action": "CANCEL"}).json()
        assert cancelled["state"] == "CANCELLED"
        assert [doc["state"] for doc in cancelled["documents"]] == ["ACCEPTED", "INTERRUPTED"]
        assert c.post(url + "/control", headers=key, json={"action": "RESUME"}).status_code == 200
        result = wait_state(c, url, key, lambda job: job["state"] == "REVIEW")
        assert [doc["attempts"] for doc in result["documents"]] == [1, 2]
        assert [doc["state"] for doc in result["documents"]] == ["ACCEPTED", "FAILED"]
        assert c.post(url + "/control", headers=key, json={"action": "RETRY"}).json()["code"] == "NO_RETRYABLE_DOCUMENTS"
