"""WP1 regressions: supplementary table ZIP/individual CSV+JSON uploads, merge/replace, preview, safety."""
from io import BytesIO
import json
from pathlib import Path
import stat
import sys
from zipfile import ZipFile, ZipInfo

from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.storage import private_read, provision

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = ROOT / "components/campusflow-data-prep"
LARGE_SYLLABI = ROOT / "docs/integration/update-1.5/MENDELU_LARGE_syllabi.zip"
LARGE_SUPP = ROOT / "docs/integration/update-1.5/MENDELU_LARGE_supplementary.zip"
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


def make_pdf_job(c, key, request_id="u15-pdfs", raw=None):
    data = raw if raw is not None else zip_bytes([("MOCK-1.pdf", b"%PDF-1.4 fixture")])
    r = c.post(P, params={"request_id": request_id}, files={"file": ("syllabi.zip", data)}, headers=key)
    assert r.status_code == 201, r.text
    return r.json()


def test_large_syllabi_and_supplementary_zip_upload_preview_and_restart_persistence(tmp_path):
    state = provision(tmp_path / "state")

    def app():
        return create_app(state, preparation=(COMPONENT, Path(sys.executable)), inventory=lambda: {})

    key = auth(state)
    with TestClient(app(), base_url=BASE) as c:
        job = make_pdf_job(c, key, "large-intake", LARGE_SYLLABI.read_bytes())
        assert job["counts"]["discovered"] == 113
        assert len(job["missing_tables"]) == 12
        url = f"{P}/{job['job_id']}"

        # Upload real supplied MENDELU_LARGE_supplementary.zip before extraction
        up = c.post(
            url + "/tables",
            files={"file": ("MENDELU_LARGE_supplementary.zip", LARGE_SUPP.read_bytes(), "application/zip")},
            headers=key,
        )
        assert up.status_code == 200, up.text
        updated = up.json()
        assert updated["missing_tables"] == []
        assert len(updated["uploaded_tables"]) == 12
        by_name = {item["name"]: item for item in updated["uploaded_tables"]}
        assert by_name["teachers.csv"]["rows"] == 36
        assert by_name["rooms.csv"]["rows"] == 40
        assert by_name["students.csv"]["rows"] == 1000

        # Preview works immediately BEFORE extraction and BEFORE DATASET_READY
        prev = c.get(url + "/supplementary/teachers.csv", headers=key)
        assert prev.status_code == 200, prev.text
        assert "T-0001" in prev.json()["text"]
        assert prev.json()["name"] == "teachers.csv"

        # Main dataset importer classifies supplementary ZIP clearly instead of generic inventory error
        misplaced = c.post(
            "/api/v1/datasets/import",
            files={"file": ("MENDELU_LARGE_supplementary.zip", LARGE_SUPP.read_bytes(), "application/zip")},
            headers=key,
        )
        assert misplaced.json()["issues"][0]["code"] == "SUPPLEMENTARY_ZIP_REQUIRES_PREPARATION"

    # Persistence across backend restart
    with TestClient(app(), base_url=BASE) as c:
        reloaded = c.get(url, headers=key).json()
        assert reloaded["missing_tables"] == []
        assert len(reloaded["uploaded_tables"]) == 12
        prev2 = c.get(url + "/supplementary/dataset_meta.json", headers=key)
        assert prev2.status_code == 200
        assert "MENDELU:LARGE" in prev2.json()["text"]


