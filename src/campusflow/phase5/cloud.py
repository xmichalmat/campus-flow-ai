"""Cloud eligibility is supplied by a verified account review, never by a key."""
from dataclasses import dataclass
from datetime import datetime, timezone
import sqlite3
import time

from llm_http_templates import Renderer

MODELS = {
    'groq':'openai/gpt-oss-120b',
    'cloudflare':'@cf/meta/llama-3.3-70b-instruct-fp8-fast',
    'openrouter':'nvidia/nemotron-3.5-lightning:free',
}


@dataclass(frozen=True)
class VerifiedGrant:
    provider: str
    model: str
    confirmed_on: str
    plan: str
    explicit_opt_in: bool
    catalog_confirmed: bool
    hard_zero_cost: bool
    quota_calls_remaining: int
    # Confirm this bound includes worst-case usage for the permitted payload size.
    cloudflare_neuron_budget_confirmed: bool = False

    def allows(self, provider, model):
        today=datetime.now(timezone.utc).date().isoformat()
        plan=Renderer().registry.get(provider,{}).get('free_plan')
        return (provider in MODELS and MODELS[provider]==model and self.provider==provider and self.model==model
                and self.confirmed_on==today and plan is not None and self.plan==plan
                and self.explicit_opt_in is True and self.catalog_confirmed is True and self.hard_zero_cost is True
                and type(self.quota_calls_remaining) is int and self.quota_calls_remaining>0
                and (provider!='cloudflare' or self.cloudflare_neuron_budget_confirmed is True))


class Ledger:
    """Durable call reservations and rate-limit holds shared across negotiations."""
    def __init__(self,path,session='phase5'):
        self.path = path
        self.session = session

    def reserve(self, provider, experiment, provider_limit):
        today=datetime.now(timezone.utc).date().isoformat()
        with sqlite3.connect(self.path,timeout=2,isolation_level=None) as db:
            db.execute('CREATE TABLE IF NOT EXISTS reservations(day TEXT, provider TEXT, experiment TEXT, session TEXT)')
            db.execute('CREATE TABLE IF NOT EXISTS rate_holds(provider TEXT PRIMARY KEY, until REAL)')
            db.execute('BEGIN IMMEDIATE')
            session_calls,provider_calls,experiment_calls=db.execute(
                'SELECT COUNT(CASE WHEN session=? THEN 1 END), '
                'COUNT(CASE WHEN provider=? AND day=? THEN 1 END), '
                'COUNT(CASE WHEN session=? AND experiment=? THEN 1 END) FROM reservations',
                (self.session,provider,today,self.session,experiment)).fetchone()
            hold=db.execute('SELECT until FROM rate_holds WHERE provider=?',(provider,)).fetchone()
            if session_calls>=48 or provider_calls>=provider_limit or experiment_calls>=12 or (hold and hold[0]>time.time()):
                db.execute('ROLLBACK')
                return False
            db.execute('INSERT INTO reservations VALUES (?,?,?,?)',(today,provider,experiment,self.session))
            db.execute('COMMIT')
            return True

    def rate_hold(self, provider, seconds):
        with sqlite3.connect(self.path,timeout=2) as db:
            db.execute('INSERT INTO rate_holds VALUES (?,?) ON CONFLICT(provider) DO UPDATE '
                       'SET until=MAX(rate_holds.until,excluded.until)',(provider,time.time()+seconds))
