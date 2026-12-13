"""Replay frozen schedules without constructing or invoking a solver."""
from collections import Counter, defaultdict
from dataclasses import asdict
from hashlib import sha256
import json

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load,validate
from campusflow.phase6_4.planning import fingerprint

from phase64_bench import ROOT,fixture_path,read,save


def decode(rows):
    return tuple(Assignment.model_validate(a) for a in rows)


def quality(problem,schedule):
    """Independent per-person quality evaluation, without attendance signatures."""
    timelines=defaultdict(list)
    preferences=0
    for assignment in schedule:
        facts=problem.facts[assignment.event_id]
        teacher=problem.entities["teachers"][facts.course.teacher_id]
        preferences+=bool(teacher.preferred_periods and assignment.period not in teacher.preferred_periods)
        for person in [("teacher",teacher.teacher_id),*(("student",s) for s in facts.students)]:
            timelines[(*person,assignment.day)].append(assignment)
    totals=[0,0,0,preferences]
    per_person=defaultdict(int)
    for (role,person,_),items in timelines.items():
        items.sort(key=lambda a:problem.periods[a.period].start_minute)
        for left,right in zip(items,items[1:]):
            gap=problem.periods[right.period].start_minute-problem.periods[left.period].end_minute
            rooms=problem.entities["rooms"]
            travel=problem.travel[rooms[left.room_id].building_id][rooms[right.room_id].building_id]
            idle=max(0,gap-travel)
            totals[0 if role=="student" else 1]+=idle
            totals[2]+=travel
            per_person[role,person]+=idle
    groups=Counter()
    for student in problem.entities["students"].values():
        groups[student.group_id]+=per_person["student",student.student_id]
    return totals,per_person,groups


def replay(problem,initial,final,metrics):
    previous=initial
    seen={fingerprint(initial)}
    moved=set()
    owner_moves=Counter()
    cumulative=0
    result=[]
    policy=metrics.get("effective_policy")
    start_quality=quality(problem,initial) if policy else None
    for index,row in enumerate(metrics.get("revisions",[]),1):
        schedule=decode(row["assignments"])
        check=validate_schedule(problem,schedule,partial=not policy)
        assert not check.violations and (check.valid or not policy),row["offer"]
        old={a.event_id:a for a in previous}
        current={a.event_id:a for a in schedule}
        changed={e for e,a in current.items() if old.get(e)!=a}
        scope=set(row["scope"])
        owners={e:problem.facts[e].course.owner_agent_id for e in scope}
        assert old.keys()<=current.keys() and changed and changed<=scope and not changed&problem.locks.keys()
        assert row["actor"] in owners.values() and all(e in row["scope_consents"][o] for e,o in owners.items())
        required=set(owners.values())|{party for event in changed for party in problem.facts[event].subscribers}
        assert set(row["final_consents"])==required and set(row["final_consents"].values())=={row["offer"]}
        before=fingerprint(previous)
        after=fingerprint(schedule)
        identity=json.dumps([problem.snapshot.fingerprint,index-1,before,row["actor"],tuple(sorted(scope)),after])
        assert sha256(identity.encode()).hexdigest()==row["offer"]
        assert row["revision"]==index and row["base_hash"]==before and row["hash"]==after and after not in seen
        assert sorted(changed)==row["changed"]
        if policy:
            base=quality(problem,previous)[0]
            updated,individual,groups=quality(problem,schedule)
            assert base==row["before"] and updated==row["after"]
            assert (updated<base if policy["mode"]=="lex" else updated!=base and all(a<=b for a,b in zip(updated,base)))
            moved.update(changed)
            cumulative+=len(changed)
            owner_moves.update(owners[e] for e in changed)
            assert len(moved)<=policy["effective_distinct"] and cumulative<=policy["cumulative"]
            assert dict(owner_moves)==row["spent"] and all(n<=policy["per_owner"] for n in owner_moves.values())
            assert sum(a!=current[a.event_id] and problem.facts[a.event_id].priority=="P" for a in initial)<=policy["mandatory"]
            individual_limit=policy["max_individual_idle_increase"]
            group_limit=policy["max_group_idle_increase"]
            if individual_limit is not None:
                assert all(individual[p]-start_quality[1][p]<=individual_limit for p in set(individual)|set(start_quality[1]))
            if group_limit is not None:
                assert all(groups[g]-start_quality[2][g]<=group_limit for g in groups)
        result.append({"revision":index,"sha256":after,"complete":check.complete,"hard_violations":0,"quality":row["after"]})
        previous=schedule
        seen.add(after)
    assert fingerprint(previous)==fingerprint(final)
    return result


