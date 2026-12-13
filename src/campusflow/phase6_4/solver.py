"""Bounded public CP-SAT with exact same-day chronological consecutive travel."""
from collections import defaultdict
from dataclasses import dataclass,field
from itertools import combinations
import time

from ortools.sat.python import cp_model

from .checker import validate_schedule
from .domain import Assignment
from .importer import Issue


class BuildLimit(RuntimeError):
    pass


@dataclass(frozen=True)
class Options:
    seconds:float=8
    seed:int=64
    max_placements:int=240_000
    max_constraints:int=480_000
    max_arcs:int=320_000
    operations:int=25
    indexed:bool=True
    retain_existing:bool=False

    def __post_init__(self):
        if not 0<self.seconds<=600 or min(self.max_placements,self.max_constraints,self.max_arcs,self.operations)<1:
            raise ValueError("invalid run limits")


@dataclass(frozen=True)
class Terms:
    avoid_slots:frozenset=frozenset()
    protect_events:frozenset=frozenset()
    required_room:str|None=None
    max_mandatory_moves:int|None=None
    objective:str="MIN_DISRUPTION"

    def __post_init__(self):
        if self.objective not in {"MIN_DISRUPTION","FEASIBILITY"}:
            raise ValueError("unsupported objective")
        if self.max_mandatory_moves is not None and (type(self.max_mandatory_moves) is not int or self.max_mandatory_moves<0):
            raise ValueError("invalid mandatory movement limit")


@dataclass
class Result:
    status:str
    assignments:tuple=()
    metrics:dict=field(default_factory=dict)
    check:object=None

    @property
    def valid(self):
        return bool(self.check and self.check.valid)


class Domains:
    """Static domains are immutable across revisions. The cache belongs to one problem."""
    def __init__(self,problem,indexed=True):
        self.problem=problem
        self.indexed=indexed
        self.cache={}
        self.hits=0
        self.misses=0

    def get(self,event,guard=lambda:None):
        if self.indexed and event in self.cache:
            self.hits+=1
            return self.cache[event]
        self.misses+=1
        p=self.problem
        f=p.facts[event]
        rooms=p.entities["rooms"]
        n=len(f.students)
        out=[]
        for room_id in sorted(f.section.allowed_room_ids):
            guard()
            room=rooms[room_id]
            eq=room.equipment
            equipment={"BASIC":True,"COMPUTER":eq.pc_count>=n,"CHEMISTRY":eq.chemistry_count>=n,
                       "ELECTRO":eq.electro_count>=n and eq.isolated_circuit}
            if room.room_type!=f.course.room_type or room.capacity<n or not equipment[f.course.room_type]:
                continue
            if self.indexed:
                available=f.unavailable|p.room_unavailable[room_id]
            else:
                teacher=p.entities["teachers"][f.course.teacher_id]
                people=(teacher,room,*(p.entities["students"][s] for s in f.students))
                available={slot.key for person in people for slot in person.unavailable_slots}
            for day,period in p.slots:
                guard()
                if (day,period) not in available:
                    out.append(Assignment(event_id=event,day=day,period=period,room_id=room_id))
        answer=tuple(out)
        if self.indexed:
            self.cache[event]=answer
        return answer


def fixed_conflicts(problem,locks):
    return [v for v in validate_schedule(problem,locks.values(),partial=True,locks=locks).violations
            if v.rule!="H10" or len(locks)==len(problem.facts)]


