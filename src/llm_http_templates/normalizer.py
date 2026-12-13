from dataclasses import dataclass,asdict
import json
from .security import safe

@dataclass(frozen=True)
class Response:
    provider: str
    requested_model: str
    actual_model: str | None = None
    final_text: str | None = None
    structured_response: object = None
    reasoning_text: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None
    duration_s: float | None = None
    http_status: int | None = None
    finish_reason: str | None = None
    error_details: str | None = None
    error_category: str | None = None
    error_kind: str | None = None
    usage_available: bool = False
    reported_cost_usd: float | None = None
    retry_after_s: float | None = None
    def as_dict(self): return safe(asdict(self))


def normalize(provider,model,data,status=200,duration=None,env=None):
    args=dict(provider=provider,requested_model=model,http_status=status,duration_s=duration)
    if not isinstance(data,dict): return Response(**args,error_category='INVALID_RESPONSE',error_kind='parse')
    if status>=400 or data.get('success') is False:
        error=data.get('error',data.get('errors'))
        if isinstance(error,dict): error=error.get('message',error.get('code'))
        if isinstance(error,list): error=error[0].get('message') if error and isinstance(error[0],dict) else 'provider rejected request'
        category={401:'AUTHENTICATION_FAILED',403:'PERMISSION_DENIED',404:'MODEL_UNAVAILABLE',429:'RATE_LIMITED',503:'TEMPORARILY_UNAVAILABLE',402:'BILLING_BLOCKED'}.get(status,'HTTP_ERROR' if status>=400 else 'PROVIDER_ERROR')
        return Response(**args,error_category=category,error_kind='http' if status>=400 else 'provider',error_details=safe(str(error)[:500],env) if error else None)
    text=actual=finish=reasoning=None;usage={}
    inp=out=thoughts=total=cost=None
    if provider=='cloudflare':
        result=data.get('result',{})
        if isinstance(result,str): text=result
        elif isinstance(result,dict):
            text=result.get('response');usage=result.get('usage',{});actual=result.get('model');finish=result.get('finish_reason')
    elif provider=='ollama':
        text=data.get('message',{}).get('content');reasoning=data.get('message',{}).get('thinking')
        actual=data.get('model');finish=data.get('done_reason')
        inp,out=data.get('prompt_eval_count'),data.get('eval_count')
        # Ollama has no total field: do not invent a provider-reported total.
    elif provider=='gemini':
        choice=next(iter(data.get('candidates',[])),{})
        parts=choice.get('content',{}).get('parts',[])
        text=''.join(x.get('text','') for x in parts if not x.get('thought'))
        reasoning=''.join(x.get('text','') for x in parts if x.get('thought')) or None
        actual=data.get('modelVersion');finish=choice.get('finishReason');usage=data.get('usageMetadata',{})
        inp,out,thoughts,total=(usage.get(k) for k in ['promptTokenCount','candidatesTokenCount','thoughtsTokenCount','totalTokenCount'])
    else:
        choice=next(iter(data.get('choices',[])),{})
        message=choice.get('message',{});text=message.get('content');reasoning=message.get('reasoning')
        actual=data.get('model');finish=choice.get('finish_reason');usage=data.get('usage',{})
        thoughts=usage.get('completion_tokens_details',{}).get('reasoning_tokens')
    if provider not in ['ollama','gemini']:
        inp,out,total=(usage.get(k) for k in ['prompt_tokens','completion_tokens','total_tokens']);cost=usage.get('cost')
    if any(x is not None and (type(x) is not int or x<0) for x in [inp,out,thoughts,total]):
        return Response(**args,error_category='INVALID_USAGE',error_kind='parse')
    structured=None
    if isinstance(text,str):
        try: structured=json.loads(text)
        except ValueError:
            stripped=text.strip()
            if stripped.startswith('```json') and stripped.endswith('```'):
                try: structured=json.loads(stripped[7:-3].strip())
                except ValueError: pass
    missing=not isinstance(text,str) or not text.strip()
    return Response(**args,actual_model=actual,final_text=text if isinstance(text,str) else None,structured_response=structured,
        reasoning_text=reasoning if isinstance(reasoning,str) else None,input_tokens=inp,output_tokens=out,
        reasoning_tokens=thoughts,total_tokens=total,finish_reason=finish,usage_available=any(x is not None for x in [inp,out,thoughts,total]),
        reported_cost_usd=cost,error_category='MISSING_FINAL_RESPONSE' if missing else None,error_kind='missing_final' if missing else None)
