import asyncio
from dataclasses import replace
from datetime import datetime,timezone
from email.utils import parsedate_to_datetime
import json
import math
import os
import time
import httpx
from .renderer import Renderer,validate_request
from .normalizer import Response,normalize
from .security import TemplateError,safe

class HTTPClient:
    """No retries or fallback inside the transport. Application ledgers count every call."""
    def __init__(self,authorization=None,transport=None,renderer=None,env=None):
        self.authorization=authorization or {};self.transport=transport;self.renderer=renderer or Renderer()
        self.env=dict(os.environ if env is None else env);self._verified=set()

    async def _http(self,request):
        async with httpx.AsyncClient(transport=self.transport,trust_env=False,follow_redirects=False) as client:
            return await asyncio.wait_for(client.request(request.method,request.url,headers=request.headers,json=request.body,timeout=request.timeout_s),request.timeout_s)

    def verify_access(self,request,health_check=False):
        p=request.provider;reg=self.renderer.registry[p];a=self.authorization
        if p=='gemini' and not health_check: raise TemplateError('TEMPORARILY_UNAVAILABLE: PROVIDER_OVERLOADED')
        if a.get('free_tier_only') is not True or a.get('max_cost_usd')!=0 or a.get('allow_paid_models',False) or a.get('allow_paid_fallback',False): raise TemplateError('free-tier authorization required')
        if p=='ollama':
            if not a.get('allow_local'): raise TemplateError('local inference authorization required')
            return
        today=datetime.now(timezone.utc).date().isoformat()
        if a.get('confirmed_on')!=today or not reg['verification_date']<=today<=reg['review_by']: raise TemplateError('stale free-tier verification')
        if a.get('accounts',{}).get(p)!=reg['free_plan']: raise TemplateError('free account confirmation required')
        if request.model not in self.renderer.models[p]: raise TemplateError('model not allowlisted')
        if p=='openrouter' and (p,request.model) not in self._verified:
            async def metadata():
                async with httpx.AsyncClient(transport=self.transport,trust_env=False,follow_redirects=False) as c:
                    models=await c.get('https://openrouter.ai/api/v1/models',headers=request.headers,timeout=request.timeout_s)
                    key=await c.get('https://openrouter.ai/api/v1/key',headers=request.headers,timeout=request.timeout_s)
                    models.raise_for_status();key.raise_for_status()
                    item=next((x for x in models.json().get('data',[]) if x.get('id')==request.model),None)
                    if not item: raise TemplateError('free model absent from catalog')
                    from decimal import Decimal
                    price=item.get('pricing',{})
                    if any(Decimal(str(price[k]))!=0 for k in ['prompt','completion']): raise TemplateError('nonzero free-model price')
                    if any(Decimal(str(v))!=0 for v in price.values() if v is not None): raise TemplateError('nonzero auxiliary price')
                    kd=key.json().get('data',{})
                    if kd.get('is_free_tier') is not True: raise TemplateError('free account status unverified')
                    if kd.get('free_model_daily_requests',{}).get('remaining',1)<=0: raise TemplateError('free quota exhausted')
            asyncio.run(asyncio.wait_for(metadata(),request.timeout_s))
            self._verified.add((p,request.model))

    def call(self,request,health_check=False):
        start=time.monotonic()
        try:
            # Re-rendered objects must come from trusted templates. Check endpoint/body identity.
            validate_request(request,self.renderer)
            self.verify_access(request,health_check)
            remaining=request.timeout_s-(time.monotonic()-start)
            if remaining<=0: raise TimeoutError()
            response=asyncio.run(self._http(replace(request,timeout_s=remaining)))
            if len(response.content)>1_000_000: return Response(request.provider,request.model,error_category='RESPONSE_TOO_LARGE',error_kind='parse',http_status=response.status_code,duration_s=time.monotonic()-start)
            try: data=response.json()
            except ValueError:
                if response.status_code>=400: data={}
                else: return Response(request.provider,request.model,error_category='INVALID_JSON',error_kind='parse',http_status=response.status_code,duration_s=time.monotonic()-start)
            result=normalize(request.provider,request.model,data,response.status_code,time.monotonic()-start,self.env)
            retry=None
            if response.headers.get('Retry-After'):
                try: retry=max(0,float(response.headers['Retry-After']))
                except ValueError:
                    try: retry=max(0,(parsedate_to_datetime(response.headers['Retry-After'])-datetime.now(timezone.utc)).total_seconds())
                    except (ValueError,TypeError): pass
            if retry is not None and not math.isfinite(retry): retry=None
            if result.reported_cost_usd is not None and result.reported_cost_usd!=0:
                result=replace(result,error_category='BILLING_BLOCKED',error_kind='policy')
            return replace(result,retry_after_s=retry)
        except TemplateError as exc:
            category='TEMPORARILY_UNAVAILABLE' if str(exc).startswith('TEMPORARILY_UNAVAILABLE') else 'FREE_TIER_UNVERIFIED'
            return Response(request.provider,request.model,error_category=category,error_kind='policy',error_details=safe(str(exc),self.env),duration_s=time.monotonic()-start)
        except (TimeoutError,httpx.TimeoutException): return Response(request.provider,request.model,error_category='TIMEOUT',error_kind='transport',duration_s=time.monotonic()-start)
        except httpx.HTTPStatusError as exc:
            return Response(request.provider,request.model,error_category='FREE_TIER_UNVERIFIED',error_kind='policy',http_status=exc.response.status_code,duration_s=time.monotonic()-start)
        except httpx.HTTPError: return Response(request.provider,request.model,error_category='TRANSPORT_ERROR',error_kind='transport',duration_s=time.monotonic()-start)
        except (KeyError,ValueError,TypeError): return Response(request.provider,request.model,error_category='INVALID_RESPONSE',error_kind='parse',duration_s=time.monotonic()-start)
