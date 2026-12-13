from dataclasses import dataclass,field
import json
import math
import os
from pathlib import Path
import re
from urllib.parse import quote,urlsplit
from .security import TemplateError,safe

RESOURCE=Path(__file__).parent/'resources'
TOKEN=re.compile(r'##\$([A-Z][A-Z0-9_]*)##')
MISSING=object()

@dataclass(frozen=True)
class HTTPRequest:
    provider: str
    model: str
    method: str
    url: str = field(repr=False)
    headers: dict = field(repr=False)
    body: dict = field(repr=False)
    timeout_s: float
    def sanitized(self,env=None):
        return safe({'provider':self.provider,'model':self.model,'method':self.method,'url':self.url,'headers':self.headers,'body':self.body,'timeout_s':self.timeout_s},env)


def gemini_messages(messages):
    contents=[];system=[]
    for m in messages:
        if set(m)-{'role','content'} or not isinstance(m.get('content'),str): raise TemplateError('unsupported message conversion')
        role=m.get('role')
        if role=='system': system.append({'text':m['content']})
        elif role in ['user','assistant']: contents.append({'role':'model' if role=='assistant' else 'user','parts':[{'text':m['content']}]})
        else: raise TemplateError('tool/unsupported role cannot be converted')
    if not contents: raise TemplateError('at least one non-system message required')
    return contents,{'parts':system} if system else MISSING

class Renderer:
    def __init__(self,resources=RESOURCE):
        self.resources=Path(resources)
        self.registry=json.loads((self.resources/'config/provider_registry.json').read_text())
        self.models=json.loads((self.resources/'config/model_allowlist.json').read_text())

    def template(self,provider):
        if provider not in self.registry: raise TemplateError('unknown provider')
        filename=self.registry[provider]['template']
        if Path(filename).name!=filename: raise TemplateError('invalid template filename')
        t=json.loads((self.resources/'templates'/filename).read_text())
        required={'schema_version','provider','method','url','headers','body','required','optional_placeholders','optional_body_fields','defaults','timeout_s','expected_response','response_extraction','documentation'}
        if set(t)!=required or t['schema_version']!='1' or t['provider']!=provider or t['method']!='POST': raise TemplateError('invalid template structure')
        if not isinstance(t['headers'],dict) or not isinstance(t['body'],dict): raise TemplateError('invalid template HTTP structure')
        tokens=set(TOKEN.findall(json.dumps({k:t[k] for k in ['url','headers','body']})))|set(t['optional_body_fields'].values())
        if not tokens<=set(t['required'])|set(t['optional_placeholders']): raise TemplateError('undocumented placeholders')
        return t

    def render(self,provider,values=None,env=None,dry_run=False):
        env=dict(os.environ if env is None else env);values=dict(values or {})
        if 'API_KEY' in values: raise TemplateError('credentials must come from environment')
        t=self.template(provider);reg=self.registry[provider]
        resolved=dict(t['defaults'])
        for name,var in reg['environment'].items():
            if env.get(var): resolved[name]=env[var]
        if provider=='cloudflare':
            keys={env[k] for k in ['CLOUDFLARE_API_KEY',*reg['credential_aliases']] if env.get(k)}
            if len(keys)>1: raise TemplateError('Cloudflare credential alias conflict')
            if keys: resolved['API_KEY']=keys.pop()
        if provider=='ollama' and env.get('OLLAMA_BASE_URL'): resolved['BASE_URL']=env['OLLAMA_BASE_URL']
        resolved.update(values)
        if provider=='gemini' and 'MESSAGES_JSON' in values:
            resolved['CONTENTS_JSON'],system=gemini_messages(values['MESSAGES_JSON'])
            if system is not MISSING: resolved['SYSTEM_JSON']=system
        # Typed tokens resolve per JSON node, never by interpolating a serialized document.
        for key,val in list(resolved.items()):
            if key.endswith('_JSON') and isinstance(val,str):
                try: resolved[key]=json.loads(val)
                except ValueError as e: raise TemplateError('invalid typed JSON placeholder '+key) from e
        for key in t['required']:
            if key not in resolved or resolved[key] is None or resolved[key]=='':
                if dry_run and key in ['API_KEY','ACC_ID']: resolved[key]='0'*32 if key=='ACC_ID' else '[REDACTED]'
                else: raise TemplateError('missing required placeholder '+key)
        model=resolved['MODEL']
        if model not in self.models.get(provider,[]): raise TemplateError('model is not allowlisted')
        if provider=='openrouter' and not model.endswith(':free'): raise TemplateError('paid model variant forbidden')
        if provider=='cloudflare' and not re.fullmatch(r'[a-fA-F0-9]{32}',resolved.get('ACC_ID','')): raise TemplateError('invalid account ID')
        for name in ['MAX_TOKENS_JSON','CONTEXT_SIZE_JSON']:
            if name in resolved and (type(resolved[name]) is not int or resolved[name]<=0 or (name=='MAX_TOKENS_JSON' and resolved[name]>1024)):
                raise TemplateError('invalid bounded integer '+name)
        if 'TEMPERATURE_JSON' in resolved and (type(resolved['TEMPERATURE_JSON']) not in [int,float] or not math.isfinite(resolved['TEMPERATURE_JSON']) or not 0<=resolved['TEMPERATURE_JSON']<=2): raise TemplateError('invalid temperature')
        for name in ['REASONING_ENABLED_JSON','THINKING_JSON']:
            if name in resolved and type(resolved[name]) is not bool: raise TemplateError('invalid boolean '+name)
        if provider!='gemini':
            messages=resolved.get('MESSAGES_JSON')
            if not isinstance(messages,list) or not messages: raise TemplateError('messages must be a nonempty array')
            if any(not isinstance(m,dict) or set(m)!={'role','content'} or m['role'] not in ['system','user','assistant'] or not isinstance(m['content'],str) for m in messages): raise TemplateError('invalid chat messages')
        def node(obj):
            if isinstance(obj,dict): return {k:v for k,x in obj.items() if (v:=node(x)) is not MISSING}
            if isinstance(obj,list): return [node(x) for x in obj]
            if not isinstance(obj,str): return obj
            match=TOKEN.fullmatch(obj)
            if match:
                name=match[1]
                if name not in resolved:
                    if name in t['optional_placeholders']: return MISSING
                    raise TemplateError('unresolved placeholder '+name)
                return resolved[name]
            if TOKEN.search(obj): raise TemplateError('embedded placeholder is only allowed in URL/header')
            return obj
        def embedded(text,url=False):
            def subst(m):
                name=m[1];value=resolved.get(name,MISSING)
                if not isinstance(value,str) or any(c in value for c in ['\r','\n']): raise TemplateError('invalid URL/header value')
                if url:
                    if name=='BASE_URL': return value.rstrip('/')
                    if name=='MODEL' and provider=='cloudflare': return quote(value,safe='@/-')
                    return quote(value,safe='')
                return value
            return TOKEN.sub(subst,text)
        url=embedded(t['url'],True)
        parsed=urlsplit(url)
        reg=self.registry[provider]
        encoded_model=model if provider=='cloudflare' else quote(model,safe='')
        pattern=reg['path_regex'].replace('{model}',re.escape(encoded_model))
        if not re.fullmatch(pattern,parsed.path): raise TemplateError('endpoint injection')
        if provider=='ollama':
            if parsed.scheme!='http' or parsed.hostname not in ['localhost','127.0.0.1','::1']: raise TemplateError('non-loopback Ollama endpoint')
        elif parsed.scheme!=reg['scheme'] or parsed.hostname!=reg['allowed_host'] or parsed.port not in [None,443]: raise TemplateError('unapproved provider host')
        body=node(t['body'])
        for field,name in t['optional_body_fields'].items():
            if name in resolved: body[field]=resolved[name]
        if provider=='groq' and body.get('reasoning_effort') not in [None,'low','medium','high']: raise TemplateError('unsupported reasoning effort')
        timeout=resolved.get('TIMEOUT_S',t['timeout_s'])
        if type(timeout) not in [int,float] or not math.isfinite(timeout) or not 0<timeout<=120: raise TemplateError('invalid timeout')
        headers={k:embedded(v) for k,v in t['headers'].items()}
        return HTTPRequest(provider,model,'POST',url,headers,body,float(timeout))


