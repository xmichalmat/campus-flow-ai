"""Local B1 suggestions and bounded coalitions share one Phase 4 approval pipeline."""
from collections import Counter
from dataclasses import dataclass, replace
from itertools import chain
import time

from campusflow.config import Config
from campusflow.coordination.dependencies import DependencyGraph
from campusflow.phase4.engine import Bargaining, Offer, Settings
from campusflow.phase4.utility import Utilities, fairness
from campusflow.solver.coalition import CoalitionSolver
from campusflow.validation.validator import validate_complete

from .proposals import local_scopes, propose_only, stage_limits


@dataclass(frozen=True)
class HybridSettings(Settings):
    progress: str = 'STRICT'
    local_only: bool = False
    b1_injection: bool = True
    counteroffers_enabled: bool = True
    proof_counteroffer_control: bool = False
    seed_override: int | None = None
    max_local_injections: int = 2


class Hybrid(Bargaining):
    def __init__(self, case, settings, deadline, run_id, snapshot=None, strategy=None):
        settings = replace(settings)  # run-local immutable settings
        super().__init__(case,settings,deadline,run_id,snapshot,None)
        if settings.progress not in ('STRICT','IMPROVING'):
            raise ValueError('invalid progress policy')
        if settings.consent not in ('protective','permissive'):
            raise ValueError('invalid consent policy')
        self.board.acceptance_policy = settings.progress
        self.strategy = strategy
        self.local_solver = CoalitionSolver(max_agents=1,max_events=case.controls.max_mutable_events,
                                            cache=settings.cache,hints=settings.hints)
        self.config = Config.model_validate({
            'run':{'seed':case.seed,'max_candidates':case.controls.initial_candidate_count},
            'search':{'max_coalition_size':1,'max_mutable_events':case.controls.max_mutable_events},
        })
        self.allowed = frozenset(getattr(case,'mutable',case.campus.events))
        self.denials = Counter()
        self.pending = None
        self.counter_count = Counter()
        self.model_picks = {}
        self.fixed = {a.event_id:a for a in case.initial if a.event_id not in self.allowed}
        self.move_terms = getattr(case,'terms',{})
        if self.move_terms:
            self.ceilings = {aid:t.max_concession for aid,t in self.move_terms.items()} | {
                aid:p.concession_budget for aid,p in case.profiles.items() if aid not in self.move_terms}
            self.owner_policies = {a:replace(p,ceiling=self.ceilings[a]) for a,p in self.owner_policies.items()}

    def _failure(self, code, **detail):
        self.denials[code] += 1
        self.emit('ABORT',detail={'classification':code,**detail})

    def emit(self,kind,sender='coordinator',recipients=(),**payload):
        detail=payload.setdefault('detail',{})
        if kind=='VETO':
            tx=next((x['transaction'] for x in reversed(self.impacts)
                     if x['transaction_id']==payload.get('transaction_id')), {})
            moving={p['owner_agent_id'] for p in tx.get('candidates',[])}
            category='OWNER_VETO' if sender in moving else 'SUBSCRIBER_VETO'
            detail['classification']=category
            self.denials[category]+=1
            self.pending=(payload.get('transaction_id'),self.board.revision,sender)
        if kind=='COUNTEROFFER':
            self.counter_count[self.board.revision]+=1
        if kind=='PREPARE' and self.pending and self.pending[1]==self.board.revision:
            tx_id=payload.get('transaction_id')
            preceding=self.messages[-3:]
            if not any(x['kind']=='COUNTEROFFER' and x['transaction_id']==tx_id for x in preceding):
                self.counter_count[self.board.revision]+=1
                self.stats['counteroffers']+=1
                super().emit('COUNTEROFFER',self.pending[2],recipients,transaction_id=tx_id,
                             detail={'replaces':self.pending[0],'source':'new verified pool at same revision'})
        if kind=='COMMIT':
            if self.pending:
                if not detail.get('counter_to'):
                    self.stats['counter_commits']+=1
                    detail['counter_to']=self.pending[0]
                self.pending=None
            picks=self.model_picks.pop(payload.get('transaction_id'),[])
            detail['model_decisions']=picks
        return super().emit(kind,sender,recipients,**payload)

    def _with_terms(self,offer):
        if not self.move_terms:
            return offer
        report=offer.report
        groups=report['local']
        reference={a.event_id:a for a in self.board.reference}
        normalized=[]
        for aid,row in groups.items():
            if aid in self.move_terms:
                term=self.move_terms[aid]
                row['concession']=sum(term.move_cost(a) for a in offer.schedule
                                      if self.utilities.owner[a.event_id]==aid and a!=reference[a.event_id])
                row['ceiling']=term.max_concession
            normalized.append(row['concession']/max(1,row['ceiling']))
        report['fairness']=fairness(normalized)
        return offer

    def _scoped(self, events, count, relaxed=False):
        scope=set(events)&self.allowed
        if not scope:
            return []
        old=len(self.traces)
        offers=super()._scoped(scope,count,relaxed)
        for row in self.traces[old:]:
            if row['status']=='INFEASIBLE':
                self._failure('PROVEN_SCOPE_INFEASIBLE',events=row['scope'],excluded_prior_offers=row['no_goods'])
            elif row['status']=='UNKNOWN':
                self._failure('SOLVER_UNKNOWN',events=row['scope'])
        return [self._with_terms(x) for x in offers]

    def _from_b1(self, scope, count, protected):
        scope=frozenset(scope)&self.allowed
        if not scope or self.exhausted():
            return []
        key=('B1',self.board.revision,scope)
        if key in self.scopes_tried:
            return []
        self.scopes_tried.add(key)
        self.emit('REQUEST_LOCAL_OPTIONS',event_ids=tuple(sorted(scope)),
                  detail={'source':'B1-propose-only','fixed_count':len(self.campus.events)-len(scope)})
        result=propose_only(self.local_solver,self.campus,self.board.assignments,self.board.reference,
                            self.board.revision,scope,
                            stage_limits(self.deadline,self.settings.stage_seconds,self.case.seed),
                            min(count,self.settings.solver_operations-len(self.traces)),protected=protected)
        offers=[]
        for row in result.log:
            self.traces.append({**row,'source':'B1-propose-only','phases':[{'status':p} for p in row['phases']]})
            if row['status']=='INFEASIBLE':
                self._failure('PROVEN_SCOPE_INFEASIBLE',events=sorted(scope),source='B1')
            elif row['status']=='UNKNOWN':
                self.unknown=True
                self._failure('SOLVER_UNKNOWN',events=sorted(scope),source='B1')
        for tx in result.transactions:
            if not tx.candidates:
                continue
            self.stats['b1_proposals']+=1
            forbidden=set(tx.affected_event_ids)&self.protected
            if forbidden and not self.permission:
                self.emit('REJECT',transaction_id=tx.transaction_id,event_ids=tuple(sorted(forbidden)),
                          reason='PRIORITY_PERMISSION',detail={'source':'B1-propose-only'})
                self.denials['PRIORITY_PERMISSION']+=1
                continue
            trial,reason=self.board.simulate(tx.candidates)
            if trial is None or any(a!=self.fixed[a.event_id] for a in trial if a.event_id in self.fixed):
                self.emit('REJECT',transaction_id=tx.transaction_id,reason='HARD_VIOLATION',
                          detail={'source':'B1-propose-only','validation':reason})
                self.denials['NO_CANDIDATE_GENERATED']+=1
                continue
            # Same complete offer and priority-protection semantics as joint proposals.
            from campusflow.coordination.transactions import build_transaction
            patched=build_transaction(self.campus,self.board.assignments,self.board.reference,self.board.revision,
                                      trial,tx.coalition_members,{**tx.solver_provenance,'source':'B1-propose-only'},
                                      self.protected)
            scopes={aid:tuple(e for e in scope if self.utilities.owner[e]==aid) for aid in tx.coalition_members}
            impact=self.utilities.evaluate(trial)
            offers.append(self._with_terms(Offer(patched,trial,self.utilities.report(impact,self.ceilings),
                                                impact['local'],scopes,self.protected)))
        if not result.transactions and result.status not in ('UNKNOWN','INFEASIBLE'):
            self._failure('NO_CANDIDATE_GENERATED',source='B1',events=sorted(scope))
        return offers

    def _negotiate(self,offers):
        remaining=self.settings.max_counteroffers-self.counter_count[self.board.revision]
        if self.pending and (not self.settings.counteroffers_enabled or remaining<=0):
            self._failure('COUNTEROFFER_EXHAUSTED')
            return False
        previous=self.settings
        try:
            self.settings=replace(previous,max_counteroffers=max(0,remaining) if previous.counteroffers_enabled else 0)
            return super()._negotiate(offers)
        finally:
            self.settings=previous

    def _choose(self,pool,proposer,counterparty=None):
        if self.settings.proof_counteroffer_control and self.board.revision==0 and len(pool)>1 and not self.pending:
            poor=next((x for x in pool if self._vetoes(x)),None)
            if poor is not None:
                self.emit('DECISION',sender=proposer,transaction_id=poor.tx.transaction_id,
                          detail={'decision_gate':'scripted_control','action_id':'probe-vetoed-verified-offer'})
                return poor,False
        if self.strategy is None:
            return super()._choose(pool,proposer,counterparty)
        return self.strategy.select(self,pool,proposer,counterparty)

    def _levels(self,graph,component):
        cap=min(self.settings.coalition_cap,self.case.controls.max_coalition_agents)
        seeds=set(component.event_ids)&self.allowed
        eligible=seeds if self.permission else seeds-self.protected
        if not eligible:
            return
        current=set(eligible)
        for size in range(2,cap+1):
            # Expand only the runtime mutable domains. Ignore immovable anchors as recruits.
            for _ in range(3):
                counts=Counter()
                for event in sorted(current):
                    for placement in graph.explain(event,limit=16)['placements']:
                        for blocker in placement.event_ids:
                            if blocker in self.allowed and blocker not in current and (self.permission or blocker not in self.protected):
                                counts[blocker]+=1
                selected=False
                for event,n in sorted(counts.items(),key=lambda x:(-x[1],x[0])):
                    trial=current|{event}
                    if len({self.utilities.owner[e] for e in trial})<=size and len(trial)<=self.case.controls.max_mutable_events:
                        current=trial
                        selected=True
                        self.emit('REQUEST_BLOCKERS',event_ids=(event,),
                                  detail={'promoted_owner':self.utilities.owner[event],'blocked_placements':n,'owner_limit':size})
                if not selected:
                    break
            if len({self.utilities.owner[e] for e in current})>=2:
                yield frozenset(current)
        if len(current)<len(self.allowed):
            self.denials['BLOCKER_SCOPE_LIMIT']+=1

    def run(self):
        for self.round in range(1,self.case.controls.max_rounds+1):
            check=validate_complete(self.campus,self.board.assignments)
            if check.valid:
                return 'COMMITTED'
            if self.exhausted():
                break
            graph=DependencyGraph(self.campus,self.board.assignments,self.cache)
            self.version=graph.version
            progress=False
            for component in sorted(graph.components(),key=lambda c:(-len(c.conflict_keys),c.event_ids)):
                if self.exhausted():
                    break
                count=self.case.controls.initial_candidate_count
                options=[]
                if self.settings.b1_injection:
                    for index,(_,scope,protected,_,_) in enumerate(local_scopes(self.campus,graph,component,self.config)):
                        if index>=self.settings.max_local_injections:
                            self._failure('BLOCKER_SCOPE_LIMIT',source='B1',events=sorted(scope))
                            break
                        options.extend(self._from_b1(scope,count,protected))
                        if options:
                            break
                if self._negotiate(options):
                    progress=True
                    break
                if self.settings.local_only or not self.case.controls.enable_conditional_transactions:
                    continue
                for scope in self._levels(graph,component):
                    if self.exhausted():
                        break
                    if self._negotiate(self._scoped(scope,count,self.permission)):
                        progress=True
                        break
                if progress:
                    break
            if not progress:
                break
        if validate_complete(self.campus,self.board.assignments).valid:
            return 'COMMITTED'
        if self.invalid_model:
            return 'INPUT_ERROR'
        if self.exhausted():
            self._failure('WALL_LIMIT_REACHED' if self.expired() else 'OPERATION_LIMIT_REACHED')
            return 'LIMIT_REACHED'
        if self.unknown:
            return 'SOLVER_UNKNOWN'
        if not self.impacts:
            self._failure('NO_CANDIDATE_GENERATED')
        # Only the post-run evaluator can certify the complete scoped consent space.
        return 'UNRESOLVED'
