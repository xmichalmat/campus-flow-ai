"""Sparse CP-SAT engine shared by isolated local solvers and explicit central baseline."""
from collections import defaultdict
from dataclasses import dataclass
from itertools import combinations
import time
from ortools.sat.python import cp_model
from campusflow.domain.models import Assignment
from campusflow.validation.validator import validate_partial

STATUSES = {cp_model.OPTIMAL:'OPTIMAL',cp_model.FEASIBLE:'FEASIBLE',cp_model.INFEASIBLE:'INFEASIBLE',
            cp_model.UNKNOWN:'UNKNOWN',cp_model.MODEL_INVALID:'MODEL_INVALID'}

@dataclass(frozen=True)
class Limits:
    deadline: float
    seed: int = 42
    workers: int = 1

@dataclass(frozen=True)
class SolverResult:
    status: str
    assignments: tuple[Assignment, ...] = ()
    lex_optimal: bool = False
    phases: tuple[str, ...] = ()
    detail: str = ''


def compatible(c, event, a):
    course,room = c.course(event),c.rooms[a.room_id]
    slot=(a.day,a.period)
    return (room.room_type==course.room_type and room.capacity>=len(c.students_for(event))
            and slot not in {(x.day,x.period) for x in room.unavailable_slots}
            and slot not in {(x.day,x.period) for x in c.teachers[course.teacher_id].unavailable_slots}
            and all(slot not in {(x.day,x.period) for x in c.students[s].unavailable_slots}
                    for s in c.students_for(event)))


def candidates(c, event):
    return tuple(a for d in c.calendar.days for p in range(len(c.calendar.periods))
                 for r in sorted(c.rooms)
                 if compatible(c,event,a:=Assignment(event_id=event,room_id=r,day=d,period=p)))


