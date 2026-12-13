"""WP2 tests: local dataset editor drafts, teacher competencies sidecar, atomic mutations, immutable revisions."""
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.storage import private_read, provision
from campusflow.phase6_4.importer import load, validate

ROOT = Path(__file__).resolve().parents[1]
LARGE_ZIP = ROOT / "docs/integration/update-1.5/MENDELU_LARGE_campusflow_v1.zip"
SMALL_ZIP = ROOT / "components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip"
BASE = "http://127.0.0.1:8000"


def auth(state, role="decision_maker"):
    return {"Authorization": "Bearer " + private_read(state / f"{role}.token").decode().strip()}


def import_zip(c, path, headers):
    r = c.post("/api/v1/datasets/import", files={"file": (path.name, path.read_bytes(), "application/zip")}, headers=headers)
    assert r.status_code == 200, r.text
    return r.json()


def test_editor_full_lifecycle_competencies_safe_removal_and_immutable_hybrid_revision(tmp_path):
    state = provision(tmp_path / "state")

    def app():
        return create_app(state, inventory=lambda: {})

    dm = auth(state, "decision_maker")
    op = auth(state, "operator")
    vw = auth(state, "observer")

    with TestClient(app(), base_url=BASE) as c:
        imp = import_zip(c, LARGE_ZIP, dm)
        base_fp = imp["fingerprint"]
        assert imp["import_status"] == "ACCEPTED"
        # Authorize original rev 1 to verify rev 2 NEVER silently inherits grant!
        gr = c.post(
            f"/api/v1/imports/{imp['import_id']}/local-simulation-grant",
            json={"fingerprint": base_fp, "attested": True},
            headers=dm,
        )
        assert gr.status_code == 200 and gr.json()["local_simulation_allowed"] is True

        # Role checks: operator & viewer forbidden from creating/reading drafts
        assert c.post(f"/api/v1/datasets/{base_fp}/drafts", headers=op).status_code == 403
        assert c.post(f"/api/v1/datasets/{base_fp}/drafts", headers=vw).status_code == 403

        # Create draft as decision_maker
        cr = c.post(f"/api/v1/datasets/{base_fp}/drafts", headers=dm)
        assert cr.status_code == 201, cr.text
        draft = cr.json()
        draft_id = draft["draft_id"]
        assert draft["base_revision"] == 1
        assert draft["manifest"]["revision"] == 2
        assert draft["draft_revision"] == 0
        assert len(draft["teachers"]) == 36
        first_course = draft["courses"][0]
        orig_teacher = first_course["teacher_id"]
        cid = first_course["course_id"]

        # 1. Add new teacher T-EDIT-1 with competency for cid (NOT assigned yet!) + T-UNUSED (to test safe removal)
        m1 = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-add-teachers",
                "expected_draft_revision": 0,
                "operations": [
                    {
                        "op": "add_teacher",
                        "teacher_id": "T-EDIT-1",
                        "unavailable_slots": [{"day": 0, "period": 0}, {"day": 4, "period": 5}],
                        "preferred_periods": [1, 2],
                        "competent_course_ids": [cid],
                    },
                    {
                        "op": "add_teacher",
                        "teacher_id": "T-UNUSED",
                        "unavailable_slots": [],
                        "preferred_periods": [0],
                        "competent_course_ids": [],
                    },
                ],
            },
            headers=dm,
        )
        assert m1.status_code == 200, m1.text
        d1 = m1.json()
        assert d1["draft_revision"] == 1
        t_edit = next(t for t in d1["teachers"] if t["teacher_id"] == "T-EDIT-1")
        assert t_edit["assigned_course_ids"] == []
        assert t_edit["competent_course_ids"] == [cid]
        assert t_edit["preferred_periods"] == [1, 2]

        # Idempotent replay of exact same request_id + body
        replay = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-add-teachers",
                "expected_draft_revision": 0,
                "operations": [
                    {
                        "op": "add_teacher",
                        "teacher_id": "T-EDIT-1",
                        "unavailable_slots": [{"day": 0, "period": 0}, {"day": 4, "period": 5}],
                        "preferred_periods": [1, 2],
                        "competent_course_ids": [cid],
                    },
                    {
                        "op": "add_teacher",
                        "teacher_id": "T-UNUSED",
                        "unavailable_slots": [],
                        "preferred_periods": [0],
                        "competent_course_ids": [],
                    },
                ],
            },
            headers=dm,
        )
        assert replay.status_code == 200 and replay.json()["draft_revision"] == 1

        # Conflicting idempotency key rejected
        conflict = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-add-teachers",
                "expected_draft_revision": 0,
                "operations": [{"op": "update_meta", "name": "Different"}],
            },
            headers=dm,
        )
        assert conflict.status_code == 409 and conflict.json()["code"] == "IDEMPOTENCY_CONFLICT"

        # Stale draft revision rejected
        stale = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-stale",
                "expected_draft_revision": 0,
                "operations": [{"op": "update_meta", "name": "Stale"}],
            },
            headers=dm,
        )
        assert stale.status_code == 409 and stale.json()["code"] == "STALE_DRAFT_REVISION"

        # 2. Reassigning cid to T-UNUSED (NOT competent) fails without declare_competency
        no_comp = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-no-comp",
                "expected_draft_revision": 1,
                "operations": [{"op": "update_course", "course_id": cid, "teacher_id": "T-UNUSED"}],
            },
            headers=dm,
        )
        assert no_comp.status_code == 422 and no_comp.json()["code"] == "TEACHER_COMPETENCY_REQUIRED"

        # 3. Atomic batch rollback: valid op + invalid op MUST NOT apply first op!
        rollback = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-atomic-rollback",
                "expected_draft_revision": 1,
                "operations": [
                    {"op": "update_meta", "name": "Should Roll Back"},
                    {"op": "update_course", "course_id": cid, "teacher_id": "T-UNUSED"},
                ],
            },
            headers=dm,
        )
        assert rollback.status_code == 422
        assert c.get(f"/api/v1/datasets/drafts/{draft_id}", headers=dm).json()["manifest"]["name"] != "Should Roll Back"

        # 4. Removing teacher with assigned courses is blocked (NO cascade deletion!)
        blocked_rm = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-rm-assigned",
                "expected_draft_revision": 1,
                "operations": [{"op": "remove_teacher", "teacher_id": orig_teacher}],
            },
            headers=dm,
        )
        assert blocked_rm.status_code == 422 and blocked_rm.json()["code"] == "TEACHER_HAS_ASSIGNED_COURSES"

        # 5. Reassign cid to competent T-EDIT-1, update room capacity, remove unused T-UNUSED
        first_room = d1["rooms"][0]
        m2 = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "op-apply-edits",
                "expected_draft_revision": 1,
                "operations": [
                    {"op": "update_course", "course_id": cid, "teacher_id": "T-EDIT-1", "distinct_days": False},
                    {"op": "update_room", "room_id": first_room["room_id"], "capacity": first_room["capacity"] + 4},
                    {"op": "remove_teacher", "teacher_id": "T-UNUSED"},
                ],
            },
            headers=dm,
        )
        assert m2.status_code == 200, m2.text
        d2 = m2.json()
        assert d2["draft_revision"] == 2
        assert not any(t["teacher_id"] == "T-UNUSED" for t in d2["teachers"])
        t_edit2 = next(t for t in d2["teachers"] if t["teacher_id"] == "T-EDIT-1")
        assert t_edit2["assigned_course_ids"] == [cid]

    # 6. Persistence across backend restart, then publish new immutable revision!
    with TestClient(app(), base_url=BASE) as c:
        reloaded = c.get(f"/api/v1/datasets/drafts/{draft_id}", headers=dm).json()
        assert reloaded["draft_revision"] == 2

        saved = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/save",
            json={
                "request_id": "save-rev-2",
                "expected_draft_revision": 2,
                "name": "MENDELU LARGE — revize 2 (upraveno)",
            },
            headers=dm,
        )
        assert saved.status_code == 200, saved.text
        res = saved.json()
        new_fp = res["fingerprint"]
        assert new_fp != base_fp
        assert res["revision"] == 2
        assert res["data_kind"] == "hybrid"
        # CRITICAL: new hybrid revision does NOT inherit original snapshot's grant!
        assert res["local_simulation_allowed"] is False
        assert res["authorization_required"] is True

        # Export new revision ZIP & validate through canonical importer.validate + load
        exp = c.get(f"/api/v1/datasets/{new_fp}/export", headers=dm)
        assert exp.status_code == 200
        out_zip = tmp_path / "rev2.zip"
        out_zip.write_bytes(exp.content)
        rep = validate(out_zip)
        assert rep.import_status == "ACCEPTED", rep.issues
        assert rep.snapshot.fingerprint == new_fp
        prob = load(rep.snapshot)
        assert prob.entities["courses"][cid].teacher_id == "T-EDIT-1"
        assert prob.entities["teachers"]["T-EDIT-1"].course_ids == (cid,)
        # Ensure strict v1 JSON has NO unknown competency keys injected!
        with ZipFile(BytesIO(exp.content)) as z:
            teachers_raw = json.loads(z.read("teachers.json"))
            for row in teachers_raw:
                assert set(row.keys()) == {"teacher_id", "course_ids", "unavailable_slots", "preferred_periods"}

        # Competencies sidecar exists cleanly for new revision
        comp_sidecar = c.get(f"/api/v1/datasets/{new_fp}/competencies", headers=dm).json()
        assert comp_sidecar["dataset_fingerprint"] == new_fp
        assert comp_sidecar["competencies"]["T-EDIT-1"] == [cid]

        # Original snapshot remains 100% unchanged and still authorized
        orig_detail = c.get(f"/api/v1/datasets/{base_fp}", headers=dm).json()
        assert orig_detail["dataset_revision"] == 1
        assert orig_detail["local_simulation_allowed"] is True
        assert orig_detail["counts"]["teachers"] == 36


