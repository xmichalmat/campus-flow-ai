"""Offline-first, independently validated Phase 5 experiment runner."""
from collections import Counter
from dataclasses import asdict, fields, replace
from hashlib import sha256
import json
from pathlib import Path
import platform
import time

import ortools

from campusflow.audit import atomic_json
from campusflow.coordination.dependencies import campus_hash, state_hash
from campusflow.domain.views import ProblemView
from campusflow.phase4.engine import BUDGETS
from campusflow.phase4.runner import run_case as run_legacy
from campusflow.phase4.utility import Utilities, fairness
from campusflow.solver.cp_sat import Limits, candidates, solve
from campusflow.validation.validator import validate_complete, validate_partial

from .hybrid import Hybrid, HybridSettings
from .proof import digest, fixed_preserved, moved_cost

HISTORY = ('B1','B1+consent','B2-old','B2-hybrid','B4')
PROOF = ('B1+consent','B2-hybrid','B4','B4-consent')
LEGACY = {'B1':'B1','B2-old':'B2','B4':'B4'}
OUTPUT = Path('report-evidence-phase5')


def settings(budget, **overrides):
    return replace(HybridSettings(**asdict(BUDGETS[budget])),**({'priority_exceptions':True}|overrides))


def write_jsonl(path, rows):
    with path.open('w',encoding='utf-8') as stream:
        for row in rows:
            stream.write(json.dumps(row,ensure_ascii=False)+'\n')


def central(case, config, deadline, constrained):
    scope = tuple(sorted(case.mutable))
    fixed = tuple(a for a in case.initial if a.event_id not in case.mutable)
    if not validate_partial(case.campus,fixed,{a.event_id for a in fixed}).valid:
        return 'PROVEN_SCOPE_INFEASIBLE',case.initial,[{'status':'FIXED_CONFLICT','scope':scope}]
    initial = {a.event_id:a for a in case.initial}
    catalog = {}
    for event in scope:
        owner = case.campus.course(event).owner_agent_id
        term = case.terms[owner]
        if constrained and sum(case.campus.course(e).owner_agent_id==owner for e in scope)!=1:
            raise ValueError('exact consent encoding requires one mutable event per owner')
        catalog[event] = tuple(a for a in candidates(case.campus,event) if not constrained
                               or a==initial[event] or term.move_cost(a)<=term.max_concession)
    phases = []
    result = solve(ProblemView(case.campus,scope,None),fixed,reference=case.initial,
                   limits=Limits(deadline,case.seed,1),placement_catalog=catalog,
                   hints=case.initial if config.hints else (),phase_log=phases)
    trace = [{'status':result.status,'scope':scope,'phases':phases,'lex_optimal':result.lex_optimal,
              'scope_relative':True,'consent_encoded':constrained}]
    if result.status in ('OPTIMAL','FEASIBLE'):
        return 'COMMITTED',(*fixed,*result.assignments),trace
    code = {'INFEASIBLE':'SCOPED_CONSENT_INFEASIBLE' if constrained else 'PROVEN_SCOPE_INFEASIBLE',
            'UNKNOWN':'SOLVER_UNKNOWN','MODEL_INVALID':'INPUT_ERROR'}
    return code[result.status],case.initial,trace


