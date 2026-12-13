"""Immutable canonical domain. No solver or provider imports."""
from dataclasses import dataclass
from typing import Annotated, Literal, Mapping
from pydantic import BaseModel, ConfigDict, Field

Priority = Literal['P', 'PV', 'V']
RoomType = Literal['COMPUTER', 'BASIC', 'CHEMISTRY', 'ELECTRO']
Day = Annotated[int, Field(ge=0, le=4)]
PeriodIndex = Annotated[int, Field(ge=0, le=5)]

class StrictModel(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True, frozen=True)

class Slot(StrictModel):
    day: Day
    period: PeriodIndex

class Assignment(Slot):
    event_id: str
    room_id: str

class Equipment(StrictModel):
    pc_count: Annotated[int, Field(ge=0)]
    chemistry_count: Annotated[int, Field(ge=0)]
    electro_count: Annotated[int, Field(ge=0)]
    isolated_circuit: bool
    board: Literal['SMART', 'WHITEBOARD']

class Room(StrictModel):
    room_id: str
    building_id: str
    room_type: RoomType
    capacity: Annotated[int, Field(gt=0)]
    equipment: Equipment
    unavailable_slots: tuple[Slot, ...]

class Building(StrictModel):
    building_id: str
    dominant_type: RoomType
    travel_minutes: dict[str, Annotated[int, Field(ge=0)]]

class Period(StrictModel):
    period: PeriodIndex
    start_minute: int
    end_minute: int

class Calendar(StrictModel):
    days: tuple[Day, ...]
    periods: tuple[Period, ...]

class Membership(StrictModel):
    course_id: str
    priority: Priority

class Agent(StrictModel):
    agent_id: str
    theme: str
    home_building_id: str
    group_id: str
    memberships: tuple[Membership, ...]

class Course(StrictModel):
    course_id: str
    name: str
    room_type: RoomType
    owner_agent_id: str
    teacher_id: str
    blocks_per_section: Annotated[int, Field(ge=2,le=2)]
    distinct_days: Literal[True]

class Teacher(StrictModel):
    teacher_id: str
    course_ids: tuple[str, ...]
    unavailable_slots: tuple[Slot, ...]
    preferred_periods: tuple[PeriodIndex, ...]

class Student(StrictModel):
    student_id: str
    group_id: str
    enrolled_section_ids: tuple[str, ...]
    unavailable_slots: tuple[Slot, ...]

class Section(StrictModel):
    section_id: str
    course_id: str
    group_ids: tuple[str, ...]

class Event(StrictModel):
    event_id: str
    section_id: str
    ordinal: Annotated[int, Field(ge=1,le=2)]

@dataclass(frozen=True)
class Campus:
    buildings: Mapping[str, Building]
    rooms: Mapping[str, Room]
    calendar: Calendar
    agents: Mapping[str, Agent]
    courses: Mapping[str, Course]
    teachers: Mapping[str, Teacher]
    students: Mapping[str, Student]
    sections: Mapping[str, Section]
    events: Mapping[str, Event]

    def course(self, event_id):
        return self.courses[self.sections[self.events[event_id].section_id].course_id]

    def students_for(self, event_id):
        section = self.events[event_id].section_id
        return frozenset(s.student_id for s in self.students.values() if section in s.enrolled_section_ids)

    def priority(self, event_id):
        section = self.sections[self.events[event_id].section_id]
        priorities = [m.priority for a in self.agents.values() if a.group_id in section.group_ids
                      for m in a.memberships if m.course_id == section.course_id]
        return min(priorities, key={'P':0, 'PV':1, 'V':2}.get)

    def owned(self, agent_id):
        return tuple(e for e in sorted(self.events) if self.course(e).owner_agent_id == agent_id)

    def subscribers(self, event_id):
        groups = self.sections[self.events[event_id].section_id].group_ids
        return frozenset(a.agent_id for a in self.agents.values() if a.group_id in groups)
