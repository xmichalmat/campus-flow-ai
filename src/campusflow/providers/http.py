import asyncio
import time
import httpx
from .base import ProviderError


def request_json(method,url,deadline,transport=None,headers=None,payload=None):
    async def request():
        timeout=deadline-time.monotonic()
        if timeout<=0: raise ProviderError('provider timeout before request')
        async with httpx.AsyncClient(transport=transport,trust_env=False,follow_redirects=False) as client:
            response=await asyncio.wait_for(client.request(method,url,json=payload,headers=headers,timeout=timeout),timeout)
            if response.status_code>=400: raise ProviderError(f'provider HTTP error {response.status_code}')
            # Size cap prevents unbounded JSON responses.
            if len(response.content)>1_000_000: raise ProviderError('provider response too large')
            try: return response.json()
            except ValueError as exc: raise ProviderError('provider invalid JSON body') from exc
    try: return asyncio.run(request())
    except (httpx.HTTPError,TimeoutError) as exc: raise ProviderError('provider transport/timeout error') from exc
