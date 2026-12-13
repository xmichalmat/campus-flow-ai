from dataclasses import dataclass,field
import time
from campusflow.agents.messages import Envelope
from campusflow.agents.scheduler import SchedulerAgent
from campusflow.coordination.board import Board
from campusflow.coordination.negotiation import components,ranked_combinations
from campusflow.validation.validator import validate_complete
from campusflow.validation.metrics import score
from campusflow.solver.cp_sat import Limits

@dataclass
class RunResult:
    status: str
    initial: tuple
    final: tuple
    messages: list = field(default_factory=list)
    changes: list = field(default_factory=list)
    rounds: int = 0
    detail: str = ''
    solver_calls: int = 0
    combinations_by_round: dict = field(default_factory=dict)

class Orchestrator:
    def __init__(self,campus,run_id='run',provider=None,agent_factory=SchedulerAgent,config=None,output_path=None):
        self.campus=campus
        self.run_id=run_id
        self.config=config
        self.output_path=output_path
        self.agents={a:agent_factory(campus,a,provider) for a in sorted(campus.agents)}
        self.messages=[]
        self.provider=provider

    def send(self,kind,sender,recipients,round,revision,**payload):
        env=Envelope.model_validate(dict(schema_version='1',run_id=self.run_id,
            message_id=f'{self.run_id}:{len(self.messages)+1:06}',correlation_id=f'{self.run_id}:{round}:{revision}',
            sender_id=sender,recipient_ids=tuple(recipients),round=round,base_revision=revision,
            message_type=kind,payload=dict(kind=kind,**payload)))
        self.messages.append(env.model_dump())
        if self.output_path:
            from campusflow.audit import append_jsonl
            append_jsonl(self.output_path/'messages.jsonl',env.model_dump())
        if sender in self.agents:
            self.agents[sender].history.append(env)
            self.agents[sender].history=self.agents[sender].history[-16:]
        for recipient in recipients:
            if recipient in self.agents:
                self.agents[recipient].history.append(env)
                self.agents[recipient].history=self.agents[recipient].history[-16:]
        return env.message_id

    def prepare(self,deadline,seed=42,workers=1,locks=()):
        all_drafts=[]
        states=[]
        for aid,agent in self.agents.items():
            r=agent.initial(Limits(min(deadline,time.monotonic()+8),seed,workers),
                            tuple(a for a in locks if a.event_id in agent.view.event_ids))
            states.append(r.status)
            if r.status not in ['FEASIBLE','OPTIMAL'] or not r.assignments: return (),states
            all_drafts.extend(r.assignments)
        # Publication occurs only once all five complete drafts exist.
        for aid,agent in self.agents.items():
            self.send('PUBLISH_DRAFT',aid,tuple(self.agents),0,0,
                      assignments=tuple(a for a in all_drafts if a.event_id in agent.view.event_ids))
        return tuple(sorted(all_drafts,key=lambda a:a.event_id)),states

    def run(self,initial,deadline,seed=42,max_rounds=20,k=3,max_combinations=12,
            allow_priority_exception=False,workers=1):
        c=self.campus
        board=Board(c,initial,self.output_path/'snapshot.json' if self.output_path else None)
        result=RunResult('UNRESOLVED',initial,initial,self.messages)
        for aid,agent in self.agents.items():
            agent.state=tuple(a for a in initial if a.event_id in agent.view.event_ids)
            agent.initial_reference=agent.state
            agent.read_only=tuple(a for a in initial if aid in c.subscribers(a.event_id) and a.event_id not in agent.view.event_ids)
        seen=set()
        for round in range(1,max_rounds+1):
            if self.provider and hasattr(self.provider,'begin_round'): self.provider.begin_round(round)
            result.rounds=round-1
            check=validate_complete(c,board.assignments)
            if check.valid:
                result.status='COMMITTED'; break
            if not check.complete:
                result.detail='incomplete initial draft'; break
            if time.monotonic()>=deadline:
                result.status='LIMIT_REACHED'; result.detail='wall-clock deadline'; break
            state=tuple(board.assignments)
            if state in seen: result.detail='cycle/no progress'; break
            seen.add(state)
            rank={'P':0,'PV':1,'V':2}
            comps=sorted(components(check.conflicts),key=lambda es:(min(rank[c.priority(e)] for e in es),min(es)))
            progress=False
            combinations_left=max_combinations
            for component in comps:
                if time.monotonic()>=deadline: break
                self.send('CONFLICT_NOTICE','coordinator',tuple(self.agents),round,board.revision,
                          conflict_ids=tuple(str(v.key) for v in check.conflicts if set(v.event_ids)&component),
                          event_ids=tuple(sorted(component)))
                # Protect higher priorities, then try focused, wider and coordinated release.
                low=max(rank[c.priority(e)] for e in component)
                mutable={e for e in component if rank[c.priority(e)]==low}
                locked={e for e in c.events if rank[c.priority(e)]<low}
                stages=[(False,False),(True,False),(True,True)]
                if allow_priority_exception: stages.append(('exception',True))
                for wide,coordinated in stages:
                    if time.monotonic()>=deadline or combinations_left<=0: break
                    if wide=='exception':
                        self.send('ESCALATE','coordinator',tuple(self.agents),round,board.revision,
                                  event_ids=tuple(sorted(component)),reason='preapproved priority exception')
                        mutable=set(component); locked=set()
                    owners=sorted({c.course(e).owner_agent_id for e in mutable},
                                  key=lambda aid:(-max(rank[c.priority(e)] for e in mutable if c.course(e).owner_agent_id==aid),aid))
                    released=set(mutable) if coordinated else set()
                    options={}
                    for aid in owners:
                        agent=self.agents[aid]
                        scope=(set(agent.view.event_ids)-locked) if wide else (mutable&set(agent.view.event_ids))
                        self.send('REQUEST_OPTIONS','coordinator',(aid,),round,board.revision,
                                  event_ids=tuple(sorted(scope)),locked_event_ids=tuple(sorted(set(agent.view.event_ids)-scope)),
                                  released_event_ids=tuple(sorted(released)),reason='wider local repair' if wide else 'focused lower-priority repair')
                        candidates=agent.options(current=board.assignments,reference=board.reference,revision=board.revision,
                                                 mutable=scope,released=released,deadline=deadline,k=k,seed=seed,workers=workers)
                        if candidates and self.provider:
                            from campusflow.providers.base import ProviderError
                            try:
                                candidates=self.provider.rank(agent,candidates,board.revision,deadline)
                            except ProviderError as exc:
                                result.status='PROVIDER_ERROR';result.detail=str(exc)
                                result.final=board.assignments;result.changes=board.changes
                                result.rounds=round
                                result.solver_calls=sum(a.solver_calls for a in self.agents.values())
                                return result
                        candidates=tuple(o.model_copy(update={'conflict_ids':tuple(str(v.key) for v in check.conflicts if set(v.event_ids)&component)}) for o in candidates)
                        options[aid]=candidates
                        for candidate in candidates:
                            self.send('PROPOSE',aid,('coordinator',),round,board.revision,candidate=candidate)
                    evaluated=[]
                    for combo in ranked_combinations(options,combinations_left):
                        if time.monotonic()>=deadline: break
                        combinations_left-=1
                        result.combinations_by_round[round]=result.combinations_by_round.get(round,0)+1
                        trial,reason=board.simulate(combo,released=released,locked=locked)
                        ids=tuple(o.candidate_id for o in combo)
                        if trial is None:
                            self.send('REJECT','coordinator',tuple(o.owner_agent_id for o in combo),round,board.revision,
                                      candidate_ids=ids,reason=reason); continue
                        affected={o.owner_agent_id for o in combo}
                        for o in combo:
                            for ch in o.changes: affected.update(c.subscribers(ch.new_assignment.event_id))
                        consents=set()
                        for aid in sorted(affected):
                            if self.agents[aid].consent(trial,check.keys):
                                consents.add(aid)
                                self.send('ACCEPT',aid,('coordinator',),round,board.revision,candidate_ids=ids)
                            else:
                                self.send('REJECT',aid,('coordinator',),round,board.revision,candidate_ids=ids,reason='subscriber conflict')
                        if consents!=affected: continue
                        evaluated.append((score(c,trial,board.reference),ids,combo,consents))
                    if evaluated and time.monotonic()<deadline:
                        _,ids,combo,consents=min(evaluated,key=lambda x:(x[0],x[1]))
                        revision=board.revision
                        commit_id=f'{self.run_id}:transaction:{round}:{revision}'
                        success,reason=board.commit(commit_id,combo,consents,released,locked)
                        if success:
                            for aid,agent in self.agents.items():
                                agent.state=tuple(a for a in board.assignments if a.event_id in agent.view.event_ids)
                                agent.read_only=tuple(a for a in board.assignments if aid in c.subscribers(a.event_id) and a.event_id not in agent.view.event_ids)
                            self.send('COMMIT','coordinator',tuple(self.agents),round,revision,
                                      candidate_ids=ids,new_revision=board.revision)
                            progress=True;break
                        self.send('STALE','coordinator',tuple(self.agents),round,revision,
                                  candidate_ids=ids,current_revision=board.revision)
                if progress: break
            result.rounds=round
            if not progress:
                self.send('ESCALATE','coordinator',tuple(self.agents),round,board.revision,
                          event_ids=tuple(sorted(set().union(*comps))),reason='no monotone local/combined repair; higher priorities require approval')
                result.status='LIMIT_REACHED' if time.monotonic()>=deadline else 'UNRESOLVED'
                result.detail='no progress within locks/limits'; break
        else: result.status='LIMIT_REACHED';result.detail='round limit'
        result.final=board.assignments
        result.changes=board.changes
        if validate_complete(c,result.final).valid: result.status='COMMITTED'
        result.solver_calls=sum(a.solver_calls for a in self.agents.values())
        return result
