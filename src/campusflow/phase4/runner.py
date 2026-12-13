"""Phase 4 paired execution and raw evidence. Legacy entry points remain separate."""
from dataclasses import asdict, replace
import hashlib
import json
from pathlib import Path
import platform
import resource
import time

import ortools
from campusflow.audit import atomic_json
from campusflow.config import Config
from campusflow.coordination.adaptive import AdaptiveOrchestrator
from campusflow.coordination.dependencies import campus_hash, state_hash
from campusflow.domain.views import ProblemView
from campusflow.solver.cp_sat import Limits, candidates, solve
from campusflow.validation.validator import validate_complete

from .dataset import ROOT, digest, load_case, load_profile, require, suite_paths
from .engine import BUDGETS, Bargaining
from .strategy import MODEL, VERSION, Qwen
from .utility import Utilities

METHODS=('B1','B2','B3-mock','B3-Qwen','B4')
SOURCE_ROOT=Path(__file__).resolve().parents[3]


class Mock:
    kind='mock'

    def __init__(self):
        self.calls=[]

    def choose(self,context,deadline):
        return 'offer-1',None


def legacy_b1(case,settings,deadline):
    """Phase 3 single-owner algorithm using the common input and explicit trial limits."""
    cfg=Config.model_validate({
        'run':{'seed':case.seed,'max_rounds':case.controls.max_rounds,
               'max_candidates':case.controls.initial_candidate_count,'wall_timeout_s':settings.wall_seconds,
               'allow_priority_exception':False,'workers':1},
        'search':{'max_coalition_size':1,'max_mutable_events':case.controls.max_mutable_events,
                  'stage_timeout_s':settings.stage_seconds,'max_solver_calls':settings.solver_operations,
                  'cache':settings.cache,'hints':settings.hints},
    })
    solver=AdaptiveOrchestrator(case.campus,cfg,coalitions=False)
    result=solver.run(case.initial,deadline)
    trace=[{**x,'phases':[{'status':p} for p in x['phases']]} for x in solver.solver_log]
    return result.status,result.final,solver.messages,trace,[t.model_dump(mode='json') for t in solver.transactions],solver.metrics(case.initial,result.final)


