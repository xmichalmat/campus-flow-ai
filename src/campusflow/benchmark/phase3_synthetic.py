"""Separate deterministic synthetic research datasets; canonical campus is never mutated."""
from dataclasses import replace
import random
from campusflow.domain.models import Campus,Agent,Membership,Course,Section,Event,Teacher,Student,Room,Equipment,Assignment,Slot
from campusflow.domain.loader import load
from campusflow.validation.validator import validate_complete,validate_partial


def make_campus(owners,allowed=None,shared_teacher_ratio=0.0,rooms=1):
    base=load();ids=sorted(set(owners));courses={};sections={};events={};teachers={};agents={};students={}
    for aid in ids:
        courses_for=[f'X{i}' for i,a in enumerate(owners) if a==aid]
        agents[aid]=Agent(agent_id=aid,theme='Synthetic coalition fixture',home_building_id='A',group_id='G'+aid,
            memberships=tuple(Membership(course_id=x,priority='P') for x in courses_for))
        students['U'+aid]=Student(student_id='U'+aid,group_id='G'+aid,enrolled_section_ids=tuple(x+'-01' for x in courses_for),unavailable_slots=())
    for i,aid in enumerate(owners):
        cid=f'X{i}';tid=f'T{i}'
        if shared_teacher_ratio and i and i%max(2,int(1/shared_teacher_ratio))==1: tid=f'T{i-1}'
        courses[cid]=Course(course_id=cid,name='Synthetic '+cid,room_type='BASIC',owner_agent_id=aid,teacher_id=tid,blocks_per_section=2,distinct_days=True)
        section=cid+'-01';sections[section]=Section(section_id=section,course_id=cid,group_ids=('G'+aid,))
        for ordinal in [1,2]:
            eid=f'{section}-E{ordinal}';events[eid]=Event(event_id=eid,section_id=section,ordinal=ordinal)
        available=set(allowed[i]) if allowed else {(d,p) for d in range(5) for p in range(6)}
        if tid not in teachers:
            teachers[tid]=Teacher(teacher_id=tid,course_ids=(),unavailable_slots=tuple(Slot(day=d,period=p) for d in range(5) for p in range(6) if (d,p) not in available),preferred_periods=(1,2,3))
    teachers={t:v.model_copy(update={'course_ids':tuple(k for k,co in courses.items() if co.teacher_id==t)}) for t,v in teachers.items()}
    roommap={f'R{i}':Room(room_id=f'R{i}',building_id='A',room_type='BASIC',capacity=30,
        equipment=Equipment(pc_count=0,chemistry_count=0,electro_count=0,isolated_circuit=False,board='WHITEBOARD'),unavailable_slots=()) for i in range(rooms)}
    return Campus(base.buildings,roommap,base.calendar,agents,courses,teachers,students,sections,events)


def chain(n=3,owner_count=None):
    """X0 fixed at slot1. X1 needs slot2 occupied by X2, etc. No single-owner repair."""
    if not 2<=n<=5: raise ValueError('chain supports 2..5 courses')
    owners=[f'A{i}' for i in range(n)]
    if owner_count==1: owners=['A0']*n
    if owner_count==2 and n==3: owners=['A0','A0','A1']
    allowed=[{(0,1),(1,0)}]+[{(0,i),(0,i+1),(1,i)} for i in range(1,n)]
    c=make_campus(owners,allowed)
    witness=[];initial=[]
    for i in range(n):
        first=Assignment(event_id=f'X{i}-01-E1',room_id='R0',day=0,period=1 if i==0 else i+1)
        second=Assignment(event_id=f'X{i}-01-E2',room_id='R0',day=1,period=i)
        witness.extend([first,second]);initial.extend([first.model_copy(update={'period':1 if i<=1 else i}),second])
    assert validate_complete(c,witness).valid
    return c,tuple(sorted(initial,key=lambda a:a.event_id)),tuple(sorted(witness,key=lambda a:a.event_id))


def scaling(n=5,seed=42,shared_teacher_ratio=0.5,utilization=0.5):
    """Greedy validated witness, then disclosed collision injection; feasibility remains witnessed."""
    rng=random.Random(seed);owners=[f'A{i}' for i in range(n)]
    c=make_campus(owners,shared_teacher_ratio=shared_teacher_ratio,rooms=max(1,int(n/(15*utilization))+1))
    witness=[]
    for e in sorted(c.events):
        choices=[Assignment(event_id=e,room_id=r,day=d,period=p) for d in range(5) for p in range(6) for r in c.rooms]
        rng.shuffle(choices)
        valid=next((a for a in choices if not validate_partial(c,(*witness,a),expected={x.event_id for x in witness}|{e}).conflicts),None)
        if valid is None: raise ValueError('synthetic greedy witness failed')
        witness.append(valid)
    assert validate_complete(c,witness).valid
    draft=list(witness)
    first=draft[0]
    for i in range(1,min(n,len(draft))):
        if draft[i].event_id.endswith('E1'): draft[i]=draft[i].model_copy(update={'day':first.day,'period':first.period,'room_id':first.room_id})
    return c,tuple(draft),tuple(witness)


