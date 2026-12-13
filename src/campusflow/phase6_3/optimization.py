"""Post-feasibility agent runtime, using addressed offers and an independent quality gate."""
import time

from campusflow.agents.messages import candidate_id
from campusflow.coordination.dependencies import state_hash
from campusflow.coordination.transactions import build_transaction
from campusflow.domain.views import ProblemView
from campusflow.phase5.proof import digest
from campusflow.phase6.runtime import Option, Work
from campusflow.phase6_2.runtime import BundleBoard, ReliableGateway, ReliableRuntime
from campusflow.solver.cp_sat import Limits, solve
from campusflow.validation.validator import validate_complete

from .quality import Quality, QualityLimits, constrain_improvement, improved


class QualityBoard(BundleBoard):
    def __init__(self, gateway, quality, policy, spent, cancelled):
        super().__init__(gateway.case,gateway.config,gateway.rules,gateway.unlocks,gateway.deadline)
        if not validate_complete(self.campus,self.assignments).valid:
            raise ValueError("optimization requires a complete valid starting schedule")
        self.quality=quality
        self.limits=policy
        self.mutable=gateway.rules.mutable-gateway.rules.protected
        self.states={state_hash(self.assignments)}
        self.cumulative=0
        self.moved=set()
        self.spent=dict(spent)
        self.initial_spent=dict(spent)
        if self.spent.keys()!=self.rules.ceilings.keys() or any(
                type(v) is not int or v<0 or v>self.rules.ceilings[a] for a,v in self.spent.items()):
            raise ValueError("invalid carried concession ledger")
        self.cancelled=cancelled
        self._unadjusted=self.rules.assess
        self.rules.assess=self.assess

    def assess(self,schedule):
        impact,cost=self._unadjusted(schedule)
        _,prior=self._unadjusted(self.assignments)
        return impact,{a:self.spent[a]+max(0,v-prior[a]) for a,v in cost.items()}

    def simulate(self,candidates,consents=None,released=(),locked=()):
        before={a.event_id:a for a in self.assignments}
        state=dict(before)
        touched=set()
        required=set()
        for option in candidates:
            if (option.base_revision!=self.revision or option.candidate_id!=candidate_id(
                    option.owner_agent_id,option.base_revision,option.changes)):
                return None,"stale revision or candidate hash"
            required.add(option.owner_agent_id)
            for delta in option.changes:
                e=delta.new_assignment.event_id
                if (e not in self.mutable or e in locked or e in touched or before.get(e)!=delta.old_assignment
                        or delta.old_assignment.event_id!=e or delta.old_assignment==delta.new_assignment
                        or self.campus.course(e).owner_agent_id!=option.owner_agent_id):
                    return None,"locked, foreign, stale or duplicate change"
                state[e]=delta.new_assignment
                required.update(self.campus.subscribers(e))
                touched.add(e)
        if released or (consents is not None and not required<=set(consents)):
            return None,"missing consent or unexpected release"
        trial=tuple(state[e] for e in sorted(state))
        if not touched or state_hash(trial) in self.states:
            return None,"no-op or repeated state"
        if not validate_complete(self.campus,trial).valid:
            return None,"independent hard validation"
        mandatory=sum(a!=state[a.event_id] and self.campus.priority(a.event_id)=="P" for a in self.reference)
        if (mandatory>self.limits.max_mandatory or len(self.moved|touched)>self.limits.max_distinct
                or self.cumulative+len(touched)>self.limits.max_cumulative):
            return None,"movement cap"
        _,costs=self.assess(trial)
        if any(v>self.rules.ceilings[a] or 1000*(v-self.initial_spent[a])>
               self.limits.max_burden_increase_permille*max(self.rules.ceilings[a],1) for a,v in costs.items()):
            return None,"concession or fairness cap"
        if not improved(self.quality.measure(self.assignments)["potential"],self.quality.measure(trial)["potential"],self.limits):
            return None,"quality gate"
        return trial,""

    def commit(self,message_id,candidates,consents,released=(),locked=()):
        with self._lock:
            if self.cancelled():
                return False,"cancelled"
            if message_id in self._seen:
                return self._seen[message_id]
            trial,reason=self.simulate(candidates,consents,released,locked)
            if trial is None:
                return False,reason
            _,spend=self.assess(trial)
            touched={d.new_assignment.event_id for p in candidates for d in p.changes}
            result=super().commit(message_id,candidates,consents,released,locked)
            if result[0]:
                self.spent=spend
                self.cumulative+=len(touched)
                self.moved.update(touched)
                self.states.add(state_hash(self.assignments))
            return result


