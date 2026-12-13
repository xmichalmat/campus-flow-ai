import hashlib
import json
from typing import Annotated, Literal, Union
from pydantic import Field, model_validator
from campusflow.domain.models import StrictModel, Assignment

class Change(StrictModel):
    old_assignment: Assignment
    new_assignment: Assignment

    @model_validator(mode='after')
    def same_event(self):
        if self.old_assignment.event_id!=self.new_assignment.event_id:
            raise ValueError('patch changes event identity')
        return self

class Candidate(StrictModel):
    candidate_id: str
    owner_agent_id: str
    base_revision: int
    changes: tuple[Change,...]
    conflict_ids: tuple[str,...]
    local_score: tuple[int,...]


def candidate_id(owner,revision,changes):
    body=dict(owner=owner,revision=revision,changes=[x.model_dump() for x in sorted(changes,key=lambda x:x.new_assignment.event_id)])
    return 'candidate-'+hashlib.sha256(json.dumps(body,sort_keys=True,separators=(',',':')).encode()).hexdigest()[:20]

class Publish(StrictModel):
    kind: Literal['PUBLISH_DRAFT']
    assignments: tuple[Assignment,...]
class Notice(StrictModel):
    kind: Literal['CONFLICT_NOTICE']
    conflict_ids: tuple[str,...]
    event_ids: tuple[str,...]
class Request(StrictModel):
    kind: Literal['REQUEST_OPTIONS']
    event_ids: tuple[str,...]
    locked_event_ids: tuple[str,...]
    released_event_ids: tuple[str,...]
    reason: str
class Propose(StrictModel):
    kind: Literal['PROPOSE']
    candidate: Candidate
class Accept(StrictModel):
    kind: Literal['ACCEPT']
    candidate_ids: tuple[str,...]
class Reject(StrictModel):
    kind: Literal['REJECT']
    candidate_ids: tuple[str,...]
    reason: str
class Commit(StrictModel):
    kind: Literal['COMMIT']
    candidate_ids: tuple[str,...]
    new_revision: int
class Stale(StrictModel):
    kind: Literal['STALE']
    candidate_ids: tuple[str,...]
    current_revision: int
class Escalate(StrictModel):
    kind: Literal['ESCALATE']
    event_ids: tuple[str,...]
    reason: str

Payload=Annotated[Union[Publish,Notice,Request,Propose,Accept,Reject,Commit,Stale,Escalate],Field(discriminator='kind')]
class Envelope(StrictModel):
    schema_version: Literal['1']
    run_id: str
    message_id: str
    correlation_id: str
    sender_id: str
    recipient_ids: tuple[str,...]
    round: int
    base_revision: int
    message_type: Literal['PUBLISH_DRAFT','CONFLICT_NOTICE','REQUEST_OPTIONS','PROPOSE','ACCEPT','REJECT','COMMIT','STALE','ESCALATE']
    payload: Payload

    @model_validator(mode='after')
    def matching_type(self):
        if self.message_type!=self.payload.kind: raise ValueError('payload/envelope mismatch')
        return self
