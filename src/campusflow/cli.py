import argparse
import json
import sys
from pathlib import Path
from campusflow.config import load_config
from campusflow.domain.loader import load,schedule,DEFAULT_DATA,source_integrity
from campusflow.validation.validator import validate_complete
from campusflow.benchmark.runner import execute,benchmark


def main(argv=None):
    parser=argparse.ArgumentParser(prog='campusflow')
    sub=parser.add_subparsers(dest='command',required=True)
    from campusflow.phase4.cli import add_parser
    add_parser(sub)
    ng=sub.add_parser('negotiate');ng.add_argument('--method',choices=['B0','B1','B2','B3','B4'],default='B2')
    ng.add_argument('--initial',required=True);ng.add_argument('--config');ng.add_argument('--output',default='runs/phase3')
    ng.add_argument('--strategy',choices=['mock','ollama'],default='ollama')
    ng.add_argument('--data-json',help='explicit separate synthetic dataset; canonical catalogs are unchanged')
    vd=sub.add_parser('validate-data');vd.add_argument('--data',default=str(DEFAULT_DATA))
    vs=sub.add_parser('validate-schedule');vs.add_argument('--schedule',required=True);vs.add_argument('--data',default=str(DEFAULT_DATA))
    for name in ['demo','benchmark','doctor']:
        p=sub.add_parser(name)
        p.add_argument('--config');p.add_argument('--dry-run',action='store_true');p.add_argument('--allow-cloud',action='store_true')
        p.add_argument('--json',action='store_true')
        if name!='doctor':
            p.add_argument('--seed',type=int);p.add_argument('--output',default='runs');p.add_argument('--wall-timeout',type=float)
            p.add_argument('--allow-priority-exception',action='store_true')
        if name=='demo':
            p.add_argument('--mode',choices=['independent','central','multi-rule','multi-llm'])
            p.add_argument('--scenario');p.add_argument('--suite',choices=['dev','final'],default='dev')
        if name=='benchmark':
            p.add_argument('--suite',choices=['dev','final'],default='dev')
            p.add_argument('--modes',default='independent,central,multi-rule');p.add_argument('--offline',action='store_true')
    args=parser.parse_args(argv)
    try:
        if args.command=='phase4':
            from campusflow.phase4.cli import execute as execute_phase4
            return execute_phase4(args)
        if args.command=='negotiate':
            from campusflow.benchmark.phase3 import execute as phase3_execute
            from campusflow.agents.strategic import StrategyPolicy
            config=load_config(args.config);strategy=None
            if args.method=='B3':
                from campusflow.providers.strategic import ScriptedStrategicProvider,LocalStrategicProvider
                provider=ScriptedStrategicProvider() if args.strategy=='mock' else LocalStrategicProvider(config)
                strategy=StrategyPolicy(provider,config.search.decision_gate,config.llm.max_calls)
            if args.data_json:
                from campusflow.benchmark.phase3_synthetic import deserialize
                campus=deserialize(json.loads(Path(args.data_json).read_text()))
            else: campus=load()
            row=phase3_execute(campus,schedule(args.initial),config,args.method,args.output,strategy)
            print(json.dumps(row,indent=2));return 0 if row['status']=='COMMITTED' else 1
        if args.command=='validate-data':
            c=load(args.data)
            if not source_integrity(): raise ValueError('source document hash changed')
            print(json.dumps(dict(valid=True,buildings=len(c.buildings),rooms=len(c.rooms),events=len(c.events),students=len(c.students))))
            return 0
        if args.command=='validate-schedule':
            result=validate_complete(load(args.data),schedule(args.schedule))
            print(json.dumps(result.as_dict(),indent=2));return 0 if result.valid else 1
        config=load_config(args.config)
        updates={}
        if getattr(args,'seed',None) is not None: updates['seed']=args.seed
        if getattr(args,'wall_timeout',None) is not None: updates['wall_timeout_s']=args.wall_timeout
        if getattr(args,'allow_priority_exception',False): updates['allow_priority_exception']=True
        # Revalidate command-line overrides (model_copy would skip bounds validation).
        config=type(config).model_validate({**config.model_dump(),'run':{**config.run.model_dump(),**updates}})
        if args.dry_run:
            print(json.dumps(dict(dry_run=True,config=config.model_dump(),provider_called=False),indent=2));return 0
        if args.command=='doctor':
            from campusflow.providers.base import doctor
            print(json.dumps(doctor(config,args.allow_cloud),indent=2));return 0
        c=load()
        if args.command=='benchmark':
            modes=args.modes.split(',')
            if set(modes)-{'independent','central','multi-rule','multi-llm'}:
                raise ValueError('unknown benchmark mode')
            path,report=benchmark(c,config,args.suite,modes,args.output,args.offline,args.allow_cloud)
            print(json.dumps(dict(report=str(path.resolve()),rows=report['rows']),indent=2))
            return 0 # Failed experimental cases are recorded in report, not CLI input errors.
        mode=args.mode or config.run.mode.replace('_','-')
        provider=None
        if mode=='multi-llm':
            from campusflow.providers.base import make_provider
            provider=make_provider(config,args.allow_cloud)
        report=execute(c,mode,config,args.scenario,args.suite,provider,args.output)
        print(json.dumps(report,indent=2))
        return 0 if report['status']=='COMMITTED' else 1
    except (ValueError,OSError) as exc:
        # Avoid reflecting provider bodies, keys or raw headers in user errors.
        from campusflow.providers.base import ProviderError
        from pydantic import ValidationError
        error='invalid input schema at '+','.join('.'.join(map(str,e['loc'])) for e in exc.errors()) if isinstance(exc,ValidationError) else str(exc)
        from campusflow.providers.base import redact
        print(json.dumps(dict(status='PROVIDER_ERROR' if isinstance(exc,ProviderError) else 'INPUT_ERROR',error=redact(error))),file=sys.stderr)
        return 2

if __name__=='__main__': sys.exit(main())
