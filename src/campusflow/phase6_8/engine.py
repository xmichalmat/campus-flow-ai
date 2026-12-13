"""Active owner strategies, persistent residual scheduling and exact board commits."""
from collections import deque
from dataclasses import asdict, dataclass
from hashlib import sha256
import json
from time import monotonic

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.planning import Board, fingerprint
from campusflow.phase6_4.solver import Domains, Options, Terms, fixed_conflicts, solve_scope
from campusflow.phase6_5.planning import RecoveryLimits, dependencies, recovery_scopes
from campusflow.phase6_6.engine import order_actors

POLICY = "H68_ACTIVE"
DENIED = {"CONSENT_DENIED", "SCOPE_DENIED"}
STOP = {"CANCELLED", "PAUSED", "WALL_LIMIT", "OPERATION_LIMIT"}
FAILED_REASONS = {"INFEASIBLE", "UNKNOWN", "RESOURCE_LIMIT", "MODEL_BUILD_LIMIT", "WALL_LIMIT",
                  "INDEPENDENT_REJECTION", "INVALID_CANDIDATE", "NO_PROGRESS"}


def digest(value):
    return sha256(json.dumps(value,sort_keys=True,separators=(",",":")).encode()).hexdigest()


def scope_key(board_hash, scope, terms):
    return digest([board_hash, sorted(scope), sorted(terms.avoid_slots), terms.objective,
                   sorted(terms.protect_events), terms.required_room, terms.max_mandatory_moves])


def assignments(rows):
    return tuple(Assignment.model_validate(a) for a in rows)


def choice_schema(options):
    return {"type":"object","properties":{"choice":{"type":"string","enum":list(options)}},
            "required":["choice"],"additionalProperties":False}


def decode_choice(text, choices):
    def pairs(items):
        if len(dict(items))!=len(items):
            raise ValueError("duplicate key")
        return dict(items)
    obj=json.loads(text,object_pairs_hook=pairs)
    if not isinstance(obj,dict) or set(obj)!={"choice"} or not isinstance(obj["choice"],str) or obj["choice"] not in choices:
        raise ValueError("unknown choice")
    return obj["choice"]


@dataclass(frozen=True)
class Config:
    owner_order: str = "constraint_first"
    seed: int = 65
    batch: int = 6
    operations: int = 64
    calls: int = 32
    seconds: float = 240
    request_seconds: float = 22
    solver_seconds: float = 4
    quality_ops: int = 24
    quality_seconds: float = 45
    fallback: bool = True
    causal_samples: int = 0
    last_chance: bool = True

    def __post_init__(self):
        if (self.owner_order not in {"constraint_first","asc","desc"} or not 1<=self.batch<=6
                or not 1<=self.operations<=128 or not 0<=self.calls<=64
                or not 0<self.seconds<=900 or not 0<self.request_seconds<=45
                or not 0<self.solver_seconds<=10 or not 0<=self.quality_ops<=64
                or not 0<self.quality_seconds<=120 or not 0<=self.causal_samples<=3
                or not isinstance(self.last_chance, bool)):
            raise ValueError("configuration outside supported bounds")


def restore_board(board, history, agents):
    """Reconstruct the validated board by reapplying exact offers and fresh host checks."""
    for row in history:
        proposal=board.offer(row["actor"],row["scope"],assignments(row["assignments"]))
        if proposal.offer_id!=row["offer"] or proposal.base_hash!=row["base_hash"]:
            raise ValueError("invalid checkpoint transaction binding")
        if commit(board,agents,proposal,lambda:False)!="COMMITTED" or board.history[-1]!=row:
            raise ValueError("checkpoint transaction no longer authorized")
    return board


def commit(board, agents, proposal, cancelled):
    owners={board.problem.facts[e].course.owner_agent_id for e in proposal.scope}
    consents={a:agents[a].scope_consent(proposal.scope,board) for a in owners}
    old={a.event_id:a for a in board.state}
    changed={a.event_id for a in proposal.assignments if old.get(a.event_id)!=a}
    required=board.affected(changed)|owners
    approvals={a:agents[a].approve(proposal,board) for a in required}
    return board.commit(proposal,approvals,scoped_consents=consents,cancelled=cancelled)


