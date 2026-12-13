"""Controlled full drafts are built only with agent-local solves and public reservations."""
from dataclasses import replace
from pathlib import Path
import json
import time
from campusflow.domain.loader import DEFAULT_DATA,schedule
from campusflow.domain.models import Assignment,Slot
from campusflow.domain.views import ProblemView
from campusflow.solver.cp_sat import solve,Limits
from campusflow.validation.validator import validate_partial,validate_complete

SCENARIOS=DEFAULT_DATA.parent/'scenarios'

def anchors(name):
    def a(e,r,d,p): return Assignment(event_id=e,room_id=r,day=d,period=p)
    return {
        'N1':(a('PROG-01-E1','A101',1,1),a('GIS-01-E1','A102',1,1)),
        'N2':(a('PROG-01-E1','A101',1,1),a('ANALYT-01-E1','B103',1,1),a('GIS-01-E1','A102',1,1)),
        'N3':(a('CIR-01-E1','D101',1,2),a('SENS-01-E1','D101',1,2)),
        'N5':(a('CHEM-01-E1','C101',1,2),a('CHEM-02-E1','C102',1,2)),
        'N6':(a('DB-01-E1','A101',0,1),a('LOG-01-E1','D104',0,2)),
    }.get(name,())


def controlled(c,initial,name,deadline,seed=42,custom_anchors=None):
    anchor=tuple(custom_anchors if custom_anchors is not None else anchors(name))
    if name=='N5':
        # Deliberately locally invalid case; build other events avoiding the anchor pair.
        base=controlled(c,initial,'N1',deadline,seed,())
        state={a.event_id:a for a in base}
        state.update({a.event_id:a for a in anchor})
        return tuple(state[e] for e in sorted(state))
    # Explicit scenario calibration starts with public forced anchors and publishes
    # each local solution. It does not read uncalibrated drafts as fixed bookings.
    state={a.event_id:a for a in anchor}
    anchor_ids={a.event_id for a in anchor}
    for aid in sorted(c.agents):
        view=ProblemView.for_agent(c,aid)
        own=set(view.event_ids)
        owned_anchors=tuple(a for a in anchor if a.event_id in own)
        # Only the explicit deliberate pair/triple is released at this stage.
        ext=tuple(a for e,a in state.items() if e not in own and not (owned_anchors and e in anchor_ids))
        r=solve(view,ext,owned_anchors,(),Limits(min(deadline,time.monotonic()+8),seed))
        if not r.assignments: raise ValueError(f'{name}: local fixture construction failed {aid}: {r.status}')
        state.update({a.event_id:a for a in r.assignments})
    draft=tuple(state[e] for e in sorted(state))
    for aid in c.agents:
        part=tuple(a for a in draft if a.event_id in c.owned(aid))
        if validate_partial(c,part,expected=c.owned(aid)).conflicts:
            raise ValueError(f'{name}: locally invalid {aid}')
    conflicts=validate_complete(c,draft).conflicts
    if any(not set(v.event_ids)<=anchor_ids for v in conflicts):
        raise ValueError(f'{name}: unexpected uncalibrated conflicts {conflicts}')
    return draft


def close_rooms(c,ids,slots=None):
    slots=tuple(slots) if slots is not None else tuple(Slot(day=d,period=p) for d in range(5) for p in range(6))
    return replace(c,rooms={rid:r.model_copy(update={'unavailable_slots':tuple(set(r.unavailable_slots)|set(slots))})
                   if rid in ids else r for rid,r in c.rooms.items()})


def apply(c,spec,initial):
    if spec.get('closed_rooms'):
        slots=tuple(Slot(**s) for s in spec['closed_slots']) if 'closed_slots' in spec else None
        c=close_rooms(c,spec['closed_rooms'],slots)
    if spec.get('teacher_unavailable'):
        item=spec['teacher_unavailable']
        t=c.teachers[item['teacher_id']]
        slot=Slot(day=item['day'],period=item['period'])
        c=replace(c,teachers={**c.teachers,t.teacher_id:t.model_copy(update={'unavailable_slots':tuple(set(t.unavailable_slots)|{slot})})})
    return c,initial


def load_case(c,name,suite='dev'):
    path=SCENARIOS/suite/f'{name}.json'
    if not path.exists(): raise ValueError(f'scenario fixture missing: {path}; run tools/build_scenarios.py')
    spec=json.loads(path.read_text())
    initial=tuple(Assignment.model_validate(x) for x in spec['initial_draft'])
    c,initial=apply(c,spec,initial)
    return c,initial,spec
