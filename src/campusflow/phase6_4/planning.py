"""Public deterministic coordination and atomic quality transactions."""
from collections import defaultdict
from dataclasses import asdict,dataclass
from hashlib import sha256
import json
from threading import RLock
import time

from .checker import validate_schedule
from .solver import Domains,Options,Result,Terms,fixed_conflicts,solve_scope


def schedule_bytes(assignments):
    return (json.dumps([a.model_dump() for a in sorted(assignments,key=lambda x:x.event_id)],
                       sort_keys=True,ensure_ascii=False,separators=(",",":"))+"\n").encode()


def fingerprint(assignments):
    return sha256(schedule_bytes(assignments)).hexdigest()


def measure(problem,assignments):
    by_event={a.event_id:a for a in assignments}
    room=problem.entities["rooms"]
    individual={"student":{},"teacher":{}}
    totals=[0,0,0,0]
    for signature,people in problem.signatures.items():
        days=defaultdict(list)
        for e in signature:
            if a:=by_event.get(e):
                days[a.day].append(a)
        idle=raw=travel=transfers=0
        for items in days.values():
            items.sort(key=lambda a:problem.periods[a.period].start_minute)
            for x,y in zip(items,items[1:]):
                gap=problem.periods[y.period].start_minute-problem.periods[x.period].end_minute
                source,target=room[x.room_id].building_id,room[y.room_id].building_id
                direction=problem.travel[source][target]
                raw+=max(0,gap)
                idle+=max(0,gap-direction)
                travel+=direction
                transfers+=int(source!=target)
        for role,person in people:
            individual[role][person]={"idle":idle,"raw_gap":raw,"travel":travel,"transfers":transfers}
            totals[0 if role=="student" else 1]+=idle
            totals[2]+=travel
    for a in assignments:
        p=problem.entities["teachers"][problem.facts[a.event_id].course.teacher_id].preferred_periods
        totals[3]+=bool(p and a.period not in p)
    groups=defaultdict(int)
    for student,x in individual["student"].items():
        groups[problem.entities["students"][student].group_id]+=x["idle"]
    seat_waste=sum(room[a.room_id].capacity-len(problem.facts[a.event_id].students) for a in assignments)
    booked=defaultdict(int)
    for a in assignments:
        booked[a.room_id]+=1
    utilization={r:{"booked_periods":booked[r],"available_periods":len(problem.slots)-len(problem.room_unavailable[r])}
                 for r in room}
    return {"potential":totals,"individual":individual,"groups":dict(groups),"unused_booked_seats":seat_waste,
            "room_utilization":utilization}


