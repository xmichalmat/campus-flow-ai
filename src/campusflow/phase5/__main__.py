"""Phase 5 command line. Live local inference requires an explicit subcommand."""
import argparse
from pathlib import Path

from .experiments import (
    REPS, cases, controls, gated_proof, history, local_models, lock, proof, run, verify,
)
from .runner import HISTORY, OUTPUT, settings


def main():
    parser=argparse.ArgumentParser(prog='python -m campusflow.phase5')
    parser.add_argument('--output',type=Path,default=OUTPUT)
    commands=parser.add_subparsers(dest='command',required=True)
    commands.add_parser('verify')
    commands.add_parser('freeze')
    proof_parser=commands.add_parser('proof')
    proof_parser.add_argument('split',choices=('dev','holdout'))
    history_parser=commands.add_parser('history')
    history_parser.add_argument('--workers',type=int,choices=(1,2,3),default=1)
    history_parser.add_argument('--repeats',type=int,choices=range(1,6),default=REPS)
    history_parser.add_argument('--methods',nargs='+',choices=HISTORY,default=HISTORY)
    commands.add_parser('controls')
    commands.add_parser('proof-gates')
    commands.add_parser('live-local')
    one=commands.add_parser('run')
    one.add_argument('scenario')
    one.add_argument('--budget',choices=('wall','operations'),default='wall')
    one.add_argument('--method',choices=(*HISTORY,'B4-consent'),default='B2-hybrid')
    one.add_argument('--progress',choices=('STRICT','IMPROVING'),default='STRICT')
    one.add_argument('--consent',choices=('protective','permissive'),default='protective')
    args=parser.parse_args()
    if args.command=='verify':
        verify(args.output)
    elif args.command=='freeze':
        lock(args.output)
    elif args.command=='proof':
        if args.split=='holdout':
            lock(args.output)
        proof(args.output,args.split)
    elif args.command=='history':
        history(args.output,args.repeats,args.workers,args.methods)
    elif args.command=='controls':
        controls(args.output)
    elif args.command=='proof-gates':
        lock(args.output)
        gated_proof(args.output)
    elif args.command=='live-local':
        lock(args.output)
        local_models(args.output)
    else:
        case=cases()[args.scenario]
        run(case,args.method,settings(args.budget,progress=args.progress,consent=args.consent),args.output)


if __name__=='__main__':
    main()
