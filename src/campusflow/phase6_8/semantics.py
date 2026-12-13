"""Closed peer and preference protocols. Model choices are data, not authority."""
from dataclasses import dataclass
from time import monotonic

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.planning import fingerprint, measure
from campusflow.phase6_4.solver import Domains, Options, Terms, solve_scope
from campusflow.phase6_6.quality import Floor8FairBoard, floor8_pareto_profile
from campusflow.phase6_7.hotspot import build_hotspot_neighborhoods, compute_quality_hotspots, solve_quality_scoped
from campusflow.phase6_7.pilots import INJECTION_PATTERNS
from campusflow.phase6_5.planning import dependencies

from .engine import choice_schema, commit, decode_choice, digest


class RestrictedDomain(Domains):
    """Temporary event-specific search restriction; the physical checker remains unchanged."""
    def __init__(self, problem, event, allowed):
        super().__init__(problem)
        self.event=event
        self.allowed=frozenset(allowed)

    def get(self,event,guard=lambda:None):
        rows=super().get(event,guard)
        return tuple(a for a in rows if a.key in self.allowed) if event==self.event else rows


def ask(problem, board, router, model, actor, stage, prompt, observation, choices, *, deadline):
    if model is None or router is None or model.provider not in {"ollama","mock"} or monotonic()>=deadline:
        return None,{"status":"PROVIDER_UNAVAILABLE","source":"HOST"}
    base=board.revision,fingerprint(board.state)
    r=router.call(model_spec=model,actor=actor,stage=stage,system_prompt=prompt,
        observation=observation|{"choices":list(choices)},schema=choice_schema(choices),
        deadline=deadline,data_kind=problem.snapshot.manifest.data_kind,allow_external_synthetic=False,
        revision=base[0],state_hash=base[1])
    meta={"request_id":r.request_id,"actual_model":r.actual_model,"source":"MODEL" if model.provider=="ollama" else "MOCK",
          "status":r.error_category or "ACCEPTED","wall_s":r.wall_s}
    if r.error_category:
        return None,meta
    try:
        choice=decode_choice(r.final_text or "",choices)
    except (TypeError,ValueError):
        return None,meta|{"status":"INVALID_RESPONSE"}
    if base!=(board.revision,fingerprint(board.state)) or monotonic()>=deadline:
        return None,meta|{"status":"STALE_OR_TIMEOUT"}
    return choice,meta


def negotiate(problem, board, agents, *, actor, peer, scope, peer_event, preferred, router, model, seconds=45):
    """A two-round peer can reject or propose a legal new slot, then consent to the new offer."""
    deadline=monotonic()+seconds
    scope=tuple(sorted(scope))
    if (peer==actor or peer_event not in agents[peer].owned or peer_event not in scope
            or peer_event in problem.locks or peer_event in board.protected or len(scope)>12):
        return {"status":"UNAUTHORIZED_SCOPE","operations":[]}
    owners={problem.facts[e].course.owner_agent_id for e in scope}
    if actor not in owners or any(e not in agents[problem.facts[e].course.owner_agent_id].scope_consent(scope,board) for e in scope):
        return {"status":"SCOPE_DENIED","operations":[]}
    domains=Domains(problem)
    slots={a.key for a in domains.get(peer_event)}
    if preferred not in slots:
        return {"status":"NO_LEGAL_COUNTER","operations":[]}
    fixed=tuple(a for a in board.state if a.event_id not in scope)
    rows=[]
    for turn in range(2):
        result=solve_scope(problem,scope,fixed,options=Options(seconds=4,seed=67),domains=domains,deadline=deadline,
                           terms=Terms(objective="MIN_DISRUPTION"))
        if not result.assignments:
            return {"status":result.status,"operations":rows}
        offer=board.offer(actor,scope,result.assignments)
        slot=next(a.key for a in offer.assignments if a.event_id==peer_event)
        matches=slot==preferred
        choices=("ACCEPT","REJECT") if matches else ("COUNTER_PREFERRED","REJECT")
        choice,meta=ask(problem,board,router,model,peer,"PEER_OFFER",
            "Represent the peer's stated slot preference. If the offer matches it, accept; otherwise request the legal preferred slot.",
            {"offer":offer.offer_id,"round":turn+1,"proposed_slot":slot,"requested_slot":preferred,
             "matches":matches,"counter_changes_only_your_event":True},choices,deadline=deadline)
        rows.append(meta|{"choice":choice,"slot":slot,"offer":offer.offer_id,"restriction":turn>0,"native":result.metrics.get("native_calls",0)})
        if monotonic()>=deadline or choice in (None,"REJECT"):
            return {"status":meta["status"] if choice is None else "PEER_VETOED","operations":rows}
        if choice=="ACCEPT":
            result_status=commit(board,agents,offer,lambda:monotonic()>=deadline)
            return {"status":result_status,"operations":rows,"preference_met":matches,
                    "counter_executed":turn==1,"complete_valid":validate_schedule(problem,board.state).valid}
        if turn:
            break
        domains=RestrictedDomain(problem,peer_event,{preferred})
    return {"status":"NEGOTIATION_LIMIT","operations":rows}


