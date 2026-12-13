"""Bounded protected-release sets. Diagnostics never write to the Board."""

from itertools import combinations, product
from math import prod
import time

from campusflow.coordination.dependencies import state_hash
from campusflow.phase5.proof import digest
from campusflow.phase6.runtime import Choice, Work
from campusflow.phase6_1.arbitration import PRIORITY, conflict_pairs
from campusflow.validation.validator import validate_complete

from .arbitration import ContextualRuntime


def masked_repair(g, events, *, max_assignments=5000, deadline=None):
    """Enumerate a fixed-scope authorization mask with exact consent on the full board."""
    deadline = min(g.deadline, deadline) if deadline is not None else g.deadline
    before = g.graph.check
    initial = g.graph.by_id
    domains = [g.cache.get(g.campus, e, g.graph.version) for e in events]
    total = prod(map(len, domains))
    fixed = tuple(a for e, a in initial.items() if e not in events)
    examined = 0
    feasible = 0
    ceilings_blocked = 0
    for changes in product(*domains):
        if examined >= max_assignments or time.monotonic() >= deadline:
            return {"status": "UNKNOWN", "examined": examined, "domain_product": total, "admissible_progress": feasible}
        examined += 1
        trial = (*fixed, *changes)
        after = validate_complete(g.campus, trial)
        if not after.complete or not after.keys < before.keys:
            continue
        if not all(a != initial[a.event_id] for a in changes):
            continue  # these are exact masks, not "at most" masks
        feasible += 1
        _, costs = g.rules.assess(trial)
        needed = {g.rules.utility.owner[e] for e in events} | {a for e in events for a in g.campus.subscribers(e)}
        if not all(g.rules.allows(a, costs[a]) for a in needed):
            ceilings_blocked += 1
            continue
        return {"status": "VERIFIED_SCOPED_PROGRESS", "examined": examined, "domain_product": total,
                "before_conflicts": len(before.keys), "after_conflicts": len(after.keys),
                "witness": [a.model_dump() for a in sorted(trial, key=lambda a: a.event_id)], "costs": costs}
    return {"status": "NO_ADMISSIBLE_SCOPED_PROGRESS_PROVEN", "examined": examined, "domain_product": total,
            "admissible_progress": feasible, "ceilings_blocked": ceilings_blocked}


