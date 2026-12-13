"""Sequential observed experiments sharing one canonical initial draft and quota ledger."""
from collections import Counter
from dataclasses import replace
from datetime import datetime
import csv
import hashlib
import importlib.metadata
import json
from pathlib import Path
import platform
import shutil
import time
import uuid
from zoneinfo import ZoneInfo
from campusflow.audit import atomic_json
from campusflow.config import Config,load_config
from campusflow.domain.loader import load,schedule,DEFAULT_DATA,source_integrity
from campusflow.benchmark.runner import execute
from campusflow.benchmark.scenarios import apply,load_case
from campusflow.providers.router import LLMRouter,PROMPT_VERSION
from campusflow.providers.base import RankingPolicy,ProviderError
from campusflow.providers.mock import MockProvider
from campusflow.validation.validator import validate_complete
from campusflow.validation.metrics import score
from campusflow.security import load_secrets,redact


def digest(path): return hashlib.sha256(Path(path).read_bytes()).hexdigest()

def enrich(root,c,report,eid,kind,perturbation=None):
    path=Path(report['path'])
    meta=json.loads((path/'metadata.json').read_text())
    initial=schedule(path/'initial_drafts.json');final=schedule(path/'final_draft.json')
    validation=validate_complete(c,final)
    if report['status']=='COMMITTED': assert validation.valid
    messages=[json.loads(l) for l in (path/'messages.jsonl').read_text().splitlines() if l]
    calls=[json.loads(l) for l in (path/'provider_calls.jsonl').read_text().splitlines() if l] if (path/'provider_calls.jsonl').exists() else []
    commit_ids={cid for m in messages if m['message_type']=='COMMIT' for cid in m['payload']['candidate_ids']}
    ranked=[r for r in calls if r.get('event_type')=='ranking_validated']
    influenced=sum(bool(commit_ids.intersection(r['ranked_candidate_ids'])) for r in ranked)
    duplicate_counts=Counter(a.event_id for a in final)
    solver_elapsed=sum(e.get('elapsed_s',0) for log in meta['solver_log'].values() for e in log)
    if meta.get('central_solver'): solver_elapsed+=meta['central_solver']['elapsed_s']
    proposal_ids={m['payload']['candidate']['candidate_id'] for m in messages if m['message_type']=='PROPOSE'}
    rejected={cid for m in messages if m['message_type']=='REJECT' for cid in m['payload']['candidate_ids']}
    metrics={**report,'experiment_id':eid,'kind':kind,'timestamp':datetime.now(ZoneInfo('Europe/Prague')).isoformat(),
       'dataset_hash':digest(DEFAULT_DATA/'catalog_manifest.json'),'prompt_version':PROMPT_VERSION,
       'agents':len(c.agents),'unique_subjects':len(c.courses),'memberships':sum(len(a.memberships) for a in c.agents.values()),
       'sections':len(c.sections),'teachers':len(c.teachers),'students':len(c.students),'rooms':len(c.rooms),
       'teaching_blocks':len(final),'missing_events':list(validation.missing_events),
       'duplicated_events':[k for k,v in duplicate_counts.items() if v>1],
       'moved_blocks':sum(a!=b for a,b in zip(sorted(initial,key=lambda a:a.event_id),sorted(final,key=lambda a:a.event_id))),
       'proposals_generated':len(proposal_ids),'proposals_committed':len(commit_ids),'proposals_rejected':len(rejected),
       'commit_messages':sum(m['message_type']=='COMMIT' for m in messages),
       'replanning_operations':sum(e.get('stage')=='repair' for log in meta['solver_log'].values() for e in log),
       'committed_decisions_ranked_by_llm':influenced,'live_causal_improvement_established':False,
       'initial_scheduling_runtime_s':meta.get('shared_preparation_s'),'solver_runtime_including_model_build_s':solver_elapsed,
       'negotiation_runtime_s':meta.get('repair_time_s') if report['mode'] in ['multi-rule','multi-llm'] else None,
       'termination_reason':meta['detail'] or report['status'],'global_validation':validation.as_dict(),
       'git_commit':None,'git_dirty':None,'git_reason':'no Git repository present',
       'initial_hash':meta['initial_draft_sha256'],'perturbation':perturbation,
       'reported_api_charge_usd':None,'estimated_api_cost_usd':0.0 if kind=='live_llm' else None,
       'cost_estimation_method':'documented free plan + attestation; no independent billing audit' if kind=='live_llm' else 'no cloud inference'}
    atomic_json(path/'observed-metrics.json',metrics)
    atomic_json(path/'validation.json',validation.as_dict())
    atomic_json(path/'configuration.json',meta['config'])
    atomic_json(path/'scenario.json',{'origin':'fresh E02 independent schedules' if not perturbation else 'separate immutable perturbation',
                                    'dataset_hash':metrics['dataset_hash'],'initial_hash':metrics['initial_hash'],'perturbation':perturbation})
    return metrics


