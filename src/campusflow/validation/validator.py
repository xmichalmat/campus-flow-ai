"""Independent pairwise validator. Deliberately no solver imports or constraint reuse."""
from collections import Counter
from dataclasses import dataclass
from itertools import combinations
from campusflow.domain.models import Assignment

@dataclass(frozen=True, order=True)
class Conflict:
    kind: str
    event_ids: tuple[str, ...]
    resources: tuple[str, ...]

    @property
    def key(self):
        return (self.kind, self.event_ids, self.resources)

    def as_dict(self):
        return dict(kind=self.kind,event_ids=list(self.event_ids),resources=list(self.resources))

@dataclass(frozen=True)
class ValidationResult:
    conflicts: tuple[Conflict, ...]
    missing_events: tuple[str, ...]
    complete: bool

    @property
    def valid(self):
        return not self.conflicts and self.complete

    @property
    def keys(self):
        return frozenset(c.key for c in self.conflicts)

    def as_dict(self):
        return dict(valid=self.valid, complete=self.complete, missing_events=list(self.missing_events),
                    conflicts=[c.as_dict() for c in self.conflicts])

def validate_partial(c, assignments, expected=None):
    assignments = tuple(assignments)
    expected = set(c.events) if expected is None else set(expected)
    conflicts = set()
    def add(kind, events, resources=()):
        conflicts.add(Conflict(kind,tuple(sorted(set(events))),tuple(sorted(set(resources)))))
    counts = Counter(a.event_id for a in assignments)
    for eid,n in counts.items():
        if n>1: add('duplicate_event',[eid])
    known=[]
    for a in assignments:
        if a.event_id not in c.events:
            add('unknown_event',[a.event_id]); continue
        if a.room_id not in c.rooms:
            add('unknown_room',[a.event_id],[a.room_id]); continue
        if a.day not in c.calendar.days or a.period not in range(len(c.calendar.periods)):
            add('invalid_slot',[a.event_id]); continue
        known.append(a)
        course = c.course(a.event_id)
        room = c.rooms[a.room_id]
        if room.room_type != course.room_type: add('room_type',[a.event_id],[a.room_id])
        if room.capacity < len(c.students_for(a.event_id)): add('capacity',[a.event_id],[a.room_id])
        slot=(a.day,a.period)
        if slot in {(s.day,s.period) for s in room.unavailable_slots}: add('room_unavailable',[a.event_id],[a.room_id])
        t = c.teachers[course.teacher_id]
        if slot in {(s.day,s.period) for s in t.unavailable_slots}: add('teacher_unavailable',[a.event_id],[t.teacher_id])
        banned = [sid for sid in c.students_for(a.event_id)
                  if slot in {(s.day,s.period) for s in c.students[sid].unavailable_slots}]
        if banned: add('student_unavailable',[a.event_id],banned)
    for a,b in combinations(known,2):
        if a.event_id==b.event_id: continue
        ids=[a.event_id,b.event_id]
        if c.events[a.event_id].section_id==c.events[b.event_id].section_id and a.day==b.day:
            add('section_days',ids,[c.events[a.event_id].section_id])
        if a.day!=b.day: continue
        ca,cb = c.course(a.event_id),c.course(b.event_id)
        students = c.students_for(a.event_id)&c.students_for(b.event_id)
        teacher = ca.teacher_id==cb.teacher_id
        if a.period==b.period:
            if a.room_id==b.room_id: add('room_overlap',ids,[a.room_id])
            if teacher: add('teacher_overlap',ids,[ca.teacher_id])
            if students: add('student_overlap',ids,students)
        elif teacher or students:
            first,last=sorted([a,b],key=lambda x:x.period)
            gap=c.calendar.periods[last.period].start_minute-c.calendar.periods[first.period].end_minute
            origin,dest=c.rooms[first.room_id].building_id,c.rooms[last.room_id].building_id
            if gap < c.buildings[origin].travel_minutes[dest]:
                if teacher: add('teacher_travel',ids,[ca.teacher_id])
                if students: add('student_travel',ids,students)
    missing=tuple(sorted(expected-set(counts)))
    return ValidationResult(tuple(sorted(conflicts)),missing,not missing and set(counts)==expected)

def validate_complete(c, assignments):
    return validate_partial(c, assignments)
