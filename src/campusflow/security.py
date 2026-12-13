"""Literal dotenv loading and centralized secret-safe serialization. Never execute shell text."""
import os
from pathlib import Path
import re
from urllib.parse import urlsplit, urlunsplit

SECRET_NAMES = ('CF_API_KEY','OPENAI_API_KEY','GROQ_API_KEY','GEMINI_API_KEY','GOOGLE_API_KEY',
                'OPENROUTER_API_KEY','CLOUDFLARE_API_KEY','CLOUDFLARE_API_TOKEN','CLOUDFLARE_ACCOUNT_ID')
KNOWN_SECRETS=set()


def read_dotenv(path='.env'):
    result={}
    p=Path(path)
    if not p.exists(): return result
    for line in p.read_text().splitlines():
        line=line.strip()
        if not line or line.startswith('#'): continue
        match=re.fullmatch(r'(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)',line)
        if not match: raise ValueError('invalid dotenv assignment; contents suppressed')
        value=match[2].strip()
        if value[:1] in ['"',"'"]:
            if len(value)<2 or value[-1]!=value[0]: raise ValueError('invalid dotenv quote; contents suppressed')
            value=value[1:-1]
        else: value=value.split(' #',1)[0].rstrip()
        result[match[1]]=value
    KNOWN_SECRETS.update(v for k,v in result.items() if k in SECRET_NAMES and v)
    return result


def load_secrets(path='.env'):
    for key,value in read_dotenv(path).items(): os.environ.setdefault(key,value)
    KNOWN_SECRETS.update(os.environ[k] for k in SECRET_NAMES if os.environ.get(k))


def redact(value):
    if isinstance(value,dict):
        return {k:('[REDACTED]' if re.search(r'(?i)(authorization|api[_-]?key|api[_-]?token|account_id|password|secret)',str(k))
                   else redact(v)) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [redact(v) for v in value]
    if not isinstance(value,str): return value
    for secret in sorted(KNOWN_SECRETS | {os.environ[k] for k in SECRET_NAMES if os.environ.get(k)},key=len,reverse=True):
        if secret: value=value.replace(secret,'[REDACTED]')
    value=re.sub(r'(?i)Bearer\s+[^\s"\']+', 'Bearer [REDACTED]',value)
    value=re.sub(r'(?i)([?&](?:key|api_key|token|access_token)=)[^&\s"\']+',r'\1[REDACTED]',value)
    value=re.sub(r'(https?://)[^/\s:@]+:[^/\s@]+@',r'\1[REDACTED]@',value)
    return value
