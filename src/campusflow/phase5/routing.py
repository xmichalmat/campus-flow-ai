"""Per-agent validated decisions through the existing portable HTTP client."""
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
import json
from pathlib import Path
from threading import BoundedSemaphore, Event, Lock
import time

from llm_http_templates import HTTPClient, Renderer
from llm_http_templates.security import TemplateError

from campusflow.phase4.protocol import select_action
from campusflow.security import read_dotenv

from .cloud import MODELS

REGISTRY = Path('experimental/phase5/config/model-registry.example.json')
LOCAL = {'qwen3.5:9b','deepseek-r1:8b','qwen3.5:4b'}
SYSTEM = ('Choose one candidate for your organization. Prefer lower concession and soft cost, '
          'honor the ceiling, and use only the listed candidate IDs. Return just {"action_id":"offer-N"}. '
          'The action is a proposal. All required parties independently consent before commit.')
QUEUES = {'local':BoundedSemaphore(4),'cloud':BoundedSemaphore(4)}
ACTIVE = {'local':BoundedSemaphore(1),'cloud':BoundedSemaphore(2)}
VERSION = 'campusflow-phase5-strategy/1'


@dataclass(frozen=True)
class Model:
    provider: str
    name: str


def assignment(agent_ids, profile, rotation=0):
    records=json.loads(REGISTRY.read_bytes())['models']
    registry={m['name']:Model(m['provider'],m['model_id']) for m in records}
    names={
        'B3-Qwen':('local_qwen9',),
        'B3-DeepSeek':('local_deepseek',),
        'B3-MultiLocal':('local_qwen9','local_deepseek'),
        'B3-MultiCloud':('local_qwen9','groq_gptoss','cloudflare_llama','openrouter_nemotron','local_deepseek'),
    }[profile]
    return {a:registry[names[(i+rotation)%len(names)]] for i,a in enumerate(sorted(agent_ids))}


def render(model, messages, choices, timeout, env, grant=None):
    renderer=Renderer()
    values={'MODEL':model.name,'MAX_TOKENS_JSON':384,'TEMPERATURE_JSON':0.01,
            'MESSAGES_JSON':messages,'TIMEOUT_S':timeout}
    if model.provider=='ollama':
        if model.name not in LOCAL:
            raise TemplateError('local model not allowlisted')
        renderer.models['ollama']=sorted(LOCAL)
        renderer.registry['ollama']['allowed_body_fields'].append('keep_alive')
        values.update(BASE_URL='http://127.0.0.1:11434',CONTEXT_SIZE_JSON=4096,THINKING_JSON=False,
                      FORMAT_JSON={'type':'object','properties':{'action_id':{'type':'string','enum':choices}},
                                   'required':['action_id'],'additionalProperties':False})
        req=renderer.render('ollama',values,env={})
        return renderer,replace(req,body={**req.body,'keep_alive':0})
    if MODELS.get(model.provider)!=model.name or grant is None or not grant.allows(model.provider,model.name):
        raise TemplateError('account or exact model unverified')
    # Refresh the in-memory copy only after the current provider/account review.
    renderer.registry[model.provider]['review_by']=grant.confirmed_on
    renderer.models[model.provider]=[model.name]
    if model.provider=='groq':
        values['REASONING_EFFORT']='low'
    if model.provider=='openrouter':
        values['REASONING_ENABLED_JSON']=False
    req=renderer.render(model.provider,values,env=env)
    if model.provider=='openrouter':
        registry=renderer.registry['openrouter']['allowed_body_fields']
        if 'provider' not in registry:
            registry.append('provider')
        req=replace(req,body={**req.body,'provider':{'allow_fallbacks':False,'max_price':{'prompt':0,'completion':0}}})
    return renderer,req


