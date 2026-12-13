"""Immutable, content-addressed conditional agreements (protocol v2)."""
import hashlib,json
from typing import Literal
from pydantic import Field
from campusflow.domain.models import StrictModel
from campusflow.agents.messages import Candidate,Change,candidate_id
from campusflow.validation.validator import validate_complete
from campusflow.validation.metrics import score
from .dependencies import state_hash,campus_hash


class CoalitionTransaction(StrictModel):
    transaction_id:str
    base_revision:int=Field(ge=0)
    coalition_members:tuple[str,...]
    affected_event_ids:tuple[str,...]
    candidates:tuple[Candidate,...]
    per_agent_effects:dict[str,tuple[int,...]]
    required_approvals:tuple[str,...]
    expected_conflict_reduction:int
    priority_exception_events:tuple[str,...]
    preconditions:dict[str,str]
    status:Literal['PROPOSED']='PROPOSED'
    solver_provenance:dict


def transaction_id(data):
    return 'trade-'+hashlib.sha256(json.dumps(data,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:24]


def build_transaction(c,current,reference,revision,assignments,members,provenance,priority_exceptions=()):
    old={a.event_id:a for a in current};updated={**old,**{a.event_id:a for a in assignments}}
    patches=[];affected=[];approvals=set(members);effects={}
    for aid in sorted(members):
        changes=tuple(Change(old_assignment=old[e],new_assignment=updated[e]) for e in sorted(updated)
                      if c.course(e).owner_agent_id==aid and updated[e]!=old[e])
        if changes:
            patches.append(Candidate(candidate_id=candidate_id(aid,revision,changes),owner_agent_id=aid,base_revision=revision,
                changes=changes,conflict_ids=(),local_score=score(c,tuple(updated[e] for e in c.owned(aid)),reference)))
            for ch in changes:
                affected.append(ch.new_assignment.event_id);approvals.update(c.subscribers(ch.new_assignment.event_id))
        effects[aid]=score(c,tuple(updated[e] for e in c.owned(aid)),reference)
    reduction=len(validate_complete(c,current).conflicts)-len(validate_complete(c,tuple(updated.values())).conflicts)
    data=dict(base_revision=revision,coalition_members=tuple(sorted(members)),affected_event_ids=tuple(sorted(affected)),
        candidates=tuple(patches),per_agent_effects=effects,required_approvals=tuple(sorted(approvals)),
        expected_conflict_reduction=reduction,priority_exception_events=tuple(sorted(set(priority_exceptions)&set(affected))),
        preconditions={'state_sha256':state_hash(current),'hard_constraints_sha256':campus_hash(c)},status='PROPOSED',solver_provenance=provenance)
    serial={**data,'candidates':[x.model_dump() for x in patches]}
    return CoalitionTransaction(transaction_id=transaction_id(serial),**data)


def valid_transaction_hash(tx):
    data=tx.model_dump();tid=data.pop('transaction_id')
    return tid==transaction_id(data)
