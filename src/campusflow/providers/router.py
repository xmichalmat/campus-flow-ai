"""Free-tier router compatible with the existing ranking-only negotiation interface."""
from collections import defaultdict
from dataclasses import replace
from datetime import datetime
import json
import os
from pathlib import Path
import time
import threading
import uuid
from zoneinfo import ZoneInfo
from campusflow.security import load_secrets,redact
from campusflow.audit import append_jsonl
from .base import PolicyResponse,validate_response,ProviderError
from .free_adapters import FreeAdapter
from .free_policy import FreeTierPolicy,SessionLedger
from .response import LLMResponse,ProviderFailure

PROMPT_VERSION='campusflow-rank-v6-portable-2026-11-21'
ENV_MODELS={'groq':'GROQ_MODEL','gemini':'GEMINI_MODEL','cloudflare':'CLOUDFLARE_MODEL','openrouter':'OPENROUTER_MODEL','ollama':'OLLAMA_MODEL'}

class LLMRouter:
    def __init__(self,config,adapters=None,load_env=True,log_path=None):
        if load_env: load_secrets()
        self.config=config
        ft=config.free_tier
        if not ft.enabled or ft.max_cost_usd!=0 or ft.allow_paid_models or ft.allow_paid_fallback:
            raise ProviderFailure('FREE_TIER_UNVERIFIED')
        for name,want in [('FREE_TIER_ONLY','true'),('MAX_COST_USD','0.0'),('ALLOW_PAID_MODELS','false'),('ALLOW_PAID_FALLBACK','false')]:
            value=os.environ.get(name,want).lower()
            if name=='MAX_COST_USD':
                if value not in ['0','0.0','0.00']: raise ProviderFailure('FREE_TIER_UNVERIFIED')
            elif value!=want: raise ProviderFailure('FREE_TIER_UNVERIFIED')
        p=Path(ft.confirmations_path)
        confirmations=json.loads(p.read_text()) if p.exists() else {}
        local=ft.local_model or os.environ.get('OLLAMA_MODEL','')
        self.policy=FreeTierPolicy(confirmations,local)
        self.ledger=SessionLedger(ft.session_path,ft.max_attempts_per_provider,ft.max_cloud_attempts)
        self.adapters=adapters or {};self.calls_log=[];self.fallback_count=0
        self.log_path=Path(log_path) if log_path else None
        self.run_id='llm-'+uuid.uuid4().hex[:12]
        self.run_attempts=0;self.run_tokens_reserved_or_used=0;self._budget_lock=threading.RLock()
        self.round=0;self.decisions={};self.inventory_cache={};self.invoked_agents=set()

    def begin_round(self,round): self.round=round

    def selection(self,agent_id):
        override=self.config.agents.get(agent_id,{})
        kind=override.get('provider',self.config.llm.provider)
        model=override.get('model',self.config.llm.model) or os.environ.get(ENV_MODELS.get(kind,''),'')
        if kind=='ollama' and not model: model=self.policy.local_model
        return kind,model

    def adapter(self,provider,model):
        self.policy.check(provider,model)
        key=(provider,model)
        if key not in self.adapters:
            self.adapters[key]=FreeAdapter(provider,model,os.environ.get('OLLAMA_BASE_URL',self.config.llm.base_url),
                output_limit=min(1024,self.config.llm.max_output_tokens),temperature=0.01)
            self.adapters[key].confirmations=self.policy.confirmations
            self.adapters[key].reasoning_enabled=self.config.free_tier.openrouter_reasoning_enabled
        return self.adapters[key]

    def preflight(self,provider,model,deadline):
        self.policy.check(provider,model)
        if (provider,model) not in self.inventory_cache:
            self.inventory_cache[provider,model]=self.adapter(provider,model).inventory(deadline)
        return self.inventory_cache[provider,model]

    def log(self,value):
        value=redact({'run_id':self.run_id,'record_id':uuid.uuid4().hex,
            'timestamp':datetime.now(ZoneInfo('Europe/Prague')).isoformat(),**value})
        self.calls_log.append(value)
        if self.log_path:
            self.log_path.parent.mkdir(parents=True,exist_ok=True)
            append_jsonl(self.log_path,value)

    def decide(self,provider,model,context,schema,deadline,experiment_id=None):
        self.preflight(provider,model,deadline)
        # Strengthen native schemas using only the offered immutable solver IDs.
        schema=json.loads(json.dumps(schema))
        ids=[x['candidate_id'] for x in context.get('candidates',[]) if 'candidate_id' in x]
        if ids and 'ranked_candidate_ids' in schema.get('properties',{}):
            schema['properties']['ranked_candidate_ids'].update(minItems=len(ids),maxItems=len(ids),items={'type':'string','enum':ids})
        if len(json.dumps(context).encode())+len(json.dumps(schema).encode())>self.config.llm.max_input_tokens:
            raise ProviderFailure('INVALID_RESPONSE')
        adapter=self.adapter(provider,model)
        for attempt in range(self.config.free_tier.max_retries+1):
            self.ledger.pace(provider,deadline)
            reservation=self.config.llm.max_input_tokens+min(1024,self.config.llm.max_output_tokens)
            with self._budget_lock:
                if self.run_attempts>=self.config.llm.max_calls or self.run_tokens_reserved_or_used+reservation>self.config.llm.max_total_tokens:
                    raise ProviderFailure('RATE_LIMITED',diagnostic='local run call/token budget exhausted')
                self.run_attempts+=1
                self.run_tokens_reserved_or_used+=reservation
            self.ledger.reserve(provider)
            start=time.monotonic()
            try:
                response=adapter.generate(context,schema,min(deadline,start+self.config.llm.request_timeout_s),attempt)
                self.ledger.success(provider)
                if response.rate_limit_remaining==0: self.ledger.failure(provider,'RATE_LIMITED')
                actual_tokens=response.total_tokens
                if actual_tokens is None and response.input_tokens is not None and response.output_tokens is not None:
                    actual_tokens=response.input_tokens+response.output_tokens
                if actual_tokens is not None:
                    with self._budget_lock:
                        self.run_tokens_reserved_or_used+=actual_tokens-reservation
                record={'timestamp':datetime.now(ZoneInfo('Europe/Prague')).isoformat(),'experiment_id':experiment_id,
                        'agent_id':context.get('agent_id'),'round':self.round,'prompt_version':PROMPT_VERSION,
                        'request_context':context,'response':response.as_dict(),'event_type':'live_inference'}
                self.log(record)
                return response
            except ProviderFailure as exc:
                self.ledger.failure(provider,exc.category,getattr(exc,'retry_after_s',None))
                response=LLMResponse(provider,model,latency_s=time.monotonic()-start,error_category=exc.category,
                                     http_status=exc.http_status,retry_count=attempt,diagnostic=exc.diagnostic,
                                     actual_model=getattr(getattr(exc,'normalized',None),'actual_model',None),
                                     input_tokens=getattr(getattr(exc,'normalized',None),'input_tokens',None),
                                     output_tokens=getattr(getattr(exc,'normalized',None),'output_tokens',None),
                                     reasoning_tokens=getattr(getattr(exc,'normalized',None),'reasoning_tokens',None),
                                     total_tokens=getattr(getattr(exc,'normalized',None),'total_tokens',None),
                                     finish_reason=getattr(getattr(exc,'normalized',None),'finish_reason',None),
                                     usage_available=getattr(getattr(exc,'normalized',None),'usage_available',False))
                self.log({'experiment_id':experiment_id,'agent_id':context.get('agent_id'),'round':self.round,
                          'prompt_version':PROMPT_VERSION,'response':response.as_dict(),'event_type':'live_inference_error'})
                # Stop on quota/auth/schema errors. Only bounded transient failures retry.
                if exc.category not in ['NETWORK_ERROR','TIMEOUT','TRANSPORT_ERROR','TEMPORARILY_UNAVAILABLE'] or attempt>=self.config.free_tier.max_retries: raise
                delay=min(2.0,0.5*(attempt+1))
                if time.monotonic()+delay>=deadline: raise
                time.sleep(delay)
        raise ProviderFailure('NETWORK_ERROR')

    def rank(self,agent,candidates,revision,deadline):
        if not candidates: return ()
        provider,model=self.selection(agent.agent_id)
        ids=tuple(x.candidate_id for x in candidates)
        key=(agent.agent_id,self.round)
        if key in self.decisions:
            previous_ids,ranked=self.decisions[key]
            if set(ids)==set(previous_ids):
                lookup={x.candidate_id:x for x in candidates}
                return tuple(lookup[i] for i in ranked)
            # No unannounced deterministic ranking of an unreviewed candidate pool.
            self.log({'event_type':'decision_cap','agent_id':agent.agent_id,'round':self.round,'new_pool_skipped':True})
            return ()
        context={'schema_version':'1','agent_id':agent.agent_id,'base_revision':revision,'round':self.round,
                 'memberships':[m.model_dump() for m in agent.view.campus.agents[agent.agent_id].memberships],
                 'candidates':[{'candidate_id':x.candidate_id,'local_score':list(x.local_score),'moves_by_priority':dict(zip(['P','PV','V'],x.local_score[:3])),
                    'changes':[ch.model_dump() for ch in x.changes],
                    'event_priorities':{ch.new_assignment.event_id:agent.view.campus.priority(ch.new_assignment.event_id) for ch in x.changes}}
                    for x in candidates],
                 'score_order':['moved_P','moved_PV','moved_V','preference_violations','travel_minutes'],
                 'history':[{'type':m.message_type,'revision':m.base_revision} for m in agent.history[-4:]]}
        review=getattr(self,'reviewed_context',None)
        if review and provider!='ollama':
            fields=['schema_version','agent_id','base_revision','round','memberships','candidates']
            if any(context.get(k)!=review.get(k) for k in fields):
                raise ProviderFailure('PERMISSION_DENIED',diagnostic='outbound candidates differ from specifically approved review')
            context={k:review[k] for k in fields}
        try:
            self.decisions[key]=(ids,()) # One logical decision, retries remain part of it.
            response=self.decide(provider,model,context,PolicyResponse.model_json_schema(),deadline)
            decision=validate_response(response.content,revision,ids)
            self.invoked_agents.add(agent.agent_id)
            self.decisions[key]=(ids,decision.ranked_candidate_ids)
            self.log({'event_type':'ranking_validated','agent_id':agent.agent_id,'round':self.round,'base_revision':revision,
                      'provider':provider,'model':model,'ranked_candidate_ids':list(decision.ranked_candidate_ids),
                      'reason':decision.reason,'inference_record_index':len(self.calls_log)-1})
            lookup={x.candidate_id:x for x in candidates}
            return tuple(lookup[i] for i in decision.ranked_candidate_ids)
        except ProviderError as exc:
            self.log({'event_type':'ranking_failed','agent_id':agent.agent_id,'round':self.round,'category':getattr(exc,'category','INVALID_RESPONSE')})
            fallback=self.config.free_tier.fallback
            if fallback=='rule':
                self.fallback_count+=1
                self.log({'event_type':'explicit_rule_fallback','agent_id':agent.agent_id,'round':self.round})
                return candidates
            if fallback=='local' and provider!='ollama':
                self.fallback_count+=1
                response=self.decide('ollama',self.policy.local_model,context,PolicyResponse.model_json_schema(),deadline)
                decision=validate_response(response.content,revision,ids)
                lookup={x.candidate_id:x for x in candidates}
                self.log({'event_type':'explicit_local_fallback','agent_id':agent.agent_id,'round':self.round})
                return tuple(lookup[i] for i in decision.ranked_candidate_ids)
            raise

    def metrics(self):
        records=[x['response'] for x in self.calls_log if 'response' in x]
        by_provider={}
        for p in sorted({r['requested_provider'] for r in records}):
            rs=[r for r in records if r['requested_provider']==p]
            by_provider[p]={'requests':len(rs),'latency_s':sum(r['latency_s'] or 0 for r in rs),
                'input_tokens':sum(r['input_tokens'] for r in rs) if all(r['input_tokens'] is not None for r in rs) else None,
                'output_tokens':sum(r['output_tokens'] for r in rs) if all(r['output_tokens'] is not None for r in rs) else None,
                'reasoning_tokens':sum(r['reasoning_tokens'] for r in rs) if all(r['reasoning_tokens'] is not None for r in rs) else None}
        return {'provider_kind':'live_free_router','calls':len(records),'tokens_reserved_or_used':self.run_tokens_reserved_or_used,'per_provider':by_provider,
                'invoked_agents':sorted({x.get('agent_id') for x in self.calls_log if 'response' in x and x.get('agent_id')}),'fallback_count':self.fallback_count,'degraded':self.fallback_count>0,
                'provider_failures':sum(bool(r['error_category']) for r in records),
                'invalid_llm_responses':sum(x['event_type']=='ranking_failed' and x['category']=='INVALID_RESPONSE' for x in self.calls_log),
                'missing_usage_records':sum(not r['usage_available'] for r in records),
                'api_billable_cost_usd':None,'reported_cost_usd':None,
                'estimated_cost_usd':0.0 if records else None,
                'cost_method':'expected free-tier eligibility; charges not independently verified'}