def experiments(root='report-evidence'):
    root=Path(root);dest=root/'experiments';dest.mkdir(parents=True,exist_ok=True)
    load_secrets();c=load();assert source_integrity()
    base=load_config('config/phase2-local.toml')
    rule=Config.model_validate({**base.model_dump(),'run':{**base.run.model_dump(),'mode':'multi-rule'}})
    group=datetime.now(ZoneInfo('Europe/Prague')).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]
    entries=[];rows=[]
    def record(eid,mode,cc=c,initial=None,config=rule,provider=None,kind='offline',perturbation=None,prep_s=0.0,label=None):
        run_id=group+'-'+(label or eid)
        output=dest/eid
        try:
            report=execute(cc,mode,config,provider=provider,output=output,initial=initial,prep_s=prep_s,run_id=run_id)
            metrics=enrich(root,cc,report,eid,kind,perturbation)
            rows.append(metrics)
            entries.append({'experiment_id':eid,'run_id':run_id,'status':report['status'],'kind':kind,
                            'path':str(Path(report['path']).relative_to(root.resolve()))})
            print(eid,label or '',report['status'],report['initial_conflicts'],'->',report['final_conflicts'],flush=True)
            atomic_json(root/'run-manifest.json',{'group_id':group,'experiments':entries,'complete':False})
            return report
        except Exception as exc:
            path=output/run_id;path.mkdir(parents=True,exist_ok=True)
            atomic_json(path/'technical-error.json',{'status':'TECHNICAL_ERROR','error_type':type(exc).__name__})
            entries.append({'experiment_id':eid,'run_id':run_id,'status':'TECHNICAL_ERROR','error_type':type(exc).__name__,'kind':kind})
            print(eid,'TECHNICAL_ERROR',type(exc).__name__,flush=True)
            return None
    e02=record('E02','independent')
    if not e02 or not Path(e02['path'],'initial_drafts.json').exists(): raise RuntimeError('E02 preparation unavailable')
    initial=schedule(Path(e02['path'])/'initial_drafts.json')
    prep=json.loads(Path(e02['path'],'metadata.json').read_text())['shared_preparation_s']
    e03=record('E03','central',initial=initial,prep_s=prep)
    e04=record('E04','multi-rule',initial=initial,prep_s=prep)
    connectivity=json.loads((root/'providers/connectivity.json').read_text())['rows']
    passes={r['provider']:r['status']=='PASS' for r in connectivity}
    local_available=any(r['provider']=='ollama' and r.get('inventory',{}).get('available') for r in connectivity)
    if local_available:
        e05=record('E05','multi-llm',initial=initial,config=base,provider=LLMRouter(base),kind='live_llm',prep_s=prep)
    else:
        entries.append({'experiment_id':'E05','status':'SKIPPED','reason':'local E00 semantic/connectivity tests not PASS'})
    hetero=load_config('config/phase2-heterogeneous.toml')
    # The controlled mixed configuration is retained even if a provider fails; fail-closed
    # preflight/circuits produce a genuine recorded technical outcome, never a fallback.
    e06=record('E06','multi-llm',initial=initial,config=hetero,provider=LLMRouter(hetero),kind='live_llm',prep_s=prep)
    if e06 and e06['status'] not in ['PROVIDER_ERROR','INPUT_ERROR','LIMIT_REACHED']:
        record('E07','multi-llm',initial=initial,config=hetero,provider=LLMRouter(hetero),kind='live_llm',prep_s=prep)
    else: entries.append({'experiment_id':'E07','status':'SKIPPED','reason':'E06 had provider/technical/limit failure; no identical failed retries requested'})
    if e03 and e03['status']=='COMMITTED':
        committed=schedule(Path(e03['path'])/'schedule.json')
        mat=next(a for a in committed if a.event_id.startswith('MAT-'))
        change={'teacher_unavailable':{'teacher_id':'T01','day':mat.day,'period':mat.period}}
        cc,_=apply(c,change,committed)
        record('E08','multi-rule',cc,committed,perturbation=change)
        occupied=next((a for a in committed if c.rooms[a.room_id].room_type=='COMPUTER'),committed[0])
        outage={'closed_rooms':[occupied.room_id],'closed_slots':[{'day':occupied.day,'period':occupied.period}]}
        cc,_=apply(c,outage,committed)
        record('E09','multi-rule',cc,committed,perturbation=outage)
        impossible={'closed_rooms':['C101','C102']}
        cc,_=apply(c,impossible,committed)
        record('E10','multi-rule',cc,committed,perturbation=impossible)
    else:
        for eid in ['E08','E09','E10']: entries.append({'experiment_id':eid,'status':'SKIPPED','reason':'validated committed E03 start unavailable'})
    nc,ndraft,_=load_case(c,'N1')
    for label,script,fallback in [('abort',[ProviderError('simulated provider outage')],'abort'),
                                  ('fallback',[ProviderError('simulated provider outage')],'rule'),
                                  ('invalid-json',['bad','bad'],'abort')]:
        cfg=Config.model_validate({**rule.model_dump(),'llm':{**rule.llm.model_dump(),'provider':'mock','model':'','fallback':fallback},
                                   'free_tier':{**rule.free_tier.model_dump(),'enabled':False}})
        policy=RankingPolicy(cfg,adapters={('mock',''):MockProvider(script)})
        record('E11','multi-llm',nc,ndraft,cfg,policy,'failure_injection',label='E11-'+label,
               perturbation={'simulated_failure':label,'fixture':'N1','not_a_live_outage':True})
    # Successful full N1 transcript, same bounded candidate visibility for rule and LLM.
    demo_cfg=Config.model_validate({**base.model_dump(),'run':{**base.run.model_dump(),'max_combinations_per_round':1}})
    demo_rule=record('DEMO','multi-rule',nc,ndraft,demo_cfg,label='DEMO-rule',perturbation={'fixture':'N1','bounded_combinations':1})
    if local_available:
        record('DEMO','multi-llm',nc,ndraft,demo_cfg,LLMRouter(demo_cfg),'live_llm',label='DEMO-local',
               perturbation={'fixture':'N1','bounded_combinations':1})
    # Canonical fixtures copied once; perturbed cases store explicit modifications separately.
    shutil.copytree(DEFAULT_DATA,root/'dataset/campus-v2',dirs_exist_ok=True)
    atomic_json(root/'benchmark.json',{'group_id':group,'rows':rows})
    fields=['experiment_id','run_id','kind','status','initial_conflicts','final_conflicts','rounds','moved_blocks','calls','elapsed_s','initial_hash']
    with (root/'benchmark.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(rows)
    atomic_json(root/'run-manifest.json',{'group_id':group,'experiments':entries,'complete':True,
        'shared_initial_hash':json.loads(Path(e02['path'],'metadata.json').read_text())['initial_draft_sha256'],
        'dataset_hash':digest(DEFAULT_DATA/'catalog_manifest.json'),'canonical_sources_unchanged':source_integrity(),
        'recorded_provider_connectivity':'providers/connectivity.json'})
    atomic_json(root/'environment-sanitized.json',{'timestamp':datetime.now(ZoneInfo('Europe/Prague')).isoformat(),
        'python':platform.python_version(),'platform':platform.platform(),'git_commit':None,'git_dirty':None,'git_reason':'no .git',
        'versions':{p:importlib.metadata.version(p) for p in ['ortools','pydantic','httpx','pytest']},
        'prompt_version':PROMPT_VERSION,'canonical_sources_unchanged':source_integrity()})
    return rows


def rerun_local(root='report-evidence'):
    """Only affected local runs after the permutation fix; never overwrite prior observations."""
    root=Path(root);load_secrets();c=load();cfg=load_config('config/phase2-local.toml')
    manifest=json.loads((root/'run-manifest.json').read_text());bench=json.loads((root/'benchmark.json').read_text())
    e02=next(e for e in manifest['experiments'] if e['experiment_id']=='E02')
    source=root/e02['path'];initial=schedule(source/'initial_drafts.json')
    prep=json.loads((source/'metadata.json').read_text())['shared_preparation_s']
    group=datetime.now(ZoneInfo('Europe/Prague')).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]
    nc,ndraft,_=load_case(c,'N1')
    demo_cfg=Config.model_validate({**cfg.model_dump(),'run':{**cfg.run.model_dump(),'max_combinations_per_round':1}})
    for eid,cc,draft,config,perturb in [('E05',c,initial,cfg,None),('DEMO',nc,ndraft,demo_cfg,{'fixture':'N1','bounded_combinations':1})]:
        run_id=group+'-'+eid+'-v5'
        row=execute(cc,'multi-llm',config,provider=LLMRouter(config),output=root/'experiments'/eid,initial=draft,prep_s=prep if eid=='E05' else 0.0,run_id=run_id)
        metrics=enrich(root,cc,row,eid,'live_llm',perturb)
        bench['rows'].append(metrics)
        manifest['experiments'].append({'experiment_id':eid,'run_id':run_id,'status':row['status'],'kind':'live_llm','development_rerun':True,
                                       'path':str(Path(row['path']).relative_to(root.resolve()))})
        atomic_json(root/'benchmark.json',bench);atomic_json(root/'run-manifest.json',manifest)
        print(eid,'v5',row['status'],row['initial_conflicts'],'->',row['final_conflicts'],flush=True)
    fields=['experiment_id','run_id','kind','status','initial_conflicts','final_conflicts','rounds','moved_blocks','calls','elapsed_s','initial_hash']
    with (root/'benchmark.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(bench['rows'])


def targeted_heterogeneous(root='report-evidence'):
    """Separate focused fixture: all five configurations, exactly two affected owners."""
    from campusflow.benchmark.scenarios import controlled
    from campusflow.domain.models import Assignment
    root=Path(root);load_secrets();c=load();cfg=load_config('config/phase2-heterogeneous.toml')
    manifest=json.loads((root/'run-manifest.json').read_text());bench=json.loads((root/'benchmark.json').read_text())
    e02=next(e for e in manifest['experiments'] if e['experiment_id']=='E02')
    original=schedule(root/e02['path']/'initial_drafts.json')
    prepared=json.loads((root/'providers/targeted-initial-fixture.json').read_text())
    draft=tuple(Assignment.model_validate(a) for a in prepared['initial_draft'])
    prep=prepared['preparation_s']
    anchors=tuple(Assignment.model_validate(a) for a in prepared['anchors'])
    fixture={'label':'focused heterogeneous shared-student P/P fixture; distinct from common E02 cohort',
             'anchors':[a.model_dump() for a in anchors],'active_expected_agents':['S1','S2'],
             'other_configured_agents':'S3-S5 remain configured but have no affected owned events; no inference expected'}
    group=datetime.now(ZoneInfo('Europe/Prague')).strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:6]
    for eid in ['E06','E07']:
        run_id=group+'-'+eid+'-targeted'
        router=LLMRouter(cfg)
        router.reviewed_context=json.loads((root/'providers/targeted-outbound-review.json').read_text())
        row=execute(c,'multi-llm',cfg,provider=router,output=root/'experiments'/eid,initial=draft,prep_s=prep,run_id=run_id)
        metrics=enrich(root,c,row,eid,'live_llm',fixture)
        bench['rows'].append(metrics)
        manifest['experiments'].append({'experiment_id':eid,'run_id':run_id,'status':row['status'],'kind':'live_llm',
            'targeted_fixture':True,'not_comparable_to_fresh_E02':True,'path':str(Path(row['path']).relative_to(root.resolve()))})
        atomic_json(root/'benchmark.json',bench);atomic_json(root/'run-manifest.json',manifest)
        print(eid,'targeted',row['status'],row['initial_conflicts'],'->',row['final_conflicts'],'invoked',row.get('invoked_agents'),flush=True)
        if row['status'] in ['PROVIDER_ERROR','INPUT_ERROR','LIMIT_REACHED']:
            if eid=='E06': manifest['experiments'].append({'experiment_id':'E07','status':'SKIPPED','reason':'targeted E06 technical failure'})
            break
    fields=['experiment_id','run_id','kind','status','initial_conflicts','final_conflicts','rounds','moved_blocks','calls','elapsed_s','initial_hash']
    with (root/'benchmark.csv').open('w',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=fields,extrasaction='ignore');writer.writeheader();writer.writerows(bench['rows'])
    atomic_json(root/'run-manifest.json',manifest)
