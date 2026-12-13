import hashlib
import json
from pathlib import Path
import time
import uuid
from campusflow.coordination.orchestrator import Orchestrator,RunResult
from campusflow.domain.views import ProblemView
from campusflow.domain.loader import DEFAULT_DATA
from campusflow.solver.cp_sat import solve,Limits,candidates
from campusflow.validation.validator import validate_complete
from campusflow.exports import export_run
from campusflow.benchmark.scenarios import load_case,SCENARIOS
from campusflow.audit import atomic_json


def execute(c,mode,config,scenario=None,suite='dev',provider=None,output='runs',initial=None,prep_s=0.0,run_id=None):
    start=time.monotonic()
    run_id=run_id or f'{time.strftime("%Y%m%d-%H%M%S")}-{mode}-{uuid.uuid4().hex[:8]}'
    path=Path(output)/run_id
    path.mkdir(parents=True,exist_ok=False)
    if provider is not None and hasattr(provider,'run_id'): provider.run_id=run_id
    deadline=start+config.run.wall_timeout_s
    orchestrator=Orchestrator(c,run_id,provider,config=config,output_path=path)
    case=None
    if scenario:
        c,initial,case=load_case(c,scenario,suite)
        timings_path=SCENARIOS/'preparation_timings.json'
        prep_s=json.loads(timings_path.read_text()).get(f'{suite}/{scenario}') if timings_path.exists() else None
        orchestrator=Orchestrator(c,run_id,provider,config=config,output_path=path)
    preparation_states=[]
    prepared_here=False
    central_solver=None
    if initial is None:
        prepared_here=True
        before=time.monotonic()
        initial,preparation_states=orchestrator.prepare(deadline,config.run.seed,config.run.workers)
        prep_s=time.monotonic()-before
    else:
        # Explicit cached/published full scenario draft, identical across all modes.
        for aid in c.agents:
            orchestrator.send('PUBLISH_DRAFT',aid,tuple(c.agents),0,0,
                assignments=tuple(a for a in initial if a.event_id in c.owned(aid)))
    atomic_json(path/'initial_drafts.json',[a.model_dump() for a in initial])
    structural=[e for e in sorted(c.events) if not candidates(c,e)]
    proof=None
    if structural:
        proof=dict(kind='zero_compatible_assignments',event_ids=structural)
        result=RunResult('INFEASIBLE_PROVEN',initial,initial,orchestrator.messages,detail='mandatory event has no compatible placement')
    elif len(initial)!=len(c.events):
        result=RunResult('LIMIT_REACHED' if time.monotonic()>=deadline else 'UNRESOLVED',initial,initial,
                         orchestrator.messages,detail='independent preparation incomplete')
    elif mode=='independent':
        result=RunResult('COMMITTED' if validate_complete(c,initial).valid else 'UNRESOLVED',initial,initial,orchestrator.messages)
    elif mode=='central':
        central_start=time.monotonic()
        r=solve(ProblemView.central(c),reference=initial,limits=Limits(deadline,config.run.seed,config.run.workers))
        central_solver={'status':r.status,'phases':list(r.phases),'lex_optimal':r.lex_optimal,'elapsed_s':time.monotonic()-central_start}
        status='COMMITTED' if r.status in ['OPTIMAL','FEASIBLE'] and r.assignments and validate_complete(c,r.assignments).valid else ('INFEASIBLE_PROVEN' if r.status=='INFEASIBLE' else 'LIMIT_REACHED' if r.status=='UNKNOWN' else 'INPUT_ERROR')
        if status=='INFEASIBLE_PROVEN': proof=dict(kind='complete_central_model',solver_status=r.status)
        result=RunResult(status,initial,r.assignments or initial,orchestrator.messages,detail=f'{r.status}; lex_optimal={r.lex_optimal}; phases={r.phases}',solver_calls=1)
    else:
        result=orchestrator.run(initial,deadline,config.run.seed,config.run.max_rounds,config.run.max_candidates,
                                config.run.max_combinations_per_round,config.run.allow_priority_exception,config.run.workers)
    if mode in ['independent','central'] or structural or len(initial)!=len(c.events):
        result.solver_calls+=sum(a.solver_calls for a in orchestrator.agents.values())
    metadata=dict(run_id=run_id,mode=mode,scenario=scenario,seed=config.run.seed,config=config.model_dump(),
                  elapsed_s=time.monotonic()-start,shared_preparation_s=prep_s,
                  repair_time_s=time.monotonic()-start-prep_s if prepared_here else time.monotonic()-start,
                  preparation_included_in_elapsed=prepared_here,central_solver=central_solver,
                  timing_policy='cached shared preparation reported separately; identical repair limits' if not prepared_here else 'end-to-end includes preparation',
                  preparation_solver_states=preparation_states,infeasibility_proof=proof,
                  solver_log={aid:agent.solver_log for aid,agent in orchestrator.agents.items()},
                  dataset_provenance=json.loads((DEFAULT_DATA/'provenance.json').read_text()),
                  initial_draft_sha256=hashlib.sha256(json.dumps([a.model_dump() for a in initial],sort_keys=True).encode()).hexdigest(),
                  scenario_sha256=hashlib.sha256((SCENARIOS/suite/f'{scenario}.json').read_bytes()).hexdigest() if scenario else None)
    metrics=export_run(path,c,result,metadata,provider)
    return dict(run_id=run_id,path=str(path.resolve()),mode=mode,scenario=scenario,status=result.status,**metrics)


def benchmark(c,config,suite,modes,output='runs',offline=False,allow_cloud=False):
    manifest_path=SCENARIOS/f'{suite}-manifest.json'
    manifest=json.loads(manifest_path.read_text())
    rows=[]
    if suite=='final':
        mapping={'max_rounds':'max_rounds','max_candidates':'max_candidates',
                 'max_combinations_per_round':'max_combinations_per_round','wall_timeout_s':'wall_timeout_s','workers':'workers'}
        if config.run.seed!=manifest['seed'] or config.run.allow_priority_exception or any(
                getattr(config.run,field)!=manifest['parameters'][key] for key,field in mapping.items()):
            raise ValueError('final evaluation parameters differ from frozen manifest; create a new version first')
    for entry in manifest['cases']:
        path=SCENARIOS/suite/entry['file']
        if hashlib.sha256(path.read_bytes()).hexdigest()!=entry['sha256']: raise ValueError('manifest hash mismatch')
        name=path.stem
        for mode in modes:
            try:
                provider=None
                if mode=='multi-llm':
                    from campusflow.providers.base import make_provider
                    kinds={config.llm.provider,*[x.get('provider',config.llm.provider) for x in config.agents.values()]}
                    if offline and kinds!={'mock'}: raise ValueError('offline benchmark forbids live providers')
                    provider=make_provider(config,allow_cloud)
                row=execute(c,mode,config,name,suite,provider=provider,output=output)
                spec=json.loads(path.read_text())
                row['feasibility']=spec['feasibility']
                rows.append(row)
            except Exception as exc:
                # Preserve a separate failed row, never silently drop a case.
                rows.append(dict(mode=mode,scenario=name,status='INPUT_ERROR',error=type(exc).__name__))
    report=dict(suite=suite,manifest_sha256=hashlib.sha256(manifest_path.read_bytes()).hexdigest(),rows=rows)
    report_path=Path(output)/f'benchmark-{suite}-{uuid.uuid4().hex[:8]}.json'
    atomic_json(report_path,report)
    return report_path,report