def test_folder_wrapped_zip_individual_csv_json_merge_remove_and_failed_replacement_preserves_valid(tmp_path):
    state = provision(tmp_path / "state")
    app = create_app(state, preparation=(COMPONENT, Path(sys.executable)), inventory=lambda: {})
    key = auth(state)

    with TestClient(app, base_url=BASE) as c:
        job = make_pdf_job(c, key, "tables-flow")
        url = f"{P}/{job['job_id']}"

        # 1. Folder-wrapped supplementary ZIP with explicit directory entry
        wrapped_entries = [("MENDELU_LARGE_supplementary/", b"")]
        with ZipFile(LARGE_SUPP) as src:
            for info in src.infolist():
                wrapped_entries.append((f"MENDELU_LARGE_supplementary/{info.filename}", src.read(info.filename)))
        r_wrap = c.post(
            url + "/tables",
            files={"file": ("wrapped.zip", zip_bytes(wrapped_entries), "application/zip")},
            headers=key,
        )
        assert r_wrap.status_code == 200, r_wrap.text
        assert r_wrap.json()["missing_tables"] == []
        assert len(r_wrap.json()["uploaded_tables"]) == 12

        # 2. Failed replacement (missing required column & invalid slot) MUST preserve previously valid 12 tables!
        bad_teachers = b"teacher_id,unavailable_slots,preferred_periods\nT-BAD,not-a-slot,0\n"
        r_bad = c.post(
            url + "/tables",
            files=[("file", ("teachers.csv", bad_teachers, "text/csv"))],
            headers=key,
        )
        assert r_bad.status_code == 422
        body = r_bad.json()
        assert body["code"] == "INVALID_SUPPLEMENTARY_TABLE"
        assert body["issues"][0]["file"] == "teachers.csv"
        assert body["issues"][0]["row"] == 2
        assert body["issues"][0]["field"] == "unavailable_slots"
        # Verify old valid tables still intact
        after_bad = c.get(url, headers=key).json()
        assert after_bad["missing_tables"] == []
        assert len(after_bad["uploaded_tables"]) == 12
        assert "T-0001" in c.get(url + "/supplementary/teachers.csv", headers=key).json()["text"]

        # 3. Individual valid CSV/JSON upload merges and replaces only matching files
        custom_teachers = b"teacher_id,unavailable_slots,preferred_periods\nT-NEW,0:1,2;3\n"
        custom_buildings = b"building_id,dominant_type\nB-NEW,BASIC\n"
        r_ind = c.post(
            url + "/tables",
            files=[
                ("file", ("teachers.csv", custom_teachers, "text/csv")),
                ("file", ("buildings.csv", custom_buildings, "text/csv")),
            ],
            headers=key,
        )
        assert r_ind.status_code == 200, r_ind.text
        assert r_ind.json()["missing_tables"] == []
        assert "T-NEW" in c.get(url + "/supplementary/teachers.csv", headers=key).json()["text"]
        assert "B-NEW" in c.get(url + "/supplementary/buildings.csv", headers=key).json()["text"]
        # Unrelated table remained intact
        assert "MENDELU:BRNO:Q:ROOM:Q32" in c.get(url + "/supplementary/rooms.csv", headers=key).json()["text"]

        # 4. Remove one table and then remove all tables
        r_rm1 = c.post(url + "/tables/remove", json={"names": ["teachers.csv"]}, headers=key)
        assert r_rm1.status_code == 200
        assert r_rm1.json()["missing_tables"] == ["teachers.csv"]
        assert len(r_rm1.json()["uploaded_tables"]) == 11
        assert c.get(url + "/supplementary/teachers.csv", headers=key).status_code == 404

        r_rm_all = c.post(url + "/tables/remove", json={"names": []}, headers=key)
        assert r_rm_all.status_code == 200
        assert len(r_rm_all.json()["missing_tables"]) == 12
        assert r_rm_all.json()["uploaded_tables"] == []


