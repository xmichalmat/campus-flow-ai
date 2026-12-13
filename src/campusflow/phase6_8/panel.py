"""Independent local votes over a sealed, comparable set of case evidence."""
from dataclasses import replace
import json
from time import monotonic

from campusflow.phase6_2.contract import Rejection
from campusflow.phase6_3.arbitration import Fact, ranking, verify

from .casework import CaseWorkError, base_failures
from .engine import digest

ROLES = {
    "ACADEMIC": "Preserve verified instructional requirements and cohort coverage. Prefer assigning more outstanding events. Treat missing credits and priorities as unknown.",
    "IMPACT": "Compare affected people, relocations, changes to idle minutes and travel. Prefer smaller disruption with comparable gains.",
    "FAIRNESS": "Compare the highest burden placed on any owner and previous verified relocations. Prefer proportionate changes for comparable outcomes.",
}


def consensus(votes, allowed):
    counts = {}
    for vote in votes:
        choice = vote.get("candidate_id")
        if vote.get("status")=="VALID" and choice in allowed:
            counts.setdefault(choice,set()).add(vote["role"])
    winner = next((choice for choice,roles in counts.items() if len(roles)>=2),None)
    return {"status":"UNANIMOUS" if winner and len(counts[winner])==3 else "MAJORITY" if winner else "NO_CONSENSUS",
            "recommendation":winner,"tally":{key:len(roles) for key,roles in counts.items()}}


def strict_json(raw):
    def pairs(items):
        output = dict(items)
        if len(output)!=len(items):
            raise ValueError("duplicate key")
        return output
    result = json.loads(raw,object_pairs_hook=pairs)
    if not isinstance(result,dict):
        raise ValueError("expected object")
    return result


def evidence(work, packet):
    choices = {}
    archived = work.board.history
    for c in packet["candidates"]:
        past = {alias:0 for alias in c["required_owners"]}
        for row in archived:
            before = {a["event_id"] for a in row["assignments"]} - set(row["changed"])
            # Count only proven relocations of already committed events. A first
            # assignment is not counted as a concession.
            if row["revision"]>1:
                prior = {a["event_id"] for a in archived[row["revision"]-2]["assignments"]}
                before |= prior
            for event in set(row["changed"]) & before:
                owner = work.aliases[work.p.facts[event].course.owner_agent_id]
                if owner in past:
                    past[owner]+=1
        choices[c["candidate_id"]] = {"kind":c["kind"],"newly_assigned":c["newly_assigned"],
            "remaining":c["remaining"],"students":c["students"],"teachers":c["teachers"],"moves":c["moves"],
            "gap_delta":c["gap_delta"],"travel_delta":c["travel_delta"],"owner_moves":c["owner_moves"],
            "prior_owner_relocations":past,"priority_counts":c["priority_counts"],"ects":c["ects"]}
    if not choices and packet["next_round"]:
        choices[packet["next_round"]["plan_id"]]={"kind":"START_NEW_ROUND","bounded_probes":len(packet["next_round"]["scopes"]),
                                                  "assignment_witness":False}
    for preview in packet["exclusions"]:
        if len(choices)>=5:
            break
        if preview["eligible"]:
            choices[preview["proposal_id"]]={"kind":"DEFER_SECTION_FOR_MANUAL_WORK","required_manual":preview["required_manual"],
                "students":preview["students"],"teachers":preview["teachers"],"excluded_assigned":len(preview["assigned_events"]),"ects":None}
    if not choices:
        choices["DEFER"]={"kind":"DEFER_CASE","verified_alternatives":0,"board_mutation":False}
    scope = packet["packet_id"]
    facts = {}
    for index,(choice,metrics) in enumerate(choices.items(),1):
        for name,value in metrics.items():
            if value is not None:
                key = f"A{index}_{name}"
                facts[key]=Fact(name,choice,(value,),"SUBSTANTIVE_COMPARISON",work.revision,scope,"validated case evidence",(choice,))
    rules = {(choice,"VERIFIED_TRADEOFF"):([k for k,f in facts.items() if choice in f.supports],[]) for choice in choices}
    return choices,facts,rules