def diagnose_domains(problem,deadline):
    domains=Domains(problem)
    if fixed_conflicts(problem,problem.locks):
        return (Issue("G5","LOCK_CONFLICT","existing_schedule.json",severity="WARNING"),),"INFEASIBLE"
    masks={}
    try:
        def guard():
            if time.monotonic()>=deadline:
                raise BuildLimit("IMPORT_DIAGNOSTIC_LIMIT")
        for e in problem.facts:
            available=domains.get(e,guard)
            if not available:
                return (Issue("G5","EMPTY_EVENT_DOMAIN","events.json",entity_id=e,severity="WARNING"),),"INFEASIBLE"
            masks[e]={a.key for a in available}
    except BuildLimit:
        return (Issue("G5","DIAGNOSTIC_TIMEOUT",severity="WARNING"),),"UNKNOWN"
    for events in problem.signatures:
        slots=set().union(*(masks[e] for e in events))
        if len(slots)<len(events):
            return (Issue("G5","PARTICIPANT_WORKLOAD_BOUND",severity="WARNING"),),"INFEASIBLE"
    for section in problem.entities["sections"].values():
        course=problem.entities["courses"][section.course_id]
        if course.distinct_days and course.blocks_per_section>len(problem.days):
            return (Issue("G5","DISTINCT_DAYS_BOUND","sections.json",entity_id=section.section_id,severity="WARNING"),),"INFEASIBLE"
    return (),"NOT_TESTED"


