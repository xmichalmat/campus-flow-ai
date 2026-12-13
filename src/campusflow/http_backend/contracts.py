"""HTTP v1 request and response types."""
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Id = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
Fingerprint = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{64}$")]
RequestId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9._:-]{1,100}$")]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Error(Strict):
    code: str


class RunOptions(Strict):
    seconds: Annotated[float, Field(gt=0, le=900)] = 180.0
    operations: Annotated[int, Field(ge=1, le=128)] = 64
    calls: Annotated[int, Field(ge=1, le=64)] = 32
    quality_ops: Annotated[int, Field(ge=1, le=64)] = 24
    quality_seconds: Annotated[float, Field(gt=0, le=120)] = 45.0
    fallback: bool = True


class RunCreate(Strict):
    request_id: RequestId
    dataset_fingerprint: Fingerprint
    mode: Literal["fresh", "replan", "validate_existing"] = "fresh"
    policy: Literal["H68_ACTIVE"] = "H68_ACTIVE"
    local_simulation: bool = False
    options: RunOptions = Field(default_factory=RunOptions)


class Revision(Strict):
    request_id: RequestId
    expected_seq: Annotated[int, Field(ge=0)]
    expected_revision: Annotated[int, Field(ge=0)]


class Command(Revision):
    action: Literal["PAUSE", "RESUME", "CANCEL"]


class Decision(Revision):
    action: Literal["DEFER", "ABORT", "RESUME"]


class Preview(Revision):
    text: Annotated[str, StringConstraints(min_length=1, max_length=400)]


class Approve(Revision):
    proposal_id: Fingerprint


class Job(Strict):
    job_id: Id
    request_id: RequestId
    state: Literal["ACCEPTED","RUNNING","PENDING","COMPLETED","FAILED","INTERRUPTED","NOT_APPLIED"]
    run_id: Id | None = None
    outcome: str | None = None
    child_run_id: Id | None = None
    result: dict | None = None
    accepted_config: dict | None = None


class Health(Strict):
    status: Literal["ok"] = "ok"


class Readiness(Strict):
    ready: bool
    storage: str
    runtime: str
    model_ready: bool
    unavailable_models: list[str]
    api_ready: bool = True
    planning_ready: bool
    extraction_ready: bool
    extraction_blocker: str | None = None


class SimulationCandidate(Strict):
    fingerprint: Fingerprint
    dataset_id: str
    name: str
    revision: int
    data_kind: Literal["hybrid"]
    purpose: Literal["phase65-local-research-simulation"]
    scope: Literal["local-only"]


class SimulationReceipt(Strict):
    grant_id: Id
    import_id: Id
    authorized_by: str
    authorized_at: str
    expires_at: str
    revoked_at: str | None = None


class SimulationConsent(Strict):
    fingerprint: Fingerprint
    attested: bool


class SimulationRevocation(Strict):
    fingerprint: Fingerprint
    grant_id: Id


class ImportResult(Strict):
    import_id: Id
    import_status: str
    feasibility_status: str
    fingerprint: Fingerprint | None
    issues: list[dict]
    local_simulation_allowed: bool
    candidate: SimulationCandidate | None = None
    simulation_receipt: SimulationReceipt | None = None
    authorization_status: Literal["REQUIRED", "AUTHORIZED", "EXPIRED", "REVOKED"] | None = None


class DatasetSummary(Strict):
    snapshot_id: Fingerprint
    dataset_id: str
    name: str
    data_kind: str
    dataset_revision: int
    counts: dict[str, int]
    local_simulation_allowed: bool


class DatasetDetail(DatasetSummary):
    days: list[int]
    periods: list[dict]
    timetable_entities: dict
    format_version: str
    academic_period: str
    existing_schedule: dict | None
    has_existing: bool
    immutable_locks: int


class ModelSettings(Strict):
    provider: str
    available: list[str]
    assignments: dict[str, str]
    requested_temperature: float
    local_only: bool
    ready: bool


class Capabilities(Strict):
    api_version: str
    facade_version: str
    facade_source: str
    policy: str
    modes: list[str]
    notice: str
    active_workloads: int
    event_page_limit: int
    upload_max_bytes: int
    commands: list[str]
    human_actions: list[str]
    preferences: list[str]
    unsupported: list[str]
    models: ModelSettings


class RunView(Strict):
    run_id: Id
    parent_run_id: Id | None
    dataset_fingerprint: Fingerprint
    policy: str
    mode: str
    raw_status: str
    lifecycle: str
    termination: str | None
    seq: int
    revision: int
    feasibility_revision: int
    quality_revision: int
    assigned: int
    total: int
    complete: bool
    valid: bool
    partial: bool
    operations: int
    inference_reservations: int
    local_simulation: bool
    notice: str | None
    participation: dict | None
    open_cases: list[dict]
    configured_options: dict
    preference_result: dict | None


class Event(Strict):
    run_id: Id
    seq: int
    stage: str
    source: str
    revision: int
    quality_revision: int | None = None
    actor: str | None
    data: dict


class EventPage(Strict):
    events: list[Event]
    next_cursor: int
    last_seq: int


class Schedule(Strict):
    run_id: Id
    seq: int
    revision: int
    partial: bool
    complete: bool
    valid: bool
    publishes_result: bool
    assignments: list[dict]


class Case(Strict):
    case_id: str
    run_id: Id
    seq: int
    revision: int
    unassigned_event_ids: list[str]
    failed_attempts: int
    remaining_attempts: int
    legal_actions: list[str]
    advisory_only: bool = True
    reason: str | None
    history: list[dict]
    remaining_operations: int


class ResultView(Strict):
    run: RunView
    validation: dict
    quality: dict | None
    export_available: bool
    files: list[dict]


class RunPreflight(Strict):
    mode: Literal["fresh", "replan", "validate_existing"] = "fresh"
    local_simulation: bool = False


class RunPreflightResult(Strict):
    g6: Literal["PASSED", "FAILED"]
    blocking: list[Error]