def run_panel(work):
    packet = work.packet()
    runtime=work.runtime
    existing=runtime.s["case_panels"].get(work.group)
    if existing and existing["packet_id"]==packet["packet_id"]:
        return existing  # an interrupted attempt also consumes the same bounded reservation
    options,facts,rules=evidence(work,packet)
    difficult = len(packet["parties"])>=3 or (base_failures(work.s,work.members)>=5 and len(options)>=2)
    candidates=[c for c in packet["candidates"] if c["executable"]]
    comparable = [c for c in candidates if c["remaining"]==min(item["remaining"] for item in candidates)] if candidates else []
    sides = [{"label":c["candidate_id"],"event":c["candidate_id"],"priority":"P","simulated_moves":c["moves"],
              "direct_students":c["students"],"direct_teachers":c["teachers"],
              "prior_relocations":sum(options[c["candidate_id"]]["prior_owner_relocations"].values()),
              "simulation":{"total_concessions":c["moves"]}} for c in comparable]
    baseline,comparison = ranking({"sides":sides},[side["label"] for side in sides])
    baseline = baseline or (packet["next_round"]["plan_id"] if packet["next_round"] else "DEFER")
    result = {"packet_id":packet["packet_id"],"board_hash":work.base,"revision":work.revision,"votes":[],
              "status":"RUNNING","recommendation":None,"baseline":baseline,"advisory_only":True,
              "choices":list(options),"same_model_possible":True,"tally":{},"baseline_detail":comparison}
    runtime.s["case_panels"][work.group]=result
    if not difficult or len(options)<2:
        result["status"]="PANEL_NOT_REQUIRED"
        runtime.event("ADVISORY_PANEL",source="HOST",lineage=work.lineage,status=result["status"])
        runtime.save()
        return result
    candidate_refs = {f"C{i}":choice for i,choice in enumerate(options,1)}
    fact_refs = {f"F{i}":key for i,key in enumerate(facts,1)}
    reverse = {choice:key for key,choice in candidate_refs.items()}
    schema={"type":"object","additionalProperties":False,"required":["candidate_id","reason_code","supporting_fact_ids","opposing_fact_ids"],
            "properties":{"candidate_id":{"type":"string","enum":[*candidate_refs,"ABSTAIN"]},
                          "reason_code":{"type":"string","enum":["VERIFIED_TRADEOFF","INSUFFICIENT_EVIDENCE"]},
                          "supporting_fact_ids":{"type":"array","maxItems":3,"items":{"type":"string","enum":list(fact_refs)}},
                          "opposing_fact_ids":{"type":"array","maxItems":0,"items":{"type":"string"}}}}
    common = {"choices":list(candidate_refs),"facts":{ref:{"candidate":reverse[facts[key].subject],
              "metric":facts[key].claim,"value":facts[key].value[0]} for ref,key in fact_refs.items()}}
    example_ref,example_fact=next(iter(common["facts"].items()))
    example=json.dumps({"candidate_id":example_fact["candidate"],"reason_code":"VERIFIED_TRADEOFF",
                        "supporting_fact_ids":[example_ref],"opposing_fact_ids":[]},separators=(",",":"))
    request_seconds=max(runtime.config.request_seconds, 40)
    deadline=min(runtime.deadline,monotonic()+3*request_seconds)
    for role, lens in ROLES.items():
        model=runtime.models.get(role) or runtime.models.get("default")
        row={"role":role,"source":"UNAVAILABLE","status":"MODEL_UNAVAILABLE","configured_model":model.model_id if model else None}
        if runtime.stop() or deadline<=monotonic() or runtime.s["calls"]>=runtime.config.calls:
            result["votes"].append(row|{"status":"INFERENCE_BUDGET_OR_CANCELLED"})
            continue
        if not model or model.provider not in {"ollama","mock"} or not runtime.router:
            result["votes"].append(row)
            continue
        if model.provider=="mock" and work.p.snapshot.manifest.data_kind!="synthetic":
            result["votes"].append(row|{"status":"PROVIDER_BLOCKED"})
            continue
        runtime.s["calls"]+=1
        nonce=digest([packet["packet_id"],role,runtime.s["calls"],runtime.run_id,work.revision])
        runtime.s["inflight"]={"stage":"CASE_PANEL","panel_role":role,"panel_group":work.group,"seconds":request_seconds}
        runtime.save()
        end=min(deadline,monotonic()+request_seconds)
        response=runtime.router.call(model_spec=replace(model,max_output_tokens=128,context_size=4096),actor=role,
            stage="ADVISORY_PANEL",system_prompt=lens+" Advisory only. Pick one candidate, cite facts assigned to that candidate, and use this exact JSON shape: "
            +example+". Use ABSTAIN with INSUFFICIENT_EVIDENCE and two empty lists if needed.",
            observation=common|{"nonce":nonce},schema=schema,deadline=end,data_kind=work.p.snapshot.manifest.data_kind,
            allow_external_synthetic=False,revision=work.revision,state_hash=work.base)
        runtime.s["inflight"]=None
        row.update(actual_model=response.actual_model,wall_seconds=response.wall_s,request_id=response.request_id,
                   input_tokens=response.input_tokens,output_tokens=response.output_tokens)
        try:
            if response.error_category or runtime.stop() or response.actual_model!=model.model_id:
                row["status"]=response.error_category or ("CANCELLED" if runtime.stop() else "MODEL_IDENTITY_MISMATCH")
            else:
                raw=strict_json(response.final_text or "")
                if set(raw)!=set(schema["required"]):
                    raise ValueError("Vote shape")
                choice_ref=raw.pop("candidate_id")
                choice=choice_ref if choice_ref=="ABSTAIN" else candidate_refs[choice_ref]
                if choice=="ABSTAIN":
                    if raw!={"reason_code":"INSUFFICIENT_EVIDENCE","supporting_fact_ids":[],"opposing_fact_ids":[]}:
                        raise ValueError("Invalid abstention")
                    status="ABSTAIN"
                else:
                    if any(not isinstance(raw[key],list) or len(raw[key])>3 for key in ("supporting_fact_ids","opposing_fact_ids")):
                        raise ValueError("Invalid references")
                    for field in ("supporting_fact_ids","opposing_fact_ids"):
                        raw[field]=[fact_refs[ref] for ref in raw[field]]
                    verify(raw|{"decision":choice},rules,facts,revision=work.revision,scope=packet["packet_id"])
                    status="VALID"
                row.update(candidate_id=choice,status=status,source="MODEL" if model.provider=="ollama" else "TEST",**raw)
        except (KeyError,ValueError,TypeError,Rejection):
            row["status"]="INVALID_VOTE"
        result["votes"].append(row)
        runtime.event("ADVISORY_VOTE",source=row["source"],lineage=work.lineage,status=row["status"],
                      model=row.get("actual_model"),wall_s=row["wall_seconds"],panel_role=role)
        runtime.save()
    result.update(consensus(result["votes"],options.keys()))
    result["differs_from_baseline"]=bool(result["recommendation"] and result["recommendation"]!=baseline)
    result["evidence"]={key:{"choice":item.subject,"metric":item.claim,"value":item.value[0]} for key,item in facts.items()}
    runtime.event("ADVISORY_PANEL",source="HOST",lineage=work.lineage,status=result["status"])
    runtime.save()
    return result
