import time
from campusflow.agents.messages import Candidate, Change, candidate_id
from campusflow.solver.cp_sat import solve, Limits
from campusflow.validation.metrics import score


def generate_options(view,current,reference,revision,mutable,released,deadline,k=3,seed=42,workers=1,on_solve=None,on_result=None):
    own=set(view.event_ids)
    mutable=set(mutable)&own
    external=tuple(a for a in current if a.event_id not in own and a.event_id not in released)
    locks=tuple(a for a in current if a.event_id in own-mutable)
    previous=[]
    result=[]
    for _ in range(k):
        if time.monotonic()>=deadline: break
        if on_solve: on_solve()
        start=time.monotonic()
        r=solve(view,external,locks,reference,Limits(min(deadline,time.monotonic()+4),seed,workers),previous)
        if on_result: on_result(r,time.monotonic()-start)
        if r.status not in ['FEASIBLE','OPTIMAL'] or not r.assignments: break
        previous.append(r.assignments)
        old={a.event_id:a for a in current}
        changes=tuple(Change(old_assignment=old[a.event_id],new_assignment=a) for a in r.assignments
                      if a!=old[a.event_id] or a.event_id in released)
        if not changes: continue
        cid=candidate_id(view.agent_id,revision,changes)
        result.append(Candidate(candidate_id=cid,owner_agent_id=view.agent_id,base_revision=revision,
                                changes=changes,conflict_ids=(),local_score=score(view.campus,r.assignments,reference)))
    return tuple(result)