class AgentModelRouter:
    def __init__(self, models, installed, *, experiment, grants=None, ledger=None, transport=None,
                 timeout=16.0, dotenv=Path('.env')):
        self.models = dict(models)
        self.installed = frozenset(installed)
        self.grants = grants or {}
        self.ledger = ledger
        self.experiment = experiment
        self.transport = transport
        self.timeout = min(timeout,16.)
        self.dotenv = dotenv
        self.cancelled = Event()
        self.lock = Lock()
        self.calls = []
        self.turns = Counter()
        self.history = defaultdict(list)

    def manifest(self):
        return {a:{'provider':m.provider,'model':m.name} for a,m in sorted(self.models.items())}

    def cancel(self):
        self.cancelled.set()

    def _acquire(self, gate, deadline):
        while not self.cancelled.is_set() and (remaining:=deadline-time.monotonic())>0:
            if gate.acquire(timeout=min(0.05,remaining)):
                return True
        return False

    def choose(self, aid, action_id, context, deadline):
        model = self.models[aid]
        grant = self.grants.get(model.provider)
        local = model.provider=='ollama'
        family = 'local' if local else 'cloud'
        with self.lock:
            if self.turns[aid]>=2:
                return None,'AGENT_BUDGET'
            self.turns[aid]+=1
        if local and model.name not in self.installed:
            return None,'MODEL_NOT_INSTALLED'
        if not local and (not self.ledger or not grant or not grant.allows(model.provider,model.name)):
            return None,'FREE_TIER_UNVERIFIED'
        if not QUEUES[family].acquire(blocking=False):
            return None,'QUEUE_FULL'
        queued=time.monotonic()
        try:
            if not self._acquire(ACTIVE[family],deadline):
                return None,'CANCELLED' if self.cancelled.is_set() else 'TIMEOUT'
            try:
                if self.cancelled.is_set() or (remaining:=deadline-time.monotonic())<=0:
                    return None,'CANCELLED'
                env={}
                auth={'free_tier_only':True,'max_cost_usd':0,'allow_local':local}
                if not local:
                    try:
                        env=read_dotenv(self.dotenv)
                    except (OSError,ValueError):
                        return None,'CREDENTIAL_STORE_UNAVAILABLE'
                    auth.update(confirmed_on=grant.confirmed_on,accounts={model.provider:grant.plan})
                messages=[{'role':'system','content':SYSTEM},
                          {'role':'user','content':json.dumps(context,separators=(',',':'))}]
                choices=[a['action_id'] for a in context['actions']]
                try:
                    renderer,req=render(model,messages,choices,min(self.timeout,remaining),env,grant)
                except TemplateError:
                    return None,'REQUEST_POLICY'
                if not local and not self.ledger.reserve(model.provider,self.experiment,grant.quota_calls_remaining):
                    return None,'CLOUD_BUDGET'
                start=time.monotonic()
                client=HTTPClient(auth,renderer=renderer,env=env,transport=self.transport)
                response=client.call(req)
                error=response.error_category
                if not local and (response.retry_after_s is not None or error in ('RATE_LIMITED','BILLING_BLOCKED')):
                    retry_after=response.retry_after_s if response.retry_after_s is not None else 86400
                    self.ledger.rate_hold(model.provider,retry_after)
                if self.cancelled.is_set():
                    error='CANCELLED'
                elif not error and (response.actual_model or model.name)!=model.name:
                    error='MODEL_ID_MISMATCH'
                vote=None
                if not error:
                    try:
                        vote=select_action(response.final_text or '',choices)
                    except ValueError:
                        error='INVALID_LLM_ACTION'
                duration=time.monotonic()-start
                row={'agent_id':aid,'action_id':action_id,'provider':model.provider,'model':model.name,
                     'actual_model':response.actual_model,'revision':context['revision'],
                     'prompt_version':VERSION,'temperature':0.01,'reasoning_separate':bool(response.reasoning_text),
                     'input_tokens':response.input_tokens,'output_tokens':response.output_tokens,
                     'reasoning_tokens':response.reasoning_tokens,'queue_s':start-queued,
                     'wall_s':duration,'http_status':response.http_status,'finish_reason':response.finish_reason,
                     'error':error,'vote':vote,'provider_reported_cost_usd':response.reported_cost_usd,
                     'retry_after_s':response.retry_after_s,'free_tier':'local' if local else 'verified',
                     'transport':'mock' if self.transport else 'live'}
                with self.lock:
                    self.calls.append(row)
                    self.history[aid].append({'revision':context['revision'],'action_id':action_id,'vote':vote,
                                              'error':error})
                return vote,error
            finally:
                ACTIVE[family].release()
        finally:
            QUEUES[family].release()


