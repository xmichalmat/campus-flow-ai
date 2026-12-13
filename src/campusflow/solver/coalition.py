"""Owner-authorized bounded joint repair. Never constructs ProblemView.central."""
from dataclasses import dataclass
import time
from campusflow.domain.views import ProblemView
from campusflow.coordination.dependencies import PlacementCache,campus_hash,state_hash
from campusflow.coordination.transactions import build_transaction
from .cp_sat import solve,Limits


@dataclass(frozen=True)
class CoalitionResult:
    status:str
    transactions:tuple=()
    log:tuple=()
    cache_hit:bool=False


class CoalitionSolver:
    def __init__(self,cache=True,hints=True,max_agents=3,max_events=16):
        self.placements=PlacementCache(cache);self.cache=cache;self.hints=hints
        self.max_agents=max_agents;self.max_events=max_events;self.results={};self.cache_hits=0

    def solve(self,c,current,reference,revision,authorized_scopes,limits,k=1,protected=(),priority_policy=False):
        members=tuple(sorted(authorized_scopes));mutable=set().union(*map(set,authorized_scopes.values())) if members else set()
        if not mutable or len(members)>self.max_agents or len(mutable)>self.max_events: return CoalitionResult('SCOPE_LIMIT')
        if any(aid not in c.agents or any(e not in c.events or c.course(e).owner_agent_id!=aid for e in es) for aid,es in authorized_scopes.items()): return CoalitionResult('MODEL_INVALID')
        if mutable&set(protected) and not priority_policy: return CoalitionResult('PERMISSION_DENIED')
        version=campus_hash(c);signature=(version,state_hash(current),state_hash(reference),revision,members,tuple(sorted(mutable)),limits.seed,limits.workers,k,tuple(sorted(protected)),priority_policy,self.hints)
        if self.cache and signature in self.results:
            self.cache_hits+=1;r=self.results[signature];return CoalitionResult(r.status,r.transactions,(),True)
        catalog={e:self.placements.get(c,e,version) for e in sorted(mutable)}
        fixed=tuple(a for a in current if a.event_id not in mutable)
        previous=[];transactions=[];logs=[];status='UNKNOWN'
        for i in range(k):
            if time.monotonic()>=limits.deadline: break
            start=time.monotonic()
            result=solve(ProblemView(c,tuple(sorted(mutable)),None),fixed,reference=reference,limits=limits,
                forbidden=previous,placement_catalog=catalog,hints=current if self.hints else ())
            status=result.status
            provenance={'status':status,'lex_optimal':result.lex_optimal,'phases':list(result.phases),
                'mutable_events':sorted(mutable),'members':members,'external_fixed_count':len(fixed),'hints':self.hints,
                'seed':limits.seed,'workers':limits.workers,'elapsed_s':time.monotonic()-start,'alternative':i}
            logs.append(provenance)
            if status=='INFEASIBLE' and previous: provenance['detail']='no additional distinct assignment under no-good constraints'
            if status not in ['FEASIBLE','OPTIMAL'] or not result.assignments: break
            previous.append(result.assignments)
            tx=build_transaction(c,current,reference,revision,result.assignments,members,provenance,mutable&set(protected))
            if tx.candidates and tx.transaction_id not in {x.transaction_id for x in transactions}: transactions.append(tx)
        overall=transactions[0].solver_provenance['status'] if transactions else status
        out=CoalitionResult(overall,tuple(transactions),tuple(logs))
        if self.cache and transactions: self.results[signature]=out
        return out
