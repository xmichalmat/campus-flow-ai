"""Shared integer quality potential and CP-SAT encoding for valid timetables."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations

from campusflow.phase4.utility import fairness

OBJECTIVES = ("student_idle_minutes","teacher_idle_minutes","travel_minutes","preference_violations")


@dataclass(frozen=True)
class QualityLimits:
    mode: str = "LEX"
    max_mandatory: int = 0
    max_distinct: int = 8
    max_cumulative: int = 12
    max_burden_increase_permille: int = 1000

    def __post_init__(self):
        if self.mode not in ("LEX","PARETO") or min(self.max_mandatory,self.max_distinct,
                self.max_cumulative,self.max_burden_increase_permille)<0:
            raise ValueError("invalid quality policy")


def improved(before, after, policy):
    return after < before if policy.mode=="LEX" else after!=before and all(a<=b for a,b in zip(after,before))


class Quality:
    def __init__(self,campus):
        self.campus = campus
        self.periods = {p.period:p for p in campus.calendar.periods}
        if (tuple(self.periods)!=tuple(range(6)) or any(p.end_minute<=p.start_minute for p in self.periods.values())
                or any(self.periods[i].end_minute>self.periods[i+1].start_minute for i in range(5))):
            raise ValueError("quality optimization needs the supported six chronological periods")
        if any(campus.buildings[a].travel_minutes.get(b)!=campus.buildings[b].travel_minutes.get(a)
               or b not in campus.buildings[a].travel_minutes for a in campus.buildings for b in campus.buildings):
            raise ValueError("asymmetric or missing travel unsupported by current hard solver")
        attendance={sid:set() for sid in campus.sections}
        for student in campus.students.values():
            for sid in student.enrolled_section_ids:
                attendance[sid].add(student.student_id)
        self.enrollment={e:attendance[event.section_id] for e,event in campus.events.items()}
        people={"student":{p:[] for p in campus.students},"teacher":{p:[] for p in campus.teachers}}
        for e in sorted(campus.events):
            for person in self.enrollment[e]:
                people["student"][person].append(e)
            people["teacher"][campus.course(e).teacher_id].append(e)
        self.people={role:{p:tuple(events) for p,events in by_person.items()} for role,by_person in people.items()}
        slots={(d,p) for d in campus.calendar.days for p in self.periods}
        unavailable=lambda person: {(s.day,s.period) for s in person.unavailable_slots}
        teacher_blocked={t:unavailable(p) for t,p in campus.teachers.items()}
        student_blocked={s:unavailable(p) for s,p in campus.students.items()}
        minimum={}
        for e,members in self.enrollment.items():
            course=campus.course(e)
            blocked=teacher_blocked[course.teacher_id].union(*(student_blocked[s] for s in members))
            for slot in slots-blocked:
                key=(course.room_type,slot)
                minimum[key]=min(minimum.get(key,len(members)),len(members))
        self.compatible_periods={room.room_id:sum(minimum.get((room.room_type,slot),room.capacity+1)<=room.capacity
                                    for slot in slots-unavailable(room)) for room in campus.rooms.values()}

    def interval(self,left,right):
        c = self.campus
        a,b = (c.rooms[p.room_id].building_id for p in (left,right))
        travel = c.buildings[a].travel_minutes[b] if a!=b else 0
        gap = max(0,self.periods[right.period].start_minute-self.periods[left.period].end_minute)
        return gap,max(0,gap-travel),travel,int(a!=b)

    def preferred_violation(self,a):
        return int(a.period not in self.campus.teachers[self.campus.course(a.event_id).teacher_id].preferred_periods)

    def measure(self,schedule):
        c = self.campus
        schedule = tuple(schedule)
        by_id = {a.event_id:a for a in schedule}
        totals = {}
        raw_people = {}
        for role, population in self.people.items():
            raw_people[role] = {}
            totals[role] = [0,0,0,0]
            for person,events in population.items():
                day = defaultdict(list)
                for e in events:
                    day[by_id[e].day].append(by_id[e])
                values = [0,0,0,0]
                for placements in day.values():
                    placements.sort(key=lambda a:a.period)
                    for left,right in zip(placements,placements[1:]):
                        values = [a+b for a,b in zip(values,self.interval(left,right))]
                raw_people[role][person] = values
                totals[role] = [a+b for a,b in zip(totals[role],values)]
        pref = sum(self.preferred_violation(a) for a in schedule)
        student,teacher = totals["student"],totals["teacher"]
        seats = sum(c.rooms[a.room_id].capacity for a in schedule)
        occupied = sum(len(self.enrollment[a.event_id]) for a in schedule)
        possible = len(c.calendar.days)*len(c.calendar.periods)*len(c.rooms)-sum(
            len({(s.day,s.period) for s in r.unavailable_slots if s.day in c.calendar.days}) for r in c.rooms.values())
        booked = defaultdict(int)
        for a in schedule:
            booked[a.room_id]+=1
        return {"potential":[student[1],teacher[1],student[2]+teacher[2],pref],
                "student":{"raw_gap":student[0],"idle":student[1],"travel":student[2],"transfers":student[3]},
                "teacher":{"raw_gap":teacher[0],"idle":teacher[1],"travel":teacher[2],"transfers":teacher[3]},
                "room":{"seats_used":occupied,"seats_booked":seats,"capacity_waste":seats-occupied,
                        "booked_periods":len(schedule),"available_periods":possible,
                        "per_room":{room:{"booked":booked[room],"compatible_available":n}
                                    for room,n in self.compatible_periods.items()}},"participants":raw_people,
                "groups":{group:{metric:sum(raw_people["student"][s][i] for s,p in c.students.items() if p.group_id==group)
                                for i,metric in enumerate(("raw_gap","idle","travel","transfers"))}
                          for group in sorted({s.group_id for s in c.students.values()})}}

    def potentials(self,model,choices,literals,fixed):
        """Encode consecutive meetings per actual attendance signature, including fixed meetings."""
        by_event = {e:list(zip(places,literals[e])) for e,places in choices.items()}
        by_event.update({a.event_id:[(a,1)] for a in fixed})
        signature = defaultdict(int)
        for role,people in self.people.items():
            for events in people.values():
                signature[role,events] += 1
        idle = {"student":[],"teacher":[]}
        travel = []
        for (role,events),weight in signature.items():
            by_day = defaultdict(list)
            for e in events:
                for a,lit in by_event[e]:
                    by_day[a.day].append((a,lit))
            for options in by_day.values():
                options.sort(key=lambda x:x[0].period)
                for (a,x),(b,y) in combinations(options,2):
                    if a.period==b.period or a.event_id==b.event_id:
                        continue
                    _,gap,distance,_ = self.interval(a,b)
                    if not (gap or distance):
                        continue
                    middle = [z for p,z in options if a.period<p.period<b.period]
                    arc = model.new_bool_var("consecutive")
                    model.add(arc<=x)
                    model.add(arc<=y)
                    for z in middle:
                        model.add(arc + z<=1)
                    model.add(arc>=x+y-1-sum(middle))
                    idle[role].append(arc*gap*weight)
                    travel.append(arc*distance*weight)
        preference = sum(self.preferred_violation(a)*v for options in by_event.values() for a,v in options)
        return sum(idle["student"]),sum(idle["teacher"]),sum(travel),preference


def constrain_improvement(model, potentials, target, limits):
    branches = []
    for i,(current,base) in enumerate(zip(potentials,target)):
        if limits.mode=="PARETO":
            model.add(current<=base)
        branch = model.new_bool_var("improves component")
        model.add(current<base).only_enforce_if(branch)
        if limits.mode=="LEX":
            for j in range(i):
                model.add(potentials[j]==target[j]).only_enforce_if(branch)
        branches.append(branch)
    model.add_bool_or(branches)


def burden(costs, ceilings):
    return fairness([v/max(1,ceilings[a]) for a,v in costs.items()])