class Deliberation:
    def __init__(self, router, *, fallback=True):
        self.router=router
        self.fallback=fallback
        self.decisions=[]

    def select(self, engine, pool, proposer, counterparty=None):
        # Apply the same deterministic eligibility filters in paired runs.
        first=pool[0]
        options=[o for o in pool if engine._key(o)==engine._key(first)][:4]
        affected=sorted(set.intersection(*(set(o.tx.required_approvals) for o in options)),
                        key=lambda a:(a!=proposer,a))
        public=[{'action_id':f'offer-{i}','patch_ids':sorted(p.candidate_id for p in o.tx.candidates),
                 'approval_count':len(o.tx.required_approvals)} for i,o in enumerate(options)]
        views={}
        for aid in affected:
            actions=[{**action,**{k:o.report['local'][aid][k] for k in
                      ('concession','soft_delta','owned_moves','subscribed_moves')}}
                     for action,o in zip(public,options)]
            if len({(a['concession'],a['soft_delta'],tuple(a['owned_moves']),tuple(a['subscribed_moves']))
                    for a in actions})>1:
                views[aid]={'agent':aid,'revision':engine.board.revision,'ceiling':engine.ceilings[aid],
                            'actions':actions,'previous_actions':list(self.router.history[aid])}
        participants=list(views)[:2]
        pattern={'revision':engine.board.revision,'public':public,'agent_views':{a:views[a] for a in participants},
                 'deterministic_pick':'offer-0','decision_gate':'ambiguous' if participants else 'unique_or_equivalent'}
        decision=len(self.decisions)
        assigned=[a for a in participants if a in self.router.models]
        votes={}
        if assigned:
            with ThreadPoolExecutor(max_workers=min(2,len(assigned))) as pool_exec:
                jobs={a:pool_exec.submit(self.router.choose,a,f'd{decision}-{a}',views[a],engine.deadline)
                      for a in assigned}
                for aid,job in jobs.items():
                    vote,error=job.result()
                    if error:
                        engine.stats['fallbacks']+=int(self.fallback)
                        reason='INVALID_ACTION' if error=='INVALID_LLM_ACTION' else 'UNAVAILABLE'
                        classification='INVALID_LLM_ACTION' if reason=='INVALID_ACTION' else 'PROVIDER_UNAVAILABLE'
                        engine.emit('REJECT',sender=aid,reason=reason,
                                    detail={'classification':classification,'category':error,'fallback':self.fallback})
                    if vote:
                        votes[aid]=vote
            if len(votes)!=len(assigned) and not self.fallback:
                # Terminate the attempt before prepare/approval. No provider failure can authorize a move.
                self.router.cancel()
                engine.deadline=time.monotonic()
        count=Counter(votes.values())
        choice=max(votes.values(),key=count.get) if votes else 'offer-0'
        chosen=options[int(choice.rsplit('-',1)[1])]
        picks=[{'agent_id':aid,'action_id':f'd{decision}-{aid}','vote':vote}
               for aid,vote in votes.items() if vote==choice]
        if picks:
            engine.model_picks[chosen.tx.transaction_id]=picks
        self.decisions.append({**pattern,'votes':votes,'selected':choice,'counterparty':counterparty})
        engine.emit('DECISION',sender=proposer,transaction_id=chosen.tx.transaction_id,
                    detail={'decision_gate':pattern['decision_gate'],'action_id':choice,'votes':votes,
                            'action_ref':decision})
        return chosen,choice!='offer-0'