class QualityGateway(ReliableGateway):
    def __init__(self,case,config,deadline,policy,spent,cancelled):
        super().__init__(case,config,deadline)
        self.quality=Quality(case.campus)
        self.board=QualityBoard(self,self.quality,policy,spent,cancelled)
        self.rules.mutable=self.board.mutable

    def search(self,actor,action_id,request,*,simulation=False,simulate_scope=None):
        events=tuple(sorted(request.events))
        scopes,grants=self.scopes(actor,events)
        if (simulation or grants or not scopes or
                request.kind=="REQUEST_LOCAL_OPTIONS" and len(scopes)!=1 or
                request.kind=="REQUEST_COALITION_SOLVE" and len(scopes)<2):
            return {"status":"UNAUTHORIZED_SCOPE"}
        if len(self.solver_log)>=self.config.solver_operations:
            return {"status":"OPERATION_LIMIT"}
        excluded=[]
        for offer in request.exclude_offers:
            opt=self.options.get(offer)
            if (not opt or opt.proposer!=actor or opt.transaction.base_revision!=self.board.revision
                    or set(e for es in opt.scope.values() for e in es)!=set(events)):
                return {"status":"UNKNOWN_EXCLUSION"}
            excluded.append(tuple(a for a in opt.schedule if a.event_id in events))
        terms=request.constraints
        key=digest([actor,self.board.revision,self.board.limits.mode,events,request.kind,
                    sorted(request.exclude_offers),request.objective,terms.required_room,terms.max_mandatory_moves,
                    sorted(terms.protect_events),sorted((s.day,s.period) for s in terms.avoid_slots)])
        if key in self.seen_requests:
            return {"status":"DUPLICATE_REQUEST"}
        self.seen_requests.add(key)
        result,details=self.solve_quality(events,request.constraints,request.objective,excluded)
        index=len(self.solver_log)
        record={"action_id":action_id,"actor":actor,"scope":events,"owners":list(scopes),"revision":self.board.revision,
                "request_hash":key,"constraints":request.constraints.model_dump(mode="json"),
                "objective":request.objective,"excluded":request.exclude_offers,"candidate":None,**details}
        if result.assignments:
            tx=build_transaction(self.campus,self.board.assignments,self.board.reference,self.board.revision,
                result.assignments,tuple(scopes),{"initiator":actor,"action":action_id,"search":key},self.rules.protected)
            trial,why=self.board.simulate(tx.candidates)
            if trial is None:
                record.update(status="CANDIDATE_REJECTED",reason=why)
            else:
                patch=(self.board.revision,actor,state_hash(trial))
                if patch not in self.seen_patches and self.board.bind(tx,actor,{}):
                    self.seen_patches.add(patch)
                    _,costs=self.rules.assess(trial)
                    self.options[tx.transaction_id]=Option(tx,scopes,trial,costs,action_id,actor)
                    record.update(candidate=tx.transaction_id,quality=self.quality.measure(trial)["potential"],
                                  candidate_count_lower_bound=1,consent_blockers=[])
        self.solver_log.append(record)
        return {k:v for k,v in record.items() if k in ("status","candidate","quality","candidate_count_lower_bound","consent_blockers")}|{"solver_index":index}

    def solve_quality(self,events,terms,objective,excluded=(),*,target=None):
        start=time.monotonic()
        old={a.event_id:a for a in self.board.assignments}
        reference={a.event_id:a for a in self.board.reference}
        fixed=tuple(a for e,a in old.items() if e not in events)
        baseline=self.quality.measure(old.values())["potential"] if target is None else target
        avoid={(s.day,s.period) for s in terms.avoid_slots}
        domains={e:tuple(a for a in self.cache.get(self.campus,e,self.graph.version)
                         if (a.day,a.period) not in avoid and (not terms.required_room or terms.required_room==a.room_id)
                         and (e not in terms.protect_events or a==old[e])) for e in events}
        phases=[]
        policy=self.board.limits

        def constrain(model,choices,literals,slots):
            constrain_improvement(model,self.quality.potentials(model,choices,literals,fixed),baseline,policy)
            moves={e:sum(v for a,v in zip(choices[e],literals[e]) if a!=old[e]) for e in events}
            model.add(sum(moves.values())<=policy.max_cumulative-self.board.cumulative)
            model.add(sum(v for e,v in moves.items() if e not in self.board.moved)<=policy.max_distinct-len(self.board.moved))
            fixed_p=sum(a!=reference[a.event_id] and self.campus.priority(a.event_id)=="P" for a in fixed)
            model.add(sum(v for e in events if self.campus.priority(e)=="P"
                          for a,v in zip(choices[e],literals[e]) if a!=reference[e]) + fixed_p<=policy.max_mandatory)
            if terms.max_mandatory_moves is not None:
                model.add(sum(moves[e] for e in events if self.campus.priority(e)=="P")<=terms.max_mandatory_moves)

        result=solve(ProblemView(self.campus,events,None),fixed,reference=self.board.reference,
            limits=Limits(min(self.deadline,start+self.config.stage_seconds),self.case.seed,1),placement_catalog=domains,
            hints=self.board.assignments,forbidden=excluded,placement_cost=self.rules.utility.placement_cost,
            static_constraints=constrain,optimize_travel=False,compact_lex=True,
            feasibility_only=objective=="FEASIBILITY",phase_log=phases)
        return result,{"status":result.status,"phases":phases,"elapsed_s":time.monotonic()-start,
                      "domain_sizes":{e:len(v) for e,v in domains.items()},"target":baseline}


