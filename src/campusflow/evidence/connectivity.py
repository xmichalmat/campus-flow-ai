import json
import time
from pathlib import Path
from campusflow.config import load_config
from campusflow.domain.loader import load
from campusflow.domain.views import ProblemView
from campusflow.solver.candidates import generate_options
from campusflow.benchmark.scenarios import load_case
from campusflow.providers.base import PolicyResponse,ProviderError,validate_response
from campusflow.providers.router import LLMRouter,PROMPT_VERSION
from campusflow.providers.free_policy import SOURCES,VERIFIED_ON
from campusflow.providers.response import ProviderFailure
from campusflow.security import redact
from campusflow.audit import atomic_json
from campusflow.validation.validator import validate_complete


def decision_fixture():
    c,initial,_=load_case(load(),'N1')
    options=[]
    for owner,event in [('S4','GIS-01-E1'),('S1','PROG-01-E1')]:
        offered=generate_options(ProblemView.for_agent(c,owner),initial,initial,0,{event},set(),time.monotonic()+10,k=1)
        option=offered[0]
        state={a.event_id:a for a in initial}
        state.update({ch.new_assignment.event_id:ch.new_assignment for ch in option.changes})
        assert validate_complete(c,tuple(state.values())).valid
        options.append(option)
    candidates=[{'candidate_id':x.candidate_id,'local_score':list(x.local_score),
                 'changes':[ch.model_dump() for ch in x.changes],
                 'moves_by_priority':dict(zip(['P','PV','V'],x.local_score[:3])),
                 'priorities':{ch.new_assignment.event_id:c.priority(ch.new_assignment.event_id) for ch in x.changes}}
                for x in options]
    return candidates


