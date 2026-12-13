"""Private host policy for bounded research simulation, separate from dataset files."""
from dataclasses import dataclass

from campusflow.phase6_4.planning import fingerprint

PURPOSE = "phase65-local-research-simulation"


@dataclass(frozen=True)
class HostPolicy:
    fingerprint: str
    purpose: str
    kind: str
    max_scope: int = 64
    max_relocations: int = 12
    veto: frozenset = frozenset()

    def actors(self, problem):
        if (self.fingerprint != problem.snapshot.fingerprint or self.purpose != PURPOSE
                or self.kind != problem.snapshot.manifest.data_kind or self.kind not in ("hybrid","real","synthetic")
                or type(self.max_scope) is not int or not 1 <= self.max_scope <= 128
                or type(self.max_relocations) is not int or not 0 <= self.max_relocations <= 12
                or not self.veto <= problem.by_owner.keys()):
            raise PermissionError("missing or incompatible trusted simulation policy")
        return {actor: SimulatedActor(actor, frozenset(events), self) for actor, events in problem.by_owner.items()}


@dataclass(frozen=True)
class SimulatedActor:
    actor: str
    owned: frozenset
    policy: HostPolicy

    def scope_consent(self, events, board):
        allowed = (self.owned & set(events)) - (board.problem.locks.keys() | board.protected)
        if (board.problem.snapshot.fingerprint != self.policy.fingerprint or self.actor in self.policy.veto
                or len(events) > self.policy.max_scope):
            return frozenset()
        return frozenset(allowed)

    def approve(self, proposal, board):
        if (board.problem.snapshot.fingerprint != self.policy.fingerprint or self.actor in self.policy.veto
                or proposal.revision != board.revision or proposal.base_hash != fingerprint(board.state)
                or len(proposal.scope) > self.policy.max_scope):
            return None
        old = {a.event_id: a for a in board.state}
        new = {a.event_id: a for a in proposal.assignments}
        changed = {e for e,a in new.items() if old.get(e) != a}
        if (old.keys() - new.keys() or not changed or not changed <= set(proposal.scope)
                or len(changed & old.keys()) > self.policy.max_relocations
                or changed & (board.problem.locks.keys() | board.protected)):
            return None
        if self.actor in board.affected(changed | set(proposal.scope)):
            return proposal.offer_id
        return None

    def approve_scope_review(self, proposal, board):
        """Authorize manual disposition in a read-only child of the original board."""
        scope = set(proposal.scope)
        assigned = {a.event_id for a in board.state}
        retained = tuple(a for a in board.state if a.event_id not in scope)
        if (board.problem.snapshot.fingerprint != self.policy.fingerprint or self.actor in self.policy.veto
                or not scope or not scope <= board.problem.facts.keys() or len(scope) > self.policy.max_scope
                or len(scope & assigned) > self.policy.max_relocations
                or scope & (board.problem.locks.keys() | board.protected)
                or proposal != board.offer(proposal.actor,scope,retained)):
            return None
        if self.actor in board.affected(scope):
            return proposal.offer_id
        return None
