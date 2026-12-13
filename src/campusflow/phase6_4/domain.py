"""Strict public wire types and immutable planning indexes."""
from collections import defaultdict
from dataclasses import dataclass
from types import MappingProxyType
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, TypeAdapter

FORMAT = "campusflowai/1.0"
Id = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]*$", max_length=128)]
Text = Annotated[str, StringConstraints(min_length=1, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$")]
Nonnegative = Annotated[int, Field(ge=0)]
Positive = Annotated[int, Field(ge=1)]
Day = Annotated[int, Field(ge=0, le=6)]
RoomType = Literal["BASIC", "COMPUTER", "CHEMISTRY", "ELECTRO"]
Priority = Literal["P", "PV", "V"]
DataKind = Literal["real", "hybrid", "synthetic"]


class Wire(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Slot(Wire):
    day: Day
    period: Nonnegative

    @property
    def key(self):
        return self.day, self.period


class Assignment(Slot):
    event_id: Id
    room_id: Id


class Existing(Assignment):
    locked: bool

    def placement(self):
        return Assignment(**self.model_dump(exclude={"locked"}))


class Period(Wire):
    period: Nonnegative
    start_minute: Annotated[int, Field(ge=0,le=1439)]
    end_minute: Annotated[int, Field(ge=1,le=1440)]


class Calendar(Wire):
    days: Annotated[tuple[Day, ...], Field(min_length=1,json_schema_extra={"uniqueItems":True})]
    periods: Annotated[tuple[Period, ...], Field(min_length=1)]


class Building(Wire):
    building_id: Id
    dominant_type: RoomType
    travel_minutes: dict[Id, Nonnegative]


class Equipment(Wire):
    pc_count: Nonnegative
    chemistry_count: Nonnegative
    electro_count: Nonnegative
    isolated_circuit: bool
    board: Literal["NONE","WHITEBOARD","SMART"]


UniqueIds = Annotated[tuple[Id, ...], Field(json_schema_extra={"uniqueItems":True})]
Slots = Annotated[tuple[Slot, ...], Field(json_schema_extra={"uniqueItems":True})]


class Room(Wire):
    room_id: Id
    building_id: Id
    room_type: RoomType
    capacity: Positive
    equipment: Equipment
    unavailable_slots: Slots


class Teacher(Wire):
    teacher_id: Id
    course_ids: UniqueIds
    unavailable_slots: Slots
    preferred_periods: Annotated[tuple[Nonnegative,...],Field(json_schema_extra={"uniqueItems":True})]


class Group(Wire):
    group_id: Id
    name: Text


class Student(Wire):
    student_id: Id
    group_id: Id
    enrolled_section_ids: Annotated[UniqueIds,Field(min_length=1)]
    unavailable_slots: Slots


class Membership(Wire):
    course_id: Id
    priority: Priority


class Agent(Wire):
    agent_id: Id
    group_id: Id
    home_building_id: Id
    theme: Text
    memberships: Annotated[tuple[Membership,...],Field(json_schema_extra={"uniqueItems":True})]


class Course(Wire):
    course_id: Id
    name: Text
    owner_agent_id: Id
    teacher_id: Id
    room_type: RoomType
    blocks_per_section: Positive
    distinct_days: bool
    parent_course_id: Id = None
    activity_type: Literal["lecture","exercise","seminar","laboratory","other"] = None


class Section(Wire):
    section_id: Id
    course_id: Id
    group_ids: Annotated[UniqueIds,Field(min_length=1)]
    allowed_room_ids: Annotated[UniqueIds,Field(min_length=1)]


class Event(Wire):
    event_id: Id
    section_id: Id
    ordinal: Positive


class FileDigest(Wire):
    file: Text
    sha256: Annotated[str,StringConstraints(pattern=r"^[a-f0-9]{64}$")]


class Manifest(Wire):
    format_version: Literal["campusflowai/1.0"]
    dataset_id: Id
    revision: Positive
    name: Text
    academic_period: Text
    data_kind: DataKind
    files: Annotated[tuple[FileDigest,...],Field(min_length=10,max_length=12)]


class Source(Wire):
    source_id: Id
    description: Text
    kind: DataKind


class Assumption(Wire):
    file: Text
    pointer: str
    classification: Literal["observed","derived","approximated","synthetic","transformed"]
    method: Text
    source_ids: UniqueIds


class Provenance(Wire):
    sources: tuple[Source,...]
    assumptions: tuple[Assumption,...]


ENTITIES = {"buildings":Building,"rooms":Room,"teachers":Teacher,"groups":Group,"students":Student,
            "agents":Agent,"courses":Course,"sections":Section,"events":Event}
ID_FIELDS = {name:{"buildings":"building","courses":"course"}.get(name,name[:-1])+"_id" for name in ENTITIES}
ADAPTERS = {name+".json":TypeAdapter(Annotated[tuple[t,...],Field(min_length=1)]) for name,t in ENTITIES.items()}
ADAPTERS.update({"calendar.json":TypeAdapter(Calendar),"catalog_manifest.json":TypeAdapter(Manifest),
                 "existing_schedule.json":TypeAdapter(tuple[Existing,...]),"provenance.json":TypeAdapter(Provenance)})
OPTIONAL = frozenset({"existing_schedule.json","provenance.json"})
REQUIRED = ADAPTERS.keys()-OPTIONAL


def public_schema(name):
    schema=ADAPTERS[name].json_schema()
    schema["$schema"]="https://json-schema.org/draft/2020-12/schema"
    schema["$id"]="urn:campusflowai:1.0:"+name
    # A default in the Python wire model implements omission only. It is not a JSON default.
    for obj in [schema,*schema.get("$defs",{}).values()]:
        for prop in obj.get("properties",{}).values():
            prop.pop("default",None)
    return schema


@dataclass(frozen=True)
class Snapshot:
    manifest: Manifest
    fingerprint: str
    files: MappingProxyType


@dataclass(frozen=True)
class EventFacts:
    section: Section
    course: Course
    students: tuple
    subscribers: frozenset
    priority: Priority
    unavailable: frozenset


class Problem:
    """Immutable indexed view of a validated public snapshot."""
    __slots__=("snapshot","entities","days","periods","chronology","slots","travel","facts","signatures",
               "by_owner","existing","locks","room_unavailable","membership","_sealed")

    def __init__(self,snapshot,raw):
        self.snapshot=snapshot
        self.entities=MappingProxyType({name:MappingProxyType({
            getattr(row,ID_FIELDS[name]):row for row in raw[name+".json"]}) for name in ENTITIES})
        calendar=raw["calendar.json"]
        self.days=tuple(sorted(calendar.days))
        self.chronology=tuple(sorted(calendar.periods,key=lambda p:p.start_minute))
        self.periods=MappingProxyType({p.period:p for p in self.chronology})
        self.slots=tuple((d,p.period) for d in self.days for p in self.chronology)
        self.travel=MappingProxyType({b.building_id:MappingProxyType(dict(b.travel_minutes))
                                     for b in self.entities["buildings"].values()})
        attendees=defaultdict(list)
        members=defaultdict(list)
        group_agent={a.group_id:a.agent_id for a in self.entities["agents"].values()}
        for s in self.entities["students"].values():
            for section in s.enrolled_section_ids:
                attendees[section].append(s.student_id)
        self.membership=MappingProxyType({a.agent_id:MappingProxyType({m.course_id:m.priority for m in a.memberships})
                                        for a in self.entities["agents"].values()})
        infos={}
        owners=defaultdict(list)
        for e,event in sorted(self.entities["events"].items()):
            section=self.entities["sections"][event.section_id]
            course=self.entities["courses"][section.course_id]
            students=tuple(sorted(attendees[section.section_id]))
            subscribers=frozenset(group_agent[g] for g in section.group_ids)
            rank=min((self.membership[a][course.course_id] for a in subscribers),key=("P","PV","V").index)
            teacher=self.entities["teachers"][course.teacher_id]
            unavailable={s.key for s in teacher.unavailable_slots}
            members["teacher",course.teacher_id].append(e)
            for s in students:
                members["student",s].append(e)
                unavailable.update(t.key for t in self.entities["students"][s].unavailable_slots)
            infos[e]=EventFacts(section,course,students,subscribers,rank,frozenset(unavailable))
            owners[course.owner_agent_id].append(e)
        signatures=defaultdict(list)
        for person,events in members.items():
            signatures[tuple(events)].append(person)
        self.facts=MappingProxyType(infos)
        self.signatures=MappingProxyType({k:tuple(v) for k,v in signatures.items()})
        self.by_owner=MappingProxyType({a:tuple(owners[a]) for a in sorted(self.entities["agents"])})
        entries=raw.get("existing_schedule.json")
        self.existing=None if entries is None else tuple(a.placement() for a in entries)
        self.locks=MappingProxyType({a.event_id:a.placement() for a in entries or () if a.locked})
        self.room_unavailable=MappingProxyType({r.room_id:frozenset(s.key for s in r.unavailable_slots)
                                               for r in self.entities["rooms"].values()})
        self._sealed=True

    def __setattr__(self,name,value):
        if getattr(self,"_sealed",False):
            raise AttributeError("immutable planning problem")
        object.__setattr__(self,name,value)
