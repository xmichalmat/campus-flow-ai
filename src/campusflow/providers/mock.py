import json
import time
from .base import Usage

class MockProvider:
    """Offline test provider. Script entries can be JSON text or exceptions."""
    def __init__(self,script=(),reverse=False):
        self.script=list(script);self.reverse=reverse;self.contexts=[]

    def rank_candidates(self,context,schema,deadline):
        self.contexts.append(context)
        if time.monotonic()>=deadline: raise TimeoutError()
        if self.script:
            item=self.script.pop(0)
            if isinstance(item,Exception): raise item
            return item,Usage(10,10)
        ids=[x['candidate_id'] for x in context['candidates']]
        if self.reverse: ids.reverse()
        return json.dumps(dict(schema_version='1',base_revision=context['base_revision'],
                               ranked_candidate_ids=ids,reason='Deterministic offline mock ranking.')),Usage(10,10)