def test_supplementary_table_archive_security_boundaries(tmp_path):
    state = provision(tmp_path / "state")
    app = create_app(state, preparation=(COMPONENT, Path(sys.executable)), inventory=lambda: {})
    key = auth(state)

    with TestClient(app, base_url=BASE) as c:
        job = make_pdf_job(c, key, "sec-tables")
        url = f"{P}/{job['job_id']}/tables"

        # Path traversal in ZIP
        r1 = c.post(url, files={"file": ("t.zip", zip_bytes([("../teachers.csv", b"teacher_id\nT1\n")]))}, headers=key)
        assert r1.status_code == 422 and r1.json()["code"] == "UNSAFE_ARCHIVE_PATH"

        # Symlink in ZIP
        link = ZipInfo("teachers.csv")
        link.create_system = 3
        link.external_attr = (stat.S_IFLNK | 0o777) << 16
        r2 = c.post(url, files={"file": ("t.zip", zip_bytes([(link, b"teacher_id\nT1\n")]))}, headers=key)
        assert r2.status_code == 422 and r2.json()["code"] == "UNSUPPORTED_ARCHIVE_ENTRY"

        # Unexpected non-table file inside folder-wrapped ZIP
        r3 = c.post(
            url,
            files={"file": ("t.zip", zip_bytes([("folder/teachers.csv", b"teacher_id\nT1\n"), ("folder/evil.txt", b"x")]))},
            headers=key,
        )
        assert r3.status_code == 422 and r3.json()["code"] == "UNEXPECTED_ARCHIVE_ENTRY"

        # Mixed root + subfolder ZIP rejected
        r4 = c.post(
            url,
            files={"file": ("t.zip", zip_bytes([("teachers.csv", b"teacher_id\nT1\n"), ("sub/buildings.csv", b"building_id,dominant_type\nB1,BASIC\n")]))},
            headers=key,
        )
        assert r4.status_code == 422 and r4.json()["code"] == "UNEXPECTED_ARCHIVE_ENTRY"

        # Two different enclosing folders rejected
        r5 = c.post(
            url,
            files={"file": ("t.zip", zip_bytes([("a/teachers.csv", b"teacher_id\nT1\n"), ("b/buildings.csv", b"building_id,dominant_type\nB1,BASIC\n")]))},
            headers=key,
        )
        assert r5.status_code == 422 and r5.json()["code"] == "UNEXPECTED_ARCHIVE_ENTRY"

        # Non-allowlisted individual file rejected
        r6 = c.post(url, files=[("file", ("notes.txt", b"hello", "text/plain"))], headers=key)
        assert r6.status_code == 422 and r6.json()["code"] == "UNEXPECTED_ARCHIVE_ENTRY"

        # Duplicate individual CSV filenames rejected
        r7 = c.post(
            url,
            files=[
                ("file", ("teachers.csv", b"teacher_id\nT1\n", "text/csv")),
                ("file", ("TEACHERS.csv", b"teacher_id\nT2\n", "text/csv")),
            ],
            headers=key,
        )
        assert r7.status_code == 422 and r7.json()["code"] == "ARCHIVE_PATH_COLLISION"

        # Missing required column diagnosed cleanly
        r8 = c.post(url, files=[("file", ("rooms.csv", b"room_id,capacity\nR1,20\n", "text/csv"))], headers=key)
        assert r8.status_code == 422 and r8.json()["code"] == "INVALID_SUPPLEMENTARY_TABLE"
        assert any(i["code"] == "MISSING_REQUIRED_COLUMN" and i["field"] == "building_id" for i in r8.json()["issues"])