def validate_request(request,renderer=None):
    """Recheck even manually constructed objects against trusted registry policy."""
    renderer=renderer or Renderer()
    p=request.provider;u=urlsplit(request.url)
    if p not in renderer.registry or request.method!='POST' or request.model not in renderer.models.get(p,[]): raise TemplateError('unapproved request model/method')
    reg=renderer.registry[p]
    if u.username or u.password or u.query or u.fragment or '..' in u.path: raise TemplateError('unsafe endpoint')
    encoded=request.model if p=='cloudflare' else quote(request.model,safe='')
    if not re.fullmatch(reg['path_regex'].replace('{model}',re.escape(encoded)),u.path): raise TemplateError('unapproved endpoint path')
    if p=='ollama':
        if u.scheme!='http' or u.hostname not in ['127.0.0.1','localhost','::1']: raise TemplateError('unapproved local endpoint')
    elif u.scheme!=reg['scheme'] or u.hostname!=reg['allowed_host'] or u.port not in [None,443]: raise TemplateError('unapproved cloud endpoint')
    if set(request.body)-set(reg['allowed_body_fields']): raise TemplateError('auxiliary services/unsupported fields forbidden')
    if p not in ['cloudflare','gemini'] and request.body.get('model')!=request.model: raise TemplateError('body model mismatch')
    if p=='openrouter':
        if not request.model.endswith(':free'): raise TemplateError('paid routing forbidden')
        route=request.body.get('provider',{})
        if route and (route.get('allow_fallbacks') is not False or any(x!=0 for x in route.get('max_price',{}).values())): raise TemplateError('paid/fallback routing forbidden')
    if p=='ollama' and request.body.get('stream') is not False: raise TemplateError('streaming unsupported')
