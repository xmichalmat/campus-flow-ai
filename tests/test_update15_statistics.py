"""WP3 tests: truthful hard/soft constraint statistics, rounding guard, original vs retained scope, export ZIP."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from zipfile import ZipFile

from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.statistics import compute_constraint_statistics, truthful_percentage
from campusflow.http_backend.storage import private_read, provision
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.planning import measure
from campusflow.phase6_6.transport import TransportResponse

BASE = "http://127.0.0.1:8000"


def _make_five_event_dataset(tmp_path: Path, *, with_preferences=True, existing_schedule=None) -> Path:
    """5-event synthetic dataset:
    - E1, E2, E3 taught by T1 (preferred_periods=[0] when with_preferences=True)
    - E4 taught by T2 (preferred_periods=[] -> not applicable)
    - E5 taught by T3 (preferred_periods=[1] when with_preferences=True) -> used to test deferred/unscheduled
    """
    tables = {
        "calendar.json": {
            "days": [0, 1],
            "periods": [
                {"period": 0, "start_minute": 480, "end_minute": 555},
                {"period": 1, "start_minute": 570, "end_minute": 645},
                {"period": 2, "start_minute": 660, "end_minute": 735},
            ],
        },
        "buildings.json": [{"building_id": "B1", "dominant_type": "BASIC", "travel_minutes": {"B1": 0}}],
        "rooms.json": [
            {"room_id": "R1", "building_id": "B1", "room_type": "BASIC", "capacity": 20,
             "equipment": {"pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": False, "board": "WHITEBOARD"},
             "unavailable_slots": [{"day": 1, "period": 2}]},
            {"room_id": "R2", "building_id": "B1", "room_type": "BASIC", "capacity": 20,
             "equipment": {"pc_count": 0, "chemistry_count": 0, "electro_count": 0, "isolated_circuit": False, "board": "WHITEBOARD"},
             "unavailable_slots": []},
        ],
        "teachers.json": [
            {"teacher_id": "T1", "course_ids": ["C1", "C2", "C3"], "unavailable_slots": [], "preferred_periods": [0] if with_preferences else []},
            {"teacher_id": "T2", "course_ids": ["C4"], "unavailable_slots": [], "preferred_periods": []},
            {"teacher_id": "T3", "course_ids": ["C5"], "unavailable_slots": [], "preferred_periods": [1] if with_preferences else []},
        ],
        "groups.json": [{"group_id": "G1", "name": "Group 1"}],
        "agents.json": [{
            "agent_id": "A1", "group_id": "G1", "home_building_id": "B1", "theme": "CS",
            "memberships": [{"course_id": f"C{i}", "priority": "P"} for i in range(1, 6)],
        }],
        "students.json": [{
            "student_id": "S1", "group_id": "G1",
            "enrolled_section_ids": [f"SEC{i}" for i in range(1, 6)],
            "unavailable_slots": [],
        }],
        "courses.json": [
            {"course_id": "C1", "name": "Course 1", "owner_agent_id": "A1", "teacher_id": "T1", "room_type": "BASIC", "blocks_per_section": 1, "distinct_days": False},
            {"course_id": "C2", "name": "Course 2", "owner_agent_id": "A1", "teacher_id": "T1", "room_type": "BASIC", "blocks_per_section": 1, "distinct_days": False},
            {"course_id": "C3", "name": "Course 3", "owner_agent_id": "A1", "teacher_id": "T1", "room_type": "BASIC", "blocks_per_section": 1, "distinct_days": False},
            {"course_id": "C4", "name": "Course 4", "owner_agent_id": "A1", "teacher_id": "T2", "room_type": "BASIC", "blocks_per_section": 1, "distinct_days": False},
            {"course_id": "C5", "name": "Course 5", "owner_agent_id": "A1", "teacher_id": "T3", "room_type": "BASIC", "blocks_per_section": 1, "distinct_days": False},
        ],
        "sections.json": [
            {"section_id": f"SEC{i}", "course_id": f"C{i}", "group_ids": ["G1"], "allowed_room_ids": ["R1", "R2"]}
            for i in range(1, 6)
        ],
        "events.json": [
            {"event_id": f"E{i}", "section_id": f"SEC{i}", "ordinal": 1}
            for i in range(1, 6)
        ],
    }
    if existing_schedule is not None:
        tables["existing_schedule.json"] = existing_schedule
    raw = {k: (json.dumps(v, sort_keys=True, separators=(",", ":")) + "\n").encode() for k, v in tables.items()}
    manifest = {
        "format_version": "campusflowai/1.0",
        "dataset_id": "TEST:WP3:STATS",
        "revision": 1,
        "name": "WP3 Stats Fixture",
        "academic_period": "2026/2027-ZS",
        "data_kind": "synthetic",
        "files": [{"file": k, "sha256": sha256(v).hexdigest()} for k, v in sorted(raw.items())],
    }
    raw["catalog_manifest.json"] = (json.dumps(manifest, sort_keys=True, separators=(",", ":")) + "\n").encode()
    out = tmp_path / ("stats_pref.zip" if with_preferences else "stats_nopref.zip")
    with ZipFile(out, "w") as z:
        for k, v in sorted(raw.items()):
            z.writestr(k, v)
    return out


def test_truthful_percentage_never_masks_violations_as_100():
    assert truthful_percentage(0, 0, 0) is None
    assert truthful_percentage(100, 100, 0) == 100.0
    assert truthful_percentage(9999, 10000, 1) == 99.9
    assert truthful_percentage(2, 3, 1) == 66.7


def test_exact_soft_preference_2_of_3_plus_not_applicable_and_deferred(tmp_path):
    zip_path = _make_five_event_dataset(tmp_path, with_preferences=True)
    prob = load(validate(zip_path).snapshot)
    # E1 -> period 0 (satisfied), E2 -> period 0 (satisfied), E3 -> period 1 (violated),
    # E4 -> period 2 (T2 has no preferred_periods -> N/A), E5 -> deferred (not evaluated!)
    schedule = (
        Assignment(event_id="E1", day=0, period=0, room_id="R1"),
        Assignment(event_id="E2", day=1, period=0, room_id="R1"),
        Assignment(event_id="E3", day=0, period=1, room_id="R1"),
        Assignment(event_id="E4", day=1, period=1, room_id="R2"),
    )
    stats = compute_constraint_statistics(
        prob, schedule, run_id="r" * 32,
        scope_review={"events": ["E5"], "scope_fingerprint": "a" * 64},
    )
    comp = stats["completeness"]
    assert comp["original_total"] == 5 and comp["original_assigned"] == 4 and comp["original_complete"] is False
    assert comp["retained_total"] == 4 and comp["retained_assigned"] == 4 and comp["retained_complete"] is True
    assert comp["retained_scope_valid"] is True and comp["deferred_count"] == 1

    hard = stats["hard_constraints"]
    assert hard["scope"] == "retained_scope"
    assert hard["independent_checker_valid"] is True
    assert hard["full_catalog_valid"] is False
    assert hard["active_checker_violations"] == 0
    assert hard["compliance_percentage"] == 100.0

    soft = stats["soft_preferences"]
    assert soft["applicable"] is True
    assert soft["evaluated_instances"] == 3
    assert soft["satisfied_instances"] == 2
    assert soft["violated_instances"] == 1
    assert soft["not_applicable_events"] == 1
    assert soft["not_evaluated_missing"] == 1
    assert soft["not_evaluated_deferred"] == 1
    assert soft["satisfaction_percentage"] == 66.7
    assert soft["measure_potential_preference_violations"] == measure(prob, schedule)["potential"][3] == 1
    assert len(soft["violated_events"]) == 1 and soft["violated_events"][0]["event_id"] == "E3"


def test_zero_applicable_soft_preferences_reports_na(tmp_path):
    zip_path = _make_five_event_dataset(tmp_path, with_preferences=False)
    prob = load(validate(zip_path).snapshot)
    schedule = (
        Assignment(event_id="E1", day=0, period=0, room_id="R1"),
        Assignment(event_id="E2", day=0, period=1, room_id="R1"),
        Assignment(event_id="E3", day=0, period=2, room_id="R1"),
        Assignment(event_id="E4", day=1, period=0, room_id="R1"),
        Assignment(event_id="E5", day=1, period=1, room_id="R1"),
    )
    stats = compute_constraint_statistics(prob, schedule, run_id="b" * 32)
    assert stats["completeness"]["original_complete"] is True
    assert stats["hard_constraints"]["compliance_percentage"] == 100.0
    assert stats["soft_preferences"]["applicable"] is False
    assert stats["soft_preferences"]["evaluated_instances"] == 0
    assert stats["soft_preferences"]["satisfaction_percentage"] is None
    assert stats["soft_preferences"]["not_applicable_events"] == 5


def test_hard_violations_h05_and_h08_reported_truthfully_in_api_and_export_zip(tmp_path):
    # Existing schedule with BOTH H05 room collision (E1 & E4 in R1 at 0:0) AND H08 unavailability (E5 in R1 at 1:2)
    existing = [
        {"event_id": "E1", "day": 0, "period": 0, "room_id": "R1", "locked": False},
        {"event_id": "E2", "day": 1, "period": 0, "room_id": "R1", "locked": False},
        {"event_id": "E3", "day": 0, "period": 1, "room_id": "R1", "locked": False},
        {"event_id": "E4", "day": 0, "period": 0, "room_id": "R1", "locked": False},
        {"event_id": "E5", "day": 1, "period": 2, "room_id": "R1", "locked": False},
    ]
    zip_path = _make_five_event_dataset(tmp_path, with_preferences=True, existing_schedule=existing)
    state = provision(tmp_path / "state")

    class DummyRouter:
        def call(self, **params):
            return TransportResponse("ok", "mock", params["model_spec"].model_id, text="{}")

    def app():
        return create_app(state, inventory=lambda: {"qwen3.5:4b": "digest"}, router=DummyRouter())

    key = {"Authorization": "Bearer " + private_read(state / "decision_maker.token").decode().strip()}
    with TestClient(app(), base_url=BASE) as c:
        imp = c.post("/api/v1/datasets/import", files={"file": (zip_path.name, zip_path.read_bytes(), "application/zip")}, headers=key).json()
        ack = c.post(
            "/api/v1/runs",
            json={"request_id": "val-existing", "dataset_fingerprint": imp["fingerprint"], "mode": "validate_existing"},
            headers=key,
        ).json()
        run_id = ack["run_id"]
        # Wait for job completion
        for _ in range(50):
            job = c.get(f"/api/v1/jobs/{ack['job_id']}", headers=key).json()
            if job["state"] == "COMPLETED":
                break
        res = c.get(f"/api/v1/runs/{run_id}/result", headers=key)
        assert res.status_code == 200, res.text
        stats = res.json()["constraint_statistics"]
        assert stats["hard_constraints"]["independent_checker_valid"] is False
        assert stats["hard_constraints"]["compliance_percentage"] < 100.0
        by_rule = {r["rule"]: r for r in stats["hard_constraints"]["by_rule"]}
        assert by_rule["H05"]["checker_violations"] >= 1
        assert by_rule["H08"]["checker_violations"] >= 1
        assert by_rule["H05"]["compliance_percentage"] < 100.0
        assert by_rule["H08"]["compliance_percentage"] < 100.0

        # Verify export ZIP contains identical constraint-statistics.json
        exp = c.get(f"/api/v1/runs/{run_id}/export", headers=key)
        assert exp.status_code == 200
        with ZipFile(BytesIO(exp.content)) as z:
            assert "constraint-statistics.json" in z.namelist()
            exported_stats = json.loads(z.read("constraint-statistics.json"))
            assert exported_stats == stats

    # Verify identical statistics after backend restart
    with TestClient(app(), base_url=BASE) as c:
        reloaded = c.get(f"/api/v1/runs/{run_id}/result", headers=key).json()["constraint_statistics"]
        assert reloaded == stats