class CoalitionRuntime(ContextualRuntime):
    def __init__(self, *args, bundle_cap=1, agent_disputes=False, **kwargs):
        if bundle_cap not in (1, 2, 3):
            raise ValueError("invalid bundle size")
        super().__init__(*args, **kwargs)
        self.bundle_cap = bundle_cap
        self.bundle_checks = []
        self.bundle_scope = ()
        self.agent_disputes = agent_disputes

    def choices(self, agent, message):
        choices = super().choices(agent, message)
        if self.bundle_scope and not message and agent.job and not agent.job.pending and not agent.job.waiting:
            own = agent.owned.intersection(self.bundle_scope)
            if own and set(agent.job.focus) == own and set(agent.job.scope) != set(self.bundle_scope):
                g = self.gateway
                return [Choice("INVITE_COALITION", {"target": g.rules.utility.owner[e], "events": (e,)})
                        for e in self.bundle_scope if e not in agent.job.scope and e not in agent.job.invited
                        and g.rules.utility.owner[e] != agent.agent_id]
        if self.agent_disputes and not message and not self.bundle_scope and not choices:
            g = self.gateway
            relevant = sorted({pair for (_,pair) in conflict_pairs(g) if set(pair) & agent.owned
                               and any(g.lock_policy.classes[e] == "PROTECTED" for e in pair)})
            return [Choice("REQUEST_ARBITRATION", {"events": pair}) for pair in relevant
                    if (g.board.revision,pair) not in g.disputes]
        return choices

    def packet(self, episode, pair, kinds):
        if self.agent_disputes:
            action_id = self.gateway.disputes.get((self.gateway.board.revision,tuple(sorted(pair))))
            if not action_id:
                packet = {"episode":episode.key, "case_id":f"arb-{len(self.arbitrator.history)+1}",
                          "revision":self.gateway.board.revision, "sides":[], "fact_ledger":{}, "unrequested":True}
                return packet,set()
            route = self.actions[-1]
            if route["action_id"].startswith("arb-request-"):
                route.update(source="MECHANICAL_BINDING",parent_action_id=action_id)
        return super().packet(episode,pair,kinds)

    def eligible_graph(self, pair, kinds):
        g = self.gateway
        top = min(PRIORITY[g.campus.priority(e)] for e in pair)
        seeds = {e: next((k for k in sorted(kinds) if g.lock_policy.permits(e, k)), None)
                 for e in pair if PRIORITY[g.campus.priority(e)] >= top}
        seeds = {e: k for e, k in seeds.items() if k}
        connected = dict(seeds)
        frontier = set(seeds)
        areas = {e: {e} for e in seeds}
        for _ in range(self.bundle_cap-1):
            new = set()
            for e in sorted(frontier):
                g.graph.explain(e, limit=24)
                for dep in sorted(g.graph.dependencies, key=lambda d: (d.event_id, d.blocking_event_id, d.kind)):
                    other = dep.blocking_event_id
                    if (dep.event_id != e or other in pair or PRIORITY[g.campus.priority(other)] < top
                            or not g.lock_policy.permits(other, dep.kind)):
                        continue
                    connected.setdefault(other, dep.kind)
                    areas.setdefault(other, set()).add(e)
                    new.add(other)
            frontier = new
        return seeds, connected, areas

    def bundle_repair(self, episode, pair, kinds):
        g = self.gateway
        seeds, allowed, parents = self.eligible_graph(pair, kinds)
        owner_cap = min(g.case.controls.max_coalition_agents, g.config.coalition_cap)
        remaining = self.bundle_cap
        for size in range(2, self.bundle_cap+1):
            for es in combinations(sorted(allowed), size):
                events = set(es)
                actors = {g.rules.utility.owner[e] for e in es}
                if (not events & seeds.keys() or any(not parents[e] & events for e in es)
                        or len(actors) < 2 or len(actors) > owner_cap
                        or size > g.case.controls.max_mutable_events or size >= len(g.campus.events)):
                    continue
                signature = digest([state_hash(g.board.assignments), es])
                if signature in episode.signatures:
                    continue
                # One aggregate operation is reserved for the owner's actual CP-SAT request.
                if (remaining <= 0 or len(g.solver_log)+1 >= g.config.solver_operations
                        or time.monotonic() >= self.deadline or episode.failures >= 5):
                    return False
                remaining -= 1
                revision = g.board.revision
                proof = masked_repair(g, es, deadline=time.monotonic()+min(1.0, g.config.stage_seconds))
                self.bundle_checks.append({"episode": episode.key, "revision": revision, "scope": es, **proof})
                initiator = g.rules.utility.owner[min(events & seeds.keys())]
                g.solver_log.append({"action_id": f"bundle-check-{len(self.bundle_checks)}", "scope": es, "owners": sorted(actors),
                                     "initiator_agent": initiator, "revision": revision, "status": proof["status"],
                                     "simulation": True, "simulation_kind": "AUTHORIZED_MASK_ENUMERATION", "candidate": None,
                                     "phases": [], "request_hash": signature})
                if proof["status"] != "VERIFIED_SCOPED_PROGRESS":
                    continue
                n = episode.begin(signature, revision, pair)
                if n is None:
                    return False
                episode.pending(n)
                self.component_rounds += 1
                requests = {"action_id": f"bundle-request-{len(self.bundle_checks)}", "initiator_agent": initiator,
                            "revision": revision, "source": "DETERMINISTIC",
                            "executed": {"kind": "REQUEST_ARBITRATION", "events": pair},
                            "result": {"status": "ROUTED_BUNDLE", "episode": episode.key}}
                self.actions.append(requests)
                ids = []
                try:
                    for e in es:
                        ids.append(g.unlocks.issue(episode.key, e, allowed[e], revision, self.deadline, n,
                                                   delegate=initiator))
                    g.board.register_bundle(ids)
                except ValueError:
                    for token in ids:
                        g.unlocks.retire(g.unlocks.grants[token], "REVOKED_BUNDLE")
                    episode.finish(n, False, "BUNDLE_ISSUE_FAILED")
                    return False
                self.arbitrator.history.append({"case_id": f"bundle-{len(self.bundle_checks)}", "revision": revision,
                    "source": "BUNDLE_POLICY", "selected_label": "BUNDLE", "deterministic_label": "BUNDLE",
                    "round": n, "issued_grants": ids, "packet": {"episode": episode.key, "scope": es},
                    "eligibility": {e: allowed[e] for e in es}})
                self.checkpoint()
                self.bundle_scope = es
                origin = self.agents[initiator]
                for a in self.agents.values():
                    a.job = None
                owned = tuple(sorted(events & origin.owned))
                origin.job = Work(owned, owned, blockers=tuple(e for e in es if e not in owned))
                try:
                    for _ in range(24):
                        if self.abort or g.board.revision != revision or time.monotonic() >= self.deadline:
                            break
                        progress = False
                        for a in self.agents.values():
                            if self.used_steps >= self.max_steps:
                                break
                            msg = g.bus.deliver(a.agent_id, revision)
                            progress |= self.step(a, msg) or msg is not None
                            if g.board.revision != revision:
                                break
                        if not progress or origin.job.previous:
                            break
                finally:
                    self.bundle_scope = ()
                succeeded = g.board.revision != revision
                for token in ids:
                    g.unlocks.retire(g.unlocks.grants[token], "REVOKED_BUNDLE")
                self.refresh()
                remains = any(p == pair for _, p in conflict_pairs(g))
                episode.finish(n, succeeded and not remains, "COMMITTED" if succeeded else "BUNDLE_REPAIR_FAILED")
                self.checkpoint()
                if succeeded:
                    return True
                if episode.state == "ESCALATED":
                    return False
        return False

    def dossier(self, episode, pair, kinds, reason, packet=None):
        if packet and packet.get("unrequested"):
            reason = "NO_AGENT_REQUEST"
        strict_failed = bool(self.arbitrator.history and self.arbitrator.history[-1].get("source") == "STRICT_ABORT")
        if strict_failed and packet and self.arbitrator.history[-1]["packet"] is packet:
            self.abort = f'INCONCLUSIVE_{self.arbitrator.history[-1]["error"]}'
            reason = "ARBITRATOR_INCONCLUSIVE"
        if (self.bundle_cap > 1 and not self.abort and reason == "NO_NEW_ADMISSIBLE_REPAIR"
                and episode.state != "ESCALATED" and self.bundle_repair(episode, pair, kinds)):
            return
        super().dossier(episode, pair, kinds, reason, packet)

    def run(self):
        outcome = super().run()
        return "COMMITTED" if self.gateway.graph.check.valid else self.abort or outcome
