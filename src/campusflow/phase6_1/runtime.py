"""Parameterized policies over the Phase 6 scheduler, with a guarded Board."""
from collections import Counter
import json
import time

from campusflow.coordination.transactions import build_transaction
from campusflow.domain.views import ProblemView
from campusflow.phase5.proof import digest
from campusflow.phase6.protocol import Action as Legacy
from campusflow.phase6.runtime import Autonomous, Choice, Gateway, Option
from campusflow.solver.cp_sat import Limits, solve

from .actions import Action, Dispute, PeerRequest, Search, Terms, Vote
from .locks import LockPolicy, ProtectedBoard, Unlocks

SEARCH_KINDS={'REQUEST_LOCAL_OPTIONS','REQUEST_COALITION_SOLVE','REQUEST_ALTERNATIVES'}
DENIED={'INVALID_OR_STALE_ACTION','UNAUTHORIZED_SCOPE','INVALID_TERMS','UNKNOWN_EXCLUSION','DUPLICATE_REQUEST',
        'UNAUTHORIZED_PEER_SCOPE','UNAUTHORIZED_REPLY','UNAUTHORIZED_OFFER','UNAUTHORIZED_REVIEW',
        'UNAUTHORIZED_PEER','INVALID_COUNTEROFFER','PRIORITY_ACK_REQUIRED','STALE_OFFER','UNAUTHORIZED_ACTION'}


