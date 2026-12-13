"""Public contract fixtures. Reference placements are returned separately."""
from hashlib import sha256
import json
from pathlib import Path
from zipfile import ZipFile,ZIP_DEFLATED


def equipment(kind):
    return {"pc_count":12 if kind=="COMPUTER" else 0,"chemistry_count":12 if kind=="CHEMISTRY" else 0,
            "electro_count":12 if kind=="ELECTRO" else 0,"isolated_circuit":kind=="ELECTRO","board":"NONE"}


def calendar(days,periods):
    return {"days":days,"periods":[{"period":p,"start_minute":480+i*70,"end_minute":530+i*70}
                                 for i,p in enumerate(periods)]}


def assignment(e,day,period,room):
    return {"event_id":e,"day":day,"period":period,"room_id":room}


def named(data,kind,key):
    return next(x for x in data[kind] if x[kind[:-1] + "_id"]==key)


def catalogue(days,periods):
    return {k:[] for k in ("buildings","rooms","teachers","groups","students","agents","courses","sections","events")}|{
        "calendar":calendar(days,periods)}


def agent(data,name):
    data["groups"].append({"group_id":"cohort:"+name,"name":name})
    data["agents"].append({"agent_id":"owner:"+name,"group_id":"cohort:"+name,"home_building_id":"East",
                          "theme":name,"memberships":[]})


def participant(data,name,owner,sections):
    data["students"].append({"student_id":name,"group_id":"cohort:"+owner,
                             "enrolled_section_ids":sections,"unavailable_slots":[]})
    for s in sections:
        section=named(data,"sections",s)
        if "cohort:"+owner not in section["group_ids"]:
            section["group_ids"].append("cohort:"+owner)
        course=section["course_id"]
        a=named(data,"agents","owner:"+owner)
        if not any(m["course_id"]==course for m in a["memberships"]):
            a["memberships"].append({"course_id":course,"priority":"PV"})


def component(data,name,owner,rooms,kind,count=1,distinct=False,single_teacher=None):
    teacher=single_teacher or "teacher:"+name
    if not any(t["teacher_id"]==teacher for t in data["teachers"]):
        data["teachers"].append({"teacher_id":teacher,"course_ids":[],"unavailable_slots":[],"preferred_periods":[]})
    named(data,"teachers",teacher)["course_ids"].append("course:"+name)
    named(data,"agents","owner:"+owner)["memberships"].append({"course_id":"course:"+name,"priority":"PV"})
    data["courses"].append({"course_id":"course:"+name,"name":name,"owner_agent_id":"owner:"+owner,
        "teacher_id":teacher,"room_type":kind,"blocks_per_section":count,"distinct_days":distinct})
    data["sections"].append({"section_id":"section:"+name,"course_id":"course:"+name,"group_ids":[],
                            "allowed_room_ids":rooms})
    ids=[f"event:{name}:{i}" for i in range(1,count+1)]
    data["events"].extend({"event_id":e,"section_id":"section:"+name,"ordinal":i} for i,e in enumerate(ids,1))
    return ids


def venue(data,room,building,kind="BASIC"):
    data["rooms"].append({"room_id":room,"building_id":building,"room_type":kind,"capacity":12,
                          "equipment":equipment(kind),"unavailable_slots":[]})


def write_package(data,path,dataset,revision=1):
    path=Path(path)
    path.mkdir(parents=True,exist_ok=True)
    metadata=[]
    for name,value in sorted(data.items()):
        filename=name+".json"
        raw=(json.dumps(value,separators=(",",":"),ensure_ascii=False)+"\n").encode()
        (path/filename).write_bytes(raw)
        metadata.append({"file":filename,"sha256":sha256(raw).hexdigest()})
    manifest={"format_version":"campusflowai/1.0","dataset_id":dataset,"revision":revision,"name":dataset,
              "academic_period":"synthetic-pilot","data_kind":"synthetic","files":metadata}
    raw=(json.dumps(manifest,separators=(",",":"))+"\n").encode()
    (path/"catalog_manifest.json").write_bytes(raw)
    return sha256(raw).hexdigest()


