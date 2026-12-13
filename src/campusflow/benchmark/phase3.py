"""Separately selectable Phase 3 methods and reproducible audit artifacts."""
from dataclasses import asdict
import hashlib,json,time,uuid
from pathlib import Path
from campusflow.audit import atomic_json
from campusflow.coordination.adaptive import AdaptiveOrchestrator
from campusflow.coordination.dependencies import campus_hash,state_hash
from campusflow.agents.strategic import StrategyPolicy,PROMPT_VERSION
from campusflow.benchmark.runner import execute as legacy_execute
from campusflow.exports import export_run
from campusflow.validation.validator import validate_complete


def execute(c,initial,config,method='B2',output='runs/phase3',strategy=None,run_id=None):
    if method not in ['B0','B1','B2','B3','B4']: raise ValueError('unknown Phase 3 method')
    if method in ['B0','B4']:
        return legacy_execute(c,'multi-rule' if method=='B0' else 'central',config,initial=initial,output=output,run_id=run_id)
    start=time.monotonic();run_id=run_id or method+'-'+uuid.uuid4().hex[:12];path=Path(output)/run_id;path.mkdir(parents=True,exist_ok=False)
    if method=='B3' and strategy is None: raise ValueError('B3 requires an explicit strategic provider (mock or local Ollama)')
    policy=strategy or StrategyPolicy()
    provider_log_start=len(getattr(policy.provider,'log',[]))
    orchestrator=AdaptiveOrchestrator(c,config,run_id,path,policy,coalitions=method!='B1')
    result=orchestrator.run(tuple(initial),start+config.run.wall_timeout_s)
    meta={'run_id':run_id,'mode':method,'scenario':None,'seed':config.run.seed,'config':config.model_dump(),'elapsed_s':time.monotonic()-start,
        'shared_preparation_s':0.0,'repair_time_s':time.monotonic()-start,'preparation_included_in_elapsed':False,
        'initial_draft_sha256':state_hash(initial),'dataset_sha256':campus_hash(c),'solver_log':{},'git_commit':None,
        'protocol_version':'2','strategic_prompt_version':PROMPT_VERSION,'no_full_campus_coalition':all(len(x['mutable_events'])<=config.search.max_mutable_events for x in orchestrator.solver_log)}
    metrics=export_run(path,c,result,meta)
    details=orchestrator.metrics(initial,result.final)
    details.update(provider_kind='strategic_model' if policy.provider else 'none',strategic_provider=getattr(policy.provider,'kind',None),
                   final_validation=validate_complete(c,result.final).as_dict(),llm_usage=getattr(policy.provider,'log',[])[provider_log_start:])
    responses=[x['response'] for x in details['llm_usage'] if 'response' in x]
    details['calls']=policy.calls
    details['llm_input_tokens']=sum(x['input_tokens'] for x in responses) if responses and all(x.get('input_tokens') is not None for x in responses) else None
    details['llm_output_tokens']=sum(x['output_tokens'] for x in responses) if responses and all(x.get('output_tokens') is not None for x in responses) else None
    details['llm_latency_s']=sum(x.get('latency_s') or 0 for x in responses) if responses else None
    details['valid_model_actions']=sum(x['source']=='model_action' for x in policy.log)
    details['invalid_model_actions']=policy.calls-details['valid_model_actions']
    atomic_json(path/'phase3-metrics.json',details)
    atomic_json(path/'solver-traces.json',orchestrator.solver_log)
    atomic_json(path/'search-traces.json',orchestrator.search_log)
    atomic_json(path/'coalition-transactions.json',[x.model_dump() for x in orchestrator.transactions])
    atomic_json(path/'strategic-decisions.json',policy.log)
    return {'run_id':run_id,'path':str(path.resolve()),'method':method,'status':result.status,**metrics,**details,
        'initial_hash':state_hash(initial),'dataset_hash':campus_hash(c),'termination_reason':result.detail or result.status}
