"""Bounded local/coalition destroy-repair with independent owner consent."""
from collections import Counter
from dataclasses import asdict
import time
from campusflow.agents.strategic import StrategicAgent,StrategyPolicy,CoalitionSolve,Blockers,Counter as CounterAction
from campusflow.providers.base import ProviderError
from campusflow.validation.validator import validate_complete
from campusflow.validation.metrics import score
from campusflow.solver.cp_sat import Limits,candidates
from campusflow.solver.coalition import CoalitionSolver
from campusflow.coordination.orchestrator import RunResult
from .board import Board
from .dependencies import DependencyGraph,state_hash
from .strategic_protocol import StrategicEnvelope,ToolDispatcher


class AdaptiveOrchestrator:
    def __init__(self,campus,config,run_id='adaptive',output_path=None,strategy=None,coalitions=True,agent_factory=StrategicAgent):
        self.c=campus;self.config=config;self.run_id=run_id;self.output_path=output_path;self.coalitions=coalitions
        self.agents={aid:agent_factory(campus,aid) for aid in sorted(campus.agents)}
        cfg=config.search
        self.solver=CoalitionSolver(cfg.cache,cfg.hints,cfg.max_coalition_size,cfg.max_mutable_events)
        self.strategy=strategy or StrategyPolicy(gate=cfg.decision_gate)
        self.messages=[];self.solver_log=[];self.transactions=[];self.scope_memory=set();self.candidate_memory=set();self.round=0
        self.stats=Counter();self.search_log=[];self.dispatchers=[]
        self.strategic_steps=Counter()

    def emit(self,kind,revision,sender='coordinator',recipients=(),**payload):
        m=StrategicEnvelope(run_id=self.run_id,message_id=f'{self.run_id}:{len(self.messages)+1}',
            correlation_id=f'{self.run_id}:{self.round}:{revision}',sender_id=sender,recipient_ids=tuple(recipients),
            round=self.round,base_revision=revision,message_type=kind,payload=payload).model_dump()
        self.messages.append(m)
        if self.output_path:
            from campusflow.audit import append_jsonl
            append_jsonl(self.output_path/'strategic-messages.jsonl',m)

    def scopes(self,graph,component,priority_policy):
        c=self.c;cfg=self.config.search;rank={'P':0,'PV':1,'V':2}
        lowest=max(rank[c.priority(e)] for e in component.event_ids)
        protected={e for e in c.events if rank[c.priority(e)]<lowest}
        low={e for e in component.event_ids if rank[c.priority(e)]==lowest}
        for aid in sorted({c.course(e).owner_agent_id for e in low}):
            focused={e for e in low if c.course(e).owner_agent_id==aid}
            yield 1,focused,protected,False,('focused owner repair',)
            wide=graph.expand(focused,1,min(8,cfg.max_mutable_events),min(1,cfg.dependency_depth))
            if wide:
                yield 2,set(wide.mutable_events)-protected,protected,False,wide.reasons
        if not self.coalitions: return
        # Small coalition releases low/equal priorities; protected events remain fixed.
        seed=set(component.event_ids)
        small=graph.expand(seed,cfg.max_coalition_size,min(8,cfg.max_mutable_events),min(1,cfg.dependency_depth))
        if small: yield 3,set(small.mutable_events)-protected,protected,False,small.reasons
        expanded=graph.expand(seed,cfg.max_coalition_size,cfg.max_mutable_events,cfg.dependency_depth)
        if expanded:
            yield 4,set(expanded.mutable_events)-protected,protected,False,expanded.reasons
            if priority_policy: yield 4,set(expanded.mutable_events),protected,True,(*expanded.reasons,('explicit preapproved priority relaxation',))

    def run(self,initial,deadline):
        cfg=self.config;search=cfg.search;c=self.c
        board=Board(c,initial,self.output_path/'snapshot.json' if self.output_path else None,acceptance_policy=search.acceptance)
        result=RunResult('UNRESOLVED',tuple(initial),tuple(initial),[])
        for aid,a in self.agents.items():
            a.state=tuple(x for x in initial if x.event_id in a.view.event_ids);a.initial_reference=a.state
        structural=[e for e in c.events if not self.solver.placements.get(c,e)]
        if structural:
            result.status='INFEASIBLE_PROVEN';result.detail='zero compatible placements: '+','.join(sorted(structural));return result
        seen=Counter();unknown=False
        for round in range(1,cfg.run.max_rounds+1):
            self.round=round;result.rounds=round
            check=validate_complete(c,board.assignments)
            if check.valid: result.status='COMMITTED';break
            if not check.complete: result.status='INPUT_ERROR';result.detail='incomplete initial assignments';break
            if time.monotonic()>=deadline: result.status='LIMIT_REACHED';result.detail='wall-clock deadline';break
            digest=state_hash(board.assignments);seen[digest]+=1
            if seen[digest]>search.max_repeated_states: result.detail='repeated state limit';break
            graph=DependencyGraph(c,board.assignments,self.solver.placements)
            dispatcher=ToolDispatcher(c,board,self.agents,graph,self.solver,max(0,search.max_tool_calls-self.stats['tool_calls']))
            self.dispatchers.append(dispatcher);progress=False
            for component in graph.components():
                for level,scope,protected,relax,reasons in self.scopes(graph,component,cfg.run.allow_priority_exception):
                    if not scope: continue
                    members=tuple(sorted({c.course(e).owner_agent_id for e in scope}))
                    if len(members)>search.max_coalition_size or len(scope)>search.max_mutable_events:
                        self.stats['scope_limits']+=1;continue
                    if not self.coalitions and len(members)>1: continue
                    signature=(board.revision,tuple(sorted(scope)),tuple(sorted(protected)),relax)
                    if signature in self.scope_memory:
                        self.stats['repeated_scopes_skipped']+=1;continue
                    self.scope_memory.add(signature)
                    if len(self.solver_log)>=search.max_solver_calls or time.monotonic()>=deadline or self.stats['tool_calls']>=search.max_tool_calls:
                        result.status='LIMIT_REACHED';result.detail='search/tool/solver deadline or budget';break
                    scopes={aid:self.agents[aid].authorize({e for e in scope if c.course(e).owner_agent_id==aid}) for aid in members}
                    if any(v is None for v in scopes.values()): raise ValueError('owner denied search scope')
                    for aid in members: self.agents[aid].memory.coalition_participation+=int(len(members)>1)
                    initiator=self.agents[members[0]]
                    action=CoalitionSolve(action_type='REQUEST_COALITION_SOLVE',action_id=f'solve-L{level}',agent_id=initiator.agent_id,
                        negotiation_id=component.component_id,base_revision=board.revision,event_ids=tuple(sorted(scope)),target_agents=members,
                        rationale='joint repair of selected owner-authorized events' if len(members)>1 else 'bounded local repair')
                    alternatives=[action]
                    owned=tuple(e for e in component.event_ids if c.course(e).owner_agent_id==initiator.agent_id)
                    if level>=3 and owned:
                        alternatives.append(Blockers(action_type='REQUEST_BLOCKERS',action_id='inspect-blockers',agent_id=initiator.agent_id,
                            negotiation_id=component.component_id,base_revision=board.revision,event_ids=owned,rationale='inspect missing dependencies before solving'))
                    try:
                        old_scope=set(scope)
                        step_key=(board.revision,component.component_id)
                        model_needed=self.strategy.provider is not None and (not self.strategy.gate or len(alternatives)>1)
                        if model_needed and self.strategic_steps[step_key]>=search.max_strategy_steps:
                            from campusflow.providers.response import ProviderFailure
                            raise ProviderFailure('RATE_LIMITED',diagnostic='per-negotiation strategic step budget exhausted')
                        self.strategic_steps[step_key]+=int(model_needed)
                        chosen=self.strategy.choose(initiator,alternatives,{'level':level,'events':sorted(scope),'members':members,
                            'conflicts':len(check.keys),'utility':initiator.utility(board.assignments,board.reference)},deadline)
                        self.emit('ACTION',board.revision,initiator.agent_id,('coordinator',),action=chosen.model_dump())
                        if chosen.action_type=='REQUEST_BLOCKERS':
                            tool=dispatcher.dispatch(chosen);self.stats['tool_calls']+=1
                            self.emit('TOOL_RESULT',board.revision,recipients=(initiator.agent_id,),label=tool['label'],events=chosen.event_ids)
                            # A bounded information step; selected scope remains owner-authorized.
                            self.stats['information_requests']+=1
                            if self.stats['tool_calls']>=search.max_tool_calls: continue
                            expanded=graph.expand(scope,search.max_coalition_size,search.max_mutable_events,search.dependency_depth)
                            if expanded:
                                scope=set(expanded.mutable_events)
                                if not relax: scope-=protected
                                members=tuple(sorted({c.course(e).owner_agent_id for e in scope}))
                                scopes={aid:self.agents[aid].authorize({e for e in scope if c.course(e).owner_agent_id==aid}) for aid in members}
                                action=action.model_copy(update={'event_ids':tuple(sorted(scope)),'target_agents':members})
                                self.emit('COALITION_SCOPE',board.revision,recipients=members,events=sorted(scope),reason='agent requested blocker-driven scope expansion')
                        stage_deadline=min(deadline,time.monotonic()+search.stage_timeout_s)
                        remaining=search.max_solver_calls-len(self.solver_log)
                        def solve_request(_):
                            r=self.solver.solve(c,board.assignments,board.reference,board.revision,scopes,Limits(stage_deadline,cfg.run.seed,cfg.run.workers),
                                min(cfg.run.max_candidates,remaining),protected=protected,priority_policy=relax)
                            return {'label':'solver_verified' if r.transactions else 'inconclusive' if r.status=='UNKNOWN' else 'infeasible_proven' if r.status=='INFEASIBLE' else 'unknown',
                                    'scope_only':True,'result':r}
                        tool=dispatcher.dispatch(action,{'REQUEST_COALITION_SOLVE':solve_request});self.stats['tool_calls']+=1
                    except ProviderError as exc:
                        result.status='PROVIDER_ERROR';result.detail=str(exc);break
                    except ValueError as exc:
                        result.status='PROVIDER_ERROR' if 'strategic' in str(exc) else 'LIMIT_REACHED';result.detail=str(exc);break
                    r=tool['result'];self.solver_log.extend(r.log)
                    unknown|=r.status=='UNKNOWN'
                    self.search_log.append({'revision':board.revision,'component':component.component_id,'level':level,'scope':sorted(scope),'members':members,
                        'protected':sorted(protected),'priority_permission':relax,'recruitment_reasons':reasons,'status':r.status,'cache_hit':r.cache_hit,
                        'next_action':'escalate_inconclusive_component' if r.status=='UNKNOWN' else 'expand_blocker_scope' if r.status=='INFEASIBLE' else 'evaluate_complete_trades'})
                    self.emit('COALITION_SCOPE',board.revision,recipients=members,events=sorted(scope),level=level,reasons=reasons,label=tool['label'])
                    if r.status=='UNKNOWN':
                        self.emit('ESCALATE',board.revision,recipients=members,reason='solver UNKNOWN; try another component without enlarging this timed-out scope')
                        break
                    if r.status=='MODEL_INVALID':
                        result.status='INPUT_ERROR';result.detail='invalid scoped CP-SAT model';break
                    options=sorted(r.transactions,key=lambda tx:(-tx.expected_conflict_reduction,tuple(sum(x[i] for x in tx.per_agent_effects.values()) for i in range(5)),tx.transaction_id))
                    pending_counter=False
                    for tx in options:
                        if time.monotonic()>=deadline:
                            result.status='LIMIT_REACHED';result.detail='deadline before conditional prepare';break
                        patch_key=tuple(p.candidate_id for p in tx.candidates)
                        if patch_key in self.candidate_memory: self.stats['repeated_candidates_skipped']+=1;continue
                        self.candidate_memory.add(patch_key);self.stats['offers']+=1;self.transactions.append(tx)
                        if pending_counter:
                            counter=CounterAction(action_type='COUNTER_PROPOSAL',action_id='counter-'+tx.transaction_id,agent_id=initiator.agent_id,
                                negotiation_id=component.component_id,base_revision=board.revision,transaction_id=tx.transaction_id,
                                candidate_ids=tuple(p.candidate_id for p in tx.candidates),event_ids=tx.affected_event_ids,target_agents=tx.coalition_members,
                                rationale='alternative complete verified trade after previous refusal')
                            self.emit('ACTION',board.revision,initiator.agent_id,tx.required_approvals,action=counter.model_dump())
                            self.stats['counteroffers']+=1
                        for aid in members: self.agents[aid].memory.previous_offers.append(tx.transaction_id)
                        ok,reason=board.prepare_transaction(tx,scopes,protected=protected,priority_policy=relax)
                        self.emit('PREPARE' if ok else 'TRADE_REJECT',board.revision,recipients=tx.required_approvals,transaction=tx.model_dump(),reason=reason)
                        if not ok: self.stats['rejected']+=1;continue
                        dispatcher.register_transaction(tx)
                        trial,_=board.simulate(tx.candidates)
                        consented=True
                        for aid in tx.required_approvals:
                            accept=self.agents[aid].review(tx,trial,check.keys,cfg.run.allow_priority_exception)
                            board.consent_transaction(tx.transaction_id,aid,accept,approve_priority=accept and cfg.run.allow_priority_exception)
                            self.emit('CONSENT' if accept else 'TRADE_REJECT',board.revision,aid,('coordinator',),transaction_id=tx.transaction_id,accepted=accept)
                            consented &=accept
                        if not consented:
                            for a in self.agents.values(): a.memory.commitments.pop(tx.transaction_id,None)
                            pending_counter=True
                            self.stats['rejected']+=1;self.stats['counteroffers_requested']+=1;continue
                        revision=board.revision
                        if time.monotonic()>=deadline:
                            result.status='LIMIT_REACHED';result.detail='deadline before atomic commit';break
                        ok,reason=board.commit_transaction(tx.transaction_id)
                        if ok:
                            self.stats['accepted']+=1;self.stats['conditional_trades']+=int(len(members)>1)
                            self.emit('TRADE_COMMIT',revision,recipients=tx.required_approvals,transaction_id=tx.transaction_id,new_revision=board.revision,
                                conflicts_before=len(check.keys),conflicts_after=len(validate_complete(c,board.assignments).keys),acceptance=search.acceptance)
                            for aid,a in self.agents.items():
                                a.state=tuple(x for x in board.assignments if x.event_id in a.view.event_ids)
                                if tx.transaction_id in a.memory.commitments:
                                    a.memory.commitments.pop(tx.transaction_id);a.memory.concessions+=int(any(c.course(e).owner_agent_id==aid for e in tx.affected_event_ids))
                            for log in self.strategy.log[-1:]:
                                if log['revision']==revision:
                                    log['participated_in_committed_trade']=log['source']=='model_action'
                                    log['influenced_commit']=log['source']=='model_action' and scope!=old_scope
                            progress=True;break
                        for a in self.agents.values(): a.memory.commitments.pop(tx.transaction_id,None)
                        self.stats['rejected']+=1;self.emit('TRADE_REJECT',board.revision,transaction_id=tx.transaction_id,reason=reason)
                    if progress or result.status in ['PROVIDER_ERROR','LIMIT_REACHED','INPUT_ERROR']: break
                if progress or result.status in ['PROVIDER_ERROR','LIMIT_REACHED','INPUT_ERROR']: break
            if result.status in ['PROVIDER_ERROR','LIMIT_REACHED','INPUT_ERROR']: break
            if not progress:
                self.emit('ESCALATE',board.revision,recipients=tuple(self.agents),reason='no admissible joint repair within bounded scopes',dependencies=graph.as_dict())
                result.status='SOLVER_UNKNOWN' if unknown else 'UNRESOLVED';result.detail='bounded neighborhood search exhausted; no global infeasibility proof';break
        else: result.status='LIMIT_REACHED';result.detail='round limit'
        result.final=board.assignments;result.changes=board.changes;result.solver_calls=len(self.solver_log)
        if validate_complete(c,result.final).valid: result.status='COMMITTED'
        return result

    def metrics(self,initial,final):
        old={a.event_id:a for a in initial};moves={aid:0 for aid in self.agents};mandatory={aid:0 for aid in self.agents}
        for a in final:
            if a!=old[a.event_id]:
                aid=self.c.course(a.event_id).owner_agent_id;moves[aid]+=1;mandatory[aid]+=int(self.c.priority(a.event_id)=='P')
        values=list(moves.values());mean=sum(values)/max(1,len(values))
        return {'negotiation':dict(self.stats),'cache':{'placement_hits':self.solver.placements.hits,'placement_misses':self.solver.placements.misses,'result_hits':self.solver.cache_hits},
            'solver_statuses':dict(Counter(x['status'] for x in self.solver_log)),
            'cp_sat_calls':sum(len(x['phases']) for x in self.solver_log),
            'warm_start_attempts':sum(x['hints'] for x in self.solver_log),'solver_runtime_s':sum(x['elapsed_s'] for x in self.solver_log),
            'neighborhood_sizes':[len(x['mutable_events']) for x in self.solver_log],
            'strategy':{'calls':self.strategy.calls,'gated':self.strategy.skipped,'model_actions_committed':sum(x['influenced_commit'] for x in self.strategy.log)},
            'fairness':{'moves_per_agent':moves,'mandatory_moves_per_agent':mandatory,'disruption_variance':sum((x-mean)**2 for x in values)/max(1,len(values)),
                'agents':{aid:{'requests':a.memory.requests,'concessions':a.memory.concessions,'rejected':len(a.memory.rejected),'coalition_participation':a.memory.coalition_participation,
                    'initial_utility':a.utility(initial,initial),'final_utility':a.utility(final,initial)} for aid,a in self.agents.items()}}}
