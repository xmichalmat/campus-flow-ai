from collections import defaultdict

def score(c, assignments, reference=()):
    assignments=tuple(assignments)
    ref={a.event_id:a for a in reference}
    moved={'P':0,'PV':0,'V':0}
    pref=0
    people=defaultdict(list)
    for a in assignments:
        co=c.course(a.event_id)
        if a.event_id in ref and a!=ref[a.event_id]: moved[c.priority(a.event_id)]+=1
        pref+=int(a.period not in c.teachers[co.teacher_id].preferred_periods)
        pref+=int(c.rooms[a.room_id].building_id!=c.agents[co.owner_agent_id].home_building_id)
        for person in [co.teacher_id,*sorted(c.students_for(a.event_id))]:
            people[person,a.day].append(a)
    travel=0
    for events in people.values():
        events.sort(key=lambda a:(a.period,a.event_id))
        for a,b in zip(events,events[1:]):
            travel+=c.buildings[c.rooms[a.room_id].building_id].travel_minutes[c.rooms[b.room_id].building_id]
    return (moved['P'],moved['PV'],moved['V'],pref,travel)


def person_metrics(c,assignments):
    people=defaultdict(list)
    for a in assignments:
        for person in [c.course(a.event_id).teacher_id,*sorted(c.students_for(a.event_id))]:
            people[person,a.day].append(a)
    result={'teacher_travel_minutes':0,'student_travel_minutes':0,
            'teacher_wait_minutes':0,'student_wait_minutes':0,'person_trips':0}
    for (person,day),items in people.items():
        kind='teacher' if person in c.teachers else 'student'
        items.sort(key=lambda a:(a.period,a.event_id))
        for a,b in zip(items,items[1:]):
            minutes=c.buildings[c.rooms[a.room_id].building_id].travel_minutes[c.rooms[b.room_id].building_id]
            gap=c.calendar.periods[b.period].start_minute-c.calendar.periods[a.period].end_minute
            result[f'{kind}_travel_minutes']+=minutes
            result[f'{kind}_wait_minutes']+=max(0,gap-minutes)
            result['person_trips']+=int(minutes>0)
    return result
