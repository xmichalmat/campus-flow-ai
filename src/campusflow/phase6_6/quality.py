"""Phase 6.6 extended quality profiles (floor8-Pareto), chronological gap metrics, and harm guards."""
from dataclasses import dataclass
from math import ceil

from campusflow.phase6_4.planning import Board, QualityPolicy, measure
from campusflow.phase6_5.profile import distribution
from campusflow.phase6_5.quality import group_measures


@dataclass(frozen=True)
class ExtendedQualityProfile:
    """Additive Phase 6.6 quality profile supporting historical profiles plus versioned floor8-Pareto."""

    budget: str = "floor8"  # "floor8" | "relative_only" | "absolute_only" | "combined"
    objective: str = "pareto"  # "pareto" | "lex"
    absolute_distinct: int = 8
    absolute_cumulative: int = 12
    permille: int = 10
    floor_distinct: int = 8
    ceiling: int = 40
    travel_harm: int | None = 0
    raw_gap_harm: int | None = None  # Explicit optional chronological gap harm guard (None = reported, not capped)
    mandatory: int = 0

    def __post_init__(self):
        if self.budget not in ("floor8", "relative_only", "absolute_only", "combined"):
            raise ValueError("unknown quality budget mode")
        if self.objective not in ("pareto", "lex"):
            raise ValueError("unknown quality objective")
        if not 0 <= self.permille <= 1000 or not 1 <= self.ceiling <= 40:
            raise ValueError("invalid permille or ceiling")
        if min(self.absolute_distinct, self.absolute_cumulative, self.floor_distinct, self.mandatory) < 0:
            raise ValueError("negative budget parameter")
        if self.travel_harm is not None and self.travel_harm < 0:
            raise ValueError("negative travel_harm")
        if self.raw_gap_harm is not None and self.raw_gap_harm < 0:
            raise ValueError("negative raw_gap_harm")

    def effective(self, problem):
        n = len(problem.facts)
        relative = min(n, self.ceiling, max(1, (n * self.permille) // 1000))
        if self.budget == "floor8":
            # B(N) = min(N, 40, max(8, floor(0.01 * N))), cumulative 2B
            distinct = min(n, self.ceiling, max(self.floor_distinct, (n * self.permille) // 1000))
            cumulative = 2 * distinct
            owners = {a: max(2, min(8, ceil(len(events) / 25))) for a, events in problem.by_owner.items()}
        elif self.budget == "absolute_only":
            distinct = min(n, self.absolute_distinct)
            cumulative = self.absolute_cumulative
            owners = {a: 8 for a in problem.by_owner}
        elif self.budget == "relative_only":
            distinct = relative
            cumulative = 2 * relative
            owners = {a: max(1, min(8, ceil(len(events) / 50))) for a, events in problem.by_owner.items()}
        elif self.budget == "combined":
            distinct = min(relative, self.absolute_distinct)
            cumulative = min(2 * relative, self.absolute_cumulative)
            owners = {a: max(1, min(8, ceil(len(events) / 50))) for a, events in problem.by_owner.items()}
        else:
            raise ValueError("unknown budget profile")
        max_owner = max(owners.values(), default=0)
        policy = QualityPolicy(
            mode=self.objective,
            distinct=distinct,
            cumulative=cumulative,
            mandatory=self.mandatory,
            per_owner=max_owner,
        )
        return policy, owners


def floor8_pareto_profile(*, travel_harm: int | None = 0, raw_gap_harm: int | None = None) -> ExtendedQualityProfile:
    return ExtendedQualityProfile(
        budget="floor8",
        objective="pareto",
        permille=10,
        floor_distinct=8,
        ceiling=40,
        travel_harm=travel_harm,
        raw_gap_harm=raw_gap_harm,
        mandatory=0,
    )


def _metric_stats(values: dict, baseline: dict | None):
    out = {}
    for metric in ("raw_gap", "travel", "idle"):
        vals = [v[metric] for v in values.values()]
        entry = {"total": sum(vals), "distribution": distribution(vals)}
        if baseline is not None:
            deltas = [v[metric] - baseline[pid][metric] for pid, v in values.items()]
            entry["harm"] = distribution(deltas)
            entry["worsened_count"] = sum(1 for d in deltas if d > 0)
            entry["improved_count"] = sum(1 for d in deltas if d < 0)
        out[metric] = entry
    return out


def extended_summarize(problem, schedule, baseline=None):
    """Compute complete quality metrics including chronological raw_gap p95/max/worsened counts."""
    now = measure(problem, schedule)
    groups = group_measures(problem, now)
    base_groups = group_measures(problem, baseline) if baseline else None
    dist = {}
    for kind, people in now["individual"].items():
        dist[kind] = _metric_stats(people, baseline["individual"][kind] if baseline else None)
    dist["groups"] = _metric_stats(groups, base_groups)
    rooms = now["room_utilization"].values()
    return {
        "potential": list(now["potential"]),
        "distribution": dist,
        "booked_room_periods": sum(r["booked_periods"] for r in rooms),
        "available_room_periods": sum(r["available_periods"] for r in rooms),
        "unused_booked_seats": now["unused_booked_seats"],
    }


class Floor8FairBoard(Board):
    """Atomic Board enforcing ExtendedQualityProfile (floor8-Pareto, travel_harm=0, optional raw_gap_harm)."""

    def __init__(self, problem, initial, profile: ExtendedQualityProfile, **kwargs):
        policy, self.owner_limits = profile.effective(problem)
        super().__init__(problem, initial, quality=policy, **kwargs)
        self.profile = profile
        self.baseline = measure(problem, initial)
        self.baseline_groups = group_measures(problem, self.baseline)

    def _quality_gate(self, schedule, changed, old, new, spend):
        deny, updated, before, after = super()._quality_gate(schedule, changed, old, new, spend)
        if deny:
            return deny, updated, before, after
        if any(n > self.owner_limits[owner] for owner, n in updated.items()):
            return "ADAPTIVE_OWNER_LIMIT", spend, before, after
        measured = measure(self.problem, schedule)
        groups = group_measures(self.problem, measured)
        if self.profile.travel_harm is not None:
            cap = self.profile.travel_harm
            if any(
                row["travel"] - self.baseline["individual"][kind][p]["travel"] > cap
                for kind, people in measured["individual"].items()
                for p, row in people.items()
            ):
                return "INDIVIDUAL_TRAVEL_FAIRNESS", spend, before, after
            if any(row["travel"] - self.baseline_groups[g]["travel"] > cap for g, row in groups.items()):
                return "GROUP_TRAVEL_FAIRNESS", spend, before, after
        if self.profile.raw_gap_harm is not None:
            gcap = self.profile.raw_gap_harm
            if any(
                row["raw_gap"] - self.baseline["individual"][kind][p]["raw_gap"] > gcap
                for kind, people in measured["individual"].items()
                for p, row in people.items()
            ):
                return "INDIVIDUAL_GAP_FAIRNESS", spend, before, after
            if any(row["raw_gap"] - self.baseline_groups[g]["raw_gap"] > gcap for g, row in groups.items()):
                return "GROUP_GAP_FAIRNESS", spend, before, after
        return "", updated, before, after
