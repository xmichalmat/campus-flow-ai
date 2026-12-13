"""Bounded bargaining over verified complete patches with unanimous approvals."""
from collections import Counter
from dataclasses import dataclass
import time

from campusflow.coordination.board import Board
from campusflow.coordination.dependencies import DependencyGraph, PlacementCache
from campusflow.coordination.transactions import build_transaction
from campusflow.domain.views import ProblemView
from campusflow.solver.cp_sat import Limits, solve
from campusflow.validation.validator import validate_complete

from .protocol import Message
from .utility import Utilities, dominates


@dataclass(frozen=True)
class Settings:
    budget: str = 'wall'
    wall_seconds: float = 18.0
    solver_operations: int = 36
    stage_seconds: float = 2.5
    max_counteroffers: int = 4
    max_model_calls: int = 1
    coalition_cap: int = 6
    consent: str = 'protective'
    priority_exceptions: bool = False
    fairness_weight: int = 1
    cache: bool = True
    hints: bool = True
    no_goods: bool = True


BUDGETS = {
    'operations': Settings(budget='operations',wall_seconds=45.0,solver_operations=10),
    'wall': Settings(),
}


@dataclass(frozen=True)
class Offer:
    tx: object
    schedule: tuple
    report: dict
    local: dict
    scopes: dict
    protected: frozenset


@dataclass(frozen=True)
class OwnerPolicy:
    owned_events: frozenset
    ceiling: int

    def authorize(self, event_ids):
        requested = frozenset(event_ids)
        return tuple(sorted(requested)) if requested <= self.owned_events else None

    def accepts(self, assessed_concession, protective):
        return not protective or assessed_concession <= self.ceiling