def grid_runs(problems):
    for path in sorted((ROOT/"runs").rglob("*.json")):
        row=read(path)
        captured={"path":str(path),"key":row["key"],"arm":row["arm"],"status":row["status"],"published":row["valid"],"revisions":[]}
        if "assignments" not in row:
            assert not row["valid"]
            yield captured|{"validation":"NO_SCHEDULE"}
            continue
        p=problems[row["key"]]
        assert p.snapshot.fingerprint==row["snapshot"]
        final=decode(row["assignments"])
        check=validate_schedule(p,final)
        assert check.valid==row["valid"] and json.loads(json.dumps([asdict(v) for v in check.violations]))==row["errors"],path
        if check.valid:
            assert quality(p,final)[0]==row["quality_final"]["potential"],path
        if row["arm"]=="A0" and "revisions" in row["metrics"]:
            initial=tuple(p.locks.values())
        elif row["arm"]=="C0-O2":
            initial=decode(row["initial_central"]["assignments"])
            assert validate_schedule(p,initial).valid
        elif row["arm"].startswith("O2"):
            initial=p.existing
            assert validate_schedule(p,initial).valid
        else:
            initial=None
        if initial is not None:
            captured["revisions"]=replay(p,initial,final,row["metrics"])
        yield captured|{"validation":"CHECKED","complete":check.complete,"hard_violations":len(check.violations),
                        "missing":len(check.missing),"sha256":fingerprint(final)}


def verify_all():
    from phase63_verify import verify as legacy_check

    registry=read(ROOT/"scaling-registration.json")
    if (ROOT/"scaling-supplement.json").exists():
        supplement=read(ROOT/"scaling-supplement.json")
        registry["fixtures"].update(supplement["fixtures"])
        registry["planned"].extend(supplement["planned"])
    problems={key:load(validate(fixture_path(key)).snapshot) for key in registry["fixtures"]}
    assert all(problems[key].snapshot.fingerprint==value["hash"] for key,value in registry["fixtures"].items())
    witnesses={}
    for path in sorted((ROOT/"evaluator-only").glob("*.json")):
        p=problems[path.stem]
        schedule=decode(read(path))
        assert validate_schedule(p,schedule).valid,path
        witnesses[path.stem]=fingerprint(schedule)
    results=list(grid_runs(problems))
    assert {str(ROOT/"runs"/s["key"]/s["arm"]/(str(s["repeat"])+".json")) for s in registry["planned"]}<={r["path"] for r in results}
    legacy=[legacy_check(read(p)) for p in sorted((ROOT/"legacy-runs").rglob("record.json"))]
    public_legacy=read(ROOT/"legacy-quality-public-comparison.json")
    p=load(validate(fixture_path("legacy-D06-v1-prepared")).snapshot)
    initial=p.existing
    final=decode(public_legacy["assignments"])
    assert validate_schedule(p,initial).valid and validate_schedule(p,final).valid==public_legacy["valid"]
    public_legacy_trace=replay(p,initial,final,public_legacy["metrics"])
    for key in read(ROOT/"strategic-registration.json")["cases"]:
        problems[key]=load(validate(fixture_path(key)).snapshot)
    strategies={}

    def check_variant(problem,outcome):
        if not outcome:
            return False
        schedule=decode(outcome["schedule"])
        assert validate_schedule(problem,schedule).valid==outcome["valid"]
        if outcome["valid"]:
            assert quality(problem,schedule)[0]==outcome["quality"]
        return outcome["valid"]

    for path in sorted((ROOT/"qualification").rglob("*.json")):
        row=read(path)
        problem=problems[row["key"]]
        strategies[str(path)]={"valid":check_variant(problem,row["outcome"]),
            "counterfactuals_checked":len([check_variant(problem,c["counterfactual"]) for c in row["causal"]])}
    for control in read(ROOT/"strategy-offline.json"):
        for outcome in [control["baseline"],*control["alternatives"].values()]:
            check_variant(problems[control["key"]],outcome)
    demo=ROOT/"demo-result"
    manifest=read(demo/"result_manifest.json")
    assert manifest["schedule_sha256"]==sha256((demo/"schedule.json").read_bytes()).hexdigest()
    assert validate_schedule(problems["published-demo"],decode(read(demo/"schedule.json"))).valid
    report={"pilot_runs":results,"legacy_runs":legacy,"legacy_public":{"valid":public_legacy["valid"],"revisions":public_legacy_trace},
            "evaluator_witnesses":witnesses,"runtime_qualification":strategies,
            "counts":{"public_runs":len(results),"public_valid_finals":sum(r["published"] for r in results),
                      "public_transaction_revisions":sum(len(r["revisions"]) for r in results)+len(public_legacy_trace),
                      "legacy_revisions":sum(len(r["revisions"]) for r in legacy)}}
    save(ROOT/"independent-schedule-validation.json",report)
    print(json.dumps(report["counts"],sort_keys=True))
    return report


if __name__=="__main__":
    verify_all()