def solve_scope(problem,scope,fixed,*,options=Options(),domains=None,deadline=None,terms=Terms(),
                reference=(),excluded=(),quality_target=None,pareto=False,cancelled=lambda:False):
    """Solve an explicitly selected physical scope. The service layer owns permission checks."""
    started=time.monotonic()
    deadline=min(deadline,started+options.seconds) if deadline is not None else started+options.seconds
    stats={"placements":0,"variables":0,"constraints":0,"arcs":0,"native_calls":0,"signatures":0,
           "domain_s":0.,"build_s":0.,"native_s":0.,"validation_s":0.}
    domain_source=domains or Domains(problem,options.indexed)
    source_hits=domain_source.hits
    source_misses=domain_source.misses
    scope=tuple(sorted(scope))
    fixed=tuple(fixed)
    old={a.event_id:a for a in reference}
    ext={a.event_id:a for a in fixed}
    locks=problem.locks
    if (len(scope)!=len(set(scope)) or not set(scope)<=problem.facts.keys() or len(ext)!=len(fixed)
            or set(scope)&ext.keys() or any(ext.get(e)!=a for e,a in locks.items() if e not in scope)
            or not terms.protect_events<=set(scope) or any(e not in old for e in terms.protect_events)
            or not terms.avoid_slots<=set(problem.slots)
            or terms.required_room is not None and terms.required_room not in problem.entities["rooms"]
            or terms.max_mandatory_moves is not None and not set(scope)<=old.keys()):
        return Result("INVALID_SCOPE",metrics=stats)
    if any(v.rule in {"H01","H02","H03","H04","H08","H11"} for v in validate_schedule(
            problem,(*fixed,*(locks[e] for e in scope if e in locks)),partial=True).violations):
        return Result("INVALID_FIXED_ASSIGNMENT",metrics=stats)

    model=None
    stage="domain_s"
    stage_started=time.monotonic()
    clocks=0
    def guard(force=False):
        nonlocal clocks
        clocks+=1
        if not force and clocks%128:
            return
        if cancelled():
            raise BuildLimit("CANCELLED")
        if time.monotonic()>=deadline:
            raise BuildLimit("WALL_LIMIT")
        if model and (len(model.proto.constraints)>options.max_constraints or len(model.proto.variables)>options.max_placements
                      or stats["arcs"]>options.max_arcs):
            raise BuildLimit("MODEL_BUILD_LIMIT")

    def complete_stage(next_stage):
        nonlocal stage,stage_started
        now=time.monotonic()
        stats[stage]+=now-stage_started
        stage_started=now
        stage=next_stage

    def finish(status,assignments=(),check=None):
        complete_stage("wall_s")
        stats.update(wall_s=time.monotonic()-started,cache_hits=domain_source.hits-source_hits,
                     cache_misses=domain_source.misses-source_misses,scope=len(scope))
        if model:
            stats.update(variables=len(model.proto.variables),constraints=len(model.proto.constraints))
        return Result(status,assignments,stats,check)

    try:
        guard(True)
        placements={}
        for e in scope:
            available=domain_source.get(e,guard)
            values=tuple(a for a in available if (
                (e not in locks or a==locks[e]) and (e not in terms.protect_events or a==old[e])
                and a.key not in terms.avoid_slots and (terms.required_room is None or a.room_id==terms.required_room)))
            if not values:
                return finish("INFEASIBLE")
            placements[e]=values
            stats["placements"]+=len(values)
            if stats["placements"]>options.max_placements:
                return finish("RESOURCE_LIMIT")
        complete_stage("build_s")
        model=cp_model.CpModel()
        choices={e:tuple((a,model.new_bool_var("placement")) for a in values) for e,values in placements.items()}
        for members in choices.values():
            guard()
            model.add_exactly_one(v for _,v in members)
        by_event=choices|{a.event_id:((a,1),) for a in fixed}
        roombins=defaultdict(list)
        sessionbins=defaultdict(list)
        for e,members in by_event.items():
            f=problem.facts[e]
            for a,v in members:
                guard()
                roombins[a.room_id,a.day,a.period].append(v)
                if f.course.distinct_days:
                    sessionbins[f.section.section_id,a.day].append(v)
        for bins in (roombins,sessionbins):
            for values in bins.values():
                guard()
                if len(values)>1:
                    model.add(sum(values)<=1)
        quality=encode_attendance(problem,model,by_event,stats,guard,quality_target is not None)
        if quality_target is not None:
            enforce_quality(model,quality,quality_target,pareto)
        if terms.max_mandatory_moves is not None:
            model.add(sum(v for e,cs in choices.items() if problem.facts[e].priority=="P"
                          for a,v in cs if a!=old[e])<=terms.max_mandatory_moves)
        for alternative in excluded:
            locations={a.event_id:a for a in alternative}
            matches=[v for e,cs in choices.items() for a,v in cs if a==locations.get(e)]
            if set(locations)!=set(scope):
                return finish("INVALID_EXCLUSION")
            if len(matches)==len(scope):
                model.add(sum(matches)<len(scope))
        if terms.objective=="MIN_DISRUPTION":
            preference=[v for e,cs in choices.items() for a,v in cs if
                        (p:=problem.entities["teachers"][problem.facts[e].course.teacher_id].preferred_periods)
                        and a.period not in p]
            changes=[v for e,cs in choices.items() if e in old for a,v in cs if a!=old[e]]
            if preference or changes:
                model.minimize(sum(changes)*(len(scope)+1)+sum(preference))
        guard(True)
        complete_stage("native_s")
        solver=cp_model.CpSolver()
        solver.parameters.num_search_workers=1
        solver.parameters.random_seed=options.seed
        solver.parameters.max_memory_in_mb=1024
        solver.parameters.max_time_in_seconds=max(.0001,deadline-time.monotonic())
        stats["native_calls"]=1
        status=solver.solve(model)
        complete_stage("validation_s")
        if cancelled():
            return finish("CANCELLED")
        if status not in (cp_model.OPTIMAL,cp_model.FEASIBLE):
            result={cp_model.INFEASIBLE:"INFEASIBLE",cp_model.MODEL_INVALID:"MODEL_INVALID"}.get(
                       status,"WALL_LIMIT" if time.monotonic()>=deadline else "UNKNOWN")
            return finish(result)
        result=tuple(sorted((*fixed,*(a for cs in choices.values() for a,v in cs if solver.boolean_value(v))),
                            key=lambda a:a.event_id))
        check=validate_schedule(problem,result,partial=len(by_event)<len(problem.facts))
        if check.violations:
            return finish("INDEPENDENT_REJECTION",check=check)
        guard(True)
        return finish("OPTIMAL" if status==cp_model.OPTIMAL and model.has_objective() else "FEASIBLE",result,check)
    except BuildLimit as stop:
        return finish(str(stop))


