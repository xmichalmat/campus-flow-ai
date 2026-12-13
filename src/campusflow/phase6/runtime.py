"""Agent initiative over scoped optimization, addressed negotiation and atomic Board commits."""
from collections import Counter, defaultdict
from dataclasses import dataclass, field
import time

from campusflow.coordination.board import Board
from campusflow.coordination.dependencies import DependencyGraph, PlacementCache
from campusflow.coordination.transactions import build_transaction
from campusflow.domain.views import ProblemView
from campusflow.solver.cp_sat import Limits, solve
from campusflow.validation.validator import validate_complete

from .consent import Consent
from .protocol import Action, Control, Decision, Envelope, MessageBus, Peer, Scope


@dataclass(frozen=True)
class Choice:
    kind: str
    fields: dict = field(default_factory=dict)


@dataclass
class Work:
    focus: tuple
    scope: tuple
    blockers: tuple = ()
    inspected: set = field(default_factory=set)
    informed: set = field(default_factory=set)
    invited: set = field(default_factory=set)
    known: list = field(default_factory=list)
    used: set = field(default_factory=set)
    tried: set = field(default_factory=set)
    pending: str | None = None
    previous: str | None = None
    alternative: tuple | None = None
    waiting: bool = False
    last_action: str | None = None


@dataclass
class AgentRuntime:
    agent_id: str
    owned: frozenset
    policy: object
    inbox: object
    outbox: list = field(default_factory=list)
    memory: list = field(default_factory=list)
    local: tuple = ()
    job: Work | None = None
    revision: int = -1
    remaining: int = 0


class Deterministic:
    def decide(self, observation, memory, menu, deadline):
        return menu[0].action_id, 'DETERMINISTIC', None


@dataclass
class Option:
    transaction: object
    scope: dict
    schedule: tuple
    costs: dict
    origin: str
    proposer: str
    proposed: bool = False
    counter_to: str | None = None


