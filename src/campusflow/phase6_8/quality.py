"""Model-selected operator priorities using the Phase 6.7 movable-only exact kernel."""
from time import monotonic

from campusflow.phase6_4.planning import fingerprint, measure
from campusflow.phase6_4.solver import Options
from campusflow.phase6_6.quality import Floor8FairBoard, floor8_pareto_profile
from campusflow.phase6_7.hotspot import build_hotspot_neighborhoods, compute_quality_hotspots, solve_quality_scoped

from .engine import assignments, commit, digest, restore_board


def quality(runtime, *, deterministic=False):
    rt=runtime
    p=rt.p
    state=rt.s
    rt.save()
    initial=rt.board.state
    q=state.setdefault("quality",{"history":[],"start_elapsed":state["elapsed"],"seen":[],"operations":0,"decision":None,
                                  "start":fingerprint(initial),"applicable":False})
    if q["start"]!=fingerprint(initial):
        raise ValueError("quality start changed")
    board=restore_board(Floor8FairBoard(p,initial,floor8_pareto_profile(),protected=rt.protected),q["history"],rt.agents)
    deadline=min(rt.deadline,monotonic()+max(0,rt.config.quality_seconds-(state["elapsed"]-q["start_elapsed"])))
    options=Options(seconds=rt.config.solver_seconds,operations=max(1,rt.config.quality_ops),seed=rt.config.seed)
    status="NOT_APPLICABLE"
    while q["operations"]<rt.config.quality_ops and monotonic()<deadline and not rt.stop():
        hotspots=compute_quality_hotspots(p,board.state,protected=rt.protected,max_hotspots=10)
        neighborhoods=build_hotspot_neighborhoods(p,board,hotspots,rt.indexes)
        if not neighborhoods:
            break
        q["applicable"]=True
        if q["decision"] is None:
            counts={}
            for op,_,_ in neighborhoods:
                counts[op]=counts.get(op,0)+1
            choices=("RANKED",*sorted(op for op,count in counts.items() if count and neighborhoods[0][0]!=op))
            decision=None
            if len(choices)>1 and not deterministic:
                decision=rt.infer(neighborhoods[0][1],"QUALITY_STRATEGY",choices,
                    {"neighborhood_counts":counts,"objective":"Pareto earliest weighted student/teacher idle, travel, preference",
                     "probes_left":rt.config.quality_ops-q["operations"],"RANKED":"use heuristic order"},
                    "Select a neighborhood operator to prioritize across several exact CP-SAT probes.",deadline=deadline)
            q["decision"]=decision or {"choice":"RANKED","source":"DETERMINISTIC" if deterministic else (
                "FALLBACK" if len(choices)>1 else "FORCED")}
            rt.save()
        choice=q["decision"]
        if choice["source"]=="FALLBACK" and not rt.config.fallback:
            status="BLOCKED_PROVIDER"
            break
        if choice["choice"]!="RANKED":
            neighborhoods.sort(key=lambda t:t[0]!=choice["choice"])
        next_scope=None
        base=board.state
        for operator,actor,scope in neighborhoods:
            key=digest([fingerprint(base),scope])
            if key not in q["seen"]:
                next_scope=operator,actor,scope,key
                break
        if next_scope is None:
            status="LOCAL_STAGNATION"
            break
        operator,actor,scope,key=next_scope
        q["seen"].append(key)
        q["operations"]+=1
        state["inflight"]={"stage":"QUALITY_SOLVE"}
        rt.save()
        used=choice["source"] if choice["choice"] in ("RANKED",operator) else "HOST"
        if any(e not in rt.agents[p.facts[e].course.owner_agent_id].scope_consent(scope,board) for e in scope):
            outcome,native="SCOPE_DENIED",0
        else:
            result=solve_quality_scoped(p,scope,tuple(a for a in base if a.event_id not in scope),
                reference=base,quality_target=measure(p,base)["potential"],options=options,domains=rt.domains,
                deadline=deadline,cancelled=lambda:bool(rt.stop()))
            outcome,native=result.status,result.metrics.get("native_calls",0)
            if result.assignments:
                outcome=commit(board,rt.agents,board.offer(actor,scope,result.assignments),
                    lambda:bool(rt.stop()) or monotonic()>=deadline)
        state["inflight"]=None
        q["history"]=board.history
        rt.event("QUALITY_SOLVE",source=used,actor=actor,request_id=choice.get("request_id") if used!="HOST" else None,
            quality_revision=board.revision,operation=q["operations"],operator=operator,scope_size=len(scope),
            consumed=bool(native and used in ("MODEL","MOCK")),native=native,status=outcome,
            offer=board.history[-1]["offer"] if outcome=="COMMITTED" else None)
        status="LOCAL_STAGNATION"
        rt.save()
    if rt.stop():
        status=rt.stop()
    elif q["operations"]>=rt.config.quality_ops and rt.config.quality_ops:
        status="OPERATION_LIMIT"
    elif monotonic()>=deadline and q["applicable"]:
        status="WALL_LIMIT"
    q["status"]=status
    q["before"]=measure(p,initial)["potential"]
    q["after"]=measure(p,board.state)["potential"]
    rt.event("QUALITY_END",source="HOST",status=status)
    rt.save()
    return board.state


def participation(runtime, feasibility):
    s=runtime.s
    events=s["events"]
    asked=[e for e in events if e.get("attempted")]
    accepted=[e for e in asked if e["source"]=="MODEL" and e["status"]=="ACCEPTED"]
    solved=[e for e in events if e.get("consumed") and e["source"]=="MODEL"]
    quality_used=sum(e["stage"]=="QUALITY_SOLVE" for e in solved)
    guided_owners={e["actor"] for e in solved if e["stage"]!="QUALITY_SOLVE"}
    owner_commits=sum(e["stage"]!="QUALITY_SOLVE" and e.get("offer") is not None for e in solved)
    fallback=sum(e.get("offer") is not None and e["source"]=="FALLBACK" for e in events)
    eligible=set(s["eligible"])
    applicable=s.get("quality",{}).get("applicable")
    if not feasibility["valid"]:
        state="HYBRID_INCOMPLETE"
    elif not s["lines"]:
        state="NOT_APPLICABLE"
    elif eligible and eligible<=guided_owners and owner_commits and (not applicable or quality_used) and not fallback:
        state="PRODUCT_HYBRID_COMPLETE"
    else:
        state="HYBRID_DEGRADED"
    last_chance_attempts=sum(e["stage"]=="LAST_CHANCE_SEARCH" for e in events)
    last_chance_commits=sum(e.get("offer") is not None and e["stage"]=="LAST_CHANCE_SEARCH" for e in events)
    return {"status":state,"eligible_owners":len(eligible),"eligible_owner_coverage":{
        a:{"strategy":s["strategies"].get(a),"consumed":a in guided_owners} for a in sorted(eligible)},
        "no_work_owners":s["no_work"],"llm_attempted":sum(e.get("provider")=="ollama" for e in asked),
        "llm_accepted":len(accepted),"llm_consumed":len({e["request_id"] for e in solved}),
        "llm_affected_commits":sum(e.get("offer") is not None for e in solved),
        "fallback_commits":fallback,"deterministic_commits":sum(e.get("offer") is not None and e["source"] in ("HOST","FORCED","DETERMINISTIC") for e in events),
        "last_chance_attempts":last_chance_attempts,"last_chance_commits":last_chance_commits,
        "quality_model_guided_probes":quality_used,"llm_causal_gain":None,"causal_replays":s["causal"]}
