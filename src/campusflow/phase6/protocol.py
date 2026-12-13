"""Revision-bound typed intents and addressed in-process mailboxes."""
from collections import deque
from dataclasses import dataclass
from typing import Annotated, Literal

from pydantic import Field, TypeAdapter
from campusflow.domain.models import StrictModel


class Intent(StrictModel):
    actor: str
    revision: int = Field(ge=0)
    action_id: str


class Scope(Intent):
    kind: Literal['REQUEST_LOCAL_OPTIONS','REQUEST_COALITION_SOLVE','REQUEST_ALTERNATIVES','REQUEST_BLOCKERS']
    events: tuple[str,...]


class Peer(Intent):
    kind: Literal['REQUEST_PEER_INFO','INVITE_COALITION','REPLY_INFO','AUTHORIZE_SCOPE','DECLINE_SCOPE']
    target: str
    events: tuple[str,...]
    reply_to: str | None = None


class Decision(Intent):
    kind: Literal['PROPOSE','COUNTER_PROPOSE','ACCEPT','REJECT','EVALUATE_OFFER']
    offer: str


class Control(Intent):
    kind: Literal['INSPECT_CONFLICT','GET_OWNED_EVENTS','ESCALATE','WAIT','STOP']


Action = TypeAdapter(Annotated[Scope|Peer|Decision|Control,Field(discriminator='kind')])


@dataclass(frozen=True)
class Envelope:
    message_id: str
    sender: str
    recipient: str
    kind: str
    revision: int
    parent_action_id: str
    correlation_id: str
    events: tuple[str,...] = ()
    offer: str | None = None
    mandatory: bool = False


class MessageBus:
    def __init__(self, agents):
        self.inboxes={a:deque() for a in agents}
        self.seen=set()
        self.log=[]

    def send(self, message):
        if (message.recipient not in self.inboxes or message.sender not in self.inboxes
                or message.message_id in self.seen):
            return False
        self.seen.add(message.message_id)
        self.inboxes[message.recipient].append(message)
        self.log.append(message)
        return True

    def deliver(self, agent, revision):
        inbox=self.inboxes[agent]
        while inbox:
            message=inbox.popleft()
            if message.revision==revision:
                return message
        return None