class Runtime:
    def __init__(self, problem, agents, *, config=Config(), mode="fresh", models=None, router=None,
                 run_id=None, protected=(), checkpoint=None, write=lambda _:None, stop=lambda:None,
                 excluded_events=(), initial_assignments=None, initial_operations=0, initial_calls=0, initial_elapsed=0.0):
        self.p=problem
        self.protected=frozenset(protected)
        self.excluded=frozenset(excluded_events)
        if not self.excluded<=set(problem.facts) or self.excluded&(problem.locks.keys()|self.protected):
            raise ValueError("invalid excluded events")
        if mode not in {"fresh","replan"} or (mode=="fresh" and problem.locks) or (mode=="replan" and problem.existing is None):
            raise ValueError("unsupported mode for dataset")
        if set(agents)!=set(problem.by_owner) or fixed_conflicts(problem,problem.locks):
            raise ValueError("invalid policies or immutable conflicts")
        self.agents,self.config,self.models,self.router=agents,config,dict(models or {}),router
        self.options=Options(seconds=config.solver_seconds,operations=config.operations,seed=config.seed)
        self.domains=Domains(problem)
        self.indexes=dependencies(problem)
        self.limits=RecoveryLimits(native=config.operations)
        if initial_assignments is not None:
            initial=tuple(initial_assignments)
            if any(a.event_id in self.excluded for a in initial):
                raise ValueError("excluded event present in initial assignments")
            for eid,locked in problem.locks.items():
                if not any(a==locked for a in initial):
                    raise ValueError("immutable lock missing from initial assignments")
        else:
            initial=tuple(problem.locks.values())
        self.initial_assignments=initial
        self.board=Board(problem,initial,protected=self.protected)
        self.stop,self.write=stop,write
        self.started=monotonic()
        policy=[]
        for actor,agent in sorted(agents.items()):
            entry=asdict(agent.policy)
            entry["veto"]=sorted(entry["veto"])
            policy.append((actor,entry))
        binding_data={"dataset":problem.snapshot.fingerprint,"mode":mode,"policy":policy,"protected":sorted(protected),
            "config":asdict(config),"models":{a:asdict(m) for a,m in self.models.items()},"runtime":POLICY}
        if self.excluded or initial_assignments is not None:
            binding_data["excluded"]=sorted(self.excluded)
            binding_data["initial_hash"]=fingerprint(initial)
        self.binding=digest(binding_data)
        self.run_id=run_id
        if checkpoint:
            if checkpoint["binding"]!=self.binding or checkpoint["run_id"]!=run_id:
                raise ValueError("checkpoint configuration mismatch")
            self.s=checkpoint
            self.base_elapsed=float(self.s["elapsed"])
            restore_board(self.board,self.s["history"],agents)
            if self.s["inflight"]:
                item=self.s["inflight"]
                if item.get("line") and item.get("stage")!="LAST_CHANCE_SEARCH":
                    self.s["lines"][item["line"]]["failures"]+=1
                if item.get("case_probe") or item.get("panel_role"):
                    from .casework import interrupted
                    interrupted(self,item)
                if item.get("probe_key") and item["probe_key"] in self.s.get("probe_history",{}):
                    self.s["probe_history"][item["probe_key"]]["status"]="INTERRUPTED"
                self.s["inflight"]=None
                self.event("INTERRUPTED_OPERATION",source="HOST",reservation=item["stage"],status="INTERRUPTED")
        else:
            assigned_initial={a.event_id for a in initial}
            lines={}
            for actor in order_actors(problem,self.domains,config.owner_order,config.seed):
                missing=sorted(set(problem.by_owner[actor])-problem.locks.keys()-self.excluded-assigned_initial)
                for start in range(0,len(missing),config.batch):
                    target=missing[start:start+config.batch]
                    ident=digest([problem.snapshot.fingerprint,actor,target])[:20]
                    lines[ident]={"actor":actor,"targets":target,"failures":0,"seen":[]}
            self.s={"binding":self.binding,"run_id":run_id,"queue":list(lines),"lines":lines,"strategies":{},
                "events":[],"history":[],"eligible":[],"operations":int(initial_operations),"calls":int(initial_calls),
                "inflight":None,"elapsed":float(initial_elapsed),"sampled":0,"causal":[],
                "excluded_events":sorted(self.excluded),"last_chance_seen":[],
                "no_work":sum(not(set(v)-problem.locks.keys()-self.excluded-assigned_initial) for v in problem.by_owner.values())}
        self.base_elapsed=float(self.s["elapsed"])
        self.deadline=self.started+max(0,config.seconds-self.base_elapsed)

    def save(self):
        self.s["elapsed"]=getattr(self,"base_elapsed",self.s["elapsed"])+monotonic()-self.started
        self.s["history"]=self.board.history
        self.write(self.s)

    def event(self, stage, *, source, **fields):
        self.s["events"].append({"seq":len(self.s["events"])+1,"run_id":self.run_id,
            "dataset_fingerprint":self.p.snapshot.fingerprint,"policy":POLICY,"revision":self.board.revision,
            "assigned":len(self.board.state),"total":len(self.p.facts),"stage":stage,"source":source,**fields})

    def guard(self):
        return self.stop() or ("WALL_LIMIT" if monotonic()>=self.deadline else None) or (
            "OPERATION_LIMIT" if self.s["operations"]>=self.config.operations else None)

    def missing(self,line):
        return tuple(sorted(set(line["targets"])-self.excluded-{a.event_id for a in self.board.state}))

    def _all_missing(self):
        return [(ident, e) for ident, line in self.s["lines"].items() for e in self.missing(line)]

    def _last_chance_reserve(self):
        if not self.config.last_chance or self.config.operations < 24:
            return 0
        return min(12, max(4, self.config.operations // 6))

    def _late_periods(self):
        periods=self.p.chronology
        if len(periods)<2:
            return frozenset()
        return frozenset(p.period for p in periods[(len(periods)+1)//2:])

    def _preference_deviations(self, before_map, after_assignments, actor):
        changed=[a for a in after_assignments if before_map.get(a.event_id)!=a]
        late=self._late_periods()
        chose_early=self.s["strategies"].get(actor,{}).get("choice")=="EARLY"
        outside_teacher=[]
        outside_early=[]
        relocated=[]
        for a in sorted(changed,key=lambda item:item.event_id):
            teacher=self.p.entities["teachers"][self.p.facts[a.event_id].course.teacher_id]
            if teacher.preferred_periods and a.period not in teacher.preferred_periods:
                outside_teacher.append(a.event_id)
            if chose_early and a.period in late:
                outside_early.append(a.event_id)
            if a.event_id in before_map:
                relocated.append(a.event_id)
        return {
            "outside_teacher_preferred":outside_teacher,
            "outside_early_slots":outside_early,
            "relocated_events":relocated,
        }

    def _last_chance_allowed(self, scope, actor):
        changed=set(scope)
        owners={self.p.facts[e].course.owner_agent_id for e in scope}
        if (not changed or len(changed)>12 or actor not in owners or len(owners)>3
                or changed&(self.p.locks.keys()|self.protected|self.excluded)):
            return False
        if len(owners)>1 and changed.intersection(getattr(self,"peer_preferences",{})):
            return False
        return all(e in self.agents[self.p.facts[e].course.owner_agent_id].scope_consent(scope,self.board) for e in scope)

    def _last_chance_probe(self, ident, scope, *, phase):
        if self.guard():
            return "BOUND"
        line=self.s["lines"][ident]
        actor=line["actor"]
        scope=tuple(sorted(scope))
        base=self.board.state
        base_hash=fingerprint(base)
        terms=Terms(objective="MIN_DISRUPTION")
        key=scope_key(base_hash,scope,terms)
        seen=self.s.setdefault("last_chance_seen",[])
        prior=self.s.setdefault("probe_history",{})
        # Reuse verified identical or already-proven-infeasible search on the same board/scope.
        if key in seen or key in prior:
            return "DUPLICATE_REQUEST"
        if any(row.get("status")=="INFEASIBLE" and row.get("board_hash")==base_hash
               and set(row.get("scope",()))==set(scope) and not row.get("avoid")
               for row in prior.values()):
            seen.append(key)
            return "DUPLICATE_REQUEST"
        if not self._last_chance_allowed(scope,actor):
            return "SCOPE_DENIED"
        seen.append(key)
        self.s["operations"]+=1
        attempt={"status":"RESERVED","revision":self.board.revision,"board_hash":base_hash,
                 "scope":list(scope),"avoid":[],"solver_limit":self.options.seconds,"native":None,
                 "objective":terms.objective,"phase":phase,"stage":"LAST_CHANCE_SEARCH"}
        prior[key]=attempt
        self.s["inflight"]={"stage":"LAST_CHANCE_SEARCH","line":ident,"probe_key":key,"seconds":self.options.seconds}
        self.save()
        before_map={a.event_id:a for a in base}
        r=solve_scope(self.p,scope,(a for a in base if a.event_id not in scope),options=self.options,
            terms=terms,reference=base,domains=self.domains,deadline=self.deadline,cancelled=lambda:bool(self.stop()))
        outcome,native,metrics=r.status,r.metrics.get("native_calls",0),r.metrics
        deviations={"outside_teacher_preferred":[],"outside_early_slots":[],"relocated_events":[]}
        newly_assigned=0
        if r.assignments:
            checked=validate_schedule(self.p,r.assignments,partial=True)
            new_keys={a.event_id for a in r.assignments}
            if checked.violations or (before_map.keys()-new_keys):
                outcome="INDEPENDENT_REJECTION"
            elif len(r.assignments)>len(base):
                outcome=commit(self.board,self.agents,self.board.offer(actor,scope,r.assignments),
                               lambda:bool(self.stop()) or monotonic()>=self.deadline)
                if outcome=="COMMITTED":
                    newly_assigned=len(self.board.state)-len(base)
                    deviations=self._preference_deviations(before_map,self.board.state,actor)
            else:
                outcome="NO_PROGRESS"
        attempt.update(status=outcome,solver_status=r.status,native=native,elapsed_seconds=metrics.get("wall_s"),
                       preference_deviations=deviations,newly_assigned=newly_assigned)
        self.s["inflight"]=None
        self.event("LAST_CHANCE_SEARCH",source="DETERMINISTIC",actor=actor,lineage=ident,
            phase=phase,status=outcome,solver_status=r.status,native=native,scope_size=len(scope),
            newly_assigned=newly_assigned,preference_deviations=deviations,
            relocated_events=deviations["relocated_events"],
            solver_metrics={k:metrics[k] for k in ("native_s","build_s","wall_s") if k in metrics},
            consumed=False,before_count=len(base),
            offer=self.board.history[-1]["offer"] if outcome=="COMMITTED" else None)
        self.save()
        return outcome

    def _room_blockers_for(self, event):
        """Find movable assigned events occupying eligible rooms in slots where participants are free."""
        dom=self.domains.get(event)
        fact=self.p.facts[event]
        placed={a.event_id:a for a in self.board.state}
        by_cell={(a.room_id,a.day,a.period):a.event_id for a in self.board.state}
        by_person=self.indexes[0][event]
        person_slots={placed[o].key for o in by_person if o in placed}
        section_days=({placed[o].day for o in self.indexes[2][fact.section.section_id] if o in placed}
                      if fact.course.distinct_days else set())
        forbidden=self.p.locks.keys()|self.protected|self.excluded|{event}
        by_slot={}
        for a in dom:
            by_slot.setdefault(a.key,[]).append(a.room_id)
        blockers=[]
        seen=set()
        for slot,room_ids in sorted(by_slot.items()):
            day,_=slot
            if slot in person_slots or day in section_days:
                continue
            for room_id in room_ids:
                occ=by_cell.get((room_id,slot[0],slot[1]))
                if occ and occ not in forbidden and occ not in seen:
                    seen.add(occ)
                    blockers.append(occ)
        blockers.sort(key=lambda e:(len(self.p.facts[e].students),-len(self.domains.get(e)),e))
        return blockers

    def last_chance_search(self):
        """Bounded automatic search across full hard-legal domains before HUMAN_HANDOFF."""
        if not self.config.last_chance or self.guard():
            return
        # Pass 1: Direct free-slot placement on fixed board (ignoring soft preferences & EARLY narrowing).
        while not self.guard():
            missing_pairs=self._all_missing()
            if not missing_pairs:
                return
            progressed=False
            # First attempt coupled distinct-day sections together so multi-event sections coordinate days cleanly.
            by_section={}
            for ident,e in missing_pairs:
                fact=self.p.facts[e]
                if fact.course.distinct_days:
                    by_section.setdefault((ident,fact.section.section_id),[]).append(e)
            candidates=[]
            for (ident,_),evs in sorted(by_section.items()):
                if len(evs)>1:
                    candidates.append((ident,tuple(sorted(evs))))
            for ident,e in sorted(missing_pairs,key=lambda item:(len(self.domains.get(item[1])),item[1])):
                candidates.append((ident,(e,)))
            for ident,scope in candidates:
                if self.guard():
                    return
                if not set(scope)<=set(self.missing(self.s["lines"][ident])):
                    continue
                outcome=self._last_chance_probe(ident,scope,phase="FREE_SLOT")
                if outcome=="COMMITTED":
                    progressed=True
                elif outcome in STOP:
                    return
            if not progressed:
                break
        # Pass 2: Bounded conflict-closure search (targeted room blockers + dependency closures).
        closure_probes=0
        max_closure_probes=12
        while not self.guard() and closure_probes<max_closure_probes:
            missing_pairs=self._all_missing()
            if not missing_pairs:
                return
            progressed=False
            for ident,event in sorted(missing_pairs,key=lambda item:(len(self.domains.get(item[1])),item[1])):
                if self.guard() or closure_probes>=max_closure_probes:
                    return
                if event not in self.missing(self.s["lines"][ident]):
                    continue
                actor=self.s["lines"][ident]["actor"]
                room_blockers=self._room_blockers_for(event)
                scopes=[(event,b) for b in room_blockers[:6]]
                for rec_scope,_ in recovery_scopes(self,{event},self.indexes):
                    scopes.append(tuple(sorted(rec_scope)))
                # Add one bounded combined closure of event + top room blockers if within limits.
                if len(room_blockers)>=2:
                    scopes.append(tuple(sorted((event,*room_blockers[:3]))))
                tried_here=set()
                for scope in scopes:
                    if self.guard() or closure_probes>=max_closure_probes:
                        return
                    scope=tuple(sorted(scope))
                    if scope in tried_here or not self._last_chance_allowed(scope,actor):
                        continue
                    tried_here.add(scope)
                    outcome=self._last_chance_probe(ident,scope,phase="CONFLICT_CLOSURE")
                    if outcome!="DUPLICATE_REQUEST":
                        closure_probes+=1
                    if outcome=="COMMITTED":
                        progressed=True
                        break
                    if outcome in STOP:
                        return
                if progressed:
                    break
            if not progressed:
                break

    def infer(self,actor,stage, choices, packet, prompt, *, deadline=None):
        model=self.models.get(stage) or self.models.get(actor) or self.models.get("default")
        end=min(self.deadline,deadline) if deadline is not None else self.deadline
        if not self.router or not model or model.provider not in {"ollama","mock"}:
            self.event(stage,source="HOST",actor=actor,status="MODEL_UNAVAILABLE")
            return None
        if self.s["calls"]>=self.config.calls or self.stop() or end<=monotonic()+self.config.solver_seconds:
            self.event(stage,source="HOST",actor=actor,status="INFERENCE_BUDGET")
            return None
        self.s["calls"]+=1
        nonce=digest([self.binding,actor,stage,self.board.revision,self.s["calls"],fingerprint(self.board.state)])
        revision=self.board.revision
        base=fingerprint(self.board.state)
        self.s["inflight"]={"stage":stage}
        self.save()
        r=self.router.call(model_spec=model,actor=actor,stage=stage,system_prompt=prompt,
            observation=packet|{"choices":list(choices)},schema=choice_schema(choices),
            deadline=min(end-self.config.solver_seconds,monotonic()+self.config.request_seconds),
            data_kind=self.p.snapshot.manifest.data_kind,allow_external_synthetic=False,revision=revision,state_hash=base)
        accepted=None
        error=r.error_category
        if not error:
            try:
                accepted=decode_choice(r.final_text or "",choices)
                if self.stop() or (revision,base)!=(self.board.revision,fingerprint(self.board.state)):
                    error="STALE_OR_STOPPED"
                    accepted=None
            except (ValueError,TypeError):
                error="INVALID_STRATEGY"
        self.s["inflight"]=None
        source="MODEL" if model.provider=="ollama" and r.actual_model==model.model_id and not error else (
            "MOCK" if model.provider=="mock" else "HOST")
        self.event(stage,source=source,actor=actor,request_id=r.request_id,nonce=nonce,choice=accepted,
                   attempted=True,status=error or "ACCEPTED",model=r.actual_model or model.model_id,provider=model.provider,
                   wall_s=r.wall_s,load_s=r.load_duration_s,input_tokens=r.input_tokens,output_tokens=r.output_tokens)
        if accepted:
            return {"choice":accepted,"source":source,"request_id":r.request_id}
        self.save()
        return None

    def early_slots(self,scope):
        periods=self.p.chronology
        if len(periods)<2:
            return frozenset()
        late={p.period for p in periods[(len(periods)+1)//2:]}
        domains=[self.domains.get(e) for e in scope]
        if all(any(a.period not in late for a in rows) for rows in domains) and any(
                a.period in late for rows in domains for a in rows):
            return frozenset((d,p) for d,p in self.p.slots if p in late)
        return frozenset()

    def strategy(self,actor,remaining):
        early=bool(self.early_slots(remaining))
        if not early:
            return {"choice":"OPEN","source":"FORCED"}
        if actor not in self.s["eligible"]:
            self.s["eligible"].append(actor)
        if actor in self.s["strategies"]:
            return self.s["strategies"][actor]
        strategy=self.infer(actor,"OWNER_STRATEGY",("OPEN","EARLY"),{
            "remaining":len(remaining),"placement_counts":[len(self.domains.get(e)) for e in remaining],
            "profiles":{"OPEN":"full legal domain","EARLY":"early periods first, reversible narrowing"},
            "operations_left":self.config.operations-self.s["operations"]},
            "Choose OPEN for flexibility or EARLY to prioritize the first half of each day. Return only the choice.")
        self.s["strategies"][actor]=strategy or {"choice":"OPEN","source":"FALLBACK"}
        self.save()
        return self.s["strategies"][actor]

    def probe(self, ident, scope, terms, decision, *, stage):
        line=self.s["lines"][ident]
        if self.guard() or line["failures"]>=5:
            return "BOUND"
        actor=line["actor"]
        base_hash=fingerprint(self.board.state)
        key=scope_key(base_hash,scope,terms)
        if key in line["seen"]:
            self.event(stage,source="HOST",actor=actor,lineage=ident,status="DUPLICATE_REQUEST")
            return "DUPLICATE_REQUEST"
        line["seen"].append(key)
        self.s["operations"]+=1
        attempt={"status":"RESERVED","revision":self.board.revision,"board_hash":base_hash,
                 "scope":list(scope),"avoid":sorted(terms.avoid_slots),"solver_limit":self.options.seconds,"native":None,
                 "objective":terms.objective}
        self.s.setdefault("probe_history",{})[key]=attempt
        self.s["inflight"]={"stage":stage,"line":ident,"probe_key":key}
        self.save()
        base=self.board.state
        owners={self.p.facts[e].course.owner_agent_id for e in scope}
        if (actor not in owners or len(owners)>3 or len(scope)>12 or any(
                e not in self.agents[self.p.facts[e].course.owner_agent_id].scope_consent(scope,self.board) for e in scope)):
            outcome,native,metrics="SCOPE_DENIED",0,{}
        else:
            r=solve_scope(self.p,scope,(a for a in base if a.event_id not in scope),options=self.options,
                terms=terms,domains=self.domains,deadline=self.deadline,cancelled=lambda:bool(self.stop()))
            outcome,native,metrics=r.status,r.metrics.get("native_calls",0),r.metrics
            if r.assignments and len(r.assignments)>len(base):
                outcome=commit(self.board,self.agents,self.board.offer(actor,scope,r.assignments),
                               lambda:bool(self.stop()) or monotonic()>=self.deadline)
            elif r.assignments:
                outcome="NO_PROGRESS"
        if outcome not in {"COMMITTED","CANCELLED","PAUSED"}:
            line["failures"]+=1
        attempt.update(status=outcome,native=native,elapsed_seconds=metrics.get("wall_s"))
        self.s["inflight"]=None
        self.event(stage,source=decision["source"],actor=actor,lineage=ident,request_id=decision.get("request_id"),
            status=outcome,failures=line["failures"],native=native,scope_size=len(scope),
            solver_metrics={k:metrics[k] for k in ("native_s","build_s","wall_s") if k in metrics},
            consumed=bool(native and decision["source"] in {"MODEL","MOCK"}),avoided_slots=sorted(terms.avoid_slots),
            before_count=len(base),offer=self.board.history[-1]["offer"] if outcome=="COMMITTED" else None)
        self.save()
        if (native and decision["source"]=="MODEL" and terms.avoid_slots and self.s["sampled"]<self.config.causal_samples
                and not self.guard()):
            self.s["sampled"]+=1
            self.save()
            alt=solve_scope(self.p,scope,(a for a in base if a.event_id not in scope),options=self.options,
                terms=Terms(objective="FEASIBILITY"),domains=self.domains,deadline=self.deadline,cancelled=lambda:bool(self.stop()))
            self.s["causal"].append({"request_id":decision.get("request_id"),"same_base":fingerprint(base),
                "default_status":alt.status,"active_status":outcome,"default_assigned":len(alt.assignments),
                "active_assigned":len(self.board.state),"matched_scope":len(scope),"native":alt.metrics.get("native_calls",0),
                "changed_path":bool(terms.avoid_slots)})
            self.save()
        return outcome

    def run(self):
        q=deque(self.s["queue"])
        postponed=[]
        reserve=self._last_chance_reserve()
        while q and not self.guard():
            ident=q.popleft()
            line=self.s["lines"][ident]
            focus=self.missing(line)
            if not focus:
                continue
            status="CONFLICT_ATTEMPT_LIMIT"
            if line["failures"]<5:
                d=self.strategy(line["actor"],focus)
                narrowed=self.early_slots(focus) if d["choice"]=="EARLY" else frozenset()
                if d["choice"]=="EARLY" and not narrowed:
                    d={"source":"FORCED","choice":"OPEN"}
                allowed=self.config.fallback or d["source"]!="FALLBACK"
                status=self.probe(ident,focus,Terms(avoid_slots=narrowed,objective="FEASIBILITY"),d,stage="OWNER_SOLVE") if allowed else "BLOCKED_PROVIDER"
                if status not in {"COMMITTED","BOUND","BLOCKED_PROVIDER"}|DENIED|STOP and self.config.fallback:
                    rescue={"source":"FALLBACK","choice":"OPEN"}
                    if narrowed and self.config.operations-self.s["operations"]>reserve:
                        status=self.probe(ident,focus,Terms(objective="FEASIBILITY"),rescue,stage="OWNER_RELAX_SEARCH")
                    if status not in {"COMMITTED","BOUND"}|DENIED|STOP:
                        for scope,_ in recovery_scopes(self,set(focus),self.indexes):
                            if self.config.operations-self.s["operations"]<=reserve:
                                break
                            status=self.probe(ident,scope,Terms(objective="FEASIBILITY"),rescue,stage="COALITION")
                            if status in {"COMMITTED","BOUND"}|DENIED|STOP:
                                break
                    if (status not in {"COMMITTED","BOUND"}|DENIED|STOP and len(focus)>1
                            and self.config.operations-self.s["operations"]>reserve):
                        status=self.probe(ident,focus[:1],Terms(objective="FEASIBILITY"),rescue,stage="PARTIAL_SCOPE")
            if status=="COMMITTED" and self.missing(line):
                q.append(ident)
                self.event("RESIDUAL_REQUEUED",source="HOST",actor=line["actor"],lineage=ident,
                           remaining=len(self.missing(line)),failures=line["failures"])
            elif status!="COMMITTED":
                postponed.append(ident)
                self.event("CASE_PENDING",source="HOST",actor=line["actor"],lineage=ident,status=status,
                           remaining=len(focus),failures=line["failures"])
            # Until this safe point, a complete commit can be present in the old queue.
            # Resume recomputes missing items from the committed board.
            self.s["queue"]=[*q,*postponed]
            self.save()
        if self.config.last_chance and self.config.fallback and not self.stop() and self._all_missing() and not self.guard():
            self.last_chance_search()
            self.s["queue"]=[ident for ident in self.s["queue"] if self.missing(self.s["lines"][ident])]
            self.save()
        full_check=validate_schedule(self.p,self.board.state)
        if self.excluded:
            scoped_check=validate_schedule(self.p,self.board.state,partial=True)
            active_missing=tuple(sorted(set(scoped_check.missing)-self.excluded))
            scoped_valid=not scoped_check.violations and not active_missing
            reason=self.stop() or ("SCOPED_FEASIBLE" if scoped_valid else (self.guard() or "HUMAN_HANDOFF"))
        else:
            scoped_valid=full_check.valid
            active_missing=full_check.missing
            reason=self.stop() or ("FEASIBLE" if full_check.valid else (self.guard() or "HUMAN_HANDOFF"))
        cases=[{"lineage":k,"actor":v["actor"],"unassigned":self.missing(v),"failed_attempts":v["failures"],
                "remaining_attempts":max(0,5-v["failures"]),"legal_actions":["DEFER","ABORT"]}
               for k,v in self.s["lines"].items() if self.missing(v)]
        self.event("FEASIBILITY_END",source="HOST",status=reason)
        self.save()
        return {"status":reason,"valid":full_check.valid,"complete":full_check.complete,
                "scoped_valid":scoped_valid,"active_missing":active_missing,"cases":cases}

