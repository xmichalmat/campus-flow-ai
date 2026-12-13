"""Ordinal priority, explicit reservation costs, and physical rather than duplicated totals."""
from collections import defaultdict
from dataclasses import asdict, dataclass
from fractions import Fraction

TIERS = ('P', 'PV', 'V')


@dataclass(frozen=True)
class Impact:
    owned_moves: tuple[int, int, int]
    subscribed_moves: tuple[int, int, int]
    unpreferred_period: int
    avoided_day: int
    outside_preferred_building: int
    outside_home: int
    teacher_travel: int
    student_travel: int
    gap_slots: int
    soft_cost: int

    @property
    def order(self):
        return (tuple(a+b for a,b in zip(self.owned_moves,self.subscribed_moves)),
                self.soft_cost, self.teacher_travel + self.student_travel)


class Utilities:
    def __init__(self, campus, profiles, reference):
        self.campus, self.profiles = campus, profiles
        self.reference = {a.event_id:a for a in reference}
        self.owner = {e:campus.course(e).owner_agent_id for e in campus.events}
        self.parties = {e: sorted(campus.subscribers(e) | {self.owner[e]}) for e in campus.events}
        self.teacher = {e:campus.course(e).teacher_id for e in campus.events}
        self.groups = {a.group_id: agent for agent,a in campus.agents.items()}
        self.priorities = {e:TIERS.index(campus.priority(e)) for e in campus.events}
        self.start = self.evaluate(reference)

    def preference(self, assignment, agent):
        p = self.profiles[agent].soft
        building = self.campus.rooms[assignment.room_id].building_id
        return (int(assignment.period not in p.preferred_periods),
                int(assignment.day in p.avoid_days), int(building not in p.preferred_buildings),
                int(building != self.campus.agents[agent].home_building_id))

    def placement_cost(self, assignment):
        # Owner preference unit once per physical event. Subscriber utility is separate.
        return sum(self.preference(assignment,self.owner[assignment.event_id]))

    def _path(self, days):
        travel = gaps = 0
        campus = self.campus
        for assignments in days.values():
            ordered = sorted(assignments,key=lambda a:(a.period,a.event_id))
            for a,b in zip(ordered,ordered[1:]):
                first = campus.rooms[a.room_id].building_id
                second = campus.rooms[b.room_id].building_id
                travel += campus.buildings[first].travel_minutes[second]
                gaps += max(0,b.period-a.period-1)
        return travel,gaps

    def evaluate(self, assignments):
        assignments = tuple(assignments)
        stats = {aid:[0]*10 for aid in self.profiles}
        students = defaultdict(lambda: defaultdict(list))
        teachers = defaultdict(lambda: defaultdict(list))
        owner_teachers = defaultdict(lambda: defaultdict(list))
        owner_cost = 0
        for a in assignments:
            event = a.event_id
            owner = self.owner[event]
            owner_cost += self.placement_cost(a)
            priority = self.priorities[event]
            for aid in self.parties[event]:
                row = stats[aid]
                if a != self.reference[event]:
                    row[priority + (0 if owner==aid else 3)] += 1
                for i,value in enumerate(self.preference(a,aid)):
                    row[6+i] += value
            teacher = self.teacher[event]
            teachers[teacher][a.day].append(a)
            owner_teachers[owner,teacher][a.day].append(a)
            for student in self.campus.students_for(event):
                students[student][a.day].append(a)
        travel_teacher = defaultdict(int)
        travel_student = defaultdict(int)
        group_gaps = defaultdict(int)
        for (owner,_),days in owner_teachers.items():
            travel_teacher[owner] += self._path(days)[0]
        for student,days in students.items():
            group = self.groups[self.campus.students[student].group_id]
            travel, gaps = self._path(days)
            travel_student[group] += travel
            group_gaps[group] += gaps
        local = {}
        for aid,row in stats.items():
            size = sum(s.group_id == self.campus.agents[aid].group_id for s in self.campus.students.values())
            mean_gaps = (group_gaps[aid] + size - 1)//max(1,size)
            cost = sum(row[6:]) + mean_gaps*self.profiles[aid].soft.gap_penalty
            local[aid] = Impact(tuple(row[:3]),tuple(row[3:6]),*row[6:],
                                travel_teacher[aid],travel_student[aid],mean_gaps,cost)
        moves = tuple(sum(row[i] for row in stats.values()) for i in range(3))
        teacher_total = sum(self._path(days)[0] for days in teachers.values())
        return {'moves':moves, 'placement_cost':owner_cost, 'teacher_travel':teacher_total,
                'student_travel':sum(travel_student.values()), 'student_gap_slots':sum(group_gaps.values()), 'local':local}

    def report(self, result, budgets=None):
        limits = budgets or {a:p.concession_budget for a,p in self.profiles.items()}
        regrets = {a:max(0,v.soft_cost-self.start['local'][a].soft_cost) for a,v in result['local'].items()}
        normalized = [Fraction(regrets[a],max(1,limits[a])) for a in regrets]
        return {
            **result,
            'local':{a:{**asdict(v),'concession':regrets[a],'ceiling':limits[a],
                        'soft_delta':v.soft_cost-self.start['local'][a].soft_cost}
                     for a,v in result['local'].items()},
            'fairness':fairness(normalized),
        }


def fairness(values):
    total = sum(values)
    n = len(values)
    if not n:
        return {'maximum':0.0,'mean':0.0,'gini':0.0}
    gini = sum(abs(a-b) for a in values for b in values)/(2*n*total) if total else 0
    return {'maximum':float(max(values)), 'mean':float(total/n), 'gini':float(gini)}


def dominates(a,b):
    """Within the same global progress/priority tier, all agents' ordinal cost vectors."""
    pairs = [(a[key].order,b[key].order) for key in a]
    return all(x<=y for x,y in pairs) and any(x<y for x,y in pairs)
