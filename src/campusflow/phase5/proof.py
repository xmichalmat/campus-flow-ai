"""Separate proof-fixture runtime and post-run evaluator."""
from dataclasses import dataclass
from hashlib import sha256
from itertools import combinations, product
import json
from pathlib import Path
import time
from types import MappingProxyType
from typing import Literal

from pydantic import Field, TypeAdapter

from campusflow.benchmark.phase3_synthetic import deserialize
from campusflow.domain.models import Assignment, Campus, PeriodIndex, Priority, StrictModel
from campusflow.domain.views import ProblemView
from campusflow.phase4.dataset import Controls, Profile, Soft, require
from campusflow.solver.cp_sat import Limits, candidates, solve
from campusflow.validation.validator import validate_complete, validate_partial

ROOT = Path('experimental/phase5')
ASSIGNMENTS = TypeAdapter(tuple[Assignment, ...])


@dataclass(frozen=True)
class RuntimeCase:
    scenario_id: str
    seed: int
    campus: Campus
    initial: tuple[Assignment, ...]
    profiles: dict
    controls: Controls
    mutable: frozenset[str]
    terms: dict
    scenario_sha: str
    campus_sha: str


@dataclass(frozen=True)
class EvaluationOracle:
    reference: tuple[Assignment, ...]
    stated_minimum: int
    stated_count: int
    stated_consent_possible: bool


class Term(StrictModel):
    cost_if_moved: int = Field(ge=0)
    max_concession: int = Field(ge=0)
    preferred_day0_periods: tuple[PeriodIndex, ...]
    subject_priority: Priority
    nonpreferred_move_penalty: int = Field(default=0,ge=0)

    def move_cost(self, assignment):
        return self.cost_if_moved + (self.nonpreferred_move_penalty
                                    if assignment.day==0 and assignment.period not in self.preferred_day0_periods else 0)


class RepairInput(StrictModel):
    schema_version: Literal['campusflow-phase5-proof/1']
    scenario_id: str
    suite: Literal['dev','holdout']
    seed: int
    catalog: dict
    initial_draft: tuple[Assignment, ...]
    fixed_event_ids: tuple[str, ...]
    mutable_event_ids: tuple[str, ...]
    preferences: dict[str, Term]
    per_event_allowed_day0_periods: dict[str, tuple[PeriodIndex, ...]]
    catalog_sha256: str
    initial_sha256: str


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':')).encode()).hexdigest()


def checked_inputs(root=ROOT):
    path=root/'data/proof-manifest.json'
    entries=json.loads(path.read_text())['cases']
    require(len(entries)==15,'expected 15 proof fixtures')
    for index,entry in enumerate(entries,1):
        number=f'CF5-P{index:02}'
        require(entry['file']==number+'.json' and entry['id']==number
                and entry['suite']==('dev' if index<=8 else 'holdout'),'proof manifest identifiers')
        file=root/'data/proof-cases'/entry['file']
        require(sha256(file.read_bytes()).hexdigest()==entry['sha256'],'proof fixture digest mismatch')
        yield file,entry['suite']


def load_runtime(path):
    data=path.read_bytes()
    raw=json.loads(data)
    typed=RepairInput.model_validate_json(json.dumps({k:raw[k] for k in RepairInput.model_fields}))
    require(typed.scenario_id==path.stem,'proof file identity mismatch')
    require(digest(raw['catalog'])==typed.catalog_sha256 and digest(raw['initial_draft'])==typed.initial_sha256,
            'internal proof hashes mismatch')
    c=deserialize(typed.catalog)
    initial=typed.initial_draft
    mutable=frozenset(typed.mutable_event_ids)
    fixed=frozenset(typed.fixed_event_ids)
    require(not fixed&mutable and fixed|mutable==c.events.keys()
            and len(fixed)==len(typed.fixed_event_ids) and len(mutable)==len(typed.mutable_event_ids),
            'fixed and mutable IDs must partition events')
    require(len(initial)==len(c.events) and {a.event_id for a in initial}==c.events.keys()
            and all(a.room_id in c.rooms for a in initial),'invalid proof draft identities')
    owners={c.course(e).owner_agent_id for e in mutable}
    require(owners==typed.preferences.keys(),'proof utility owner mismatch')
    require(all(c.priority(e)==typed.preferences[c.course(e).owner_agent_id].subject_priority for e in mutable),
            'proof priority mismatch')
    for event,periods in typed.per_event_allowed_day0_periods.items():
        require(event in c.events and set(periods)=={a.period for a in candidates(c,event) if a.day==0},
                'day-zero metadata differs from hard domains')
    profiles={}
    for aid,a in c.agents.items():
        t=typed.preferences.get(aid)
        profiles[aid]=Profile(must_not_move_priority='P',concession_budget=t.max_concession if t else 0,
                              soft=Soft(preferred_buildings=(a.home_building_id,),
                                        preferred_periods=t.preferred_day0_periods if t else tuple(range(6)),
                                        avoid_days=(),gap_penalty=0))
    controls=Controls(max_rounds=8,max_coalition_agents=6,max_mutable_events=12,initial_candidate_count=3,
                      allow_priority_exception=True,require_owner_consent=True,require_subscriber_consent=True,
                      enable_counteroffers=True,enable_conditional_transactions=True,disabled_paid_api=True)
    return RuntimeCase(path.stem,typed.seed,c,initial,MappingProxyType(profiles),controls,mutable,
                       MappingProxyType(typed.preferences),sha256(data).hexdigest(),typed.catalog_sha256)