def encode_attendance(problem,model,by_event,stats,guard,with_quality):
    """Bucket each unique attendance signature by day, period and building."""
    totals=[[],[],[]]
    rooms=problem.entities["rooms"]
    processed=set()
    for signature,people in problem.signatures.items():
        guard()
        relevant=tuple(e for e in signature if e in by_event)
        if not relevant:
            continue
        if not with_quality and relevant in processed:
            continue
        processed.add(relevant)
        stats["signatures"]+=1
        grouped=defaultdict(lambda:defaultdict(lambda:defaultdict(list)))
        for e in relevant:
            for a,v in by_event[e]:
                guard()
                grouped[a.day][a.period][rooms[a.room_id].building_id].append(v)
        weights=[sum(role==target for role,_ in people) for target in ("student","teacher")]
        for periods in grouped.values():
            ranks=[p for p in problem.chronology if p.period in periods]
            occupied={}
            building={}
            for p in ranks:
                values=periods[p.period]
                for b,terms in values.items():
                    building[p.period,b]=sum(terms)
                total=sum(v for group in values.values() for v in group)
                model.add(total<=1)
                occupied[p.period]=total
            for i,j in combinations(range(len(ranks)),2):
                guard()
                left,right=ranks[i],ranks[j]
                between=[occupied[ranks[k].period] for k in range(i+1,j)]
                gap=right.start_minute-left.end_minute
                for a in periods[left.period]:
                    for b in periods[right.period]:
                        guard()
                        travel=problem.travel[a][b]
                        if gap>=travel and not with_quality:
                            continue
                        x,y=building[left.period,a],building[right.period,b]
                        stats["arcs"]+=1
                        if gap<travel:
                            model.add(x+y<=1+sum(between))
                        elif with_quality and (gap or travel):
                            arc=model.new_bool_var("consecutive")
                            model.add(arc<=x)
                            model.add(arc<=y)
                            for middle in between:
                                model.add(arc+middle<=1)
                            model.add(arc>=x+y-1-sum(between))
                            totals[0].append(arc*(gap-travel)*weights[0])
                            totals[1].append(arc*(gap-travel)*weights[1])
                            totals[2].append(arc*travel*sum(weights))
    preference=sum(v for e,cs in by_event.items() for a,v in cs if
                   (p:=problem.entities["teachers"][problem.facts[e].course.teacher_id].preferred_periods)
                   and a.period not in p) if with_quality else 0
    return (*(sum(t) for t in totals),preference)


def enforce_quality(model,values,target,pareto):
    branches=[]
    for i,(current,bound) in enumerate(zip(values,target)):
        if pareto:
            model.add(current<=bound)
        branch=model.new_bool_var("quality_component_improves")
        model.add(current<bound).only_enforce_if(branch)
        if not pareto:
            for earlier in range(i):
                model.add(values[earlier]==target[earlier]).only_enforce_if(branch)
        branches.append(branch)
    model.add_bool_or(branches)


def solve(problem,*,mode,options=Options(),cancelled=lambda:False):
    if mode not in ("fresh","replan","validate_existing"):
        return Result("UNSUPPORTED_MODE")
    if mode=="fresh" and problem.locks:
        return Result("FRESH_BLOCKED_BY_LOCKS")
    if mode!="fresh" and problem.existing is None:
        return Result("EXISTING_SCHEDULE_REQUIRED")
    if mode=="validate_existing":
        return Result(None,problem.existing,check=validate_schedule(problem,problem.existing))
    if mode=="replan" and fixed_conflicts(problem,problem.locks):
        return Result("LOCK_CONFLICT")
    reference=problem.existing if mode=="replan" and options.retain_existing else ()
    return solve_scope(problem,problem.facts,(),options=options,reference=reference,cancelled=cancelled)