def test_own_tables_bulk_build_preserves_hybrid_kind_and_enables_supplement_download(tmp_path):
    """Build using real campusflow-prep bulk-build on a 1-doc run + own hybrid tables marks all tables supplied and preserves hybrid kind."""
    import shutil
    import subprocess

    prep_cli = COMPONENT / ".venv/bin/campusflow-prep"
    assert prep_cli.is_file()
    demo_run_root = COMPONENT / "data/output/runs"
    demo_run_id = "demo_seed42_matched_25pdf_v1"
    src_run = demo_run_root / demo_run_id
    draft_path = sorted((src_run / "drafts").glob("*.json"))[0]
    draft = json.loads(draft_path.read_text(encoding="utf-8"))
    code = draft["course_code"]["value"]
    comp = draft["components"][0]
    activity = comp["activity_type"]["value"]
    teacher = comp["teacher_refs"]["value"][0]
    doc_id = draft["source_document_id"]

    # Create a clean 1-document run copy in tmp_path
    runs_dir = tmp_path / "runs"
    one_run = runs_dir / "doc-1-1"
    (one_run / "drafts").mkdir(parents=True)
    (one_run / "documents").mkdir(parents=True)
    shutil.copyfile(draft_path, one_run / "drafts" / draft_path.name)
    for norm_src in (src_run / "documents").glob(f"{doc_id}*"):
        shutil.copyfile(norm_src, one_run / "documents" / norm_src.name)

    # Create coherent 12 own tables with data_kind="hybrid"
    tables_dir = tmp_path / "tables"
    tables_dir.mkdir()
    (tables_dir / "dataset_meta.json").write_text(json.dumps({
        "dataset_id": "TEST:WP1:HYBRID:ONE",
        "revision": 1,
        "name": "WP1 Hybrid Test",
        "academic_period": "2026/2027-ZS",
        "data_kind": "hybrid",
        "include_provenance": True,
        "provenance_notes": ["Test own tables"],
    }, indent=2), encoding="utf-8")
    (tables_dir / "academic_calendar.json").write_text(json.dumps({
        "days": [0, 1],
        "periods": [
            {"period": 0, "start_minute": 480, "end_minute": 555},
            {"period": 1, "start_minute": 570, "end_minute": 645},
        ],
    }, indent=2), encoding="utf-8")
    (tables_dir / "buildings.csv").write_text("building_id,dominant_type\nB1,BASIC\n", encoding="utf-8")
    (tables_dir / "building_travel.csv").write_text("from_building_id,to_building_id,travel_minutes\nB1,B1,0\n", encoding="utf-8")
    (tables_dir / "rooms.csv").write_text(
        "room_id,building_id,room_type,capacity,pc_count,chemistry_count,electro_count,isolated_circuit,board,unavailable_slots\n"
        "R1,B1,BASIC,30,0,0,0,false,WHITEBOARD,\n", encoding="utf-8")
    (tables_dir / "teachers.csv").write_text(
        f"teacher_id,unavailable_slots,preferred_periods\n{teacher},,0\n", encoding="utf-8")
    (tables_dir / "groups.csv").write_text("group_id,name\nG1,Skupina 1\n", encoding="utf-8")
    (tables_dir / "agents.csv").write_text("agent_id,group_id,home_building_id,theme\nA1,G1,B1,Informatika\n", encoding="utf-8")
    (tables_dir / "students.csv").write_text(
        f"student_id,group_id,enrolled_section_ids,unavailable_slots\nS1,G1,S:{code}:{activity.upper()}:1,\n", encoding="utf-8")
    (tables_dir / "study_plans.csv").write_text(
        f"course_code,activity_type,group_id,priority\n{code},{activity},G1,P\n", encoding="utf-8")
    (tables_dir / "sections.csv").write_text(
        f"course_code,activity_type,section_index,group_ids,allowed_room_ids\n{code},{activity},1,G1,R1\n", encoding="utf-8")
    (tables_dir / "planning_ownership.csv").write_text(
        f"course_code,activity_type,owner_agent_id,teacher_id,explicit_blocks_per_section,explicit_distinct_days\n"
        f"{code},{activity},A1,{teacher},,\n", encoding="utf-8")

    records_path = tmp_path / "records.json"
    records_path.write_text(json.dumps([{"run_id": "doc-1-1", "sha256": draft["source_sha256"]}]), encoding="utf-8")
    out_dir = tmp_path / "out"
    proc = subprocess.run(
        [str(prep_cli), "--runs-dir", str(runs_dir), "bulk-build", "--records", str(records_path),
         "--tables", str(tables_dir), "--output", str(out_dir)],
        capture_output=True, text=True, check=False,
    )
    assert proc.returncode == 0, proc.stderr + proc.stdout
    reply = json.loads(proc.stdout)
    assert reply["status"] == "ACCEPTED", reply
    assert reply["supplement"]["kind"] == "hybrid"
    assert all(v == "supplied" for v in reply["supplement"]["tables"].values())
    assert reply["table_sha256"]
    assert reply["feasibility"]["status"] == "FEASIBLE"
    assert reply["feasibility"]["independent_checker"] is True
    assert (out_dir / "campusflow_supplementary.zip").is_file()
