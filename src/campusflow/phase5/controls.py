"""Versioned synthetic controls derived only from development inputs."""
from dataclasses import replace
from types import MappingProxyType

from campusflow.benchmark.phase3_synthetic import padded_chain, serialize
from campusflow.domain.models import Membership
from campusflow.phase4.dataset import Profile, Soft

from .proof import ROOT, RuntimeCase, digest, load_runtime


def competing_preferences(veto=False):
    base = load_runtime(ROOT/'data/proof-cases/CF5-P01.json')
    campus = base.campus
    students = dict(campus.students)
    teachers = dict(campus.teachers)
    agents = dict(campus.agents)
    sections = dict(campus.sections)
    second = 'COURSE-02-01'
    first_student = students['G1-01']
    teachers['T1'] = teachers['T1'].model_copy(update={'unavailable_slots':first_student.unavailable_slots})
    for aid,opened in [('G1-01',{(0,2),(0,3),(1,2)}),('G2-01',{(0,3)})]:
        student = students[aid]
        students[aid] = student.model_copy(update={
            'enrolled_section_ids':student.enrolled_section_ids+((second,) if aid=='G1-01' else ()),
            'unavailable_slots':tuple(s for s in student.unavailable_slots if (s.day,s.period) not in opened),
        })
    agents['S1'] = agents['S1'].model_copy(update={
        'memberships':agents['S1'].memberships+(Membership(course_id='COURSE-02',priority='V'),),
    })
    sections[second] = sections[second].model_copy(update={'group_ids':('G2','G1')})
    campus = replace(campus,students=MappingProxyType(students),teachers=MappingProxyType(teachers),
                     agents=MappingProxyType(agents),sections=MappingProxyType(sections))
    periods = {'S1':(1,2),'S2':(3,)}
    profiles=dict(base.profiles)
    terms=dict(base.terms)
    for aid,preferred in periods.items():
        p=profiles[aid]
        t=terms[aid]
        ceiling=t.cost_if_moved if veto and aid=='S2' else p.concession_budget
        profiles[aid]=p.model_copy(update={'concession_budget':ceiling,
                                          'soft':p.soft.model_copy(update={'preferred_periods':preferred})})
        terms[aid]=t.model_copy(update={'preferred_day0_periods':preferred,'max_concession':ceiling,
                                      'nonpreferred_move_penalty':int(veto and aid=='S2')})
    variant='CF5-X02-v1' if veto else 'CF5-X01-v1'
    return replace(base,scenario_id=variant,campus=campus,profiles=MappingProxyType(profiles),
                   terms=MappingProxyType(terms),campus_sha=digest(serialize(campus)),
                   scenario_sha=digest({'parent':base.scenario_sha,'control':variant}))


def padded_control(scenario_controls):
    campus, initial, _ = padded_chain()
    profiles = {a:Profile(must_not_move_priority='V',concession_budget=20,
                          soft=Soft(preferred_buildings=('A',),preferred_periods=(1,2,3),avoid_days=(),gap_penalty=0))
                for a in campus.agents}
    scope = frozenset(a.event_id for a in initial if a.event_id.startswith('X') and a.event_id.endswith('E1'))
    stamp = digest(serialize(campus))
    return RuntimeCase('CF4-X01-v1',42,campus,initial,profiles,scenario_controls,scope,{},stamp,stamp)