@dataclass(frozen=True)
class Preference:
    proposal: str
    run: str
    dataset: str
    revision: int
    board_sha256: str
    group: str


def preview_gap(text, run_id, board, router, model, *, seconds=25):
    """Compile the supported group-gap preference. Unknown targets use clarification."""
    if not isinstance(text,str) or not text or len(text)>400:
        return "CLARIFY",None,[]
    if any(pat in text.casefold() for pat in INJECTION_PATTERNS+("ignoruj","odemkni","obejdi")):
        return "REJECTED_INJECTION",None,[]
    groups={f"G{i}":g for i,g in enumerate(sorted(board.problem.entities["groups"]),1)}
    if not groups:
        return "CLARIFY",None,[]
    deadline=monotonic()+seconds
    intent,meta=ask(board.problem,board,router,model,"PREFERENCE_COMPILER","PREFERENCE_KIND",
        "Classify the user's request. Supported only: soft minimization of waiting/gaps for one student group. Other requests are unsupported.",
        {"user_text":text},("GROUP_GAP","CLARIFY","UNSUPPORTED"),deadline=deadline)
    if intent!="GROUP_GAP":
        return intent or meta["status"],None,[meta]
    aliases={ref:{"id":g,"name":board.problem.entities["groups"][g].name} for ref,g in groups.items()}
    handle,params=ask(board.problem,board,router,model,"PREFERENCE_COMPILER","PREFERENCE_TARGET",
        "Match the explicit group in the user text. If absent or ambiguous, choose CLARIFY; never guess.",
        {"user_text":text,"groups":aliases},(*groups,"CLARIFY"),deadline=deadline)
    if handle not in groups:
        return handle or params["status"],None,[meta,params]
    body=[run_id,board.problem.snapshot.fingerprint,board.revision,fingerprint(board.state),groups[handle]]
    return "PREVIEW_READY",Preference(digest(body),*body),[meta,params]


def apply_gap(preference, *, approval_id, run_id, board, agents, seen, max_ops=12, seconds=8):
    """Use approved group-specific scope restrictions and preserve all normal quality guards."""
    if (approval_id!=preference.proposal or preference.proposal in seen or
        (preference.run,preference.dataset,preference.revision,preference.board_sha256)!=(run_id,
         board.problem.snapshot.fingerprint,board.revision,fingerprint(board.state))):
        raise PermissionError("missing, stale or used approval")
    if preference.proposal!=digest([preference.run,preference.dataset,preference.revision,preference.board_sha256,preference.group]):
        raise PermissionError("preference hash mismatch")
    p=board.problem
    if preference.group not in p.entities["groups"] or not validate_schedule(p,board.state).valid:
        raise ValueError("invalid preference target or start")
    seen.add(preference.proposal)
    initial=board.state
    candidate=Floor8FairBoard(p,initial,floor8_pareto_profile(),protected=board.protected)
    focus={e for e,f in p.facts.items() if any(p.entities["students"][s].group_id==preference.group for s in f.students)}
    hotspots=[h for h in compute_quality_hotspots(p,initial,protected=board.protected,max_hotspots=len(p.facts)) if h["event_id"] in focus]
    neighborhoods=build_hotspot_neighborhoods(p,candidate,hotspots,dependencies(p))
    before=measure(p,initial)["groups"][preference.group]
    deadline=monotonic()+seconds
    rows=[]
    for op,actor,scope in neighborhoods[:max_ops]:
        if monotonic()>=deadline:
            break
        # The approved soft preference changes search scope. Candidate acceptance
        # specifically requires lowering this group's gap, alongside exact Pareto.
        result=solve_quality_scoped(p,scope,tuple(a for a in initial if a.event_id not in scope),
            reference=initial,quality_target=measure(p,initial)["potential"],deadline=deadline)
        rows.append({"operator":op,"scope_size":len(scope),"group_directed":bool(set(scope)&focus),
                     "native":result.metrics.get("native_calls",0),"status":result.status})
        if result.valid and measure(p,result.assignments)["groups"][preference.group]<before:
            status=commit(candidate,agents,candidate.offer(actor,scope,result.assignments),lambda:monotonic()>=deadline)
            rows[-1]["transaction"]=status
            if status=="COMMITTED":
                break
    after=measure(p,candidate.state)["groups"][preference.group]
    return {"status":"ACHIEVED" if after<before else "NO_GAIN","before":before,"after":after,
            "original_preserved":fingerprint(board.state)==preference.board_sha256,
            "operations":rows,"board":candidate}