def run_case(case, method, settings, output, fault=None, strategy=None):
    require(method in METHODS,'unknown method')
    target=output/case.scenario_id/method/str(case.seed)
    target.mkdir(parents=True,exist_ok=False)
    start=time.monotonic()
    cpu=time.process_time()
    deadline=start+settings.wall_seconds
    campus=case.campus
    config=asdict(settings)
    encoded=json.dumps(config,sort_keys=True,separators=(',',':')).encode()
    hashes={'scenario':case.scenario_sha,'base_catalog':case.campus_sha,'effective_campus':campus_hash(campus),
            'initial':state_hash(case.initial),'config':hashlib.sha256(encoded).hexdigest()}
    run_id=f'{case.scenario_id}/{method}/{case.seed}/{settings.budget}'
    atomic_json(target/'input-hashes.json',hashes)
    atomic_json(target/'config.json',{'settings':config,'seed':case.seed,'workers':1,
                'scenario_policy':case.controls.model_dump(mode='json'),
                'effective_priority_permission':settings.priority_exceptions and case.controls.allow_priority_exception,
                'model':MODEL if method=='B3-Qwen' else None,'prompt_version':VERSION,
                'ortools':ortools.__version__,'python':platform.python_version(),'git_commit':None,
                'platform':platform.platform(),'synthetic_fault':fault,'external_api_usd':0.0})
    atomic_json(target/'initial.json',[a.model_dump() for a in case.initial])
    initial=validate_complete(campus,case.initial)
    missing=[e for e in sorted(campus.events) if not candidates(campus,e)]
    final=case.initial
    messages, traces, impacts, calls, extra = [],[],[],[],{}
    if missing:
        status='INFEASIBLE_PROVEN'
        extra['proof']={'type':'required_event_has_no_compatible_placement','event_ids':missing}
    elif method=='B1':
        status,final,messages,traces,impacts,extra=legacy_b1(case,settings,deadline)
    elif method=='B4':
        utility=Utilities(campus,case.profiles,case.initial)
        phases=[]
        solution=solve(ProblemView.central(campus),reference=case.initial,limits=Limits(deadline,case.seed,1),
                       hints=case.initial if settings.hints else (),placement_cost=utility.placement_cost,
                       optimize_travel=False,phase_log=phases,compact_lex=True)
        traces=[{'status':solution.status,'lex_optimal':solution.lex_optimal,'phases':phases,'scope_size':len(campus.events)}]
        status={'INFEASIBLE':'INFEASIBLE_PROVEN','UNKNOWN':'SOLVER_UNKNOWN','MODEL_INVALID':'INPUT_ERROR'}.get(solution.status,'COMMITTED')
        if solution.assignments:
            final=solution.assignments
        if status=='INFEASIBLE_PROVEN':
            extra['proof']={'type':'full_central_cp_sat','phases':phases}
    else:
        if strategy is None:
            strategy=Qwen(settings.max_model_calls) if method=='B3-Qwen' else Mock() if method=='B3-mock' else None
        engine=Bargaining(case,settings,deadline,run_id,target/'draft-snapshot.json',strategy,fault)
        status=engine.run()
        final=engine.board.assignments
        messages,traces,impacts=engine.messages,engine.traces,engine.impacts
        calls=strategy.calls if strategy else []
        extra.update(engine.stats,rounds=engine.round,cache_hits=engine.cache.hits,cache_misses=engine.cache.misses)
        extra['candidate_discovery_wall_s']=engine.discovery_wall
        extra['bargaining_commits']=[m['transaction_id'] for m in messages if m['kind']=='COMMIT']
    check=validate_complete(campus,final)
    if status=='COMMITTED' and not check.valid:
        status='INPUT_ERROR'
        extra['invalid_commit_prevented']=True
    utility=Utilities(campus,case.profiles,case.initial)
    starting=utility.report(utility.start)
    quality=utility.report(utility.evaluate(final))
    phases=[p for t in traces for p in t.get('phases',[])]
    info={
        'scenario':case.scenario_id,'method':method,'budget':settings.budget,'seed':case.seed,'status':status,
        'initial_conflicts':len(initial.keys),'final_conflicts':len(check.keys),'valid':check.valid,
        'hashes':hashes,'wall_s':time.monotonic()-start,'process_cpu_s':time.process_time()-cpu,
        'process_peak_rss_native':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        'solver_operations':len(traces),'native_phases':len(phases),
        'solver_cpu_s':sum(p['cpu_s'] for p in phases) if phases and all('cpu_s' in p for p in phases) else None,
        'native_wall_s':sum(p['wall_s'] for p in phases) if phases and all('wall_s' in p for p in phases) else None,
        'discovery_and_solve_wall_s':sum(t.get('wall_s',t.get('elapsed_s',0)) for t in traces) if method!='B4' else None,
        'baseline_utility':starting,'quality':quality,'final_hash':state_hash(final),'committed_schedule':status=='COMMITTED',
        'llm_calls':len(calls),'llm_wall_s':sum(c.get('wall_s') or 0 for c in calls),
        'llm_input_tokens':sum(c['input_tokens'] for c in calls) if calls and all(c.get('input_tokens') is not None for c in calls) else None,
        'llm_output_tokens':sum(c['output_tokens'] for c in calls) if calls and all(c.get('output_tokens') is not None for c in calls) else None,
        'cloud_calls':0,'external_api_usd':0.0,'path':str(target),'extra':extra,
    }
    atomic_json(target/'final.json',[a.model_dump() for a in final])
    atomic_json(target/'validation.json',{'before':initial.as_dict(),'after':check.as_dict(),'published':status=='COMMITTED'})
    atomic_json(target/'candidate-impacts.json',impacts)
    atomic_json(target/'solver.json',traces)
    atomic_json(target/'model.json',calls)
    atomic_json(target/'metrics.json',info)
    with (target/'negotiation.jsonl').open('w') as stream:
        for msg in messages:
            stream.write(json.dumps(msg,ensure_ascii=False)+'\n')
    return info


def source_hashes():
    paths=[*SOURCE_ROOT.glob('src/campusflow/**/*.py'),
           *SOURCE_ROOT.glob('integrations/llm_http_templates/llm_http_templates/**/*.py'),
           *SOURCE_ROOT.glob('integrations/llm_http_templates/llm_http_templates/resources/**/*.json'),
           *SOURCE_ROOT.glob('tools/phase4_*.py'),SOURCE_ROOT/'pyproject.toml']
    return {str(p.relative_to(SOURCE_ROOT)):digest(p) for p in sorted(paths)}


def freeze(root, settings_by_budget, target, registration=None):
    paths=suite_paths(root,'holdout')
    lock={'holdout_manifest_sha256':digest(root/'data/scenarios/holdout-manifest.json'),
          'cases':{p.name:digest(p) for p in paths},'source':source_hashes(),
          'configuration':{k:asdict(v) for k,v in settings_by_budget.items()},
          'registration':registration}
    if target.exists():
        require(json.loads(target.read_text())==lock,'frozen source, data or settings changed')
    else:
        atomic_json(target,lock)
    return lock


def benchmark(root,suite,methods,settings,output,selected=()):
    profile=load_profile(root)
    results=[]
    for path in suite_paths(root,suite):
        if selected and path.stem not in selected:
            continue
        case, _ = load_case(path,profile)
        for method in methods:
            result=run_case(case,method,settings,output)
            print(case.scenario_id,settings.budget,method,result['status'],result['final_conflicts'],
                  round(result['wall_s'],2),flush=True)
            results.append(result)
    return results
