"""Revision-bound typed qualification tools for the public scheduling kernel."""
from dataclasses import dataclass
import time

from campusflow.phase6_2.contract import Rejection,ref_enum,sequence,shape
from .planning import fingerprint,measure
from .solver import Domains,Options,Terms,solve_scope


@dataclass(frozen=True)
class Request:
    scope:tuple
    terms:Terms
    exclude_offers:tuple=()


class Strategy:
    def __init__(self,board,actor,permissions,*,options=Options(seconds=4,operations=6)):
        self.board=board
        self.actor=actor
        self.options=options
        self.permissions={a:frozenset(v)&set(board.problem.by_owner[a]) for a,v in permissions.items()}
        allowed=set().union(*self.permissions.values())-board.problem.locks.keys()-board.protected
        self.events={f"E{i}":event for i,event in enumerate(sorted(allowed),1)}
        self.domains=Domains(board.problem)
        self.revision=board.revision
        self.state=fingerprint(board.state)
        self.deadline=time.monotonic()+options.seconds
        self.offers={}
        self.operations=0
        self.seen=set()
        period_ids={a.key for event in allowed for a in self.domains.get(event)}
        room_ids={a.room_id for event in allowed for a in self.domains.get(event)}
        self.slots={f"S{i}":slot for i,slot in enumerate(sorted(period_ids),1)}
        self.rooms={f"R{i}":room for i,room in enumerate(sorted(room_ids),1)}

    def display(self):
        p=self.board.problem
        current={a.event_id:a for a in self.board.state}
        slots={s:{"day":d,"period_id":period,"start_minute":p.periods[period].start_minute,
                  "end_minute":p.periods[period].end_minute} for s,(d,period) in self.slots.items()}
        events={}
        slot_ref={v:k for k,v in self.slots.items()}
        room_ref={v:k for k,v in self.rooms.items()}
        for ref,e in self.events.items():
            f=p.facts[e]
            teacher=p.entities["teachers"][f.course.teacher_id]
            events[ref]={"owned":f.course.owner_agent_id==self.actor,"priority":f.priority,
                         "current_slot":slot_ref.get(current[e].key) if e in current else None,
                         "current_room":room_ref.get(current[e].room_id) if e in current else None,
                         "placements":[[slot_ref[a.key],room_ref[a.room_id]] for a in self.domains.get(e)],
                         "teacher_preferred_slots":[k for k,(_,period) in self.slots.items() if period in teacher.preferred_periods]}
        return {"version":"campusflow-tool/6.4","revision":self.revision,"snapshot":self.state,
                "mode":"quality" if self.board.quality else "repair","events":events,"slots":slots,"rooms":list(self.rooms),
                "quality":measure(p,self.board.state)["potential"] if self.board.quality else None,
                "quality_order":["student idle","teacher idle","travel","teacher preference"],
                "offers":{k:{"scope":[ref for ref,e in self.events.items() if e in scope]}
                          for k,(scope,_) in self.offers.items()}}

    def schema(self):
        fields={"events":sequence(self.events,1,6),"avoid_slots":sequence(self.slots,maximum=8),
                "protect_events":sequence(self.events,maximum=6),"required_room":
                    {"anyOf":[ref_enum(self.rooms),{"type":"null"}]} if self.rooms else {"type":"null"},
                "max_mandatory_moves":{"anyOf":[{"type":"integer","minimum":0,"maximum":6},{"type":"null"}]},
                "exclude_offers":sequence(self.offers,maximum=4),
                "objective":ref_enum(["MIN_DISRUPTION","FEASIBILITY"])}
        return shape(fields,{"events"})

    def decode(self,raw):
        if self.revision!=self.board.revision or self.state!=fingerprint(self.board.state):
            raise Rejection("STALE_OBSERVATION","revision","Request a fresh observation.",False)
        if not isinstance(raw,dict) or raw.keys()-self.schema()["properties"].keys() or "events" not in raw:
            raise Rejection("SCHEMA_ERROR","$","Use the declared tool fields.")
        def refs(key,values,minimum=0,maximum=6):
            supplied=raw.get(key,[])
            if (not isinstance(supplied,list) or not minimum<=len(supplied)<=maximum
                    or any(not isinstance(x,str) or x not in values for x in supplied) or len(set(supplied))!=len(supplied)):
                raise Rejection("UNKNOWN_OR_DUPLICATE_REFERENCE",key,"Use current distinct references.",valid_refs=tuple(values))
            return tuple(values[k] for k in supplied)
        scope=tuple(sorted(refs("events",self.events,1)))
        if not set(scope)&self.permissions.get(self.actor,frozenset()):
            raise Rejection("OWNER_REQUIRED","events","Include an event owned by the initiating party.")
        protect=frozenset(refs("protect_events",self.events))
        if not protect<=set(scope):
            raise Rejection("PROTECT_OUTSIDE_SCOPE","protect_events","Protect events inside the requested scope.")
        room=raw.get("required_room")
        if room is not None and (not isinstance(room,str) or room not in self.rooms):
            raise Rejection("UNKNOWN_ROOM","required_room","Choose an observed room.",valid_refs=tuple(self.rooms))
        cap=raw.get("max_mandatory_moves")
        if cap is not None and (type(cap) is not int or not 0<=cap<=6):
            raise Rejection("INVALID_CAP","max_mandatory_moves","Use a bounded nonnegative integer or null.")
        objective=raw.get("objective","MIN_DISRUPTION")
        if objective not in ("MIN_DISRUPTION","FEASIBILITY"):
            raise Rejection("UNKNOWN_OBJECTIVE","objective","Use a supported objective.")
        excluded=refs("exclude_offers",{k:k for k in self.offers},maximum=4)
        if any(self.offers[k][0]!=scope for k in excluded):
            raise Rejection("UNKNOWN_EXCLUSION","exclude_offers","An exclusion must have exactly the requested scope.")
        return Request(scope,Terms(frozenset(refs("avoid_slots",self.slots,maximum=8)),protect,self.rooms.get(room),cap,objective),excluded)

    def evaluate(self,request):
        if self.revision!=self.board.revision or self.state!=fingerprint(self.board.state):
            raise Rejection("STALE_OBSERVATION","revision","Request a fresh observation.",False)
        if not isinstance(request,Request) or not set(request.scope)<=set(self.events.values()):
            raise Rejection("UNAUTHORIZED_SCOPE","events","Use granted scope.",False)
        if request in self.seen:
            raise Rejection("DUPLICATE_REQUEST","events","This query was already evaluated.")
        if self.operations>=self.options.operations:
            raise Rejection("OPERATION_LIMIT","events","The solver budget is exhausted.",False)
        if (not set(request.scope)&self.permissions.get(self.actor,frozenset()) or any(
                k not in self.offers or self.offers[k][0]!=request.scope for k in request.exclude_offers)):
            raise Rejection("UNAUTHORIZED_SCOPE","events","Use a currently authorized scope.",False)
        self.seen.add(request)
        self.operations+=1
        snapshot=self.board.state
        p=self.board.problem
        fixed=tuple(a for a in snapshot if a.event_id not in request.scope)
        result=solve_scope(p,request.scope,fixed,options=self.options,domains=self.domains,deadline=self.deadline,
            terms=request.terms,reference=snapshot,excluded=tuple(self.offers[k][1] for k in request.exclude_offers),
            quality_target=measure(p,snapshot)["potential"] if self.board.quality else None,
            pareto=bool(self.board.quality and self.board.quality.mode=="pareto"))
        if result.assignments and not result.check.violations:
            self.offers[f"O{len(self.offers)+1}"]=(request.scope,tuple(a for a in result.assignments if a.event_id in request.scope))
        return result
