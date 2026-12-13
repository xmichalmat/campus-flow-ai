"""Untrusted structured requests. Identity and revision are bound by the runtime."""
from typing import Annotated, Literal
from pydantic import Field, StringConstraints, TypeAdapter, model_validator
from campusflow.domain.models import Slot, StrictModel

ID=Annotated[str,StringConstraints(pattern=r'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,95}$')]


class Terms(StrictModel):
    avoid_slots: tuple[Slot,...] = Field(default=(),max_length=8)
    protect_events: tuple[ID,...] = Field(default=(),max_length=12)
    required_room: ID | None = None
    max_mandatory_moves: int | None = Field(default=None,ge=0,le=28)

    @model_validator(mode='after')
    def require_unique(self):
        if len(set(self.protect_events))!=len(self.protect_events) or len(
                {(s.day,s.period) for s in self.avoid_slots})!=len(self.avoid_slots):
            raise ValueError('duplicate restriction')
        return self


class Request(StrictModel):
    rationale: str = Field(default='',max_length=180)


class Search(Request):
    kind: Literal['REQUEST_LOCAL_OPTIONS','REQUEST_COALITION_SOLVE','REQUEST_ALTERNATIVES','REQUEST_BLOCKERS']
    events: tuple[ID,...] = Field(min_length=1,max_length=28)
    constraints: Terms = Field(default_factory=Terms)
    objective: Literal['MIN_DISRUPTION','FEASIBILITY'] = 'MIN_DISRUPTION'
    exclude_offers: tuple[ID,...] = Field(default=(),max_length=8)

    @model_validator(mode='after')
    def check_restrictions(self):
        if len(set(self.events))!=len(self.events) or len(set(self.exclude_offers))!=len(self.exclude_offers):
            raise ValueError('duplicate identifier')
        if not set(self.constraints.protect_events)<=set(self.events):
            raise ValueError('protected event outside request')
        if self.kind=='REQUEST_BLOCKERS' and (self.constraints!=Terms() or self.exclude_offers
                                              or self.objective!='MIN_DISRUPTION'):
            raise ValueError('inspection takes event IDs only')
        return self


class PeerRequest(Request):
    kind: Literal['REQUEST_PEER_INFO','INVITE_COALITION','REPLY_INFO','AUTHORIZE_SCOPE','DECLINE_SCOPE']
    target: ID
    events: tuple[ID,...] = Field(min_length=1,max_length=28)
    reply_to: ID | None = None


class Vote(Request):
    kind: Literal['PROPOSE','COUNTER_PROPOSE','ACCEPT','REJECT','EVALUATE_OFFER']
    offer: ID
    approve_priority: bool = False


class Dispute(Request):
    kind: Literal['REQUEST_ARBITRATION']
    events: tuple[ID,...] = Field(min_length=1,max_length=2)


Action=TypeAdapter(Annotated[Search|PeerRequest|Vote|Dispute,Field(discriminator='kind')])
