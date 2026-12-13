"""Phase 4 commands are isolated from the existing CLI defaults."""
import argparse
from dataclasses import replace
import json
from pathlib import Path

from .dataset import ROOT, load_case, load_profile, require, suite_paths, verify
from .engine import BUDGETS
from .runner import METHODS, benchmark, freeze, run_case


def add_parser(subparsers):
    parser=subparsers.add_parser('phase4')
    commands=parser.add_subparsers(dest='phase4_command',required=True)
    for name in ('verify','run','benchmark'):
        p=commands.add_parser(name)
        p.add_argument('--root',type=Path,default=ROOT)
        if name=='verify':
            continue
        p.add_argument('--output',type=Path,default=Path('runs/phase4'))
        p.add_argument('--budget',choices=BUDGETS,default='wall')
        p.add_argument('--consent',choices=('protective','permissive'),default='protective')
        p.add_argument('--priority-exceptions',action='store_true')
        p.add_argument('--frozen',action='store_true')
        if name=='run':
            p.add_argument('--scenario',required=True,type=Path)
            p.add_argument('--method',choices=(*METHODS,'B3'),default='B2')
        else:
            p.add_argument('--suite',choices=('dev','holdout'),required=True)
            p.add_argument('--methods',default='B1,B2,B3,B4')
            p.add_argument('--cases',nargs='+',default=[])


def execute(args):
    if args.phase4_command=='verify':
        print(json.dumps(verify(args.root),indent=2))
        return 0
    settings=replace(BUDGETS[args.budget],consent=args.consent,priority_exceptions=args.priority_exceptions)
    def canonical(method):
        return 'B3-mock' if method=='B3' else method
    if args.phase4_command=='run':
        suite=args.scenario.parent.name
        require(suite in ('dev','holdout') and args.scenario.resolve() in
                {p.resolve() for p in suite_paths(args.root,suite)},'scenario is outside the verified manifest')
        if suite=='holdout':
            require(args.frozen,'holdout requires --frozen')
            freeze(args.root,{args.budget:settings},args.output/'holdout-freeze.json')
        case,_=load_case(args.scenario,load_profile(args.root))
        row=run_case(case,canonical(args.method),settings,args.output/args.budget)
        print(json.dumps(row,indent=2))
        return 0 if row['status']=='COMMITTED' else 1
    methods=tuple(canonical(m.strip()) for m in args.methods.split(','))
    require(len(set(methods))==len(methods) and all(m in METHODS for m in methods),'invalid methods')
    paths=suite_paths(args.root,args.suite)
    require(set(args.cases)<={p.stem for p in paths},'unknown selected scenario')
    if args.suite=='holdout':
        require(args.frozen,'holdout requires --frozen')
        freeze(args.root,{args.budget:settings},args.output/'holdout-freeze.json')
    benchmark(args.root,args.suite,methods,settings,args.output/args.budget,args.cases)
    return 0