def _build_locked_synthetic_zip(tmp_path: Path) -> Path:
    from hashlib import sha256
    tables = {
        "calendar.json": {
            "days": [0, 1],
            "periods": [
                {"period": 0, "start_minute": 480, "end_minute": 555},
                {"period": 1, "start_minute": 570, "end_minute": 645},
            ],
        },
        "buildings.json": [{"building_id": "B1", "dominant_type": "BASIC", "travel_minutes": {"B1": 0}}],
        "rooms.json": [
            {"room_id": "R1", "building_id": "B1", "room_type": "BASIC", "capacity": 30,
             "equipment": {"pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": False, "board": "WHITEBOARD"},
             "unavailable_slots": []},
            {"room_id": "R2", "building_id": "B1", "room_type": "BASIC", "capacity": 30,
             "equipment": {"pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": False, "board": "WHITEBOARD"},
             "unavailable_slots": []},
        ],
        "teachers.json": [
            {"teacher_id": "T1", "course_ids": ["C1"], "unavailable_slots": [], "preferred_periods": [0]},
            {"teacher_id": "T2", "course_ids": [], "unavailable_slots": [], "preferred_periods": [1]},
        ],
        "groups.json": [{"group_id": "G1", "name": "Group 1"}],
        "agents.json": [{"agent_id": "A1", "group_id": "G1", "home_building_id": "B1", "theme": "CS",
                         "memberships": [{"course_id": "C1", "priority": "P"}]}],
        "students.json": [{"student_id": "S1", "group_id": "G1", "enrolled_section_ids": ["SEC1"], "unavailable_slots": []}],
        "courses.json": [{"course_id": "C1", "name": "Course 1", "owner_agent_id": "A1", "teacher_id": "T1",
                          "room_type": "BASIC", "blocks_per_section": 1, "distinct_days": True}],
        "sections.json": [{"section_id": "SEC1", "course_id": "C1", "group_ids": ["G1"], "allowed_room_ids": ["R1", "R2"]}],
        "events.json": [{"event_id": "E1", "section_id": "SEC1", "ordinal": 1}],
        "existing_schedule.json": [{"event_id": "E1", "day": 0, "period": 0, "room_id": "R1", "locked": True}],
    }
    raw = {k: (json.dumps(v, sort_keys=True, separators=(",", ":")) + "\n").encode() for k, v in tables.items()}
    manifest = {
        "format_version": "campusflowai/1.0",
        "dataset_id": "TEST:LOCKED:SYNTH",
        "revision": 1,
        "name": "Locked Synthetic Test",
        "academic_period": "2026/2027-ZS",
        "data_kind": "synthetic",
        "files": [{"file": k, "sha256": sha256(v).hexdigest()} for k, v in sorted(raw.items())],
    }
    raw["catalog_manifest.json"] = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
    out = tmp_path / "locked_synth.zip"
    with ZipFile(out, "w") as z:
        for k, v in sorted(raw.items()):
            z.writestr(k, v)
    return out