def load_oracle(path):
    raw=json.loads(path.read_bytes())
    cert=raw['proof_certificate']
    return EvaluationOracle(ASSIGNMENTS.validate_json(json.dumps(raw['reference_schedule'])),
                            cert['min_required_moving_agents'],len(cert['feasible_full_coalition_assignments']),
                            raw['expected']['unanimous_consent_possible'])


def moved_cost(case, assignments):
    initial={a.event_id:a for a in case.initial}
    costs=dict.fromkeys(case.terms,0)
    for a in assignments:
        owner=case.campus.course(a.event_id).owner_agent_id
        if a!=initial[a.event_id] and owner in costs:
            costs[owner]+=case.terms[owner].move_cost(a)
    return costs


def fixed_preserved(case, assignments):
    final={a.event_id:a for a in assignments}
    return all(final.get(a.event_id)==a for a in case.initial if a.event_id not in case.mutable)


def verify_proof(case, oracle):
    c=case.campus
    check=validate_complete(c,case.initial)
    require(len(check.conflicts)==1 and check.conflicts[0].kind=='room_overlap','expected one room overlap')
    for aid in c.agents:
        ids=set(c.owned(aid))
        require(validate_partial(c,tuple(a for a in case.initial if a.event_id in ids),ids).valid,
                'invalid owner-local schedule')
    require(validate_complete(c,oracle.reference).valid and fixed_preserved(case,oracle.reference),
            'invalid offline reference')
    owners=sorted(case.terms)
    records=[]
    feasible=[]
    for size in range(len(owners)+1):
        for subset in combinations(owners,size):
            scope=tuple(sorted(e for e in case.mutable if c.course(e).owner_agent_id in subset))
            fixed=tuple(a for a in case.initial if a.event_id not in scope)
            if validate_partial(c,fixed,{a.event_id for a in fixed}).conflicts:
                status='FIXED_CONFLICT'
            elif scope:
                result=solve(ProblemView(c,scope,None),fixed,limits=Limits(time.monotonic()+4,case.seed,1))
                status=result.status
                if status in ('OPTIMAL','FEASIBLE'):
                    trial=(*fixed,*result.assignments)
                    require(validate_complete(c,trial).valid and fixed_preserved(case,trial),'unverified CP-SAT proof')
            else:
                status='EMPTY_SCOPE_CONFLICT'
            records.append({'owners':subset,'events':scope,'status':status})
    fixed=tuple(a for a in case.initial if a.event_id not in case.mutable)
    for values in product(*(candidates(c,e) for e in sorted(case.mutable))):
        trial=(*fixed,*values)
        if validate_complete(c,trial).valid:
            feasible.append(trial)
    original={a.event_id:a for a in case.initial}
    required=min(len({c.course(a.event_id).owner_agent_id for a in trial if a!=original[a.event_id]})
                 for trial in feasible)
    consent=[a for a in feasible if all(cost<=case.terms[aid].max_concession for aid,cost in moved_cost(case,a).items())]
    require(all(r['status'] in ('INFEASIBLE','FIXED_CONFLICT','EMPTY_SCOPE_CONFLICT') for r in records[:-1])
            and records[-1]['status'] in ('OPTIMAL','FEASIBLE'),'CP-SAT did not certify the complete subset comparison')
    require(required==oracle.stated_minimum==len(owners) and len(feasible)==oracle.stated_count
            and bool(consent)==oracle.stated_consent_possible,'independent enumeration contradicts supplied certificate')
    return {'scenario':case.scenario_id,'minimum_moving_owners':required,'fixed_count':len(fixed),
            'subsets':records,'mathematically_feasible':True,'feasible_count':len(feasible),
            'consent_feasible_count':len(consent),'consent_feasible':bool(consent),'reference_valid':True}
