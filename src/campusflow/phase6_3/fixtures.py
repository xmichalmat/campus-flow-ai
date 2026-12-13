"""Small synthetic valid schedules for optimization and typed strategy evaluation."""
from dataclasses import replace

from campusflow.coordination.dependencies import campus_hash, state_hash
from campusflow.domain.models import Slot
from campusflow.phase5.experiments import cases
from campusflow.phase5.proof import digest
from campusflow.phase6_1.scenarios import ANCHOR,YIELD,BLOCK
from campusflow.validation.validator import validate_complete

# Holdout families differ by underlying construction, not only seed.
FAMILIES = {
    "gap":"dev","travel":"dev","swap":"dev","preference":"dev","shared_harm":"dev","locked":"dev",
    "irregular_gap":"holdout","room_choice":"holdout","veto":"holdout","fixed_optimum":"holdout",
    "downstream_group":"holdout","single_day_preference":"holdout",
}


def fixture(name, *, registered_dependents=False):
    split=FAMILIES[name]
    c=cases()["CF5-P01"]
    campus=c.campus
    teachers={t:p.model_copy(update={"preferred_periods":(0,1,2,3)}) for t,p in campus.teachers.items()}
    students={s:p.model_copy(update={"unavailable_slots":()}) for s,p in campus.students.items()}
    profiles={a:p.model_copy(update={"concession_budget":30}) for a,p in c.profiles.items()}
    y_section=campus.events[YIELD].section_id
    enrollment=students["G0-01"]
    if name not in ("preference","single_day_preference"):
        students["G0-01"]=enrollment.model_copy(update={"enrolled_section_ids":(*enrollment.enrolled_section_ids,y_section)})
    if name in ("shared_harm","downstream_group"):
        another=students["G2-01"]
        students["G2-01"]=another.model_copy(update={"enrolled_section_ids":(*another.enrolled_section_ids,y_section)})
    allowed={t:set() for t in teachers}
    for a in c.initial:
        if a.event_id not in (YIELD,BLOCK):
            allowed[campus.course(a.event_id).teacher_id].add((a.day,a.period))
    allowed["T1"].update({(0,1),(0,3)})
    allowed["T2"].update({(0,1),(0,2)})
    block_period=2
    movable={YIELD}
    yield_period=3
    if name in ("swap","shared_harm"):
        block_period=1
        allowed["T2"]={(0,1),(0,3),(1,2)}
        movable.add(BLOCK)
    if name=="fixed_optimum":
        yield_period=1
    if name=="locked":
        movable.clear()
    if name in ("veto","shared_harm"):
        profiles["S1"]=profiles["S1"].model_copy(update={"concession_budget":0})
    if name in ("preference","single_day_preference","veto","shared_harm"):
        teachers["T1"]=teachers["T1"].model_copy(update={"preferred_periods":(1,) if name!="veto" else (3,)})
        if name=="veto":
            p=profiles["S1"]
            profiles["S1"]=p.model_copy(update={"soft":p.soft.model_copy(update={"preferred_periods":(3,)})})
    calendar=campus.calendar
    if name=="irregular_gap":
        periods=tuple(p.model_copy(update={"start_minute":p.start_minute+25,"end_minute":p.end_minute+25}) if p.period>=3 else p
                      for p in calendar.periods)
        calendar=calendar.model_copy(update={"periods":periods})
    for t,p in teachers.items():
        teachers[t]=p.model_copy(update={"unavailable_slots":tuple(Slot(day=d,period=i)
                     for d in calendar.days for i in range(6) if (d,i) not in allowed[t])})
    rooms=dict(campus.rooms)
    buildings=dict(campus.buildings)
    y_room="A101"
    if name in ("travel","room_choice"):
        origin=rooms["A101"].building_id
        a=buildings[origin]
        b="Q63"
        buildings={origin:a.model_copy(update={"travel_minutes":{origin:0,b:10}}),
                   b:a.model_copy(update={"building_id":b,"travel_minutes":{origin:10,b:0}})}
        rooms["Q301"]=rooms["A101"].model_copy(update={"room_id":"Q301","building_id":b})
        if name=="travel":
            rooms["Q301"]=rooms["Q301"].model_copy(update={"unavailable_slots":(Slot(day=0,period=1),)})
        y_room="Q301"
    sections=campus.sections
    if registered_dependents:
        sections=dict(sections)
        section=sections[y_section]
        groups={s.group_id for s in students.values() if y_section in s.enrolled_section_ids}
        sections[y_section]=section.model_copy(update={"group_ids":tuple(sorted(set(section.group_ids)|groups))})
    campus=replace(campus,students=students,teachers=teachers,calendar=calendar,rooms=rooms,buildings=buildings,sections=sections)
    start=tuple(a.model_copy(update={"period":yield_period,"room_id":y_room}) if a.event_id==YIELD
                else a.model_copy(update={"period":block_period}) if a.event_id==BLOCK else a for a in c.initial)
    assert validate_complete(campus,start).valid
    h=campus_hash(campus)
    seed=63000+list(FAMILIES).index(name)
    scenario=f"CF63-{name}{'-registered' if registered_dependents else ''}"
    return replace(c,campus=campus,campus_sha=h,scenario_id=scenario,initial=start,terms={},
        profiles=profiles,mutable=frozenset(movable),seed=seed,
        scenario_sha=digest([name,split,h,state_hash(start),sorted(movable),seed]))
