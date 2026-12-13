"""Frozen synthetic scaling and one-process-per-run measurement."""
import argparse
from dataclasses import asdict,replace
import json
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load,validate
from campusflow.phase6_4.planning import QualityPolicy,coordinate,measure
from campusflow.phase6_4.service import export
from campusflow.phase6_4.solver import Options,solve
from campusflow.phase6_4.synthetic import improvement,scale,travel_fixture,write_package,write_zip

ROOT=Path("report-evidence-phase6.4")
BUDGETS={132:(7,10),250:(10,16),500:(14,24),1000:(18,32)}


def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(data,ensure_ascii=False,indent=2,sort_keys=True)+"\n")


def read(path):
    return json.loads(path.read_bytes())


def fixture_path(key):
    return Path("experimental/phase6.4/demo") if key=="published-demo" else ROOT/"fixtures"/key


def freeze():
    marker=ROOT/"scaling-registration.json"
    if marker.exists():
        return read(marker)
    fixtures={}
    def add(key,pair,count,density):
        data,witness=pair
        p=fixture_path(key)
        identity=write_package(data,p,"SYN:"+key)
        if witness:
            save(ROOT/"evaluator-only"/(key+".json"),witness)
        fixtures[key]={"hash":identity,"events":count,"density":density}
    for size in BUDGETS:
        for dense in (False,True):
            key=f"{size}-{'dense' if dense else 'sparse'}"
            add(key,scale(size,dense),size,"dense" if dense else "sparse")
    add("quality-joint",improvement(True),3,"joint owner")
    add("quality-single",improvement(False),3,"single owner")
    add("travel-bridge",travel_fixture(),3,"directed")
    impossible,_=travel_fixture(direct=False)
    add("travel-infeasible",(impossible,None),2,"directed negative")
    write_zip(ROOT/"public-demo.zip",fixture_path("published-demo"))
    fixtures["published-demo"]={"events":3,"hash":validate(fixture_path("published-demo")).snapshot.fingerprint,"density":"spec demo"}
    planned=[]
    for key,entry in fixtures.items():
        size=entry["events"]
        wall,op=BUDGETS.get(size,(5,10))
        if size in BUDGETS:
            modes=("C0","C0-scan","A0","C0-O2") if size<=250 else ("C0","A0","C0-O2")
            for mode in modes:
                for repeat in range(3 if size==132 and mode in ("C0","C0-scan","A0") else 1):
                    planned.append({"key":key,"arm":mode,"repeat":repeat,"seconds":wall,"operations":op})
        else:
            for mode in (("C1","A0","O2","O2-fairness-off") if key.startswith("quality") else ("C1","A0")):
                planned.append({"key":key,"arm":mode,"repeat":0,"seconds":wall,"operations":op})
    manifest={"version":"6.4-synthetic-1","seed":64,"workers":1,"fixtures":fixtures,"planned":planned,
              "reference_access":"Evaluator only. Worker opens its one catalog path, never evaluator-only.",
              "outer_wall_guard":"Worker reports scheduling wall after import. Parent bounds total process separately.",
              "max_native_memory_mb":1024,"host":platform.platform()}
    save(marker,manifest)
    return manifest


