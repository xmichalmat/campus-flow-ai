"""Conservative inference reservations shared between runs and actors."""
from collections import Counter
from dataclasses import dataclass
from threading import Lock
import json

from campusflow.audit import atomic_json


@dataclass(frozen=True)
class Caps:
    run: int = 12
    actor: int = 8
    negotiation: int = 12
    model: int = 12
    arbitration: int = 3
    reserved_late: int = 3
    input_units: int = 320_000
    output_tokens: int = 6144
    queue_seconds: float = 2.
    request_seconds: float = 16.

    def __post_init__(self):
        if (min(self.run,self.actor,self.negotiation,self.model,self.arbitration,self.input_units,self.output_tokens)<0
            or not 0<=self.reserved_late<=self.run or min(self.queue_seconds,self.request_seconds)<=0):
            raise ValueError('invalid inference budget')


class Session:
    def __init__(self, requests, inputs, outputs, *, journal=None):
        self.limits=(requests,inputs,outputs)
        self.used=[0,0,0]
        self.lock=Lock()
        self.journal=journal
        if journal is not None and journal.exists():
            saved=json.loads(journal.read_bytes())
            if tuple(saved['limits'])!=self.limits:
                raise ValueError('session budget cannot be reset or reconfigured')
            self.used=list(saved['used'])

    def persist(self):
        if self.journal is not None:
            atomic_json(self.journal,{'limits':self.limits,'used':self.used})


class Budget:
    def __init__(self,caps,session):
        self.caps=caps
        self.session=session
        self.actors=Counter()
        self.models=Counter()
        self.negotiations=Counter()
        self.used=[0,0,0]
        self.arbitration=0

    def reserve(self,actor,model,negotiation,stage,inputs,outputs):
        c=self.caps
        if min(inputs,outputs)<0:
            raise ValueError('negative reservation')
        with self.session.lock:
            request=(1,inputs,outputs)
            if (self.actors[actor]>=c.actor or self.models[model]>=c.model
                or self.negotiations[negotiation]>=c.negotiation
                or stage=='arbitration' and self.arbitration>=c.arbitration):
                return 'INFERENCE_LIMIT'
            if stage=='inspection' and self.used[0]>=c.run-c.reserved_late:
                return 'RESERVED_FOR_LATER'
            if any(u+r>n for u,r,n in zip(self.used,request,(c.run,c.input_units,c.output_tokens))):
                return 'INFERENCE_LIMIT'
            if any(u+r>n for u,r,n in zip(self.session.used,request,self.session.limits)):
                return 'SESSION_LIMIT'
            for i,n in enumerate(request):
                self.used[i]+=n
                self.session.used[i]+=n
            self.session.persist()
            self.arbitration+=int(stage=='arbitration')
            self.actors[actor]+=1
            self.models[model]+=1
            self.negotiations[negotiation]+=1
            return None