@dataclass(frozen=True)
class QualityPolicy:
    mode:str="lex"
    distinct:int=8
    cumulative:int=12
    mandatory:int=0
    proportional_permille:int|None=None
    per_owner:int=8
    max_group_idle_increase:int|None=0
    max_individual_idle_increase:int|None=0

    def __post_init__(self):
        if self.mode not in ("lex","pareto") or min(self.distinct,self.cumulative,self.mandatory,self.per_owner)<0:
            raise ValueError("invalid quality policy")
        if self.proportional_permille is not None and not 0<=self.proportional_permille<=1000:
            raise ValueError("invalid proportional limit")
        if any(v is not None and v<0 for v in (self.max_group_idle_increase,self.max_individual_idle_increase)):
            raise ValueError("invalid fairness limits")

    def limit(self,size):
        return min(self.distinct,size*self.proportional_permille//1000) if self.proportional_permille is not None else self.distinct


@dataclass(frozen=True)
class Proposal:
    revision:int
    base_hash:str
    actor:str
    scope:tuple
    assignments:tuple
    offer_id:str


class Board:
    """Only explicit revision-bound offers and per-party approvals can commit."""
    def __init__(self,problem,initial,*,quality=None,protected=(),spent=None):
        self.problem=problem
        self._state=tuple(initial)
        check=validate_schedule(problem,self._state,partial=quality is None)
        awaiting_bridge=(quality is None and not check.complete and tuple(initial)==tuple(problem.locks.values())
                         and all(v.rule=="H10" for v in check.violations))
        if (check.violations and not awaiting_bridge) or (quality and not check.valid):
            raise ValueError("invalid starting board")
        self.start=self._state
        self.quality=quality
        self.protected=frozenset(protected)
        if not self.protected<=problem.facts.keys():
            raise ValueError("unknown protected reservation")
        self.revision=0
        self.history=[]
        self.receipts={}
        self.spent=dict(spent or {})
        if self.spent.keys()-problem.by_owner.keys() or any(type(v) is not int or v<0 for v in self.spent.values()):
            raise ValueError("invalid carried budget")
        self.moved=set()
        self.cumulative=0
        self.lock=RLock()
        self.seen={fingerprint(initial)}

    @property
    def state(self):
        return self._state

    def offer(self,actor,scope,assignments):
        scope=tuple(sorted(scope))
        new=tuple(assignments)
        base=fingerprint(self.state)
        identity=json.dumps([self.problem.snapshot.fingerprint,self.revision,base,actor,scope,fingerprint(new)])
        return Proposal(self.revision,base,actor,scope,new,sha256(identity.encode()).hexdigest())

    def affected(self,scope):
        return {party for e in scope for party in self.problem.facts[e].subscribers}|{
            self.problem.facts[e].course.owner_agent_id for e in scope}

    def commit(self,proposal,approvals,*,scoped_consents,cancelled=lambda:False):
        with self.lock:
            if proposal.offer_id in self.receipts:
                return self.receipts[proposal.offer_id]
            scope=set(proposal.scope)
            if (proposal.revision!=self.revision or proposal.base_hash!=fingerprint(self.state)
                    or not scope or not scope<=self.problem.facts.keys()
                    or proposal!=self.offer(proposal.actor,scope,proposal.assignments)):
                return "STALE_OR_INVALID_OFFER"
            if cancelled():
                return "CANCELLED"
            owner={e:self.problem.facts[e].course.owner_agent_id for e in scope}
            if proposal.actor not in owner.values() or any(e not in scoped_consents.get(a,()) for e,a in owner.items()):
                return "SCOPE_DENIED"
            old={a.event_id:a for a in self.state}
            new={a.event_id:a for a in proposal.assignments}
            changed={e for e,a in new.items() if old.get(e)!=a}
            if (old.keys()-new.keys() or not changed or not changed<=scope
                    or changed&(self.problem.locks.keys()|self.protected)):
                return "LOCKED_OR_FOREIGN_CHANGE"
            required=self.affected(changed)|set(owner.values())
            if set(approvals)!=required or not all(approvals[a]==proposal.offer_id for a in required):
                return "CONSENT_DENIED"
            check=validate_schedule(self.problem,proposal.assignments,partial=self.quality is None)
            if check.violations or (self.quality and not check.valid):
                return "INVALID_CANDIDATE"
            state_id=fingerprint(proposal.assignments)
            if state_id in self.seen:
                return "REPEATED_STATE"
            spend=dict(self.spent)
            before=after=None
            if self.quality:
                reason,spend,before,after=self._quality_gate(proposal.assignments,changed,old,new,spend)
                if reason:
                    return reason
            if cancelled():
                return "CANCELLED"
            self._state=tuple(sorted(proposal.assignments,key=lambda a:a.event_id))
            self.revision+=1
            self.spent=spend
            self.cumulative+=len(changed) if self.quality else 0
            self.moved.update(changed if self.quality else ())
            self.seen.add(state_id)
            self.history.append({"revision":self.revision,"base_hash":proposal.base_hash,"hash":state_id,
                                 "offer":proposal.offer_id,"actor":proposal.actor,"scope":list(proposal.scope),
                                 "scope_consents":{k:sorted(v) for k,v in scoped_consents.items()},
                                 "final_consents":dict(approvals),"changed":sorted(changed),"before":before,"after":after,
                                 "spent":dict(spend),"assignments":[a.model_dump() for a in self._state]})
            self.receipts[proposal.offer_id]="COMMITTED"
            return "COMMITTED"

    def _quality_gate(self,schedule,changed,old,new,spend):
        p=self.quality
        before=measure(self.problem,old.values())
        after=measure(self.problem,schedule)
        x,y=before["potential"],after["potential"]
        def deny(reason):
            return reason,spend,x,y
        if not (y<x if p.mode=="lex" else y!=x and all(a<=b for a,b in zip(y,x))):
            return deny("NO_QUALITY_GAIN")
        if len(changed|self.moved)>p.limit(len(old)) or len(changed)+self.cumulative>p.cumulative:
            return deny("MOVE_LIMIT")
        if sum(a!=new[a.event_id] and self.problem.facts[a.event_id].priority=="P" for a in self.start)>p.mandatory:
            return deny("MANDATORY_LIMIT")
        for e in changed:
            a=self.problem.facts[e].course.owner_agent_id
            spend[a]=spend.get(a,0)+1
        if any(v>p.per_owner for v in spend.values()):
            return deny("OWNER_LIMIT")
        baseline=measure(self.problem,self.start)
        if p.max_group_idle_increase is not None and any(after["groups"][g]-n>p.max_group_idle_increase
                                                       for g,n in baseline["groups"].items()):
            return deny("GROUP_FAIRNESS")
        if p.max_individual_idle_increase is not None and any(
                after["individual"][role][k]["idle"]-v["idle"]>p.max_individual_idle_increase
                for role,values in baseline["individual"].items() for k,v in values.items()):
            return deny("INDIVIDUAL_FAIRNESS")
        return "",spend,x,y


class DeterministicAgent:
    """Permissive approval policy for explicitly opted-in synthetic experiments."""
    def __init__(self,actor,owned):
        self.actor=actor
        self.owned=frozenset(owned)

    def scope_consent(self,events,board):
        return frozenset(events)&self.owned-board.problem.locks.keys()-board.protected

    def approve(self,proposal,board):
        return proposal.offer_id


def coordinate(problem,*,mode,options=Options(),quality=None,initial=None,agents=None,allow_synthetic_consent=False,
               cancelled=lambda:False,protected=(),spent=None):
    """Incrementally publish owned slots and optionally negotiate scoped quality moves."""
    start=time.monotonic()
    deadline=start+options.seconds
    if mode=="fresh" and problem.locks:
        return Result("FRESH_BLOCKED_BY_LOCKS"),None
    if mode not in ("fresh","replan") or mode=="replan" and problem.existing is None:
        return Result("UNSUPPORTED_MODE_OR_MISSING_SCHEDULE"),None
    if agents is None:
        if not allow_synthetic_consent or problem.snapshot.manifest.data_kind!="synthetic":
            return Result("CONSENT_POLICY_REQUIRED"),None
        agents={a:DeterministicAgent(a,owned) for a,owned in problem.by_owner.items()}
    if fixed_conflicts(problem,problem.locks):
        return Result("LOCK_CONFLICT"),None
    if quality and initial is None:
        raise ValueError("optimize from an explicit validated snapshot")
    initial=tuple(initial) if initial is not None else tuple(problem.locks.values())
    if not quality and mode=="fresh" and initial:
        raise ValueError("fresh cannot start from existing assignments")
    board=Board(problem,initial,quality=quality,protected=protected,spent=spent)
    if set(agents)!=set(problem.by_owner):
        raise ValueError("every owner and subscriber needs an actor policy")
    domains=Domains(problem,options.indexed)
    operations=[]
    status="LOCAL_STAGNATION" if quality else "FEASIBLE"

    def attempt(actor,events):
        current=board.state
        scope=tuple(sorted(events))
        others=tuple(a for a in current if a.event_id not in events)
        scopes={a:agent.scope_consent(events,board) for a,agent in agents.items()
                if any(problem.facts[e].course.owner_agent_id==a for e in events)}
        if set().union(*scopes.values())!=set(scope):
            return "SCOPE_DENIED"
        reference=current if quality else problem.existing if mode=="replan" and options.retain_existing else ()
        potential=measure(problem,current)["potential"] if quality else None
        terms=Terms(max_mandatory_moves=0) if quality and quality.mandatory==0 else Terms()
        result=solve_scope(problem,scope,others,options=options,domains=domains,deadline=deadline,
                           terms=terms,reference=reference,quality_target=potential,
                           pareto=bool(quality and quality.mode=="pareto"),cancelled=cancelled)
        operation={"actor":actor,"scope":list(scope),"source":"DETERMINISTIC","solver_status":result.status,**result.metrics}
        operations.append(operation)
        if result.assignments:
            proposal=board.offer(actor,scope,result.assignments)
            previous={a.event_id:a for a in board.state}
            changed={a.event_id for a in result.assignments if previous.get(a.event_id)!=a}
            approvals={a:agents[a].approve(proposal,board) for a in board.affected(changed)|set(scopes)}
            operation["transaction"]=board.commit(proposal,approvals,scoped_consents=scopes,
                                                   cancelled=lambda:cancelled() or time.monotonic()>=deadline)
            return operation["transaction"]
        return result.status

    def guard():
        if cancelled():
            return "CANCELLED"
        if time.monotonic()>=deadline:
            return "WALL_LIMIT"
        if len(operations)>=options.operations:
            return "OPERATION_LIMIT"
        return None

    if not quality:
        for actor,events in problem.by_owner.items():
            missing=set(events)-{a.event_id for a in board.state}
            if not missing:
                continue
            if limit:=guard():
                status=limit
                break
            outcome=attempt(actor,missing)
            if outcome!="COMMITTED":
                status="LOCAL_STAGNATION" if outcome=="INFEASIBLE" else outcome
                break
    else:
        neighbors=defaultdict(set)
        for signature in problem.signatures:
            for e in signature:
                neighbors[e].update(signature)
        by_room=defaultdict(set)
        for e,f in problem.facts.items():
            for r in f.section.allowed_room_ids:
                by_room[r].add(e)
        for actor,events in problem.by_owner.items():
            own=set(events)-problem.locks.keys()-board.protected
            for event in sorted(own):
                if limit:=guard():
                    status=limit
                    break
                if attempt(actor,{event})=="COMMITTED":
                    continue
                peers=set(neighbors[event])|set().union(*(by_room[r] for r in problem.facts[event].section.allowed_room_ids))
                peers=peers-problem.locks.keys()-board.protected-own
                for other in sorted(peers)[:3]:
                    if limit:=guard():
                        status=limit
                        break
                    if attempt(actor,{event,other})=="COMMITTED":
                        break
            if status in ("WALL_LIMIT","OPERATION_LIMIT","CANCELLED"):
                break
    final=validate_schedule(problem,board.state)
    return Result(status,board.state,{"operations":operations,"wall_s":time.monotonic()-start,
        "native_calls":sum(o.get("native_calls",0) for o in operations),
        "revisions":board.history,"effective_policy":asdict(quality)|{"effective_distinct":quality.limit(len(initial))} if quality else None},
        final),board
