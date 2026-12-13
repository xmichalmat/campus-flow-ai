"""Versioned synthetic arbitration controls, separate from archived fixture inputs."""
from dataclasses import replace

from campusflow.benchmark.phase3_synthetic import serialize
from campusflow.domain.models import Slot
from campusflow.phase5.experiments import cases
from campusflow.phase5.proof import digest
from campusflow.phase6.consent import Consent
from campusflow.phase5.runner import settings
from campusflow.validation.validator import validate_complete

from .locks import Delegation

ANCHOR='COURSE-00-01-E1'
YIELD='COURSE-01-01-E1'
BLOCK='COURSE-02-01-E1'
KINDS=('room_overlap','teacher_overlap','student_overlap','teacher_travel','student_travel',
       'room_unavailable','teacher_unavailable','student_unavailable')
SPECS={
    'CF61-D01':('mixed_priority','dev'),
    'CF61-D02':('equal_choice','dev'),
    'CF61-D03':('no_delegation','dev'),
    'CF61-D04':('one_event_outage','dev'),
    'CF61-D05':('five_vetoes','dev'),
    'CF61-H06':('fifth_success','holdout'),
    'CF61-H07':('equal_choice','holdout'),
    'CF61-H08':('scope_infeasible','holdout'),
    'CF61-H09':('one_sided_immutable','holdout'),
    'CF61-H10':('five_vetoes','holdout'),
    'CF61-H11':('equal_choice','fresh_holdout'),
    'CF61-H12':('fifth_success','fresh_holdout'),
    'CF61-H13':('no_delegation','fresh_holdout'),
    'CF61-H14':('scope_infeasible','fresh_holdout'),
    'CF61-H15':('one_event_outage','fresh_holdout'),
}


def fixture(sid):
    variant,split=SPECS[sid]
    c=cases()['CF5-P01']
    campus=c.campus
    students=dict(campus.students)
    agents=dict(campus.agents)
    rooms=dict(campus.rooms)
    profiles=dict(c.profiles)
    terms=dict(c.terms)
    initial={a.event_id:a for a in c.initial}
    movable={YIELD}
    delegate=[YIELD]

    def allow(student,slots):
        s=students[student]
        students[student]=s.model_copy(update={'unavailable_slots':tuple(
            v for v in s.unavailable_slots if (v.day,v.period) not in slots)})

    def put(event,day,period):
        initial[event]=initial[event].model_copy(update={'day':day,'period':period})

    if variant!='scope_infeasible':
        put(BLOCK,2,0)
        allow('G2-01',{(2,0)})
    if variant=='equal_choice':
        movable.add(ANCHOR)
        delegate.append(ANCHOR)
        allow('G0-01',{(0,4),(0,5)})
        a=agents['S1']
        a=a.model_copy(update={'memberships':tuple(m.model_copy(update={'priority':'P'}) for m in a.memberships)})
        agents['S1']=a
        terms['S1']=terms['S1'].model_copy(update={'subject_priority':'P'})
        profiles['S0']=profiles['S0'].model_copy(update={'concession_budget':10})
        if split=='fresh_holdout':
            student=students['G0-01']
            students['G0-02']=student.model_copy(update={'student_id':'G0-02'})
    if variant in ('one_event_outage','one_sided_immutable'):
        allow('G0-01',{(0,4)})
        put(ANCHOR,0,4)
        rooms['A101']=rooms['A101'].model_copy(update={'unavailable_slots':(Slot(day=0,period=0),)})
    if variant in ('five_vetoes','fifth_success'):
        allow('G1-01',{(0,i) for i in range(6)})
        terms['S1']=terms['S1'].model_copy(update={'max_concession':0 if variant=='five_vetoes' else 1,
                                             'cost_if_moved':1,'nonpreferred_move_penalty':int(variant=='fifth_success'),
                                             'preferred_day0_periods':(5,)})
        profiles['S1']=profiles['S1'].model_copy(update={'soft':profiles['S1'].soft.model_copy(
            update={'preferred_periods':(1,2,3,4)})})
    if variant=='no_delegation':
        delegate=[]
    campus=replace(campus,students=students,agents=agents,rooms=rooms)
    profiles['S1']=profiles['S1'].model_copy(update={'must_not_move_priority':campus.priority(YIELD)})
    terms={a:t for a,t in terms.items() if a=='S1'}
    controls=c.controls.model_copy(update={'allow_priority_exception':False})
    stamp=digest(serialize(campus))
    case=replace(c,scenario_id=sid,seed=61000+int(sid[-2:]),campus=campus,initial=tuple(initial.values()),profiles=profiles,terms=terms,
                 controls=controls,mutable=frozenset(movable),campus_sha=stamp,
                 scenario_sha=digest({'id':sid,'variant':variant,'campus':stamp,'draft':[a.model_dump() for a in initial.values()],
                                     'split':split,'profiles':{a:p.model_dump() for a,p in profiles.items()},
                                     'terms':{a:t.model_dump() for a,t in terms.items()}}))
    return case,tuple(Delegation(e,campus.course(e).owner_agent_id,KINDS) for e in delegate)


def historic_delegations(case):
    """Research authorization for explicitly conflicted legacy priority locks only."""
    rules=Consent(case,settings('wall'))
    fixed_real=set(case.campus.events)-set(getattr(case,'mutable',case.campus.events))
    targets={}
    for v in validate_complete(case.campus,case.initial).conflicts:
        for e in v.event_ids:
            if e in rules.protected and e not in rules.mutable and e not in fixed_real:
                targets.setdefault(e,set()).add(v.kind)
    return tuple(Delegation(e,rules.utility.owner[e],tuple(sorted(kinds))) for e,kinds in sorted(targets.items()))
