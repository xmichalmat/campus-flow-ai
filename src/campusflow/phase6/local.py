"""Bounded local policy using the established Phase 5 renderer and portable transport."""
from collections import Counter, defaultdict
from dataclasses import replace
from threading import BoundedSemaphore, Lock
import json
import time

from llm_http_templates import HTTPClient
from campusflow.phase4.protocol import select_action
from campusflow.phase5.routing import LOCAL, render

SYSTEM=('You are one negotiating agent. Choose an authorized next action by its ID. '
        'Explore blockers or request repair when useful. Favor scope permission, progress and consenting '
        'to affordable offers; prefer repairs with lower own cost. Return only the action_id JSON.')
SERIAL=BoundedSemaphore(1)


class MeasuredClient(HTTPClient):
    async def _http(self, request):
        response=await super()._http(request)
        self.timing={}
        if response.is_success and len(response.content)<1_000_000:
            try:
                payload=response.json()
                for key in ('load_duration','prompt_eval_duration','eval_duration','total_duration'):
                    value=payload.get(key)
                    if type(value) is int and value>=0:
                        self.timing[key+'_s']=value/1e9
            except (ValueError,AttributeError):
                pass
        return response


class SessionBudget:
    def __init__(self, total=72):
        self.remaining=total
        self.lock=Lock()

    def reserve(self):
        with self.lock:
            if self.remaining<=0:
                return False
            self.remaining-=1
            return True


class LocalRouter:
    def __init__(self,models,installed,session,*,limit=3,transport=None):
        self.models=dict(models)
        self.installed=frozenset(installed)&LOCAL
        self.session=session
        self.limit=limit
        self.transport=transport
        self.history=defaultdict(list)
        self.calls=[]
        self.turns=Counter()
        self.lock=Lock()

    def manifest(self):
        return {a:{'provider':'ollama','model':m} for a,m in self.models.items()}

    def choose(self,agent,action_id,context,deadline):
        model=self.models[agent]
        if model not in self.installed:
            return None,'MODEL_UNAVAILABLE'
        queued=time.monotonic()
        remaining=deadline-queued
        if remaining<=0 or not SERIAL.acquire(timeout=remaining):
            return None,'QUEUE_TIMEOUT'
        try:
            start=time.monotonic()
            if deadline-start<=0:
                return None,'DEADLINE'
            with self.lock:
                if len(self.calls)>=self.limit or self.turns[agent]>=2 or not self.session.reserve():
                    return None,'INFERENCE_LIMIT'
                self.turns[agent]+=1
            choices=[x['action_id'] for x in context['actions']]
            messages=[{'role':'system','content':SYSTEM},
                      {'role':'user','content':json.dumps(context,separators=(',',':'))}]
            from campusflow.phase5.routing import Model
            renderer,request=render(Model('ollama',model),messages,choices,min(16.,deadline-start),{})
            caps={**request.body['options'],'num_predict':80,'num_ctx':2048}
            request=replace(request,body={**request.body,'options':caps})
            client=MeasuredClient({'free_tier_only':True,'max_cost_usd':0,'allow_local':True},
                                  renderer=renderer,env={},transport=self.transport)
            response=client.call(request)
            vote=None
            error=response.error_category
            if not error and response.actual_model!=model:
                error='MODEL_ID_MISMATCH'
            if not error:
                try:
                    vote=select_action(response.final_text or '',choices)
                except ValueError:
                    error='INVALID_ACTION'
            row={'agent_id':agent,'action_id':action_id,'provider':'ollama','model':model,'actual_model':response.actual_model,
                 'http_status':response.http_status,'error':error,'vote':vote,'revision':context['revision'],
                 'input_tokens':response.input_tokens,'output_tokens':response.output_tokens,
                 'wall_s':time.monotonic()-start,'queue_s':start-queued,'temperature':0.01,
                 'load_policy':'keep_alive=0','transport':'mock' if self.transport else 'live',
                 'provider_reported_cost_usd':response.reported_cost_usd,**getattr(client,'timing',{})}
            self.calls.append(row)
            self.history[agent].append({'action_id':action_id,'vote':vote,'error':error})
            return vote,error
        finally:
            SERIAL.release()


class LocalPolicy:
    def __init__(self,router,*,gate=True):
        self.router=router
        self.gate=gate

    def decide(self,observation,memory,menu,deadline):
        agent=observation['agent']
        vote,error=self.router.choose(agent,menu[0].action_id, {**observation,'memory':memory},deadline)
        if error:
            source='BUDGET_FALLBACK' if error=='INFERENCE_LIMIT' else 'PROVIDER_FALLBACK'
            return menu[0].action_id,source,error
        return vote,'MOCK' if self.router.transport else 'LLM',None
