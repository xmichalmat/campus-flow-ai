"""CampusFlowAI v1.0 dataset contract models and external scheduling context.

Strict implementation of docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md.
Compatibility with the separate CampusFlow runtime is not implied without
an explicit runtime integration test.
"""

from __future__ import annotations

import re
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

CAMPUSFLOW_FORMAT_VERSION = "campusflowai/1.0"
CF_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x1f\x7f]")


def _validate_cf_id(value: str) -> str:
    if not isinstance(value, str) or not CF_ID_PATTERN.match(value):
        raise ValueError(
            f"Invalid CampusFlow ID '{value}': must match [A-Za-z0-9][A-Za-z0-9._:-]* (1..128 chars)"
        )
    return value


def _validate_clean_text(value: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Text name must be a non-empty string")
    if _CONTROL_CHAR_PATTERN.search(value):
        raise ValueError("Text name must not contain control characters")
    return value


class CFRoomType(StrEnum):
    BASIC = "BASIC"
    COMPUTER = "COMPUTER"
    CHEMISTRY = "CHEMISTRY"
    ELECTRO = "ELECTRO"


class CFPriority(StrEnum):
    P = "P"
    PV = "PV"
    V = "V"


class CFBoardType(StrEnum):
    NONE = "NONE"
    WHITEBOARD = "WHITEBOARD"
    SMART = "SMART"


class CFDataKind(StrEnum):
    REAL = "real"
    HYBRID = "hybrid"
    SYNTHETIC = "synthetic"


class CFActivityType(StrEnum):
    LECTURE = "lecture"
    EXERCISE = "exercise"
    SEMINAR = "seminar"
    LABORATORY = "laboratory"
    OTHER = "other"


class CFSlot(BaseModel):
    model_config = ConfigDict(extra="forbid")

    day: int = Field(ge=0, le=6)
    period: int = Field(ge=0)


class CFCalendarPeriod(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: int = Field(ge=0)
    start_minute: int = Field(ge=0, le=1439)
    end_minute: int = Field(ge=1, le=1440)

    @model_validator(mode="after")
    def check_interval(self) -> CFCalendarPeriod:
        if self.end_minute <= self.start_minute:
            raise ValueError("end_minute must be strictly greater than start_minute")
        return self


class CFCalendar(BaseModel):
    model_config = ConfigDict(extra="forbid")

    days: list[int] = Field(min_length=1)
    periods: list[CFCalendarPeriod] = Field(min_length=1)

    @model_validator(mode="after")
    def check_calendar_invariants(self) -> CFCalendar:
        if len(set(self.days)) != len(self.days):
            raise ValueError("calendar.days must contain unique integers")
        for d in self.days:
            if not (0 <= d <= 6):
                raise ValueError(f"calendar day out of range 0..6: {d}")
        period_ids = [p.period for p in self.periods]
        if len(set(period_ids)) != len(period_ids):
            raise ValueError("calendar.periods[].period must be unique")
        sorted_periods = sorted(self.periods, key=lambda p: p.start_minute)
        durations = {p.end_minute - p.start_minute for p in sorted_periods}
        if len(durations) != 1:
            raise ValueError("All calendar periods must have identical positive duration")
        for prev, curr in zip(sorted_periods, sorted_periods[1:]):
            if prev.end_minute > curr.start_minute:
                raise ValueError("Calendar periods must not overlap")
        return self

    @property
    def block_duration_minutes(self) -> int:
        p = self.periods[0]
        return p.end_minute - p.start_minute


class CFBuilding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    building_id: str
    dominant_type: CFRoomType
    travel_minutes: dict[str, int]

    @field_validator("building_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("travel_minutes")
    @classmethod
    def check_travel(cls, v: dict[str, int]) -> dict[str, int]:
        for dest, mins in v.items():
            _validate_cf_id(dest)
            if isinstance(mins, bool) or not isinstance(mins, int) or mins < 0:
                raise ValueError(f"travel_minutes[{dest}] must be integer >= 0")
        return v


class CFRoomEquipment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pc_count: int = Field(ge=0)
    chemistry_count: int = Field(ge=0)
    electro_count: int = Field(ge=0)
    isolated_circuit: bool
    board: CFBoardType


class CFRoom(BaseModel):
    model_config = ConfigDict(extra="forbid")

    room_id: str
    building_id: str
    room_type: CFRoomType
    capacity: int = Field(ge=1)
    equipment: CFRoomEquipment
    unavailable_slots: list[CFSlot] = Field(default_factory=list)

    @field_validator("room_id", "building_id")
    @classmethod
    def check_ids(cls, v: str) -> str:
        return _validate_cf_id(v)


class CFTeacher(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_id: str
    course_ids: list[str]
    unavailable_slots: list[CFSlot] = Field(default_factory=list)
    preferred_periods: list[int] = Field(default_factory=list)

    @field_validator("teacher_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("course_ids")
    @classmethod
    def check_course_ids(cls, v: list[str]) -> list[str]:
        for cid in v:
            _validate_cf_id(cid)
        if len(set(v)) != len(v):
            raise ValueError("teacher.course_ids must not contain duplicates")
        return v


class CFGroup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    group_id: str
    name: str

    @field_validator("group_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return _validate_clean_text(v)


class CFStudent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    student_id: str
    group_id: str
    enrolled_section_ids: list[str] = Field(min_length=1)
    unavailable_slots: list[CFSlot] = Field(default_factory=list)

    @field_validator("student_id", "group_id")
    @classmethod
    def check_ids(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("enrolled_section_ids")
    @classmethod
    def check_enrolled(cls, v: list[str]) -> list[str]:
        for sid in v:
            _validate_cf_id(sid)
        if len(set(v)) != len(v):
            raise ValueError("student.enrolled_section_ids must not contain duplicates")
        return v


class CFAgentMembership(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str
    priority: CFPriority

    @field_validator("course_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        return _validate_cf_id(v)


class CFAgent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    agent_id: str
    group_id: str
    home_building_id: str
    theme: str
    memberships: list[CFAgentMembership]

    @field_validator("agent_id", "group_id", "home_building_id")
    @classmethod
    def check_ids(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("theme")
    @classmethod
    def check_theme(cls, v: str) -> str:
        return _validate_clean_text(v)


class CFCourse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    course_id: str
    name: str
    owner_agent_id: str
    teacher_id: str
    room_type: CFRoomType
    blocks_per_section: int = Field(ge=1)
    distinct_days: bool
    parent_course_id: str | None = None
    activity_type: CFActivityType | None = None

    @field_validator("course_id", "owner_agent_id", "teacher_id")
    @classmethod
    def check_ids(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("parent_course_id")
    @classmethod
    def check_parent_id(cls, v: str | None) -> str | None:
        return _validate_cf_id(v) if v is not None else None

    @field_validator("name")
    @classmethod
    def check_name(cls, v: str) -> str:
        return _validate_clean_text(v)

    def to_contract_dict(self) -> dict[str, object]:
        """Serialize omitting optional None fields (v1.0 forbids null values)."""
        data = self.model_dump(mode="json", exclude_none=True)
        return data


class CFSection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    section_id: str
    course_id: str
    group_ids: list[str] = Field(min_length=1)
    allowed_room_ids: list[str] = Field(min_length=1)

    @field_validator("section_id", "course_id")
    @classmethod
    def check_ids(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("group_ids", "allowed_room_ids")
    @classmethod
    def check_id_lists(cls, v: list[str]) -> list[str]:
        for item in v:
            _validate_cf_id(item)
        if len(set(v)) != len(v):
            raise ValueError("Reference list must not contain duplicates")
        return v


class CFEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    event_id: str
    section_id: str
    ordinal: int = Field(ge=1)

    @field_validator("event_id", "section_id")
    @classmethod
    def check_ids(cls, v: str) -> str:
        return _validate_cf_id(v)


class CFManifestFileEntry(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str
    sha256: str = Field(min_length=64, max_length=64)


class CFCatalogManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format_version: Literal["campusflowai/1.0"] = CAMPUSFLOW_FORMAT_VERSION
    dataset_id: str
    revision: int = Field(ge=1)
    name: str
    academic_period: str
    data_kind: CFDataKind
    files: list[CFManifestFileEntry]

    @field_validator("dataset_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        return _validate_cf_id(v)

    @field_validator("name", "academic_period")
    @classmethod
    def check_text(cls, v: str) -> str:
        return _validate_clean_text(v)


class CFProvenanceSource(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source_id: str
    description: str
    kind: CFDataKind

    @field_validator("source_id")
    @classmethod
    def check_id(cls, v: str) -> str:
        return _validate_cf_id(v)


class CFProvenanceAssumption(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str
    pointer: str
    classification: Literal["observed", "derived", "approximated", "synthetic", "transformed"]
    method: str
    source_ids: list[str] = Field(default_factory=list)


class CFProvenance(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sources: list[CFProvenanceSource]
    assumptions: list[CFProvenanceAssumption]


class ComponentSchedulingBinding(BaseModel):
    """Explicit external scheduling binding for one CourseDraft component.

    Never invented by the adapter; must be supplied by external scheduling context.
    """

    model_config = ConfigDict(extra="forbid")

    course_code: str
    activity_type: CFActivityType
    course_id: str | None = None
    owner_agent_id: str
    teacher_id: str
    group_priorities: dict[str, CFPriority] = Field(min_length=1)
    section_groups: list[list[str]] = Field(min_length=1)
    allowed_room_ids: list[str] = Field(min_length=1)
    section_room_ids: list[list[str]] | None = None
    student_section_enrolments: dict[str, int] = Field(default_factory=dict)
    explicit_blocks_per_section: int | None = Field(default=None, ge=1)
    explicit_distinct_days: bool | None = None


class ExternalSchedulingContext(BaseModel):
    """Explicit external scheduling context required to produce a valid campusflowai/1.0 export."""

    model_config = ConfigDict(extra="forbid")

    dataset_id: str
    revision: int = Field(default=1, ge=1)
    name: str
    academic_period: str
    data_kind: CFDataKind = CFDataKind.SYNTHETIC
    calendar: CFCalendar
    buildings: list[CFBuilding] = Field(min_length=1)
    rooms: list[CFRoom] = Field(min_length=1)
    teachers: list[CFTeacher] = Field(min_length=1)
    groups: list[CFGroup] = Field(min_length=1)
    students: list[CFStudent] = Field(min_length=1)
    agents: list[CFAgent] = Field(min_length=1)
    component_bindings: list[ComponentSchedulingBinding] = Field(min_length=1)
    allow_academic_hour_conversion_minutes: int | None = Field(default=None, ge=1)
    include_provenance: bool = True


class ExportIssue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    severity: Literal["ERROR", "WARNING"]
    code: str
    file: str
    pointer: str
    entity_id: str | None = None
    message: str


class ExportReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["ACCEPTED", "REJECTED"]
    format_version: str = CAMPUSFLOW_FORMAT_VERSION
    output_dir: str | None = None
    manifest_sha256: str | None = None
    files_written: list[str] = Field(default_factory=list)
    issues: list[ExportIssue] = Field(default_factory=list)