class TypedGateway(Gateway):
    def __init__(self,case,config,deadline,delegations=(),**kwargs):
        super().__init__(case,config,deadline,**kwargs)
        self.lock_policy=LockPolicy(case,self.rules,delegations)
        self.unlocks=Unlocks(self.lock_policy)
        self.board=ProtectedBoard(case,config,self.rules,self.unlocks,deadline)
        self.seen_requests=set()
        self.seen_patches=set()
        self.executed=set()
        self.rejected=set()
        self.arb_forbidden={}

    def scopes(self,actor,events):
        owner=self.rules.utility.owner
        eligible=self.unlocks.eligible(self.board.revision,actor)
        permissible=self.rules.mutable|eligible.keys()
        if (not set(events)<=permissible or len(events)>self.case.controls.max_mutable_events
                or len(events)>=len(self.campus.events)):
            return None,{}
        scopes={a:tuple(e for e in events if owner[e]==a) for a in sorted({owner[e] for e in events})}
        if (actor not in scopes or len(scopes)>min(self.config.coalition_cap,self.case.controls.max_coalition_agents)
            or any(a!=actor and not set(es)<=self.grants[self.board.revision,actor,a] for a,es in scopes.items())):
            return None,{}
        return scopes,{e:eligible[e] for e in events if e in eligible}

    def search(self,actor,action_id,request,*,simulation=False,simulate_scope=None):
        events=tuple(sorted(request.events))
        if simulate_scope is not None and (not simulation or events!=simulate_scope or
                any(e not in self.lock_policy.delegations or self.rules.utility.owner[e]!=actor for e in events)):
            return {'status':'UNAUTHORIZED_SCOPE'}
        scopes,grants=self.scopes(actor,events) if simulate_scope is None else ({actor:events},{})
        if (not scopes or request.kind=='REQUEST_LOCAL_OPTIONS' and len(scopes)!=1 or
                request.kind=='REQUEST_COALITION_SOLVE' and (not self.expand or len(scopes)<2)):
            return {'status':'UNAUTHORIZED_SCOPE'}
        if len(self.solver_log)>=self.config.solver_operations:
            return {'status':'OPERATION_LIMIT'}
        terms=request.constraints
        if terms.required_room and terms.required_room not in self.campus.rooms:
            return {'status':'INVALID_TERMS'}
        if set(terms.protect_events)&grants.keys():
            return {'status':'INVALID_TERMS'}
        exclusions=[]
        for candidate in request.exclude_offers:
            option=self.options.get(candidate)
            if (not option or option.proposer!=actor or option.transaction.base_revision!=self.board.revision
                    or set(e for es in option.scope.values() for e in es)!=set(events)):
                return {'status':'UNKNOWN_EXCLUSION'}
            exclusions.append(tuple(a for a in option.schedule if a.event_id in events))
        for event,grant in grants.items():
            exclusions.extend(self.arb_forbidden.get((grant.arbitration_case,event),()))
        key=digest({'actor':actor,'revision':self.board.revision,'scope':events,
                    'grants':{e:g.grant_id for e,g in grants.items()},'terms':{
                        **terms.model_dump(mode='json'),'avoid_slots':sorted((s.day,s.period) for s in terms.avoid_slots),
                        'protect_events':sorted(terms.protect_events)},'objective':request.objective,
                    'exclusions':sorted(request.exclude_offers),'simulation':simulation})
        if key in self.seen_requests and not simulation:
            return {'status':'DUPLICATE_REQUEST'}
        if not simulation:
            self.seen_requests.add(key)
        start,cpu=time.monotonic(),time.process_time()
        old={a.event_id:a for a in self.board.assignments}
        fixed=tuple(a for e,a in old.items() if e not in events)
        avoid={(s.day,s.period) for s in terms.avoid_slots}
        domains={e:tuple(a for a in self.cache.get(self.campus,e,self.graph.version)
                         if (a.day,a.period) not in avoid and (not terms.required_room or terms.required_room==a.room_id)
                         and (e not in terms.protect_events or a==old[e])) for e in events}
        phases=[]
        def limits(model,choices,literals,slots):
            if terms.max_mandatory_moves is not None:
                model.add(sum(v for e in events if self.campus.priority(e)=='P'
                              for a,v in zip(choices[e],literals[e]) if a!=old[e])<=terms.max_mandatory_moves)
        result=solve(ProblemView(self.campus,events,None),fixed,reference=self.board.reference,
                     limits=Limits(min(self.deadline,start+self.config.stage_seconds),self.case.seed,1),
                     placement_catalog=domains,hints=self.board.assignments if self.config.hints else (),
                     forbidden=exclusions,optimize_travel=False,compact_lex=True,phase_log=phases,
                     placement_cost=self.rules.utility.placement_cost,static_constraints=limits,
                     feasibility_only=request.objective=='FEASIBILITY')
        tx_id=None
        detail={}
        if result.assignments and result.status in ('OPTIMAL','FEASIBLE'):
            tx=build_transaction(self.campus,self.board.assignments,self.board.reference,self.board.revision,
                                 result.assignments,tuple(scopes),{'initiator':actor,'action':action_id,'search':key},
                                 self.rules.protected)
            trial,reason=self.board.simulate(tx.candidates)
            if trial is not None:
                impact,costs=self.rules.assess(trial)
                vetoes=[a for a in tx.required_approvals if not self.rules.allows(a,costs[a])]
                detail={'candidate_count_lower_bound':1,'consent_blockers':vetoes,'moves':impact['moves'],
                        'total_concessions':sum(costs.values()),'concessions':costs,
                        'disruption':impact['teacher_travel']+impact['student_travel'],
                        'reduction':tx.expected_conflict_reduction}
                patch=digest([a.model_dump() for a in trial])
                if simulation:
                    detail['verified_candidate_hash']=patch
                elif ((self.board.revision,actor,patch) not in self.seen_patches
                      and self.board.bind(tx,actor,grants) and time.monotonic()<self.deadline):
                    self.seen_patches.add((self.board.revision,actor,patch))
                    tx_id=tx.transaction_id
                    self.options[tx_id]=Option(tx,scopes,trial,costs,action_id,actor)
            else:
                detail={'candidate_rejected':reason}
        status=result.status
        if simulation:
            if detail.get('consent_blockers'):
                status='CONSENT_BLOCKED_CANDIDATE'
            elif result.assignments and not detail.get('verified_candidate_hash'):
                status='NO_PROGRESS_CANDIDATE'
        self.solver_log.append({'action_id':action_id,'initiator_agent':actor,'scope':events,'owners':list(scopes),
            'revision':self.board.revision,'status':status,'native_status':result.status,'candidate':tx_id,'request_hash':key,
            'constraints':terms.model_dump(mode='json'),'domain_sizes':{e:len(x) for e,x in domains.items()},
            'excluded':len(exclusions),'simulation':simulation,'unlock_grants':[g.grant_id for g in grants.values()],
            'phases':phases,'elapsed_s':time.monotonic()-start,'cpu_s':time.process_time()-cpu,**detail})
        return {'status':status,'candidate':tx_id,'solver_index':len(self.solver_log)-1,**detail}

    def dispatch_typed(self,request,agent,action_id,revision,kinds,message):
        if request.kind not in kinds or revision!=self.board.revision or action_id in self.executed:
            return {'status':'INVALID_OR_STALE_ACTION'}
        if time.monotonic()>=self.deadline:
            return {'status':'DEADLINE'}
        actor=agent.agent_id
        if isinstance(request,Dispute):
            return {'status':'UNAUTHORIZED_ACTION'}  # only accepted by the arbitration runtime
        if isinstance(request,Search) and request.kind in SEARCH_KINDS:
            if not agent.job or agent.job.pending or agent.job.waiting:
                return {'status':'UNAUTHORIZED_SCOPE'}
            if request.kind=='REQUEST_ALTERNATIVES' and not self.counteroffers:
                return {'status':'UNAUTHORIZED_ACTION'}
            if request.kind=='REQUEST_ALTERNATIVES' and agent.job.previous and agent.job.previous not in request.exclude_offers:
                excluded=self.options[agent.job.previous].scope
                if set(request.events)=={e for es in excluded.values() for e in es}:
                    return {'status':'UNKNOWN_EXCLUSION'}
            outcome=self.search(actor,action_id,request)
            if outcome['status'] in DENIED:
                return outcome
            self.executed.add(action_id)
            self.action_actors[action_id]=actor
            agent.job.tried.add(tuple(sorted(request.events)))
            if request.kind=='REQUEST_ALTERNATIVES':
                agent.job.alternative=None
            if outcome.get('candidate'):
                agent.job.known.append(outcome['candidate'])
            return outcome
        args=request.model_dump(exclude={'rationale','constraints','objective','exclude_offers','approve_priority'})
        action=Legacy.validate_python(dict(args,actor=actor,revision=revision,action_id=action_id))
        if isinstance(request,PeerRequest) and (len(set(request.events))!=len(request.events)
                or request.target not in self.campus.agents or any(e not in self.campus.events for e in request.events)):
            return {'status':'UNAUTHORIZED_PEER'}
        if isinstance(request,Vote):
            outcome=self.vote(request,action,agent,message)
        elif isinstance(request,PeerRequest) and request.kind=='AUTHORIZE_SCOPE' and any(
                self.lock_policy.classes[e]=='PROTECTED' for e in request.events):
            eligible=self.unlocks.eligible(revision,request.target)
            pending=self.asked.get(request.reply_to)
            if (not self.messages or pending is None or pending!=message or pending.kind!='INVITE_COALITION'
                or pending.sender!=request.target or pending.recipient!=actor or pending.events!=request.events
                or not set(request.events)<=agent.owned
                or any(e not in self.rules.mutable and (e not in eligible or eligible[e].owner!=actor)
                       for e in request.events)):
                return {'status':'UNAUTHORIZED_REPLY'}
            self.asked.pop(request.reply_to)
            self.grants[revision,request.target,actor].update(request.events)
            response=self.route(action,request.target,'AUTHORIZE_SCOPE',request.events,
                                correlation=pending.correlation_id)
            outcome={'status':'SENT','message':response.message_id}
        else:
            outcome=super().dispatch(action,agent,(action,),message)
        if outcome['status'] not in DENIED:
            self.executed.add(action_id)
        return outcome

    def vote(self,request,action,agent,message):
        o=self.options.get(request.offer)
        if not o or o.transaction.base_revision!=self.board.revision:
            return {'status':'STALE_OFFER'}
        tx=o.transaction
        if request.kind in ('PROPOSE','COUNTER_PROPOSE'):
            if not agent.job or agent.job.pending or (agent.job.previous is not None)!=(request.kind=='COUNTER_PROPOSE'):
                return {'status':'UNAUTHORIZED_OFFER'}
        if request.kind!='ACCEPT' or not self.rules.allows(action.actor,o.costs.get(action.actor,0)):
            outcome=super().dispatch(action,agent,(action,),message)
            if outcome['status']=='VETO':
                self.rejected.add(tx.transaction_id)
            return outcome
        if not message or message.kind!='OFFER' or message.offer!=tx.transaction_id or action.actor not in tx.required_approvals:
            return {'status':'UNAUTHORIZED_REVIEW'}
        needs=bool(set(tx.priority_exception_events)&agent.owned)
        if needs and not request.approve_priority:
            return {'status':'PRIORITY_ACK_REQUIRED'}
        accepted,reason=self.board.consent_transaction(tx.transaction_id,action.actor,True,approve_priority=needs)
        if not accepted:
            return {'status':'CONSENT_REJECTED','reason':reason}
        self.route(action,o.proposer,'CONSENT',offer=tx.transaction_id,correlation=message.correlation_id)
        entry=self.board.prepared[tx.transaction_id]
        if set(tx.required_approvals)!=entry['consents']:
            return {'status':'CONSENT_RECORDED','priority_approval':needs}
        accepted,reason=self.board.commit_transaction(tx.transaction_id)
        if not accepted:
            return {'status':'COMMIT_REJECTED','reason':reason}
        self.commits.append({'tx':tx.model_dump(mode='json'),'scope':o.scope,'proposal_action':self.proposal_action[tx.transaction_id],
                             'origin':o.origin,'counter_to':o.counter_to,'consents':sorted(entry['consents']),
                             'priority_consents':sorted(entry['priority_consents']),'costs':o.costs,
                             'unlock_grants':[g.grant_id for g in self.board._bindings[tx.transaction_id].values()]})
        return {'status':'COMMITTED','transaction':tx.transaction_id,'priority_approval':needs}