def padded_chain():
    """Five cooperating chain owners plus five unrelated fixed owners (20 events total)."""
    c,initial,witness=chain(5)
    agents=dict(c.agents);courses=dict(c.courses);teachers=dict(c.teachers);sections=dict(c.sections);events=dict(c.events);students=dict(c.students)
    extra=[]
    for i in range(5):
        aid=f'Z{i}';cid=f'PAD{i}';sid=cid+'-01';tid='T'+aid
        agents[aid]=Agent(agent_id=aid,theme='Unrelated fixed control',home_building_id='A',group_id='G'+aid,memberships=(Membership(course_id=cid,priority='P'),))
        courses[cid]=Course(course_id=cid,name=cid,room_type='COMPUTER',owner_agent_id=aid,teacher_id=tid,blocks_per_section=2,distinct_days=True)
        teachers[tid]=Teacher(teacher_id=tid,course_ids=(cid,),unavailable_slots=(),preferred_periods=(1,2,3))
        sections[sid]=Section(section_id=sid,course_id=cid,group_ids=('G'+aid,))
        students['U'+aid]=Student(student_id='U'+aid,group_id='G'+aid,enrolled_section_ids=(sid,),unavailable_slots=())
        for ordinal in [1,2]:
            eid=sid+f'-E{ordinal}';events[eid]=Event(event_id=eid,section_id=sid,ordinal=ordinal)
            extra.append(Assignment(event_id=eid,room_id='RP',day=ordinal+2,period=i))
    room=Room(room_id='RP',building_id='A',room_type='COMPUTER',capacity=30,equipment=Equipment(pc_count=30,chemistry_count=0,electro_count=0,isolated_circuit=False,board='WHITEBOARD'),unavailable_slots=())
    c=replace(c,agents=agents,courses=courses,teachers=teachers,sections=sections,events=events,students=students,rooms={**c.rooms,'RP':room})
    initial=tuple(sorted((*initial,*extra),key=lambda a:a.event_id));witness=tuple(sorted((*witness,*extra),key=lambda a:a.event_id))
    assert validate_complete(c,witness).valid
    return c,initial,witness


def serialize(c):
    return {**{k:[v.model_dump() for v in getattr(c,k).values()] for k in ['buildings','rooms','agents','courses','teachers','students','sections','events']},'calendar':c.calendar.model_dump()}


def deserialize(data):
    import json
    from campusflow.domain.models import Building,Calendar
    mapping={'buildings':(Building,'building_id'),'rooms':(Room,'room_id'),'agents':(Agent,'agent_id'),
        'courses':(Course,'course_id'),'teachers':(Teacher,'teacher_id'),'students':(Student,'student_id'),
        'sections':(Section,'section_id'),'events':(Event,'event_id')}
    values={name:{item[key]:cls.model_validate_json(json.dumps(item)) for item in data[name]} for name,(cls,key) in mapping.items()}
    if any(len(values[name])!=len(data[name]) for name in mapping): raise ValueError('duplicate synthetic catalog ID')
    c=Campus(calendar=Calendar.model_validate_json(json.dumps(data['calendar'])),**values)
    def require(value,message):
        if not value: raise ValueError('synthetic catalog: '+message)
    require(c.calendar.days==tuple(range(5)) and tuple(p.period for p in c.calendar.periods)==tuple(range(6)),'calendar shape')
    require(all(p.start_minute<p.end_minute for p in c.calendar.periods),'calendar interval')
    require(all(a.end_minute<=b.start_minute for a,b in zip(c.calendar.periods,c.calendar.periods[1:])),'calendar ordering')
    groups={a.group_id for a in c.agents.values()};require(len(groups)==len(c.agents),'duplicate group')
    for b in c.buildings.values(): require(set(b.travel_minutes)==set(c.buildings),'travel matrix')
    for r in c.rooms.values(): require(r.building_id in c.buildings,'room building')
    for a in c.agents.values():
        require(a.home_building_id in c.buildings and all(m.course_id in c.courses for m in a.memberships),'agent references')
    for co in c.courses.values():
        require(co.owner_agent_id in c.agents and co.teacher_id in c.teachers,'course references')
        require(co.course_id in {m.course_id for m in c.agents[co.owner_agent_id].memberships},'owner membership')
    for t in c.teachers.values(): require(set(t.course_ids)=={co.course_id for co in c.courses.values() if co.teacher_id==t.teacher_id},'teacher courses')
    for s in c.sections.values():
        require(s.course_id in c.courses and bool(s.group_ids) and set(s.group_ids)<=groups,'section references')
        require(sorted(e.ordinal for e in c.events.values() if e.section_id==s.section_id)==[1,2],'section events')
    for e in c.events.values(): require(e.section_id in c.sections and e.event_id==f'{e.section_id}-E{e.ordinal}','event reference')
    for s in c.students.values():
        require(s.group_id in groups and set(s.enrolled_section_ids)=={sec.section_id for sec in c.sections.values() if s.group_id in sec.group_ids},'student enrollment')
    return c
