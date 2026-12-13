"""Deny by default: current exact models, account attestation, persistent initial-session caps."""
from contextlib import contextmanager
from datetime import date
import fcntl
import json
from pathlib import Path
import threading
import time
from campusflow.audit import atomic_json
from .response import ProviderFailure

MODELS={
 'groq':frozenset(['openai/gpt-oss-120b','openai/gpt-oss-20b']),
 'gemini':frozenset(['gemini-3.8-flash']),
 'cloudflare':frozenset(['@cf/zai-org/glm-4.7-flash','@cf/meta/llama-3.3-70b-instruct-fp8-fast']),
 'openrouter':frozenset(['google/gemma-4-31b-it:free','nvidia/nemotron-3.5-lightning:free']),
}
PLANS={'groq':'free','gemini':'free_no_paid_billing','cloudflare':'workers_free','openrouter':'free_only_no_paid_routing'}
SOURCES={
 'groq':'https://console.groq.com/docs/rate-limits',
 'gemini':'https://ai.google.dev/gemini-api/docs/pricing#gemini-3.8-flash',
 'cloudflare':'https://developers.cloudflare.com/workers-ai/platform/pricing/',
 'openrouter':'https://openrouter.ai/nvidia/nemotron-3.5-lightning:free',
}
# Re-review eligibility after this date; never silently reuse stale pricing claims.
VERIFIED_ON='2026-11-20'
REVIEW_BY='2026-11-21'

class FreeTierPolicy:
    def __init__(self,confirmations,local_model):
        self.confirmations=confirmations
        self.local_model=local_model

    def check(self,provider,model,today=None):
        if today is None and provider=='gemini': raise ProviderFailure('TEMPORARILY_UNAVAILABLE',diagnostic='PROVIDER_OVERLOADED')
        today=today or date.today().isoformat()
        if provider=='ollama':
            if not self.local_model or model!=self.local_model or not model.lower().startswith('qwen') or ':cloud' in model:
                raise ProviderFailure('MODEL_UNAVAILABLE')
            return
        if provider not in MODELS or model not in MODELS[provider]: raise ProviderFailure('MODEL_UNAVAILABLE')
        if not VERIFIED_ON<=today<=REVIEW_BY: raise ProviderFailure('FREE_TIER_UNVERIFIED')
        if self.confirmations.get('confirmations',{}).get(provider)!=PLANS[provider]:
            raise ProviderFailure('FREE_TIER_UNVERIFIED')
        if self.confirmations.get('confirmed_at')!=today: raise ProviderFailure('FREE_TIER_UNVERIFIED')

class SessionLedger:
    """Cross-process flock + atomic replacement: attempts count before every inference POST."""
    def __init__(self,path,per_provider=15,total=60):
        if per_provider>15 or total>60 or min(per_provider,total)<1: raise ValueError('session caps exceed Phase 2 policy')
        self.path=Path(path);self.per_provider=per_provider;self.total=total
        self.path.parent.mkdir(parents=True,exist_ok=True)
        self.lock=threading.RLock()

    @contextmanager
    def transaction(self):
        with self.lock, self.path.with_suffix('.lock').open('a') as lockfile:
            fcntl.flock(lockfile,fcntl.LOCK_EX)
            try:
                state=json.loads(self.path.read_text()) if self.path.exists() else {'session_id':'phase2-initial','attempts':{},'total':0,'failures':{},'circuits':{},'last_request':{}}
                yield state
                atomic_json(self.path,state)
            finally: fcntl.flock(lockfile,fcntl.LOCK_UN)

    def reserve(self,provider):
        if provider=='ollama': return
        with self.transaction() as s:
            if s['circuits'].get(provider):
                # One half-open probe after a transient-service cooldown; never quota/auth.
                if s['circuits'][provider] in ['NETWORK_ERROR','TIMEOUT','TRANSPORT_ERROR','TEMPORARILY_UNAVAILABLE'] and not s.get('half_open_used',{}).get(provider) and time.time()-s['last_request'].get(provider,time.time())>=60:
                    s['circuits'].pop(provider)
                    s.setdefault('half_open_used',{})[provider]=True
                elif s['circuits'][provider]=='RATE_LIMITED' and s.get('retry_at',{}).get(provider) is not None and time.time()>=s['retry_at'][provider]:
                    s['circuits'].pop(provider)
                else: raise ProviderFailure(s['circuits'][provider])
            if s['total']>=self.total or s['attempts'].get(provider,0)>=self.per_provider:
                raise ProviderFailure('RATE_LIMITED')
            s['attempts'][provider]=s['attempts'].get(provider,0)+1
            s['total']+=1

    def failure(self,provider,category,retry_after_s=None):
        if provider=='ollama': return
        with self.transaction() as s:
            s['failures'][provider]=s['failures'].get(provider,0)+1
            if category=='RATE_LIMITED' and retry_after_s is not None:
                s.setdefault('retry_at',{})[provider]=time.time()+max(0,retry_after_s)
            if category in ['AUTHENTICATION_FAILED','PERMISSION_DENIED','RATE_LIMITED','MODEL_UNAVAILABLE','FREE_TIER_UNVERIFIED'] or s['failures'][provider]>=3:
                s['circuits'][provider]=category

    def rearm_after_fix(self,provider,issue_id):
        # Explicit developer action after a documented payload correction, never quotas.
        with self.transaction() as s:
            if s['circuits'].get(provider) not in ['MODEL_UNAVAILABLE','INVALID_RESPONSE','MISSING_FINAL_RESPONSE']:
                raise ProviderFailure('PERMISSION_DENIED')
            if issue_id in s.get('rearms',{}): raise ProviderFailure('PERMISSION_DENIED')
            s.setdefault('rearms',{})[issue_id]={'provider':provider,'previous_category':s['circuits'].pop(provider)}

    def success(self,provider):
        if provider=='ollama': return
        with self.transaction() as s:
            s['failures'][provider]=0
            s.get('half_open_used',{}).pop(provider,None)

    def pace(self,provider,deadline):
        if provider=='ollama': return
        interval={'groq':2.1,'gemini':6.1,'cloudflare':2.1,'openrouter':3.1}[provider]
        with self.transaction() as s:
            now=time.time()
            wait=max(0,s['last_request'].get(provider,0)+interval-now)
            if time.monotonic()+wait>=deadline: raise ProviderFailure('NETWORK_ERROR')
            if wait: time.sleep(wait)
            s['last_request'][provider]=time.time()