def test_editor_atomic_reassign_and_remove_teacher_plus_locked_event_protection(tmp_path):
    state = provision(tmp_path / "state")
    app = create_app(state, inventory=lambda: {})
    dm = auth(state, "decision_maker")

    tiny = _build_locked_synthetic_zip(tmp_path)

    with TestClient(app, base_url=BASE) as c:
        imp = import_zip(c, tiny, dm)
        fp = imp["fingerprint"]
        draft = c.post(f"/api/v1/datasets/{fp}/drafts", headers=dm).json()
        draft_id = draft["draft_id"]

        # Find locked course & teacher
        locked_course = next(co for co in draft["courses"] if co["has_locked_events"])
        locked_teacher = locked_course["teacher_id"]
        locked_sec = next(s for s in draft["sections"] if s["course_id"] == locked_course["course_id"])
        locked_room = locked_sec["locked_room_ids"][0]

        # Attempt to remove locked room from allowed_room_ids -> LOCKED_EVENT_PROTECTED
        other_rooms = [r["room_id"] for r in draft["rooms"] if r["room_id"] != locked_room and r["room_type"] == locked_course["room_type"]]
        if other_rooms:
            r_lock = c.post(
                f"/api/v1/datasets/drafts/{draft_id}/mutate",
                json={
                    "request_id": "lock-room",
                    "expected_draft_revision": 0,
                    "operations": [{"op": "update_section", "section_id": locked_sec["section_id"], "allowed_room_ids": other_rooms}],
                },
                headers=dm,
            )
            assert r_lock.status_code == 422 and r_lock.json()["code"] == "LOCKED_EVENT_PROTECTED"

        # Add replacement teacher & atomically reassign all courses from locked_teacher and remove locked_teacher
        m_add = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "add-rep",
                "expected_draft_revision": 0,
                "operations": [{"op": "add_teacher", "teacher_id": "T-REPLACE", "unavailable_slots": [], "preferred_periods": [], "competent_course_ids": []}],
            },
            headers=dm,
        )
        assert m_add.status_code == 200
        d1 = m_add.json()
        assigned = next(t for t in d1["teachers"] if t["teacher_id"] == locked_teacher)["assigned_course_ids"]
        m_rm = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/mutate",
            json={
                "request_id": "reassign-and-rm",
                "expected_draft_revision": 1,
                "operations": [{
                    "op": "remove_teacher",
                    "teacher_id": locked_teacher,
                    "reassignments": {cid: "T-REPLACE" for cid in assigned},
                    "declare_competencies": True,
                }],
            },
            headers=dm,
        )
        assert m_rm.status_code == 200, m_rm.text
        d2 = m_rm.json()
        assert not any(t["teacher_id"] == locked_teacher for t in d2["teachers"])
        assert sorted(next(t for t in d2["teachers"] if t["teacher_id"] == "T-REPLACE")["assigned_course_ids"]) == sorted(assigned)

        # Save new synthetic revision -> immediately runnable (synthetic) and valid
        saved = c.post(
            f"/api/v1/datasets/drafts/{draft_id}/save",
            json={"request_id": "save-tiny", "expected_draft_revision": 2},
            headers=dm,
        )
        assert saved.status_code == 200, saved.text
        assert saved.json()["local_simulation_allowed"] is True
