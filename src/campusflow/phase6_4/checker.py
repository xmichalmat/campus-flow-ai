"""Independent public H01–H11 checker. It consumes no CP-SAT domains."""
from collections import Counter,defaultdict
from dataclasses import dataclass

from .domain import Assignment


@dataclass(frozen=True,order=True)
class Violation:
    rule:str
    events:tuple
    detail:str
    available_minutes:int=-1
    required_minutes:int=-1


@dataclass(frozen=True)
class Check:
    complete:bool
    violations:tuple
    missing:tuple

    @property
    def valid(self):
        return self.complete and not self.violations


def validate_schedule(problem,assignments,*,partial=False,locks=None):
    locks=problem.locks if locks is None else locks
    if any(locks.get(e)!=a for e,a in problem.locks.items()):
        raise ValueError("the independent checker cannot relax imported locks")
    data=tuple(assignments)
    issues=set()
    known={}
    rooms=problem.entities["rooms"]
    attendance=defaultdict(list)
    by_room=defaultdict(list)
    sessions=defaultdict(list)
    for row in data:
        if not isinstance(row,Assignment):
            issues.add(Violation("H01",(),"invalid assignment type"))
            continue
        e=row.event_id
        if e in known:
            issues.add(Violation("H01",(e,),"duplicate event"))
            continue
        if e not in problem.facts or row.room_id not in rooms or row.day not in problem.days or row.period not in problem.periods:
            issues.add(Violation("H01",(e,),"unknown event, room or slot"))
            continue
        known[e]=row
        facts=problem.facts[e]
        course=facts.course
        room=rooms[row.room_id]
        if room.room_id not in facts.section.allowed_room_ids or room.room_type!=course.room_type:
            issues.add(Violation("H02",(e,),"room eligibility"))
        demand=len(facts.students)
        if room.capacity<demand:
            issues.add(Violation("H03",(e,),"capacity"))
        equipment=room.equipment
        if ((course.room_type=="COMPUTER" and equipment.pc_count<demand)
                or (course.room_type=="CHEMISTRY" and equipment.chemistry_count<demand)
                or (course.room_type=="ELECTRO" and (equipment.electro_count<demand or not equipment.isolated_circuit))):
            issues.add(Violation("H04",(e,),"equipment"))
        teacher=problem.entities["teachers"][course.teacher_id]
        unavailable=([room,teacher]+[problem.entities["students"][s] for s in facts.students])
        if any(row.key==x.key for person in unavailable for x in person.unavailable_slots):
            issues.add(Violation("H08",(e,),"unavailability"))
        attendance["H06",course.teacher_id,row.day].append(row)
        for s in facts.students:
            attendance["H07",s,row.day].append(row)
        by_room[row.room_id,row.key].append(e)
        if course.distinct_days:
            sessions[facts.section.section_id,row.day].append(e)
    for rule,groups,detail in (("H05",by_room,"room collision"),("H09",sessions,"section days")):
        for ids in groups.values():
            if len(ids)>1:
                issues.add(Violation(rule,tuple(sorted(ids)),detail))
    for (rule,_,_),rows in attendance.items():
        rows.sort(key=lambda a:(problem.periods[a.period].start_minute,a.event_id))
        slots=defaultdict(list)
        for a in rows:
            slots[a.period].append(a.event_id)
        for ids in slots.values():
            if len(ids)>1:
                issues.add(Violation(rule,tuple(sorted(ids)),"participant collision"))
        for left,right in zip(rows,rows[1:]):
            if left.period==right.period:
                continue
            available=problem.periods[right.period].start_minute-problem.periods[left.period].end_minute
            required=problem.travel[rooms[left.room_id].building_id][rooms[right.room_id].building_id]
            if available<required:
                issues.add(Violation("H10",(left.event_id,right.event_id),
                                     "teacher travel" if rule=="H06" else "student travel",available,required))
    for e,required in locks.items():
        if known.get(e)!=required:
            issues.add(Violation("H11",(e,),"immutable reservation"))
    missing=tuple(sorted(problem.facts.keys()-known.keys()))
    if missing and not partial:
        issues.add(Violation("H01",missing,"missing events"))
    return Check(not missing and len(known)==len(data),tuple(sorted(issues)),missing)