class TypedAutonomous(Autonomous):
    def __init__(self,case,config,deadline,*,inference=None,strict=False,delegations=(),steps=480,**kwargs):
        super().__init__(case,config,deadline,**kwargs)
        self.gateway=TypedGateway(case,config,deadline,delegations,**kwargs)
        for a in self.agents.values():
            a.inbox=self.gateway.bus.inboxes[a.agent_id]
        self.inference=inference
        self.strict=strict
        self.abort=None
        self.max_steps=min(self.max_steps,steps)

    def convert(self,choice,agent):
        fields=dict(choice.fields)
        if choice.kind=='REQUEST_ALTERNATIVES' and agent.job.previous:
            old=self.gateway.options[agent.job.previous]
            if set(fields['events'])=={e for es in old.scope.values() for e in es}:
                fields['exclude_offers']=(agent.job.previous,)
        if choice.kind=='ACCEPT':
            fields['approve_priority']=bool(set(self.gateway.options[fields['offer']].transaction.priority_exception_events)&agent.owned)
        return Action.validate_python(dict(kind=choice.kind,**fields))

    def observe(self,agent,message,choices):
        g=self.gateway
        actor=agent.agent_id
        active=g.unlocks.eligible(g.board.revision,actor)
        work=agent.job
        own=sorted((agent.owned&g.rules.mutable)|active.keys())
        peers=[{'event':e,'owner':g.rules.utility.owner[e]} for e in (work.blockers[:8] if work else ())]
        grants={a:sorted(es) for (revision,recipient,a),es in g.grants.items() if revision==g.board.revision and recipient==actor}
        offer_ids=({message.offer} if message and message.kind=='OFFER' else set())|set(work.known if work else ())
        offers=[]
        for offer_id in sorted(offer_ids)[-4:]:
            option=g.options[offer_id]
            offers.append({'offer':offer_id,'own_cost':option.costs[actor],'ceiling':g.rules.ceilings[actor],
                           'used':option.proposed,'priority_ack_required':bool(set(option.transaction.priority_exception_events)&agent.owned),
                           'conflicts_removed':option.transaction.expected_conflict_reduction,
                           'scope':sorted(e for es in option.scope.values() for e in es)})
        previous=g.options.get(work.previous) if work and work.previous else None
        incoming=None if not message else {'id':message.message_id,'sender':message.sender,'kind':message.kind,
                                           'events':message.events,'offer':message.offer}
        return {'agent':actor,'revision':g.board.revision,'negotiation':'repair','allowed_kinds':sorted({x.kind for x in choices}),
                'own_events':own,'focus':work.focus if work else (), 'current_scope':work.scope if work else (),
                'peer_candidates':peers,'scope_grants':grants,'protected_release_events':sorted(active),
                'offers':offers,'incoming':incoming,'rejected_offer':work.previous if work else None,
                'rejected_scope':sorted(e for es in previous.scope.values() for e in es) if previous else [],
                'max_events':self.case.controls.max_mutable_events,
                'max_owners':min(self.config.coalition_cap,self.case.controls.max_coalition_agents),
                'rooms':sorted(g.campus.rooms),'operations_left':self.config.solver_operations-len(g.solver_log),
                'recent':agent.memory[-2:]}

    def step(self,agent,message):
        if self.abort:
            return False
        choices=self.choices(agent,message)
        if not choices:
            return False
        preferred=self.convert(choices[0],agent)
        g=self.gateway
        work=agent.job
        if self.inference and preferred.kind in ('PROPOSE','COUNTER_PROPOSE') and g.counteroffers and work:
            current=g.options[preferred.offer]
            if not g.board._bindings.get(preferred.offer) and len(g.solver_log)<self.config.solver_operations:
                events=tuple(sorted(e for es in current.scope.values() for e in es))
                choices.append(Choice('REQUEST_ALTERNATIVES',{'events':events}))
        view=self.observe(agent,message,choices)
        action_id=f'a{self.used_steps+1}'
        revision=g.board.revision
        source='DETERMINISTIC'
        error=None
        selected=None
        executable=preferred
        before=len(self.inference.calls) if self.inference else 0
        material=len(choices)>1 or preferred.kind in SEARCH_KINDS
        if self.inference and material:
            stage='inspection' if not view['offers'] and not view['rejected_offer'] and view['operations_left']>1 else 'strategy'
            selected,error=self.inference.request(agent.agent_id,action_id,view,self.deadline,stage)
            if selected:
                executable=selected
                source='MOCK' if self.inference.transport else 'LLM_LIVE'
            else:
                source=('BUDGET_FALLBACK' if error in ('INFERENCE_LIMIT','SESSION_LIMIT','RESERVED_FOR_LATER')
                        else 'INVALID_ACTION_FALLBACK' if error in ('INVALID_ACTION','TRUNCATED_JSON')
                        else 'PROVIDER_FALLBACK')
        elif not material:
            source='FORCED_SINGLE_ACTION'
        parent=message.parent_action_id if message else work.last_action if work else None
        self.used_steps+=1
        if error and self.strict:
            self.abort=f'INCONCLUSIVE_{error}'
            source='STRICT_ATTRIBUTION_ABORT'
            result={'status':self.abort}
        else:
            result=g.dispatch_typed(executable,agent,action_id,revision,view['allowed_kinds'],message)
            if selected and result['status'] in DENIED:
                error=result['status']
                source='INVALID_ACTION_FALLBACK'
                if self.strict:
                    self.abort=f'INCONCLUSIVE_{error}'
                    source='STRICT_ATTRIBUTION_ABORT'
                else:
                    executable=preferred
                    result=g.dispatch_typed(executable,agent,action_id+'.fallback',revision,view['allowed_kinds'],message)
        request_id=self.inference.calls[-1]['request_id'] if self.inference and len(self.inference.calls)>before else None
        self.actions.append({'initiator_agent':agent.agent_id,'action_id':action_id,'parent_action_id':parent,
            'causal_message_id':message.message_id if message else None,'revision':revision,'request_id':request_id,
            'source':source,'error':error,'selected':selected.model_dump(mode='json') if selected else None,
            'executed':None if self.abort else executable.model_dump(mode='json'),'result':result,'observation':view})
        agent.memory.append({'kind':executable.kind,'status':result['status'],'action_id':action_id})
        if result.get('message'):
            agent.outbox.append(result['message'])
        if agent.job:
            agent.job.last_action=action_id
        return True

    def run(self):
        outcome=super().run()
        return self.abort or outcome
