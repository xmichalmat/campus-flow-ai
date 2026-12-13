"""No implicit dotenv execution, shell expansion or credential-bearing serialization."""
import json
import os
from pathlib import Path
import re

class TemplateError(ValueError): pass

SENSITIVE=('API_KEY','API_TOKEN','ACCOUNT_ID','AUTHORIZATION','PASSWORD','SECRET')


def load_env(path='.env'):
    values={}
    if not Path(path).exists(): return values
    for line in Path(path).read_text().splitlines():
        line=line.strip()
        if not line or line.startswith('#'): continue
        m=re.fullmatch(r'(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)',line)
        if not m: raise TemplateError('invalid environment assignment')
        value=m[2].strip()
        if value[:1] in ['"',"'"]:
            if value[-1:]!=value[:1]: raise TemplateError('invalid environment quote')
            value=value[1:-1]
        else: value=value.split(' #',1)[0].strip()
        values[m[1]]=value
    for key,value in values.items(): os.environ.setdefault(key,value)
    return values


def safe(value,env=None):
    env=os.environ if env is None else env
    if isinstance(value,dict):
        return {k:'[REDACTED]' if any(s in k.upper() for s in SENSITIVE) else safe(v,env) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [safe(v,env) for v in value]
    if not isinstance(value,str): return value
    for key,secret in env.items():
        if secret and any(s in key.upper() for s in SENSITIVE): value=value.replace(secret,'[REDACTED]')
    value=re.sub(r'(/client/v4/accounts/)[^/\s]+',r'\1[REDACTED]',value)
    value=re.sub(r'(https?://)[^/\s:@]+:[^/\s@]+@',r'\1[REDACTED]@',value)
    value=re.sub(r'(?i)Bearer\s+[^\s"\']+','Bearer [REDACTED]',value)
    value=re.sub(r'(?i)([?&](?:key|token|api_key)=)[^&\s"\']+',r'\1[REDACTED]',value)
    return value