class Gateway:
    def __init__(self,case,config,deadline,*,messages=True,expand=True,counteroffers=True):
        self.case=case
        self.campus=case.campus
        self.config=config
        self.deadline=deadline
        self.rules=Consent(case,config)
        self.board=Board(self.campus,case.initial,acceptance_policy=config.progress)
        self.bus=MessageBus(self.campus.agents)
        self.cache=PlacementCache(config.cache)
        self.options={}
        self.grants=defaultdict(set)
        self.asked={}
        self.exclusions=defaultdict(list)
        self.solver_log=[]
        self.commits=[]
        self.stats=Counter()
        self.messages=messages
        self.expand=expand and case.controls.enable_conditional_transactions
        self.counteroffers=counteroffers and case.controls.enable_counteroffers
        self.graph=None
        self.senders={}
        self.proposal_action={}
        self.action_actors={}

    def route(self,action,target,kind,events=(),offer=None,mandatory=False,correlation=None):
        msg=Envelope(f'm{len(self.bus.log)+1}',action.actor,target,kind,self.board.revision,
                     action.action_id,correlation or action.action_id,events,offer,mandatory)
        if not self.bus.send(msg):
            raise ValueError('invalid route')
        self.senders[msg.message_id]=msg
        return msg

    def solve_scope(self, action, job):
        events=action.events
        owner=self.rules.utility.owner
        if (not events or len(set(events))!=len(events) or not set(events)<=self.rules.mutable
                or len(events)>self.case.controls.max_mutable_events or len(events)==len(self.campus.events)):
            return {'status':'UNAUTHORIZED_SCOPE'}
        scopes={a:tuple(e for e in events if owner[e]==a) for a in sorted({owner[e] for e in events})}
        if (action.actor not in scopes
            or len(scopes)>min(self.config.coalition_cap,self.case.controls.max_coalition_agents)
            or any(a!=action.actor and not set(es)<=self.grants[self.board.revision,action.actor,a]
                   for a,es in scopes.items())
            or (action.kind=='REQUEST_LOCAL_OPTIONS' and len(scopes)!=1)
            or (action.kind=='REQUEST_COALITION_SOLVE' and (not self.expand or len(scopes)<2))):
            return {'status':'UNAUTHORIZED_SCOPE'}
        if len(self.solver_log)>=self.config.solver_operations:
            return {'status':'OPERATION_LIMIT'}
        key=(action.actor,self.board.revision,events)
        prior=self.exclusions[key]
        if len(prior)>=self.case.controls.initial_candidate_count:
            return {'status':'ALTERNATIVES_LIMIT'}
        start,cpu=time.monotonic(),time.process_time()
        fixed=tuple(a for a in self.board.assignments if a.event_id not in events)
        phases=[]
        result=solve(ProblemView(self.campus,events,None),fixed,reference=self.board.reference,
                     limits=Limits(min(self.deadline,start+self.config.stage_seconds),self.case.seed,1),
                     forbidden=prior,placement_catalog={e:self.cache.get(self.campus,e,self.graph.version) for e in events},
                     hints=self.board.assignments if self.config.hints else (),
                     placement_cost=self.rules.utility.placement_cost,optimize_travel=False,compact_lex=True,phase_log=phases)
        if result.assignments:
            prior.append(result.assignments)
        tx=None
        if result.status in ('FEASIBLE','OPTIMAL'):
            built=build_transaction(self.campus,self.board.assignments,self.board.reference,self.board.revision,
                                    result.assignments,tuple(scopes),{'initiator':action.actor,'action':action.action_id},
                                    self.rules.protected)
            trial,_=self.board.simulate(built.candidates)
            if trial is not None:
                tx=built.transaction_id
                _,costs=self.rules.assess(trial)
                self.options[tx]=Option(built,scopes,trial,costs,action.action_id,action.actor)
                job.known.append(tx)
        log={'action_id':action.action_id,'initiator_agent':action.actor,'scope':events,'owners':list(scopes),
             'revision':action.revision,'status':result.status,'candidate':tx,'excluded':len(prior)-int(bool(result.assignments)),
             'phases':phases,'elapsed_s':time.monotonic()-start,'cpu_s':time.process_time()-cpu}
        self.solver_log.append(log)
        return {'status':result.status,'candidate':tx}

    def dispatch(self, action, agent, menu, message):
        if action.actor!=agent.agent_id or action.revision!=self.board.revision or action not in menu:
            return {'status':'INVALID_OR_STALE_ACTION'}
        if time.monotonic()>=self.deadline:
            return {'status':'DEADLINE'}
        self.action_actors[action.action_id]=action.actor
        job=agent.job
        kind=action.kind
        if isinstance(action,Scope):
            if kind=='REQUEST_BLOCKERS':
                if not set(action.events)<=set(job.scope):
                    return {'status':'UNAUTHORIZED_SCOPE'}
                job.inspected.add(job.scope)
                counts=Counter(e for seed in action.events for p in self.graph.explain(seed,limit=16)['placements']
                               for e in p.event_ids if e in self.rules.mutable and e not in job.scope)
                job.blockers=tuple(sorted(counts,key=lambda e:(-counts[e],e)))
                return {'status':'OK','blocker_events':job.blockers}
            job.tried.add(action.events)
            if kind=='REQUEST_ALTERNATIVES':
                job.alternative=None
            return self.solve_scope(action,job)
        if isinstance(action,Peer):
            if action.target==action.actor or not self.messages:
                return {'status':'UNAUTHORIZED_PEER'}
            if kind in ('REQUEST_PEER_INFO','INVITE_COALITION'):
                if not set(action.events)<=set(job.blockers) or any(
                    self.rules.utility.owner[e]!=action.target for e in action.events):
                    return {'status':'UNAUTHORIZED_PEER_SCOPE'}
                (job.informed if kind=='REQUEST_PEER_INFO' else job.invited).update(action.events)
                msg=self.route(action,action.target,kind,action.events)
                self.asked[msg.message_id]=msg
                job.waiting=True
                return {'status':'SENT','message':msg.message_id}
            request=self.asked.pop(action.reply_to,None)
            if (not request or request!=message or request.sender!=action.target
                 or not set(action.events)<=agent.owned & self.rules.mutable
                 or action.events!=request.events
                 or (kind=='AUTHORIZE_SCOPE' and request.kind!='INVITE_COALITION')):
                return {'status':'UNAUTHORIZED_REPLY'}
            if kind=='AUTHORIZE_SCOPE':
                self.grants[action.revision,action.target,action.actor].update(action.events)
            msg=self.route(action,action.target,kind,action.events,correlation=request.correlation_id)
            return {'status':'SENT','message':msg.message_id}
        if isinstance(action,Control):
            if kind=='STOP':
                agent.job=None
            return {'status':kind}
        option=self.options.get(action.offer)
        if option is None or option.transaction.base_revision!=self.board.revision:
            return {'status':'STALE_OFFER'}
        tx=option.transaction
        if kind in ('PROPOSE','COUNTER_PROPOSE'):
            if option.proposer!=action.actor or option.proposed:
                return {'status':'UNAUTHORIZED_OFFER'}
            if kind=='COUNTER_PROPOSE':
                previous=self.options.get(job.previous)
                if (previous is None or previous.schedule==option.schedule or not self.counteroffers):
                    return {'status':'INVALID_COUNTEROFFER'}
                option.counter_to=job.previous
            ok,reason=self.board.prepare_transaction(tx,option.scope,protected=self.rules.protected,
                                                     priority_policy=self.rules.exceptions)
            if not ok:
                job.used.add(action.offer)
                return {'status':'PREPARE_REJECTED','reason':reason}
            option.proposed=True
            self.proposal_action[action.offer]=action.action_id
            job.used.add(action.offer)
            job.pending=action.offer
            for aid in tx.required_approvals:
                self.route(action,aid,'OFFER',offer=tx.transaction_id)
            return {'status':'PREPARED','transaction':tx.transaction_id}
        if (message is None or message.kind!='OFFER' or message.offer!=action.offer
                or action.actor not in tx.required_approvals or not option.proposed):
            return {'status':'UNAUTHORIZED_REVIEW'}
        cost=option.costs[action.actor]
        mandatory=not self.rules.allows(action.actor,cost)
        if kind=='EVALUATE_OFFER':
            return {'status':'EVALUATED','cost':cost,'ceiling':self.rules.ceilings[action.actor]}
        if kind=='REJECT' or mandatory:
            entry=self.board.prepared[tx.transaction_id]
            if entry['status']!='PREPARED':
                return {'status':'OFFER_CLOSED'}
            self.board.consent_transaction(tx.transaction_id,action.actor,False)
            self.route(action,option.proposer,'VETO',offer=tx.transaction_id,mandatory=mandatory,
                       correlation=message.correlation_id)
            self.stats['mandatory_veto' if mandatory else 'discretionary_rejection']+=1
            return {'status':'VETO','mandatory':mandatory,'cost':cost}
        permitted=not (set(tx.priority_exception_events)&agent.owned) or self.rules.exceptions
        ok,reason=self.board.consent_transaction(tx.transaction_id,action.actor,True,approve_priority=permitted)
        if not ok:
            return {'status':'CONSENT_REJECTED','reason':reason}
        self.route(action,option.proposer,'CONSENT',offer=tx.transaction_id,correlation=message.correlation_id)
        entry=self.board.prepared[tx.transaction_id]
        if set(tx.required_approvals)!=entry['consents']:
            return {'status':'CONSENT_RECORDED'}
        if time.monotonic()>=self.deadline:
            return {'status':'DEADLINE'}
        before=self.board.revision
        ok,reason=self.board.commit_transaction(tx.transaction_id)
        if not ok:
            return {'status':'COMMIT_REJECTED','reason':reason}
        assert self.board.revision==before+1
        self.commits.append({'tx':tx.model_dump(mode='json'),'scope':option.scope,'proposal_action':self.proposal_action[tx.transaction_id],
                             'origin':option.origin,'counter_to':option.counter_to,
                             'consents':sorted(entry['consents']),'costs':option.costs})
        return {'status':'COMMITTED','transaction':tx.transaction_id}