def execute(case, method, config, output, *, certificate=None, strategy=None):
    if config.seed_override is not None:
        case = replace(case, seed=config.seed_override)
    scoped = hasattr(case,'mutable')
    if not scoped and method in LEGACY:
        compatible = replace(BUDGETS[config.budget],**{f.name:getattr(config,f.name)
                             for f in fields(BUDGETS[config.budget])})
        return run_legacy(case,LEGACY[method],compatible,output)
    target = output/case.scenario_id/method/str(case.seed)
    target.mkdir(parents=True,exist_ok=False)
    start,cpu = time.monotonic(),time.process_time()
    deadline = start+config.wall_seconds
    campus = case.campus
    initial = validate_complete(campus,case.initial)
    final = case.initial
    traces,messages,impacts = [],[],[]
    extra = {}
    run_id = '/'.join((case.scenario_id,method,str(case.seed),config.budget))
    lookup = {a.event_id:a for a in case.initial}
    hashes = {'scenario':case.scenario_sha,'base_catalog':case.campus_sha,'effective_campus':campus_hash(campus),
              'initial':state_hash(case.initial),'config':digest(asdict(config))}
    if method in ('B4','B4-consent') and scoped:
        status,final,traces = central(case,config,deadline,method=='B4-consent')
    elif not scoped and (missing := [e for e in sorted(campus.events) if not candidates(campus,e)]):
        status = 'PROVEN_GLOBAL_INFEASIBLE'
        extra['proof'] = {'type':'required_event_has_no_compatible_placement','event_ids':missing}
    else:
        engine = Hybrid(case,replace(config,local_only=method=='B1+consent' or config.local_only),
                        deadline,run_id,target/'draft-snapshot.json',strategy)
        status = engine.run()
        final = engine.board.assignments
        traces,messages,impacts = engine.traces,engine.messages,engine.impacts
        extra.update(engine.stats,rounds=engine.round,candidate_discovery_wall_s=engine.discovery_wall,
                     cache_hits=engine.cache.hits,cache_misses=engine.cache.misses,failures=dict(engine.denials))
        if (status!='COMMITTED' and certificate and not certificate['consent_feasible']
                and engine.denials['OWNER_VETO'] and config.consent=='protective'):
            extra['search_status'] = status
            status = 'CONSENT_BLOCKED'
    check = validate_complete(campus,final)
    fixed = fixed_preserved(case,final) if scoped else None
    if status=='COMMITTED' and (not check.valid or fixed is False):
        raise RuntimeError(f'independent final validation rejected {run_id}')
    if fixed is False:
        raise RuntimeError(f'fixed reservation changed in {run_id}')
    calls = strategy.router.calls if strategy else []
    contributions = {item['action_id'] for m in messages if m['kind']=='COMMIT'
                     for item in m['detail'].get('model_decisions',[])}
    for call in calls:
        call['selected_vote_on_commit'] = call['action_id'] in contributions
    prior = asdict(config)
    utility = Utilities(campus,case.profiles,case.initial)
    quality = utility.report(utility.evaluate(final))
    concessions = moved_cost(case,final) if scoped and case.terms else {a:r['concession'] for a,r in quality['local'].items()}
    phases = [p for t in traces for p in t.get('phases',[])]
    moved = [a for a in final if a!=lookup[a.event_id]]
    counts = Counter(campus.priority(a.event_id) for a in moved)
    metrics = {
        'scenario':case.scenario_id,'method':method,'budget':config.budget,'seed':case.seed,'status':status,
        'initial_conflicts':len(initial.keys),'final_conflicts':len(check.keys),'valid':check.valid,
        'committed_schedule':status=='COMMITTED','fixed_preserved':fixed,
        'mathematically_feasible':certificate['mathematically_feasible'] if certificate else
                                False if 'proof' in extra else True if status=='COMMITTED' else None,
        'consent_feasible':certificate['consent_feasible'] if certificate else
                          True if status=='COMMITTED' and method not in ('B4','B1') and config.consent=='protective' else None,
        'hashes':hashes,'final_hash':state_hash(final),'path':str(target),
        'wall_s':time.monotonic()-start,'process_cpu_s':time.process_time()-cpu,
        'solver_operations':len(traces),'native_phases':len(phases),
        'solver_statuses':dict(Counter(t['status'] for t in traces)),
        'native_wall_s':sum(p['wall_s'] for p in phases) if phases and all('wall_s' in p for p in phases) else None,
        'solver_cpu_s':sum(p['cpu_s'] for p in phases) if phases and all('cpu_s' in p for p in phases) else None,
        'baseline_utility':utility.report(utility.start),'quality':quality,'owner_concessions':concessions,
        'concession_fairness':fairness(concessions.values()),
        'moved_events_by_priority':dict(counts),'moving_owner_count':len({campus.course(a.event_id).owner_agent_id for a in moved}),
        'candidate_pool_size':len(impacts),'search_escalations':sum(m['kind']=='REQUEST_BLOCKERS' for m in messages),
        'llm_calls':len(calls),'llm_wall_s':sum(c.get('wall_s') or 0 for c in calls),
        'llm_input_tokens':sum(c['input_tokens'] for c in calls) if calls and all(c.get('input_tokens') is not None for c in calls) else None,
        'llm_output_tokens':sum(c['output_tokens'] for c in calls) if calls and all(c.get('output_tokens') is not None for c in calls) else None,
        'cloud_calls':sum(c['provider']!='ollama' for c in calls),'external_api_usd':0.0,'extra':extra,
    }
    atomic_json(target/'config.json',{'run_id':run_id,'seed':case.seed,'workers':1,'settings':prior,
                'scenario_policy':case.controls.model_dump(mode='json'),'ortools':ortools.__version__,
                'python':platform.python_version(),'platform':platform.platform(),'external_api_usd':0.0,
                'model_assignment':strategy.router.manifest() if strategy else {},
                'effective_local_only':method=='B1+consent' or config.local_only,
                'state_constraints':{'mutable':sorted(case.mutable)} if scoped else None})
    atomic_json(target/'input-hashes.json',hashes)
    atomic_json(target/'initial.json',[a.model_dump() for a in case.initial])
    atomic_json(target/'final.json',[a.model_dump() for a in final])
    atomic_json(target/'validation.json',{'before':initial.as_dict(),'after':check.as_dict(),'published':status=='COMMITTED',
                                        'fixed_preserved':fixed})
    atomic_json(target/'solver.json',traces)
    atomic_json(target/'candidate-impacts.json',impacts)
    atomic_json(target/'model.json',calls)
    if strategy:
        atomic_json(target/'decision-pools.json',strategy.decisions)
    write_jsonl(target/'negotiation.jsonl',messages)
    atomic_json(target/'metrics.json',metrics)
    return metrics


def freeze(root, output, registration):
    from .proof import checked_inputs
    paths = [*Path('src/campusflow/phase5').glob('*.py'),*Path('tools').glob('phase5_*.py'),
             *root.glob('config/*.json'),root/'data/proof-manifest.json',
             *(p for p,suite in checked_inputs(root) if suite=='holdout')]
    lock = {'files':{str(p):sha256(p.read_bytes()).hexdigest() for p in sorted(paths)},'registration':registration}
    if output.exists():
        old = json.loads(output.read_text())
        if digest(old)!=digest(lock):
            raise ValueError('frozen evaluation files or registration changed')
    else:
        atomic_json(output,lock)
