import hashlib
import json
from pathlib import Path
from types import MappingProxyType
from pydantic import TypeAdapter
from .models import (Campus, Building, Room, Calendar, Agent, Course, Teacher,
                     Student, Section, Event, Assignment)

DEFAULT_DATA = Path(__file__).resolve().parents[3] / 'data/campus-v2'
TYPES = dict(buildings=Building, rooms=Room, agents=Agent, courses=Course,
             teachers=Teacher, students=Student, sections=Section, events=Event)
IDS = dict(buildings='building_id', rooms='room_id', agents='agent_id', courses='course_id',
           teachers='teacher_id', students='student_id', sections='section_id', events='event_id')

def schedule(path):
    return TypeAdapter(tuple[Assignment, ...]).validate_json(Path(path).read_text())

def load(path=DEFAULT_DATA):
    path = Path(path)
    manifest=json.loads((path/'catalog_manifest.json').read_text())
    for entry in manifest['files']:
        name=entry['file']
        if Path(name).name!=name: raise ValueError('invalid catalog manifest path')
        if hashlib.sha256((path/name).read_bytes()).hexdigest()!=entry['sha256']:
            raise ValueError(f'catalog integrity mismatch: {name}')
    values = {}
    for name, model in TYPES.items():
        items = TypeAdapter(tuple[model, ...]).validate_json((path/f'{name}.json').read_text())
        indexed = {getattr(x, IDS[name]): x for x in items}
        if len(items) != len(indexed):
            raise ValueError(f'duplicate ID in {name}')
        values[name] = MappingProxyType(indexed)
    values['calendar'] = Calendar.model_validate_json((path/'calendar.json').read_text())
    campus = Campus(**values)
    validate_catalog(campus)
    return campus

def validate_catalog(c):
    def require(condition, message):
        if not condition:
            raise ValueError(message)
    for name, count in dict(buildings=4, rooms=13, agents=5, courses=25, teachers=13,
                             students=50, sections=26, events=52).items():
        require(len(getattr(c, name)) == count, f'{name}: expected {count}')
    require(c.calendar.days == tuple(range(5)), 'calendar days')
    require(tuple(p.period for p in c.calendar.periods) == tuple(range(6)), 'calendar periods')
    starts = [480,570,660,780,870,960]
    require(all(p.start_minute == starts[i] and p.end_minute == starts[i]+75
                for i,p in enumerate(c.calendar.periods)), 'calendar minutes')
    expected = {'COMPUTER':(4,20,20,0,0,False,'SMART'), 'BASIC':(5,30,0,0,0,False,'WHITEBOARD'),
                'CHEMISTRY':(2,10,0,10,0,False,'WHITEBOARD'), 'ELECTRO':(2,10,10,0,10,True,'SMART')}
    for t,(n,cap,pc,ch,el,iso,board) in expected.items():
        rooms = [r for r in c.rooms.values() if r.room_type == t]
        require(len(rooms)==n, f'{t} count')
        for r in rooms:
            require(r.building_id in c.buildings, 'unknown building')
            require((r.capacity,r.equipment.pc_count,r.equipment.chemistry_count,
                     r.equipment.electro_count,r.equipment.isolated_circuit,r.equipment.board)
                    == (cap,pc,ch,el,iso,board), f'{r.room_id} type equipment/capacity')
    for b in c.buildings.values():
        require(set(b.travel_minutes)==set(c.buildings), 'incomplete travel matrix')
        require(b.travel_minutes[b.building_id]==0, 'travel diagonal')
        for other,minutes in b.travel_minutes.items():
            require(c.buildings[other].travel_minutes[b.building_id]==minutes, 'asymmetric travel')
    groups = {a.group_id for a in c.agents.values()}
    require(len(groups)==5,'duplicate groups')
    for a in c.agents.values():
        require(a.home_building_id in c.buildings,'unknown home')
        require(len(a.memberships)==6 and len({m.course_id for m in a.memberships})==6,'memberships')
        require(all(m.course_id in c.courses for m in a.memberships),'unknown membership')
    for course in c.courses.values():
        require(course.owner_agent_id in c.agents and course.teacher_id in c.teachers,'course references')
        require(course.course_id in {m.course_id for m in c.agents[course.owner_agent_id].memberships},'owner membership')
    for t in c.teachers.values():
        require(set(t.course_ids)=={x.course_id for x in c.courses.values() if x.teacher_id==t.teacher_id},'teacher courses')
    for sec in c.sections.values():
        require(sec.course_id in c.courses, 'unknown section course')
        require(bool(sec.group_ids) and len(set(sec.group_ids))==len(sec.group_ids),'section groups')
        require(set(sec.group_ids)<=groups,'unknown group')
        events = [e for e in c.events.values() if e.section_id==sec.section_id]
        require({e.ordinal for e in events}=={1,2} and len(events)==2,'section events')
    for e in c.events.values():
        require(e.section_id in c.sections and e.event_id==f'{e.section_id}-E{e.ordinal}','event reference')
    for s in c.students.values():
        require(s.group_id in groups,'student group')
        expected_sections = {sec.section_id for sec in c.sections.values() if s.group_id in sec.group_ids}
        require(set(s.enrolled_section_ids)==expected_sections and len(s.enrolled_section_ids)==6,'student enrollment')
        a = next(a for a in c.agents.values() if a.group_id==s.group_id)
        require({c.sections[x].course_id for x in s.enrolled_section_ids}=={m.course_id for m in a.memberships},'membership enrollment')
    require(sum(len(s.enrolled_section_ids) for s in c.students.values())==300,'enrollments')
    require(sum(len(c.students_for(e)) for e in c.events)==600,'participations')
    require(all(sum(s.group_id==g for s in c.students.values())==10 for g in groups),'group sizes')
    require(sum(sec.course_id=='CHEM' for sec in c.sections.values())==2,'CHEM sections')
    for event,n in [('MAT-01-E1',30),('PROG-01-E1',20),('STATS-01-E1',20)]:
        require(len(c.students_for(event))==n, f'{event} students')

def source_integrity(root=DEFAULT_DATA.parents[1]):
    root = Path(root)
    manifest = json.loads((root/'data/campus-v2/provenance.json').read_text())
    return all(hashlib.sha256((root/s['source_document']).read_bytes()).hexdigest()==s['sha256']
               for s in manifest['sources'])