class Autonomous:
    """Round-robin transport and integrity enforcement. Each actor selects its own next action."""
    def __init__(self,case,config,deadline,policy_factory=None,**features):
        self.gateway=Gateway(case,config,deadline,**features)
        self.case=case
        self.config=config
        self.deadline=deadline
        self.actions=[]
        self.agents={a:AgentRuntime(a,frozenset(case.campus.owned(a)),
                                     policy_factory(a) if policy_factory else Deterministic(),
                                     self.gateway.bus.inboxes[a])
                     for a in sorted(case.campus.agents)}
        self.used_steps=0
        self.max_steps=min(480,case.controls.max_rounds*max(30,len(self.agents)*12))

    def refresh(self):
        g=self.gateway
        g.graph=DependencyGraph(g.campus,g.board.assignments,g.cache)
        check=g.graph.check
        for agent in self.agents.values():
            agent.revision=g.board.revision
            agent.remaining=max(0,self.max_steps-self.used_steps)
            agent.local=tuple(a for a in g.board.assignments if a.event_id in agent.owned)
            focus=tuple(sorted({e for conflict in check.conflicts for e in conflict.event_ids
                                if e in agent.owned & g.rules.mutable}))
            agent.job=Work(focus,focus[:g.case.controls.max_mutable_events]) if focus else None
        return check

    def choices(self,agent,message):
        g=self.gateway
        job=agent.job
        if message:
            if message.kind in ('REQUEST_PEER_INFO','INVITE_COALITION'):
                fields={'target':message.sender,'events':message.events,'reply_to':message.message_id}
                if message.kind=='REQUEST_PEER_INFO':
                    return [Choice('REPLY_INFO',fields)]
                return [Choice('AUTHORIZE_SCOPE',fields),Choice('DECLINE_SCOPE',fields)]
            if message.kind=='OFFER':
                option=g.options[message.offer]
                if g.board.prepared[message.offer]['status']!='PREPARED':
                    return []
                fields={'offer':message.offer}
                if not g.rules.allows(agent.agent_id,option.costs[agent.agent_id]):
                    return [Choice('REJECT',fields)]
                return [Choice('ACCEPT',fields),Choice('REJECT',fields)]
            if job and message.kind in ('REPLY_INFO','AUTHORIZE_SCOPE','DECLINE_SCOPE'):
                job.waiting=False
                if message.kind=='AUTHORIZE_SCOPE':
                    job.scope=tuple(sorted(set(job.scope)|set(message.events)))
            if job and message.kind=='VETO' and job.pending==message.offer:
                job.pending=None
                job.previous=message.offer
                option=g.options[message.offer]
                if g.counteroffers:
                    job.alternative=tuple(sorted(e for es in option.scope.values() for e in es))
                else:
                    agent.job=None
            return []
        if not job or job.pending or job.waiting:
            return []
        options=[]
        for candidate in job.known:
            if candidate not in job.used:
                options.append(Choice('COUNTER_PROPOSE' if job.previous else 'PROPOSE',{'offer':candidate}))
        if job.alternative:
            options.append(Choice('REQUEST_ALTERNATIVES',{'events':job.alternative}))
        if job.scope and job.scope not in job.tried:
            coalition=len({g.rules.utility.owner[e] for e in job.scope})>1
            if len(g.solver_log)<self.config.solver_operations:
                options.append(Choice('REQUEST_COALITION_SOLVE' if coalition else 'REQUEST_LOCAL_OPTIONS',
                                      {'events':job.scope}))
        if g.expand and g.messages and job.scope not in job.inspected:
            options.append(Choice('REQUEST_BLOCKERS',{'events':job.scope}))
        if job.scope in job.inspected and len(job.scope)<g.case.controls.max_mutable_events:
            owners={g.rules.utility.owner[e] for e in job.scope}
            cap=min(self.config.coalition_cap,g.case.controls.max_coalition_agents)
            for event in job.blockers:
                owner=g.rules.utility.owner[event]
                if owner in owners or event in job.invited or len(owners)>=cap:
                    continue
                fields={'target':owner,'events':(event,)}
                kind='INVITE_COALITION' if event in job.informed else 'REQUEST_PEER_INFO'
                options.append(Choice(kind,fields))
                if len(options)>=4:
                    break
        return options[:4]

    def step(self,agent,message):
        choices=self.choices(agent,message)
        if not choices:
            return False
        rev=self.gateway.board.revision
        base=f'a{self.used_steps+1}'
        menu=[]
        visible=[]
        for i,choice in enumerate(choices):
            data={'actor':agent.agent_id,'revision':rev,'action_id':f'{base}.{i}','kind':choice.kind,**choice.fields}
            action=Action.validate_python(data)
            menu.append(action)
            item=action.model_dump(mode='json',exclude={'actor','revision'})
            if isinstance(action,Decision):
                offer=self.gateway.options[action.offer]
                item.update(own_concession=offer.costs[agent.agent_id],ceiling=self.gateway.rules.ceilings[agent.agent_id],
                            conflicts_removed=offer.transaction.expected_conflict_reduction)
            visible.append(item)
        observation={'agent':agent.agent_id,'revision':rev,'cause':message.kind if message else 'work',
                     'actions':visible,'owned_conflicts':agent.job.focus if agent.job else (),
                     'remaining_solver_requests':max(0,self.config.solver_operations-len(self.gateway.solver_log))}
        decision_start=time.monotonic()
        if len(menu)==1 and getattr(agent.policy,'gate',True):
            selected,source,error=menu[0].action_id,'FORCED',None
        else:
            selected,source,error=agent.policy.decide(observation,tuple(agent.memory[-3:]),menu,self.deadline)
        decision_wall_s=time.monotonic()-decision_start
        action=next((x for x in menu if x.action_id==selected),None)
        self.used_steps+=1
        parent=message.parent_action_id if message else agent.job.last_action if agent.job else None
        result=self.gateway.dispatch(action,agent,menu,message) if action else {'status':'INVALID_ACTION_ID'}
        if result.get('message'):
            agent.outbox.append(result['message'])
        row={'initiator_agent':agent.agent_id,'action_id':selected or base,'parent_action_id':parent,
             'causal_message_id':message.message_id if message else None,'revision':rev,
             'decision_source':source,'decision_error':error,'decision_wall_s':decision_wall_s,
             'action':action.model_dump(mode='json') if action else None,'result':result,'observation':observation,
             'deterministic_counterfactual':menu[0].action_id,'wall_remaining_before_action_s':
             max(0,self.deadline-decision_start)}
        self.actions.append(row)
        agent.memory.append({'action_id':selected,'kind':action.kind if action else None,'status':result['status']})
        if agent.job:
            agent.job.last_action=row['action_id']
        return True

    def run(self):
        g=self.gateway
        check=self.refresh()
        while self.used_steps<self.max_steps and time.monotonic()<self.deadline:
            if check.valid:
                return 'COMMITTED'
            if g.board.revision>=self.case.controls.max_rounds:
                return 'REVISION_LIMIT'
            worked=False
            for agent in self.agents.values():
                if self.used_steps>=self.max_steps or time.monotonic()>=self.deadline:
                    break
                msg=g.bus.deliver(agent.agent_id,g.board.revision)
                worked |= self.step(agent,msg) or msg is not None
                if agent.revision!=g.board.revision:
                    check=self.refresh()
                    if check.valid:
                        return 'COMMITTED'
            if not worked:
                if len(g.solver_log)>=self.config.solver_operations:
                    return 'OPERATION_LIMIT'
                if g.stats['mandatory_veto']:
                    return 'VETO'
                if any(t['status']=='UNKNOWN' for t in g.solver_log):
                    return 'SOLVER_UNKNOWN'
                return 'UNRESOLVED' if g.options else 'NO_CANDIDATE'
        return 'WALL_LIMIT' if time.monotonic()>=self.deadline else 'ACTION_LIMIT'
