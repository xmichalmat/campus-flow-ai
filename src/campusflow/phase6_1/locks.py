"""Reservation classes and event-scoped, one-transaction unlock capabilities."""
from dataclasses import asdict, dataclass
import time

from campusflow.coordination.board import Board
from campusflow.phase5.proof import digest


@dataclass(frozen=True)
class Delegation:
    event: str
    owner: str
    circumstances: tuple[str,...]
    allow_priority_inversion: bool = False


class LockPolicy:
    version='campusflow-lock-policy/6.1'

    def __init__(self,case,rules,delegations=()):
        supplied=tuple(delegations)
        self.delegations={d.event:d for d in supplied}
        fixed=set(case.campus.events)-set(getattr(case,'mutable',case.campus.events))
        if (len(supplied)!=len(self.delegations) or any(
                d.event in fixed or d.event in rules.mutable or d.event not in rules.protected
                or rules.utility.owner.get(d.event)!=d.owner or not d.circumstances for d in supplied)):
            raise ValueError('delegation contradicts ownership, lock class or fixture')
        self.classes={e:('PROTECTED' if e in self.delegations else 'IMMUTABLE' if e not in rules.mutable else
                         'PREFERRED' if case.campus.priority(e) in ('P','PV') else 'FLEXIBLE')
                      for e in sorted(case.campus.events)}
        self.immutable=frozenset(e for e,v in self.classes.items() if v=='IMMUTABLE')

    def describe(self):
        return {'version':self.version,'classes':self.classes,
                'delegations':[asdict(self.delegations[e]) for e in sorted(self.delegations)]}

    def permits(self,event,kind):
        d=self.delegations.get(event)
        return bool(d and kind in d.circumstances)


@dataclass
class UnlockGrant:
    grant_id: str
    arbitration_case: str
    event: str
    owner: str
    delegate: str
    revision: int
    expires_at_monotonic: float
    round_id: int
    policy_hash: str
    operation: str = 'SCOPED_REPAIR'
    bound_offer: str | None = None
    status: str = 'ISSUED'


class Unlocks:
    def __init__(self,policy):
        self.policy=policy
        self.policy_hash=digest(policy.describe())
        self.grants={}
        self.log=[]

    def issue(self,episode,event,kind,revision,deadline,round_id,*,delegate=None):
        d=self.policy.delegations.get(event)
        if not self.policy.permits(event,kind) or deadline<=time.monotonic():
            raise ValueError('unauthorized release')
        if any(g.arbitration_case==episode and g.event==event and g.round_id==round_id for g in self.grants.values()):
            raise ValueError('duplicate release round')
        g=UnlockGrant(f'unlock-{len(self.grants)+1}',episode,event,d.owner,delegate or d.owner,
                      revision,deadline,round_id,self.policy_hash)
        self.grants[g.grant_id]=g
        self.record(g,'ISSUED')
        return g.grant_id

    def record(self,g,event):
        self.log.append({'transition':event,**asdict(g)})

    def active(self,g,revision,actor=None):
        return (self.grants.get(g.grant_id) is g and g.status=='ISSUED' and g.revision==revision and
                g.policy_hash==self.policy_hash and time.monotonic()<g.expires_at_monotonic
                and (actor is None or g.delegate==actor))

    def eligible(self,revision,actor):
        return {g.event:g for g in self.grants.values() if self.active(g,revision,actor) and g.bound_offer is None}

    def retire(self,g,reason):
        if g.status=='ISSUED':
            g.status=reason
            self.record(g,reason)


class ProtectedBoard(Board):
    def __init__(self,case,config,rules,unlocks,deadline):
        super().__init__(case.campus,case.initial,acceptance_policy=config.progress)
        self.rules=rules
        self.policy=unlocks.policy
        self.unlocks=unlocks
        self.deadline=deadline
        self._commit_context=None
        self._bindings={}

    def bind(self,tx,actor,grants):
        expected={e for e in tx.affected_event_ids if self.policy.classes[e]=='PROTECTED'}
        selected={g.event:g for g in grants.values() if g.event in expected}
        if (expected!=selected.keys() or any(not self.unlocks.active(g,tx.base_revision,actor)
                                           or g.bound_offer is not None for g in selected.values())):
            return False
        for g in selected.values():
            g.bound_offer=tx.transaction_id
            self.unlocks.record(g,'BOUND')
        self._bindings[tx.transaction_id]=selected
        return True

    def prepare_transaction(self,tx,authorized_scopes,*,protected=(),priority_policy=False):
        with self._lock:
            if time.monotonic()>=self.deadline:
                return False,'deadline'
            if set(tx.affected_event_ids)&self.policy.immutable:
                return False,'immutable'
            selected=self._bindings.get(tx.transaction_id,{})
            expected={e for e in tx.affected_event_ids if self.policy.classes[e]=='PROTECTED'}
            if expected!=selected.keys() or any(not self.unlocks.active(g,self.revision)
                or g.bound_offer!=tx.transaction_id or g.event not in authorized_scopes.get(g.owner,())
                for g in selected.values()):
                return False,'unlock binding, scope or expiry'
            if set(tx.priority_exception_events)-expected and not self.rules.exceptions:
                return False,'unauthorized priority exception'
            return super().prepare_transaction(tx,authorized_scopes,protected=self.rules.protected,
                                               priority_policy=bool(selected) or self.rules.exceptions)

    def commit_transaction(self,tx_id):
        with self._lock:
            if tx_id in self._seen:
                return self._seen[tx_id]
            entry=self.prepared.get(tx_id)
            if not entry or entry['status']!='PREPARED':
                return False,'unprepared'
            tx=entry['transaction']
            fresh,reason=self.simulate(tx.candidates)
            if fresh is None:
                return False,reason
            _,costs=self.rules.assess(fresh)
            if any(not self.rules.allows(a,costs[a]) for a in tx.required_approvals):
                return False,'binding concession ceiling'
            self._commit_context=tx_id
            try:
                accepted,reason=super().commit_transaction(tx_id)
            finally:
                self._commit_context=None
            if accepted:
                for grant in self._bindings.get(tx_id,{}).values():
                    self.unlocks.retire(grant,'CONSUMED_AND_RELOCKED')
                for grant in self.unlocks.grants.values():
                    if grant.revision!=self.revision:
                        self.unlocks.retire(grant,'REVOKED_STALE')
            return accepted,reason

    def commit(self,message_id,*args,**kwargs):
        if self._commit_context!=message_id or time.monotonic()>=self.deadline:
            return False,'transaction API and deadline required'
        return super().commit(message_id,*args,**kwargs)