def worker(spec):
    key,arm=spec["key"],spec["arm"]
    start=time.monotonic()
    cpu=time.process_time()
    imported=validate(fixture_path(key))
    after_import=time.monotonic()
    p=load(imported.snapshot)
    after_index=time.monotonic()
    o=Options(seconds=spec["seconds"],operations=spec["operations"],indexed=arm!="C0-scan")
    mode="replan" if p.existing is not None else "fresh"
    result0=None
    before_quality=None
    schedule_started=time.monotonic()
    if arm=="A0":
        r,b=coordinate(p,allow_synthetic_consent=True,mode=mode,options=o)
    elif arm in ("O2","O2-fairness-off"):
        before_quality=measure(p,p.existing)
        policy=QualityPolicy() if arm=="O2" else QualityPolicy(max_group_idle_increase=None,max_individual_idle_increase=None)
        r,b=coordinate(p,allow_synthetic_consent=True,mode=mode,options=o,quality=policy,initial=p.existing)
    else:
        r=solve(p,mode=mode,options=o)
        if arm=="C0-O2" and r.valid:
            remaining=o.seconds-(time.monotonic()-schedule_started)
            before_quality=measure(p,r.assignments)
            result0={"status":r.status,"metrics":r.metrics,"assignments":[a.model_dump() for a in r.assignments]}
            if remaining>.05:
                r,b=coordinate(p,allow_synthetic_consent=True,mode=mode,options=replace(o,seconds=remaining),
                               quality=QualityPolicy(proportional_permille=50),initial=r.assignments)
    done=time.monotonic()
    checked=validate_schedule(p,r.assignments)
    if r.valid:
        assert checked.valid
    quality=measure(p,r.assignments) if r.valid else None
    if key=="published-demo" and arm=="C1":
        destination=ROOT/"demo-result"
        destination.mkdir(exist_ok=True)
        for filename,payload in export(p,r,mode,"public-demo-v1").items():
            (destination/filename).write_bytes(payload)
    rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {**spec,"mode":mode,"snapshot":p.snapshot.fingerprint,"count":len(p.facts),
            "status":r.status,"valid":r.valid,"assigned":len(r.assignments),
            "assignments":[a.model_dump() for a in r.assignments],"errors":[asdict(v) for v in checked.violations],
            "import_s":after_import-start,"load_and_index_s":after_index-after_import,
            "scheduling_wall_s":done-schedule_started,"independent_final_s":time.monotonic()-done,
            "wall_overshoot_s":max(0,done-schedule_started-o.seconds),
            "cpu_s":time.process_time()-cpu,"peak_rss_bytes":rss if sys.platform=="darwin" else rss*1024,
            "metrics":r.metrics,"initial_central":result0,"quality_before":before_quality,"quality_final":quality,
            "import_check":imported.as_dict()}


def pilot():
    run_matrix(freeze()["planned"])


def distinct_days_control():
    marker=ROOT/"scaling-supplement.json"
    key="distinct-132"
    if not marker.exists():
        data,witness=scale(132,False)
        days=data["calendar"]["days"]=[0,1,2,4,5,6]
        for course in data["courses"]:
            course["distinct_days"]=True
        ordinal={event["event_id"]:event["ordinal"] for event in data["events"]}
        for row in witness:
            row["day"]=days[ordinal[row["event_id"]]-1]
        fingerprint=write_package(data,fixture_path(key),"SYN:"+key)
        save(ROOT/"evaluator-only"/(key+".json"),witness)
        save(marker,{"fixtures":{key:{"events":132,"hash":fingerprint,"density":"sparse, six distinct days"}},
                     "planned":[{"key":key,"arm":arm,"repeat":0,"seconds":7,"operations":10} for arm in ("C0","A0")]})
    run_matrix(read(marker)["planned"])


def run_matrix(planned):
    for spec in planned:
        path=ROOT/"runs"/spec["key"]/spec["arm"]/(str(spec["repeat"])+".json")
        if path.exists():
            continue
        wall=time.monotonic()
        try:
            proc=subprocess.run([sys.executable,__file__,"--worker",json.dumps(spec)],capture_output=True,
                                text=True,timeout=spec["seconds"]+6)
            if proc.returncode:
                row={**spec,"status":"WORKER_ERROR","returncode":proc.returncode,
                     "stderr_last":proc.stderr.splitlines()[-1:] if proc.stderr else [],"valid":False}
            else:
                row=json.loads(proc.stdout)
        except subprocess.TimeoutExpired:
            row={**spec,"status":"WORKER_DEADLINE","valid":False}
        row["process_wall_s"]=time.monotonic()-wall
        save(path,row)
        print(spec["key"],spec["arm"],spec["repeat"],row["status"],row["valid"],flush=True)


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("--worker")
    parser.add_argument("--distinct-days",action="store_true")
    args=parser.parse_args()
    if args.worker:
        print(json.dumps(worker(json.loads(args.worker))))
    elif args.distinct_days:
        distinct_days_control()
    else:
        pilot()