def solve(view, fixed_external_assignments=(), locks=(), reference=(), limits=None, forbidden=(), *, placement_catalog=None, hints=(),
          placement_cost=None, optimize_travel=True, phase_log=None, compact_lex=False,
          static_constraints=None, feasibility_only=False):
    c=view.campus
    limits=limits or Limits(time.monotonic()+120)
    if time.monotonic()>=limits.deadline: return SolverResult('UNKNOWN',detail='deadline before model')
    own=set(view.event_ids)
    if not own<=set(c.events) or len(own)!=len(view.event_ids):
        return SolverResult('MODEL_INVALID',detail='unknown or duplicate local event')
    if any(a.event_id not in c.events or a.room_id not in c.rooms for a in (*fixed_external_assignments,*locks)):
        return SolverResult('MODEL_INVALID',detail='unknown reservation')
    if view.agent_id and any(c.course(e).owner_agent_id!=view.agent_id for e in own):
        return SolverResult('MODEL_INVALID',detail='foreign event in local view')
    external=tuple(a for a in fixed_external_assignments if a.event_id not in own)
    lock={a.event_id:a for a in locks}
    if not set(lock)<=own: return SolverResult('MODEL_INVALID',detail='foreign lock')
    model=cp_model.CpModel()
    choices={}
    x={}
    for e in sorted(own):
        cs=(lock[e],) if e in lock and compatible(c,e,lock[e]) else (() if e in lock else (placement_catalog[e] if placement_catalog is not None else candidates(c,e)))
        if placement_catalog is not None and any(a.event_id!=e or not compatible(c,e,a) for a in cs):
            return SolverResult('MODEL_INVALID',detail='invalid cached placement')
        choices[e]=cs
        x[e]=[model.new_bool_var(f'{e}:{a.day}:{a.period}:{a.room_id}') for a in cs]
        model.add_exactly_one(x[e])
    hinted={a.event_id:a for a in hints}
    for e in sorted(own & hinted.keys()):
        for a,v in zip(choices[e],x[e]): model.add_hint(v,int(a==hinted[e]))
    # Aggregate local booleans by event/slot/building, avoiding candidate Cartesian products.
    y={}
    slots={}
    dayvars={}
    for e in sorted(own):
        by=defaultdict(list)
        bs=defaultdict(list)
        ds=defaultdict(list)
        for a,v in zip(choices[e],x[e]):
            by[a.day,a.period,c.rooms[a.room_id].building_id].append(v)
            bs[a.day,a.period].append(v)
            ds[a.day].append(v)
        for k,vs in by.items():
            v=model.new_bool_var(f'y:{e}:{k}')
            model.add(v==sum(vs)); y[e,*k]=v
        for k,vs in bs.items(): slots[e,*k]=sum(vs)
        for d,vs in ds.items(): dayvars[e,d]=sum(vs)
    # Room and global identity resource reservations. Ignore pure external conflicts.
    resource=defaultdict(list)
    reserved=set()
    def keys(a):
        return [('room',a.room_id,a.day,a.period),('teacher',c.course(a.event_id).teacher_id,a.day,a.period),
                *[('student',s,a.day,a.period) for s in sorted(c.students_for(a.event_id))]]
    for a in external: reserved.update(keys(a))
    for e in sorted(own):
        for a,v in zip(choices[e],x[e]):
            for key in keys(a): resource[key].append(v)
    # Deduplicate equivalent student constraints using the literal vector.
    seen=set()
    for k,vs in resource.items():
        signature=(tuple(v.index for v in vs),k in reserved)
        if signature in seen: continue
        seen.add(signature)
        model.add(sum(vs)<=int(k not in reserved))
    all_ids=sorted(own|{a.event_id for a in external})
    shared={}
    for a,b in combinations(all_ids,2):
        shared[a,b]=(c.course(a).teacher_id==c.course(b).teacher_id or bool(c.students_for(a)&c.students_for(b)))
        if a in own and b in own and c.events[a].section_id==c.events[b].section_id:
            for d in c.calendar.days:
                model.add(dayvars.get((a,d),0)+dayvars.get((b,d),0)<=1)
    for e in sorted(own):
        for a in external:
            if c.events[e].section_id==c.events[a.event_id].section_id:
                model.add(dayvars.get((e,a.day),0)==0)
    yitems=defaultdict(list)
    for (e,d,p,b),v in y.items(): yitems[e].append((d,p,b,v))
    # Travel disallowed pairs: at most 20 minutes, so only adjacent slots can violate.
    for ea,eb in combinations(all_ids,2):
        if not shared[ea,eb] or not ({ea,eb}&own): continue
        def placements(e):
            if e in own: return yitems[e]
            return [(a.day,a.period,c.rooms[a.room_id].building_id,1) for a in external if a.event_id==e]
        for d,p,b,v in placements(ea):
            for dd,pp,bb,vv in placements(eb):
                if d!=dd or abs(p-pp)!=1: continue
                first,last=sorted([p,pp])
                gap=c.calendar.periods[last].start_minute-c.calendar.periods[first].end_minute
                if gap<c.buildings[b].travel_minutes[bb]: model.add(v+vv<=1)
    for previous in forbidden:
        matching=[]
        for e in sorted(own):
            old=next((a for a in previous if a.event_id==e),None)
            matching += [v for a,v in zip(choices[e],x[e]) if a==old]
        if len(matching)==len(own): model.add(sum(matching)<=len(own)-1)
    ref={a.event_id:a for a in reference}
    if static_constraints is not None:
        static_constraints(model, choices, x, slots)
    objectives=[]
    if ref:
        for priority in ['P','PV','V']:
            objectives.append(sum(v for e in sorted(own) if c.priority(e)==priority and e in ref
                                  for a,v in zip(choices[e],x[e]) if a!=ref[e]))
    pref=sum((int(a.period not in c.teachers[c.course(e).teacher_id].preferred_periods)
              +int(c.rooms[a.room_id].building_id!=c.agents[c.course(e).owner_agent_id].home_building_id))*v
             for e in sorted(own) for a,v in zip(choices[e],x[e]))
    if placement_cost is not None:
        pref = sum(placement_cost(a) * v for e in sorted(own) for a,v in zip(choices[e],x[e]))
    objectives.append(pref)
    if optimize_travel:
        # Exact consecutive-person travel. Combine identical student attendance signatures.
        people=defaultdict(int)
        for t in sorted(c.teachers):
            es=tuple(e for e in all_ids if c.course(e).teacher_id==t)
            if set(es)&own: people[es]+=1
        for s in sorted(c.students):
            es=tuple(e for e in all_ids if s in c.students_for(e))
            if set(es)&own: people[es]+=1
        travel=[]
        for pi,(es,weight) in enumerate(sorted(people.items())):
            occ={}
            for d in c.calendar.days:
                for p in range(6):
                    for b in sorted(c.buildings):
                        terms=[y[e,d,p,b] for e in es if (e,d,p,b) in y]
                        fixed=any(a.event_id in es and a.day==d and a.period==p and c.rooms[a.room_id].building_id==b for a in external)
                        if fixed: occ[d,p,b]=1
                        elif terms:
                            o=model.new_bool_var(f'occ:{pi}:{d}:{p}:{b}')
                            model.add_max_equality(o,terms); occ[d,p,b]=o
                for p,q in combinations(range(6),2):
                    middle=[v for (dd,pp,b),v in occ.items() if dd==d and p<pp<q]
                    for b in sorted(c.buildings):
                        for bb in sorted(c.buildings):
                            cost=c.buildings[b].travel_minutes[bb]*weight
                            if not cost or (d,p,b) not in occ or (d,q,bb) not in occ: continue
                            left,right=occ[d,p,b],occ[d,q,bb]
                            arc=model.new_bool_var(f'arc:{pi}:{d}:{p}:{q}:{b}:{bb}')
                            model.add(arc<=left); model.add(arc<=right)
                            for mid in middle: model.add(arc+mid<=1)
                            model.add(arc>=left+right-1-sum(middle))
                            travel.append(cost*arc)
        objectives.append(sum(travel))
    if compact_lex:
        if placement_cost is None or optimize_travel or not ref:
            return SolverResult('MODEL_INVALID', detail='compact objective requires bounded placement costs and reference')
        # Each movement tier is <= n and the placement tier is <= 4n.
        # The mixed-radix objective preserves lexicographic order exactly.
        values = [placement_cost(a) for placements in choices.values() for a in placements]
        if any(type(cost) is not int or not 0<=cost<=4 for cost in values):
            return SolverResult('MODEL_INVALID', detail='placement cost outside [0,4]')
        n = len(own)
        radix = (n+1, n+1, 4*n+1)
        packed = objectives[0]
        for base,objective in zip(radix,objectives[1:]):
            packed=packed*base+objective
        objectives = [packed]
    if feasibility_only:
        objectives = [0]
    solver=cp_model.CpSolver()
    solver.parameters.random_seed=limits.seed
    solver.parameters.num_search_workers=limits.workers
    best=()
    phases=[]
    for objective in objectives:
        remaining=limits.deadline-time.monotonic()
        if remaining<=0:
            return SolverResult('FEASIBLE' if best else 'UNKNOWN',best,False,tuple(phases),'deadline')
        model.minimize(objective)
        solver.parameters.max_time_in_seconds=remaining
        cpu_start = time.process_time()
        status=STATUSES[solver.solve(model)]
        if phase_log is not None:
            phase_log.append({'status': status, 'wall_s': solver.wall_time, 'cpu_s': time.process_time()-cpu_start,
                              'bound': solver.best_objective_bound if status in ['OPTIMAL','FEASIBLE'] else None})
        phases.append(status)
        if status not in ['FEASIBLE','OPTIMAL']:
            return SolverResult('FEASIBLE' if best and status=='UNKNOWN' else status,best,False,tuple(phases))
        best=tuple(a for e in sorted(own) for a,v in zip(choices[e],x[e]) if solver.boolean_value(v))
        check=validate_partial(c,(*best,*external),expected=all_ids)
        bad=[v for v in check.conflicts if set(v.event_ids)&own]
        if bad or len(best)!=len(own):
            return SolverResult('MODEL_INVALID',detail=f'independent validation failed: {bad}')
        if status=='FEASIBLE': return SolverResult(status,best,False,tuple(phases))
        model.add(objective==round(solver.objective_value))
    return SolverResult('OPTIMAL',best,True,tuple(phases))
