"""Frozen Phase 5 cohorts and replayable run registration."""
from concurrent.futures import ProcessPoolExecutor
from dataclasses import asdict
from functools import lru_cache
import json
from pathlib import Path
import subprocess

from campusflow.audit import atomic_json
from campusflow.benchmark.phase3_synthetic import serialize
from campusflow.phase4.dataset import ROOT as HISTORY_ROOT, load_case, load_profile, suite_paths
from campusflow.phase4.engine import BUDGETS

from .controls import competing_preferences, padded_control
from .proof import ROOT, checked_inputs, load_oracle, load_runtime, verify_proof
from .routing import AgentModelRouter, Deliberation, assignment
from .runner import HISTORY, LEGACY, OUTPUT, PROOF, execute, freeze, settings

REPS = 3
LIVE_METHODS = ('B3-Qwen','B3-DeepSeek','B3-MultiLocal')
REGISTRATION = {
    'repeats_per_deterministic_budget':REPS,
    'seed_policy':'fixed supplied case seed, identical at every repeat',
    'budgets':{b:asdict(settings(b)) for b in BUDGETS},
    'historical_methods':HISTORY,
    'proof_methods':PROOF,
    'proof_references_observable_to_strategy':False,
    'gated_model_cohort':'all proof fixtures; no inference if gate closed',
    'matched_ambiguity_control':'CF5-X01-v1 derived from development P01',
    'models':LIVE_METHODS,
    'rotation_index_by_budget':{'wall':0,'operations':1},
    'fallback':True,
    'cloud_enabled':False,
    'external_api_cost_cap_usd':0,
}


@lru_cache
def historical():
    profile=load_profile(HISTORY_ROOT)
    return {p.stem:load_case(p,profile)[0]
            for suite in ('dev','holdout') for p in suite_paths(HISTORY_ROOT,suite)}


@lru_cache
def proof_paths():
    return {p.stem:(p,suite) for p,suite in checked_inputs()}


def cases():
    return historical() | {s:load_runtime(p) for s,(p,_) in proof_paths().items()} | {
        'CF5-X01-v1':competing_preferences(),
        'CF5-X02-v1':competing_preferences(veto=True),
        'CF4-X01-v1':padded_control(historical()['CF4-D10'].controls),
    }


def run(case, method, cfg, target, *, reuse=False, **kwargs):
    label=LEGACY.get(method,method) if case.scenario_id in historical() else method
    marker=target/case.scenario_id/label/str(case.seed)/'metrics.json'
    if marker.exists() and reuse:
        return json.loads(marker.read_bytes())
    result=execute(case,method,cfg,target,**kwargs)
    print(case.scenario_id,cfg.budget,method,result['status'],round(result['wall_s'],3),flush=True)
    return result


def _history_task(task):
    sid,method,budget,repeat,output=task
    return run(historical()[sid],method,settings(budget),output/'runs/history'/budget/f'rep{repeat}',reuse=True)


def history(output, repeats, workers, methods):
    tasks=[(sid,m,b,r,output) for b in BUDGETS for r in range(repeats) for sid in historical() for m in methods]
    if workers==1:
        for task in tasks:
            _history_task(task)
    else:
        with ProcessPoolExecutor(workers) as pool:
            for _ in pool.map(_history_task,tasks,chunksize=1):
                pass


def verify(output):
    docs=[]
    for file,suite in checked_inputs():
        docs.append({'split':suite,**verify_proof(load_runtime(file),load_oracle(file))})
    atomic_json(output/'proof-verification.json',docs)
    print('PASS',len(docs),'certified scoped cases;',sum(len(d['subsets']) for d in docs),'scope checks',flush=True)
    return docs


def proof(output, split):
    docs=[]
    for file,suite in checked_inputs():
        if split!=suite:
            continue
        case=load_runtime(file)
        # Compute independent proofs for reporting. Only the post-run classification receives the result.
        record=verify_proof(case,load_oracle(file))
        docs.append({'split':suite,**record})
        for budget in BUDGETS:
            for rep in range(REPS):
                for method in PROOF:
                    run(case,method,settings(budget),output/'runs/proof'/budget/f'rep{rep}',certificate=record,reuse=True)
    atomic_json(output/f'proof-verification-{split}.json',docs)