def write_zip(path,directory):
    with ZipFile(path,"w",ZIP_DEFLATED) as z:
        for p in sorted(Path(directory).iterdir()):
            z.write(p,p.name)


def scale(size,dense):
    days=[0,2,5,6] if dense else [1,4,6]
    periods=[10,40,90,110,170,250]
    data=catalogue(days,periods)
    data["calendar"]["periods"].reverse()
    data["buildings"]=[{"building_id":"East","dominant_type":"BASIC","travel_minutes":{"East":0,"West":35}},
                       {"building_id":"West","dominant_type":"COMPUTER","travel_minutes":{"East":9,"West":0}}]
    owners={132:6,250:10,500:16,1000:24}[size]
    for i in range(owners):
        agent(data,f"A{i}")
    witness=[]
    sections=[]
    for lane,total_start in enumerate(range(0,size,6)):
        tag=f"lane:{lane}"
        kind="COMPUTER" if lane//2%2 else "BASIC"
        primary=f"room:{lane//2 if dense else lane}"
        secondary=f"alternate:{lane//4 if dense else lane//3}:{kind}"
        for room,b in ((primary,"East"),(secondary,"West")):
            if not any(r["room_id"]==room for r in data["rooms"]):
                venue(data,room,b,kind)
        count=min(6,size-total_start)
        owner=f"A{lane%owners}"
        ids=component(data,tag,owner,[primary,secondary],kind,count)
        sections.append("section:"+tag)
        day=days[lane%2] if dense else days[lane%len(days)]
        witness.extend(assignment(e,day,period,primary) for e,period in zip(ids,periods))
        for i in range(3 if dense else 1):
            participant(data,f"student:{lane}:{i}",owner,["section:"+tag])
        if dense and lane%2:
            participant(data,f"shared:{lane}",owner,sections[-2:])
    return data,witness


def travel_fixture(direct=True,reverse=False,only_student=False):
    data=catalogue([6],[10,40,90])
    data["calendar"]["periods"].reverse()
    matrix={"East":{"East":0,"Middle":20,"West":130},
            "Middle":{"East":2,"Middle":0,"West":20},
            "West":{"East":1,"Middle":2,"West":0}}
    for b,row in matrix.items():
        data["buildings"].append({"building_id":b,"dominant_type":"BASIC","travel_minutes":row})
        venue(data,b+":room",b)
    agent(data,"T")
    names=["East","Middle","West"] if direct else ["East","West"]
    teacher=None if only_student else "travel-teacher"
    rows=[]
    for i,b in enumerate(names):
        e=component(data,b,"T",[b+":room"],"BASIC",single_teacher=teacher)[0]
        period={"East":10,"Middle":40,"West":90}[b]
        if reverse:
            period={10:90,40:40,90:10}[period]
        rows.append(assignment(e,6,period,b+":room"))
        # The assignment locks supply the experiment's fixed timing for endpoints.
    participant(data,"learner","T",["section:"+b for b in names])
    data["existing_schedule"]=[{**a,"locked":a["event_id"]!="event:Middle:1"} for a in rows]
    return data,rows


def improvement(joint):
    data=catalogue([6],[10,40,90,170])
    data["buildings"]=[{"building_id":"East","dominant_type":"BASIC","travel_minutes":{"East":0}}]
    venue(data,"shared-room","East")
    for a in ("anchor","left","right"):
        agent(data,a)
        component(data,a,a,["shared-room"],"BASIC")
    participant(data,"anchor-student","anchor",["section:anchor","section:left"])
    participant(data,"left-student","left",["section:left"])
    participant(data,"right-student","right",["section:right"])
    placements={"anchor":10,"left":170,"right":40 if joint else 90}
    permits={"anchor":{10},"left":{40,170},"right":{40,170} if joint else {90}}
    for a in placements:
        named(data,"teachers","teacher:"+a)["unavailable_slots"]=[
            {"day":6,"period":p} for p in (10,40,90,170) if p not in permits[a]]
    rows=[assignment("event:"+e+":1",6,p,"shared-room") for e,p in placements.items()]
    data["existing_schedule"]=[{**a,"locked":a["event_id"]=="event:anchor:1"} for a in rows]
    return data,rows