def connectivity(root='report-evidence',only=None):
    root=Path(root);dest=root/'providers';dest.mkdir(parents=True,exist_ok=True)
    config=load_config('config/phase2-heterogeneous.toml')
    router=LLMRouter(config,log_path=dest/'E00-calls.jsonl')
    fixture=decision_fixture()
    atomic_json(dest/'E00-decision-fixture.json',{'base_revision':0,'candidates':fixture,'expected_first':fixture[0]['candidate_id'],
                                              'provenance':'Both full N1 alternatives independently validated; no commit is performed by E00.'})
    previous=json.loads((dest/'connectivity.json').read_text())['rows'] if only and (dest/'connectivity.json').exists() else []
    rows=[r for r in previous if r['provider'] not in only] if only else []
    for aid in ['S1','S2','S3','S4','S5']:
        provider,model=router.selection(aid)
        if only and provider not in only: continue
        row={'run_id':router.run_id,'prompt_version':PROMPT_VERSION,'agent_id':aid,'provider':provider,'requested_model':model,'status':'FREE_TIER_UNVERIFIED',
             'tests':[],'official_source':SOURCES.get(provider,'https://docs.ollama.com/api/chat'),
             'eligibility_reviewed_on':VERIFIED_ON,'account_confirmation_source':'explicit user confirmation; see account-confirmations.json',
             'reported_charge_usd':None,'expected_external_cost_usd':0.0,'charge_independently_verified':False}
        try:
            row['inventory']=router.preflight(provider,model,time.monotonic()+25)
            for name,candidates in [('minimal',fixture[:1]),('priority_decision',fixture)]:
                context={'agent_id':aid,'base_revision':0,'candidates':candidates,
                         'task':'Rank all supplied alternatives. Prefer preserving P over preserving V; both repairs are solver-verified.'}
                start=time.monotonic()
                try:
                    result=router.decide(provider,model,context,PolicyResponse.model_json_schema(),time.monotonic()+65,'E00')
                    decision=validate_response(result.content,0,tuple(x['candidate_id'] for x in candidates))
                    if decision.ranked_candidate_ids[0]!=fixture[0]['candidate_id']: raise ProviderFailure('INVALID_RESPONSE',result.http_status)
                    row['tests'].append({'test':name,'status':'PASS','response':result.as_dict(),'validated_decision':decision.model_dump()})
                except ProviderError as exc:
                    row['tests'].append({'test':name,'status':getattr(exc,'category','INVALID_RESPONSE'),
                                         'http_status':getattr(exc,'http_status',None),'elapsed_s':time.monotonic()-start})
            row['status']='PASS' if all(t['status']=='PASS' for t in row['tests']) else next(t['status'] for t in row['tests'] if t['status']!='PASS')
        except ProviderError as exc:
            row['status']=getattr(exc,'category','INVALID_RESPONSE');row['http_status']=getattr(exc,'http_status',None)
        rows.append(row)
        rows.sort(key=lambda r:r['agent_id'])
        atomic_json(dest/'connectivity.json',{'experiment_id':'E00','rows':rows,'complete':len(rows)==5})
        print(f"E00 {aid} {provider} {model}: {row['status']}",flush=True)
    lines=['# E00 — živé testy připojení','',
           'PASS vyžaduje inventář, ověření free tarifu a oba skutečné strukturované testy včetně sémantiky priority.',
           'Očekávaná free-tier cena není nezávisle ověřené vyúčtování; neznámé účtování je null.','',
           '| Agent | Provider | Model | Stav |','|---|---|---|---|']
    lines += [f"| {r['agent_id']} | {r['provider']} | {r['requested_model']} | {r['status']} |" for r in rows]
    lines += ['','Raw evidence: connectivity.json, E00-calls.jsonl, E00-decision-fixture.json.']
    (dest/'connectivity.md').write_text('\n'.join(lines)+'\n')
    (dest/'free-tier-verification.md').write_text('''# Free-tier ověření — 20. 11. 2026

Uživatel potvrdil všechny čtyři požadované free plány v chatu; potvrzení je uloženo
v account-confirmations.json. Není to programové ověření aktivace fakturace. Katalog sám nestačí.
Router navíc vyžaduje níže doloženou eligibility, přesný model a inventář. OpenRouter kontroluje
/key is_free_tier a nulové ceny z /models, zakazuje routing fallback a nastavuje max_price=0.
Cloudflare bez Account ID nesmí odeslat žádnou inferenci. Žádné kredity ani billing nebyly aktivovány.

- Groq: https://console.groq.com/docs/rate-limits — GPT-OSS 120B i 20B jsou v Free Plan limits.
- Gemini: https://ai.google.dev/gemini-api/docs/pricing#gemini-3.8-flash — standard Free Tier má bezplatný vstup/výstup;
  používá se Developer API, nikoli Vertex. User confirmation: projekt bez placené fakturace.
- Cloudflare: https://developers.cloudflare.com/workers-ai/platform/pricing/ — GLM 4.7 Flash není paid-only model;
  Workers Free při vyčerpání free allowance odmítá další požadavky. Plán musí zůstat Workers Free.
- OpenRouter: https://openrouter.ai/google/gemma-4-31b-it:free a https://openrouter.ai/pricing — pouze explicitní :free varianta;
  runtime ověřuje nulový prompt/completion pricing i účet. https://openrouter.ai/docs/guides/routing/provider-selection
  dokládá max_price a zákaz provider fallbacks. Žádný openrouter/auto ani free router se nepoužívá.
- Ollama: existující qwen3.5:9b z lokálního inventáře, žádný download; https://docs.ollama.com/api/chat .

Veškeré skutečné výsledky jsou v connectivity.json. Odhad external cost=0 je podmíněný těmito
kontrolami; údaj reported_cost zůstává null, pokud jej provider nevrátí. Lokální hardware/energie se neoceňují.
Gemini 3.8 podle aktuální generateContent dokumentace nepodporuje temperature; parametr se neposílá
ani se nepředstírá skutečná temperature=0.01. Ostatní adaptéry odesílají 0.01.
''')
    return rows