def controls(output):
    inputs=cases()
    selected=('CF5-X01-v1','CF5-X02-v1','CF4-D10','CF4-X01-v1')
    for sid in selected:
        c=inputs[sid]
        if sid!='CF4-D10':
            atomic_json(output/'controls'/f'{sid}.json',{'catalog':serialize(c.campus),
                        'initial':[a.model_dump() for a in c.initial],'mutable':sorted(c.mutable),
                        'profiles':{a:p.model_dump() for a,p in c.profiles.items()},
                        'terms':{a:t.model_dump() for a,t in c.terms.items()}})
        for budget in BUDGETS:
            for rep in range(REPS):
                variants={'counter-on':{},'counter-off':{'counteroffers_enabled':False}}
                if sid=='CF4-D10':
                    variants.update(permissive={'consent':'permissive'},improving={'progress':'IMPROVING'},
                                    no_b1={'b1_injection':False},no_hint_cache={'hints':False,'cache':False})
                for label,overrides in variants.items():
                    cfg=settings(budget,proof_counteroffer_control=sid=='CF5-X02-v1',**overrides)
                    run(c,'B2-hybrid',cfg,output/'runs/ablations'/label/budget/f'rep{rep}',reuse=True)


def local_models(output):
    # The CLI never performs discovery or inference in any offline subcommand.
    result=subprocess.run(['ollama','list'],capture_output=True,text=True,timeout=10,check=True)
    installed={line.split()[0] for line in result.stdout.splitlines()[1:] if line.strip()}
    from .routing import LOCAL
    inventory=sorted(installed&LOCAL)
    if not inventory:
        raise RuntimeError('none of the registered local models are installed')
    available=set(inventory)
    atomic_json(output/'provider-connectivity.json',{'ollama':{'installed_test_models':inventory,'endpoint':'loopback'},
                'cloud':{p:{'status':'SKIPPED','reason':'no current verified account grant and Phase 5 opt-in','calls':0}
                          for p in ('groq','cloudflare','openrouter','gemini')},'external_api_usd':0})
    manifest=[]
    c=competing_preferences()
    # Register exact mappings before the first request. Homogeneous modes are diagnostics only.
    for budget in BUDGETS:
        rotation=REGISTRATION['rotation_index_by_budget'][budget]
        for method in ('B2-hybrid',*LIVE_METHODS):
            mappings={} if method=='B2-hybrid' else assignment(c.campus.agents,method,rotation)
            enabled=all(m.name in available for aid,m in mappings.items() if aid in ('S1','S2'))
            manifest.append({'scenario':c.scenario_id,'budget':budget,'method':method,'rotation':rotation,
                             'enabled':enabled,'assignments':{a:asdict(m) for a,m in mappings.items()}})
    atomic_json(output/'multimodel-run-manifest.json',{'registration':REGISTRATION,'plans':manifest})
    for planned in manifest:
        if not planned['enabled']:
            continue
        budget,method=planned['budget'],planned['method']
        mappings={} if method=='B2-hybrid' else assignment(c.campus.agents,method,planned['rotation'])
        strategy=Deliberation(AgentModelRouter(mappings,available,experiment=f'{c.scenario_id}/{budget}/{method}'))
        run(c,method,settings(budget),output/'runs/model-paired'/budget,strategy=strategy,reuse=True)


def gated_proof(output):
    """Execute the registered local model modes in proof cases with a closed local gateway."""
    for file,_ in checked_inputs():
        case=load_runtime(file)
        for budget in BUDGETS:
            for method in LIVE_METHODS:
                mappings=assignment(case.campus.agents,method,REGISTRATION['rotation_index_by_budget'][budget])
                strategy=Deliberation(AgentModelRouter(mappings,(),experiment='proof-gate-offline'))
                run(case,method,settings(budget),output/'runs/proof-gate-offline'/budget,strategy=strategy,reuse=True)


def lock(output):
    freeze(ROOT,output/'holdout-freeze.json',REGISTRATION)
