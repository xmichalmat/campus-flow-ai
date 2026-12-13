"""Explicit budget profiles and baseline-bound individual/group travel guardrails."""
from dataclasses import dataclass
from math import ceil

from campusflow.phase6_4.planning import Board, QualityPolicy, measure
from .profile import distribution


@dataclass(frozen=True)
class QualityProfile:
    budget: str = "relative_only"
    objective: str = "pareto"
    absolute_distinct: int = 8
    absolute_cumulative: int = 12
    permille: int = 10
    ceiling: int = 40
    travel_harm: int | None = 0

    def effective(self, problem):
        n = len(problem.facts)
        relative = min(n, self.ceiling, max(1, n * self.permille // 1000))
        if self.budget == "absolute_only":
            distinct, cumulative = min(n,self.absolute_distinct), self.absolute_cumulative
        elif self.budget == "relative_only":
            distinct, cumulative = relative, 2 * relative
        elif self.budget == "combined":
            distinct, cumulative = min(relative,self.absolute_distinct), min(2 * relative,self.absolute_cumulative)
        else:
            raise ValueError("unknown budget profile")
        owners = {a: (8 if self.budget == "absolute_only" else max(1,min(8,ceil(len(events)/50))))
                  for a,events in problem.by_owner.items()}
        max_owner = max(owners.values(),default=0)
        return QualityPolicy(mode=self.objective,distinct=distinct,cumulative=cumulative,per_owner=max_owner), owners

    def __post_init__(self):
        if (not 0 <= self.permille <= 1000 or not 1 <= self.ceiling <= 40 or min(self.absolute_distinct,self.absolute_cumulative)<0
                or self.travel_harm is not None and self.travel_harm < 0):
            raise ValueError("invalid quality budgets")


def group_measures(problem, measured):
    groups = {g: {"raw_gap": 0, "travel": 0, "idle": 0} for g in problem.entities["groups"]}
    for student, row in measured["individual"]["student"].items():
        group = problem.entities["students"][student].group_id
        for key in groups[group]:
            groups[group][key] += row[key]
    return groups


def summarize(problem, schedule, baseline=None):
    measure_now = measure(problem,schedule)
    groups = group_measures(problem,measure_now)
    base_groups = group_measures(problem,baseline) if baseline else None
    distribution_by = {}
    for kind, people in measure_now["individual"].items():
        distribution_by[kind] = statistics_for(people,baseline["individual"][kind] if baseline else None)
    distribution_by["groups"] = statistics_for(groups,base_groups)
    rooms = measure_now["room_utilization"].values()
    return {"potential":measure_now["potential"],"distribution":distribution_by,
            "booked_room_periods":sum(r["booked_periods"] for r in rooms),
            "available_room_periods":sum(r["available_periods"] for r in rooms),
            "unused_booked_seats":measure_now["unused_booked_seats"]}


def statistics_for(values, baseline):
    result = {}
    for k in ("raw_gap","travel","idle"):
        result[k] = {"total":sum(v[k] for v in values.values()),"distribution":distribution(v[k] for v in values.values())}
        if baseline:
            result[k]["harm"] = distribution(v[k]-baseline[pid][k] for pid,v in values.items())
    return result


class FairBoard(Board):
    def __init__(self, problem, initial, profile, **kwargs):
        policy, self.owner_limits = profile.effective(problem)
        super().__init__(problem,initial,quality=policy,**kwargs)
        self.profile = profile
        self.baseline = measure(problem,initial)
        self.baseline_groups = group_measures(problem,self.baseline)

    def _quality_gate(self, schedule, changed, old, new, spend):
        deny, updated, before, after = super()._quality_gate(schedule,changed,old,new,spend)
        if deny:
            return deny,updated,before,after
        if any(n > self.owner_limits[owner] for owner,n in updated.items()):
            return "ADAPTIVE_OWNER_LIMIT",spend,before,after
        cap = self.profile.travel_harm
        if cap is not None:
            measured = measure(self.problem,schedule)
            if any(row["travel"]-self.baseline["individual"][kind][p]["travel"]>cap
                   for kind,people in measured["individual"].items() for p,row in people.items()):
                return "INDIVIDUAL_TRAVEL_FAIRNESS",spend,before,after
            groups = group_measures(self.problem,measured)
            if any(row["travel"]-self.baseline_groups[g]["travel"]>cap for g,row in groups.items()):
                return "GROUP_TRAVEL_FAIRNESS",spend,before,after
        return "",updated,before,after