class OptimizationRuntime(ReliableRuntime):
    def __init__(self,case,config,deadline,*,policy=QualityLimits(),spent=None,cancelled=lambda:False,**kwargs):
        super().__init__(case,config,deadline,**kwargs)
        if not validate_complete(case.campus,case.initial).valid:
            raise ValueError("invalid optimization input")
        if spent is None:
            spent=dict.fromkeys(case.campus.agents,0)
        self.gateway=QualityGateway(case,config,deadline,policy,spent,cancelled)
        for a in self.agents.values():
            a.inbox=self.gateway.bus.inboxes[a.agent_id]
        self.cancelled=cancelled
        self.trace=[]

    @classmethod
    def from_feasibility(cls, prior, config, deadline, **kwargs):
        from dataclasses import replace
        from campusflow.phase6.consent import Consent
        g=prior.gateway
        if not validate_complete(prior.case.campus,g.board.assignments).valid:
            raise ValueError("feasibility has no complete valid result")
        # Carry positive increments, even when a later repair reduces the final cost.
        start=replace(prior.case,initial=g.board.assignments)
        rules=Consent(prior.case,prior.config)
        state={a.event_id:a for a in prior.case.initial}
        previous=rules.assess(state.values())[1]
        spent=dict(previous)
        for tx in g.commits:
            from campusflow.domain.models import Assignment
            for candidate in tx["tx"]["candidates"]:
                for record in candidate["changes"]:
                    a=Assignment.model_validate(record["new_assignment"])
                    state[a.event_id]=a
            cost=rules.assess(tuple(state.values()))[1]
            spent={a:spent[a]+max(0,cost[a]-previous[a]) for a in spent}
            previous=cost
        if state_hash(state.values()) != state_hash(start.initial):
            raise ValueError("unreplayable feasibility history")
        return cls(start,config,deadline,spent=spent,**kwargs)

    def refresh(self):
        check=super().refresh()
        g=self.gateway
        metric=g.quality.measure(g.board.assignments)
        for agent in self.agents.values():
            own=tuple(sorted(agent.owned&g.rules.mutable))
            if own:
                focus=own[:g.case.controls.max_mutable_events]
                participants={p for e in own for p in g.quality.enrollment[e]}
                teachers={g.campus.course(e).teacher_id for e in own}
                connections={e for role, people in (("student",participants),("teacher",teachers))
                             for person in people for e in g.quality.people[role][person]}
                for e in focus:
                    g.graph.explain(e,limit=12)
                connections.update(dep.blocking_event_id for dep in g.graph.dependencies if dep.event_id in focus)
                peers=tuple(sorted(connections & (g.rules.mutable-agent.owned)))
                agent.job=Work(focus,focus,blockers=peers)
                agent.job.inspected.add(focus)
                agent.job.informed.update(peers)
                agent.memory.append({"phase":"optimize_valid_schedule","objective":metric["potential"],
                     "period_minutes":[[p.period,p.start_minute,p.end_minute] for p in g.campus.calendar.periods],
                     "dependent_students_idle":sum(metric["participants"]["student"][p][1] for p in participants),
                     "teachers_idle":sum(metric["participants"]["teacher"][p][1] for p in teachers),
                     "own_concession_spent":g.board.spent[agent.agent_id], "strict_quality":"lex or Pareto; keep all hard constraints"})
        self.trace.append({"revision":g.board.revision,"hash":state_hash(g.board.assignments),"quality":metric,
                           "spent":dict(g.board.spent),"cumulative_moves":g.board.cumulative,
                           "distinct_moves":len(g.board.moved),"operations":len(g.solver_log)})
        return check

    def run(self):
        g=self.gateway
        self.refresh()
        while self.used_steps<self.max_steps and time.monotonic()<self.deadline:
            if self.cancelled():
                return "CANCELLED"
            if self.abort:
                return self.abort
            if g.board.revision>=self.case.controls.max_rounds:
                return "REVISION_LIMIT"
            before=g.board.revision
            worked=False
            for agent in self.agents.values():
                msg=g.bus.deliver(agent.agent_id,g.board.revision)
                worked |= self.step(agent,msg) or msg is not None
                if g.board.revision!=before:
                    self.refresh()
                    break
            if not worked:
                return "OPERATION_LIMIT" if len(g.solver_log)>=self.config.solver_operations else "LOCAL_STAGNATION"
        return "WALL_LIMIT" if time.monotonic()>=self.deadline else "ACTION_LIMIT"
