"""B1 proposal generation with no Board dependency or state mutation."""
import time

from campusflow.coordination.adaptive import AdaptiveOrchestrator
from campusflow.solver.cp_sat import Limits


def local_scopes(campus, graph, component, config):
    # The legacy B1 scope policy is reused without running its coordinator.
    planner = AdaptiveOrchestrator(campus, config, coalitions=False)
    return planner.scopes(graph, component, False)


def propose_only(solver, campus, current, reference, revision, events, limits, count, *, protected=()):
    """The same CP-SAT candidate operation used by B1, for one authorized owner."""
    scope = tuple(sorted(events))
    owners = {campus.course(e).owner_agent_id for e in scope}
    if len(owners) != 1:
        raise ValueError('B1 proposals require exactly one owner')
    owner = owners.pop()
    return solver.solve(campus, tuple(current), tuple(reference), revision, {owner:scope},
                        limits, k=count, protected=protected)


def stage_limits(deadline, seconds, seed):
    return Limits(min(deadline,time.monotonic()+seconds),seed,1)
