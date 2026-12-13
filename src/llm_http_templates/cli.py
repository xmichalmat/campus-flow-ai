import argparse,json,sys
from . import Renderer,HTTPClient,load_env,TemplateError

def main(argv=None):
    p=argparse.ArgumentParser();p.add_argument('command',choices=['list','render','smoke'])
    p.add_argument('--provider');p.add_argument('--model');p.add_argument('--dry-run',action='store_true')
    p.add_argument('--env',default='.env');p.add_argument('--authorization');p.add_argument('--health-check',action='store_true')
    args=p.parse_args(argv)
    try:
        load_env(args.env);r=Renderer()
        if args.command=='list':
            print(json.dumps(r.registry,indent=2));return 0
        if not args.provider: raise TemplateError('--provider required')
        values={'MODEL':args.model} if args.model else {}
        request=r.render(args.provider,values,dry_run=args.dry_run or args.command=='render')
        if args.command=='render' or args.dry_run:
            print(json.dumps(request.sanitized(),indent=2));return 0
        auth=json.load(open(args.authorization)) if args.authorization else {}
        result=HTTPClient(auth).call(request,health_check=args.health_check)
        print(json.dumps(result.as_dict(),indent=2));return 1 if result.error_category else 0
    except (TemplateError,OSError,ValueError):
        print(json.dumps({'error_category':'CONFIGURATION_ERROR','details':'Invalid or missing template/configuration; secret values suppressed'}));return 2
if __name__=='__main__': sys.exit(main())