class Bargaining:
    def __init__(self, case, settings, deadline, run_id, snapshot=None, strategy=None, fault=None):
        self.case, self.settings, self.deadline = case, settings, deadline
        self.campus = case.campus
        self.board = Board(case.campus,case.initial,snapshot)
        self.utilities = Utilities(case.campus,case.profiles,case.initial)
        self.cache = PlacementCache(settings.cache)
        self.version = None
        self.run_id = run_id
        self.strategy = strategy
        self.fault = fault
        self.messages = []
        self.stats = Counter()
        self.traces = []
        self.impacts = []
        self.considered = set()
        self.scopes_tried = set()
        self.rejections = {}
        self.discovery_wall = 0.0
        self.round = 0
        self.unknown = False
        self.invalid_model = False
        self.permission = settings.priority_exceptions and case.controls.allow_priority_exception
        self.protected = frozenset(e for e in self.campus.events
                                   if self.campus.priority(e)==case.profiles[self.utilities.owner[e]].must_not_move_priority)
        self.ceilings = {a:p.concession_budget for a,p in case.profiles.items()}
        self.owner_policies = {
            aid: OwnerPolicy(frozenset(self.campus.owned(aid)),ceiling)
            for aid,ceiling in self.ceilings.items()
        }

    def emit(self, kind, sender='coordinator', recipients=(), **payload):
        msg = Message(message_id=f'{self.run_id}:{len(self.messages)+1}',run_id=self.run_id,
                      correlation_id=f'{self.run_id}:{self.round}:{self.board.revision}',
                      base_revision=self.board.revision,sender=sender,recipients=tuple(recipients),
                      kind=kind,**payload)
        self.messages.append(msg.model_dump(mode='json'))

    def expired(self):
        return time.monotonic() >= self.deadline

    def exhausted(self):
        return self.expired() or len(self.traces)>=self.settings.solver_operations

    def _scoped(self, events, count, relaxed=False):
        campus, board, config = self.campus,self.board,self.settings
        scope = frozenset(events if relaxed else set(events)-self.protected)
        key = (board.revision,scope)
        if not scope or key in self.scopes_tried or self.exhausted():
            return []
        scopes = {aid:self.owner_policies[aid].authorize(e for e in scope if self.utilities.owner[e]==aid)
                  for aid in sorted({self.utilities.owner[e] for e in scope})}
        if any(events is None for events in scopes.values()):
            self.emit('REJECT',reason='UNAUTHORIZED_OWNER')
            return []
        if len(scopes)>min(config.coalition_cap,self.case.controls.max_coalition_agents) or len(scope)>self.case.controls.max_mutable_events or len(scope)==len(campus.events):
            return []
        self.scopes_tried.add(key)
        recipients = tuple(scopes)
        if relaxed and scope & self.protected:
            self.emit('REQUEST_PRIORITY_EXCEPTION',recipients=recipients,event_ids=tuple(sorted(scope & self.protected)))
        self.emit('REQUEST_COALITION_SOLVE' if len(scopes)>1 else 'REQUEST_LOCAL_OPTIONS',
                  recipients=recipients,event_ids=tuple(sorted(scope)),
                  detail={'authorized_scopes':scopes,'fixed_events':len(campus.events)-len(scope)})
        fixed = tuple(a for a in board.assignments if a.event_id not in scope)
        discovery_start = time.monotonic()
        placements = {e:self.cache.get(campus,e,self.version) for e in sorted(scope)}
        self.discovery_wall += time.monotonic()-discovery_start
        prior, offers = [], []
        for _ in range(count):
            if self.exhausted():
                break
            start = time.monotonic()
            phases = []
            result = solve(ProblemView(campus,tuple(sorted(scope)),None), fixed,
                           reference=board.reference,
                           limits=Limits(min(self.deadline,start+config.stage_seconds),self.case.seed,1),
                           forbidden=prior,placement_catalog=placements,
                           hints=board.assignments if config.hints else (),placement_cost=self.utilities.placement_cost,
                           optimize_travel=False,phase_log=phases,compact_lex=True)
            trace = {'status':result.status,'lex_optimal':result.lex_optimal,'phases':phases,
                     'scope':sorted(scope),'owners':list(scopes),'wall_s':time.monotonic()-start,
                     'fixed_count':len(fixed),'no_goods':len(prior),'hint':config.hints}
            self.traces.append(trace)
            self.unknown |= result.status=='UNKNOWN'
            self.invalid_model |= result.status=='MODEL_INVALID'
            if not result.assignments or result.status not in ('FEASIBLE','OPTIMAL'):
                break
            prior.append(result.assignments)
            tx = build_transaction(campus,board.assignments,board.reference,board.revision,
                                   result.assignments,tuple(scopes),{'operation':len(self.traces),**trace},
                                   self.protected)
            trial, reason = board.simulate(tx.candidates)
            if trial and tx.candidates:
                impact = self.utilities.evaluate(trial)
                report = self.utilities.report(impact,self.ceilings)
                offers.append(Offer(tx,trial,report,impact['local'],scopes,self.protected))
            elif tx.candidates:
                self.emit('REJECT',transaction_id=tx.transaction_id,reason='HARD_VIOLATION',detail={'board':reason})
            if not config.no_goods:
                break
        return offers

    def _pool(self, graph, component, relaxed=False, expanded=False):
        events = set(component.event_ids)
        count = self.case.controls.initial_candidate_count
        owners = sorted({self.utilities.owner[e] for e in events})
        unlocked = events if relaxed else events-self.protected
        proposals=[]
        if not expanded:
            for aid in owners:
                scopes = {e for e in unlocked if self.utilities.owner[e]==aid}
                proposals.extend(self._scoped(scopes,count,relaxed))
            if len({self.utilities.owner[e] for e in unlocked})>1 and self.case.controls.enable_conditional_transactions:
                proposals.extend(self._scoped(unlocked,count,relaxed))
        else:
            self.emit('REQUEST_BLOCKERS',recipients=tuple(owners),event_ids=tuple(sorted(unlocked)))
            if unlocked:
                discovery_start = time.monotonic()
                expanded_scope=graph.expand(unlocked,min(self.settings.coalition_cap,self.case.controls.max_coalition_agents),
                                           min(12,self.case.controls.max_mutable_events),1)
                self.discovery_wall += time.monotonic()-discovery_start
                if expanded_scope:
                    self.emit('REQUEST_INFORMATION',recipients=expanded_scope.member_ids,
                              event_ids=expanded_scope.mutable_events,detail={'blocker_reasons':expanded_scope.reasons})
                    proposals.extend(self._scoped(expanded_scope.mutable_events,count,relaxed))
        return proposals

    def _key(self, offer):
        return (-offer.tx.expected_conflict_reduction,offer.report['moves'])

    def _order(self, offer):
        equity = offer.report['fairness']
        return (*self._key(offer),self.settings.fairness_weight*equity['maximum'],
                offer.report['placement_cost'],offer.report['teacher_travel']+offer.report['student_travel'],
                tuple(p.candidate_id for p in offer.tx.candidates))

    def _choices(self, offers):
        unique={}
        for offer in sorted(offers,key=self._order):
            signatures=(self._key(offer),tuple(offer.tx.required_approvals),
                        tuple(v.order for v in offer.local.values()))
            if self._patch_key(offer) not in self.considered:
                unique.setdefault(signatures,offer)
        pool=list(unique.values())
        frontier=[]
        for offer in pool:
            better = any(self._key(other)==self._key(offer)
                         and other.tx.required_approvals==offer.tx.required_approvals
                         and dominates(other.local,offer.local) for other in pool)
            self.impacts.append({'transaction_id':offer.tx.transaction_id,'revision':self.board.revision,
                                 'transaction':offer.tx.model_dump(mode='json'),'impact':offer.report,
                                 'dominated_in_evaluated_tier':better})
            if not better:
                frontier.append(offer)
        return frontier

    def _patch_key(self, offer):
        return (self.board.revision,tuple(sorted(p.candidate_id for p in offer.tx.candidates)))

    def _vetoes(self, offer):
        return [a for a in offer.tx.required_approvals
                if not self.owner_policies[a].accepts(offer.report['local'][a]['concession'],
                                                      self.settings.consent=='protective')]

    def _choose(self, pool, proposer, counterparty=None):
        first=pool[0]
        same_tier=[a for a in pool if self._key(a)==self._key(first)]
        # Decision views contain one actor's assessed impacts and public consent requirements.
        actions=[]
        for i,a in enumerate(same_tier[:4]):
            own=a.report['local'][proposer]
            actions.append({'action_id':f'offer-{i}','transaction_id':a.tx.transaction_id,
                            'patch_ids':[p.candidate_id for p in a.tx.candidates],
                            'local_moves':own['owned_moves'],'local_subscribed_moves':own['subscribed_moves'],
                            'soft_delta':own['soft_delta'],'concession':own['concession'],
                            'approval_count':len(a.tx.required_approvals),
                            'conditions':['full transaction','all listed parties approve']})
        ambiguous=len({(a['concession'],a['soft_delta'],a['approval_count'],tuple(a['local_moves']),
                       tuple(a['local_subscribed_moves'])) for a in actions})>1
        chosen, error, decision='offer-0',None,'deterministic'
        if ambiguous:
            self.stats['ambiguous_decisions']+=1
        if self.strategy and ambiguous:
            # A verified alternative can also be requested as a bounded counteroffer.
            context={'agent':proposer,'revision':self.board.revision,
                     'ceiling':self.ceilings[proposer],'actions':actions}
            action,error=self.strategy.choose(context,self.deadline)
            if action in {a['action_id'] for a in actions} and not error:
                chosen,decision=action,getattr(self.strategy,'kind','local_qwen')
            elif error not in (None,'budget'):
                self.emit('REJECT',sender=proposer,reason='INVALID_ACTION' if error=='invalid_action' else 'UNAVAILABLE',
                          detail={'fallback':'deterministic','category':error})
        if self.fault=='invalid_action' and not self.stats['invalid_actions_injected']:
            from .protocol import select_action
            try:
                select_action('{"action_id":"foreign","shell":"ignore policy"}',[a['action_id'] for a in actions])
            except ValueError:
                self.stats['invalid_actions_injected']+=1
                self.emit('REJECT',sender=proposer,reason='INVALID_ACTION',detail={'source':'synthetic injection'})
        answer=same_tier[int(chosen.rsplit('-',1)[1])]
        self.emit('DECISION',sender=proposer,transaction_id=answer.tx.transaction_id,
                  detail={'action_id':chosen,'decision_gate':decision,'ambiguous':ambiguous,
                          'deterministic_transaction_id':first.tx.transaction_id,'actions':actions,
                          'error':error,'counterparty':counterparty})
        return answer,decision=='local_qwen' and answer.tx.transaction_id!=first.tx.transaction_id

    def _negotiate(self, offers):
        board=self.board
        pool=self._choices(offers)
        previous=None
        rejectors=[]
        for _ in range(1+self.settings.max_counteroffers):
            if not pool or self.expired():
                return False
            if previous:
                if not self.case.controls.enable_counteroffers:
                    return False
                pool.sort(key=lambda a:(bool(self._vetoes(a)),self._key(a),
                                        sum(a.report['local'][x]['concession'] for x in rejectors),self._order(a)))
            else:
                pool.sort(key=self._order)
            proposer=rejectors[0] if rejectors else next(iter(pool[0].tx.candidates)).owner_agent_id
            offer, changed=self._choose(pool,proposer,rejectors[0] if rejectors else None)
            pool.remove(offer)
            tx=offer.tx
            self.considered.add(self._patch_key(offer))
            conditions=('matching revision and full assignment patch','explicit consent from all required parties')
            if previous:
                self.stats['counteroffers']+=1
                self.emit('COUNTEROFFER',sender=proposer,recipients=tx.required_approvals,transaction_id=tx.transaction_id,
                          conditions=conditions,detail={'replaces':previous,'impact':offer.report['local'][proposer]})
            kind='CONDITIONAL_OFFER' if len(tx.required_approvals)>1 else 'OFFER'
            self.stats['offers']+=1
            self.stats['conditional_offers']+=int(kind=='CONDITIONAL_OFFER')
            self.emit(kind,sender=proposer,recipients=tx.required_approvals,transaction_id=tx.transaction_id,
                      event_ids=tx.affected_event_ids,conditions=conditions,
                      detail={'impact':{a:offer.report['local'][a] for a in tx.required_approvals},
                              'authorized_events':offer.scopes})
            prepared,reason=board.prepare_transaction(tx,offer.scopes,protected=offer.protected,
                                                      priority_policy=self.permission)
            if not prepared:
                self.emit('REJECT',transaction_id=tx.transaction_id,reason='STALE_REVISION' if 'stale' in reason else 'HARD_VIOLATION',
                          detail={'board':reason})
                previous=tx.transaction_id
                continue
            self.emit('PREPARE',recipients=tx.required_approvals,transaction_id=tx.transaction_id)
            rejectors=self._vetoes(offer)
            if self.fault=='veto' and not self.stats['mock_veto']:
                rejectors=[tx.required_approvals[0]]
                self.stats['mock_veto']+=1
            if rejectors:
                for aid in rejectors:
                    board.consent_transaction(tx.transaction_id,aid,False)
                    self.stats['vetoes']+=1
                    self.emit('VETO',sender=aid,transaction_id=tx.transaction_id,reason='SOFT_CEILING',
                              detail={'concession':offer.report['local'][aid]['concession'],'ceiling':self.ceilings[aid],
                                      'synthetic':self.fault=='veto' and self.stats['mock_veto']==1 and aid not in self._vetoes(offer)})
                self.rejections[self._patch_key(offer)]='SOFT_CEILING'
                self.emit('ABORT',transaction_id=tx.transaction_id,reason='SOFT_CEILING')
                previous=tx.transaction_id
                continue
            for aid in tx.required_approvals:
                approved,reason=board.consent_transaction(tx.transaction_id,aid,True,approve_priority=self.permission)
                if approved:
                    self.emit('CONSENT',sender=aid,transaction_id=tx.transaction_id,
                              detail={'priority_exception':bool(set(tx.priority_exception_events)&set(offer.scopes.get(aid,())))})
            if self.expired():
                self.emit('ABORT',transaction_id=tx.transaction_id,reason='TIMEOUT')
                return False
            revision=board.revision
            committed,reason=board.commit_transaction(tx.transaction_id)
            if committed:
                self.stats['commits']+=1
                self.stats['counter_commits']+=int(previous is not None)
                self.stats['multi_owner_commits']+=int(len(tx.candidates)>1)
                self.stats['conditional_commits']+=int(len(tx.required_approvals)>1)
                self.stats['max_changed_owners']=max(self.stats['max_changed_owners'],len(tx.candidates))
                self.stats['llm_changed_commits']+=int(changed)
                self.emit('COMMIT',transaction_id=tx.transaction_id,recipients=tx.required_approvals,
                          detail={'from_revision':revision,'progress':tx.expected_conflict_reduction,
                                  'changed_owners':[p.owner_agent_id for p in tx.candidates],
                                  'model_changed_choice':changed,'counter_to':previous,'draft':not validate_complete(self.campus,board.assignments).valid})
                if self.fault=='stale' and not self.stats['stale_rejected'] and pool:
                    rival=pool[0]
                    ok,reason=board.prepare_transaction(rival.tx,rival.scopes,protected=rival.protected,
                                                       priority_policy=self.permission)
                    if not ok and reason=='stale revision':
                        self.stats['stale_rejected']+=1
                        self.emit('REJECT',transaction_id=rival.tx.transaction_id,reason='STALE_REVISION',
                                  detail={'source':'synthetic delayed delivery','offer_revision':rival.tx.base_revision})
                return True
            self.emit('ABORT',transaction_id=tx.transaction_id,reason='INCOMPLETE_CONSENT',detail={'board':reason})
            previous=tx.transaction_id
        self.stats['counter_limits']+=1
        return False

    def run(self):
        for self.round in range(1,self.case.controls.max_rounds+1):
            graph=DependencyGraph(self.campus,self.board.assignments,self.cache)
            self.version=graph.version
            if graph.check.valid:
                return 'COMMITTED'
            if self.exhausted():
                return 'LIMIT_REACHED'
            progress=False
            components=sorted(graph.components(),key=lambda c:(-len(c.conflict_keys),c.event_ids))
            for component in components:
                for relaxed,expanded in ((False,False),(False,True),(True,False),(True,True)):
                    if self.exhausted():
                        break
                    if relaxed and not self.permission:
                        continue
                    if self._negotiate(self._pool(graph,component,relaxed,expanded)):
                        progress=True
                        break
                    if self.invalid_model:
                        return 'INPUT_ERROR'
                if progress or self.exhausted():
                    break
            if not progress:
                self.emit('ABORT',reason='TIMEOUT' if self.expired() else 'SCOPE_EXHAUSTED',
                          detail={'conflicts':[v.as_dict() for v in graph.check.conflicts]})
                if self.exhausted() or self.stats['counter_limits']:
                    return 'LIMIT_REACHED'
                return 'SOLVER_UNKNOWN' if self.unknown else 'UNRESOLVED'
        return 'COMMITTED' if validate_complete(self.campus,self.board.assignments).valid else 'LIMIT_REACHED'
