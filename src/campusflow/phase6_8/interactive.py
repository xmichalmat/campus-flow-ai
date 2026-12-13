"""Use the negotiated path for conflicts with a host-authorized peer preference."""
from copy import deepcopy
from time import monotonic

from .engine import Config, Runtime, digest
from .semantics import negotiate


class InteractiveRuntime(Runtime):
    def __init__(self,*args,peer_preferences=None,**kwargs):
        self.peer_preferences=dict(peer_preferences or {})
        checkpoint=kwargs.get("checkpoint")
        if checkpoint and checkpoint.get("inflight"):
            checkpoint=deepcopy(checkpoint)
            kwargs["checkpoint"]=checkpoint
            cfg=kwargs.get("config",Config())
            stage=checkpoint["inflight"]["stage"]
            reserved=cfg.request_seconds*2 if stage=="SEMANTIC_COALITION" else (
                cfg.solver_seconds if stage.endswith("_SOLVE") or checkpoint["inflight"].get("line") else cfg.request_seconds)
            checkpoint["elapsed"]+=checkpoint["inflight"].get("seconds",reserved)
        super().__init__(*args,**kwargs)
        self.s.setdefault("lineage_groups",{})
        self._synchronize_groups()

    def _synchronize_groups(self):
        for members in self.s["lineage_groups"].values():
            failures=max(self.s["lines"][k]["failures"] for k in members)
            for k in members:
                self.s["lines"][k]["failures"]=failures

    def _link_pending(self,ident,scope):
        links=self.s["lineage_groups"]
        target_set=set(scope)
        implicated={ident}|{k for k,line in self.s["lines"].items() if set(self.missing(line))&target_set}
        related={key for key,group in links.items() if implicated&set(group)}
        if not related and len(implicated)==1:
            return
        members=implicated|set().union(*(links[key] for key in related))
        old_members=set().union(*(links[key] for key in related))
        spent=sum(max(self.s["lines"][k]["failures"] for k in links[key]) for key in related)
        spent+=sum(self.s["lines"][k]["failures"] for k in members-old_members)
        for key in related:
            del links[key]
        links[min(members)]=sorted(members)
        for key in members:
            self.s["lines"][key]["failures"]=spent

    def infer(self,actor,stage,choices,packet,prompt,*,deadline=None):
        decision=super().infer(actor,stage,choices,packet,prompt,deadline=deadline)
        if decision is None and self.s["events"][-1]["status"]=="INVALID_STRATEGY":
            return super().infer(actor,stage,choices,packet|{
                "repair":"Output exactly one listed choice. Retry once with a valid closed JSON object."},prompt,deadline=deadline)
        return decision

    def probe(self, ident, scope, terms, decision, *, stage):
        if stage=="COALITION":
            self._link_pending(ident,scope)
        outcome=self._probe_linked(ident,scope,terms,decision,stage=stage)
        self._synchronize_groups()
        self.save()
        return outcome

    def _probe_linked(self,ident,scope,terms,decision,*,stage):
        line=self.s["lines"][ident]
        candidates=sorted(e for e in scope if e in self.peer_preferences
            and self.p.facts[e].course.owner_agent_id!=line["actor"] and e not in self.p.locks and e not in self.protected)
        if stage!="COALITION" or not candidates:
            return super().probe(ident,scope,terms,decision,stage=stage)
        if (self.guard() or line["failures"]>=5 or self.config.operations-self.s["operations"]<2
                or self.config.calls-self.s["calls"]<2):
            return "BOUND"
        event=candidates[0]
        peer=self.p.facts[event].course.owner_agent_id
        model=self.models.get("PEER") or self.models.get(peer) or self.models.get("default")
        actor=line["actor"]
        key=digest([self.board.revision,sorted(scope),event,self.peer_preferences[event]])
        if key in line["seen"]:
            return "DUPLICATE_REQUEST"
        line["seen"].append(key)
        self.s["operations"]+=2
        self.s["calls"]+=2
        self.s["inflight"]={"line":ident,"stage":"SEMANTIC_COALITION"}
        self.save()
        seconds=max(0,min(self.config.request_seconds*2,self.deadline-monotonic()))
        guarded={a: _CommitGuard(agent,self.stop) for a,agent in self.agents.items()}
        result=negotiate(self.p,_BoardGuard(self.board,self.stop),guarded,actor=actor,peer=peer,scope=scope,peer_event=event,
            preferred=self.peer_preferences[event],router=self.router,model=model,seconds=seconds)
        self.s["inflight"]=None
        outcome=result["status"]
        if outcome!="COMMITTED":
            line["failures"]+=int(outcome not in {"PAUSED","CANCELLED"})
        self.event("SEMANTIC_COALITION",source="HOST",actor=actor,lineage=ident,status=outcome,
                   scope_size=len(scope),failures=line["failures"],negotiation=result["operations"],
                   offer=self.board.history[-1]["offer"] if outcome=="COMMITTED" else None)
        self.save()
        return "CONSENT_DENIED" if outcome=="PEER_VETOED" else outcome

class _CommitGuard:
    def __init__(self,agent,stop):
        self.agent,self.stop=agent,stop
        self.owned=agent.owned

    def scope_consent(self,scope,board):
        return frozenset() if self.stop() else self.agent.scope_consent(scope,board)

    def approve(self,offer,board):
        return None if self.stop() else self.agent.approve(offer,board)


class _BoardGuard:
    def __init__(self,board,stop):
        self.board,self.stop=board,stop

    def __getattr__(self,name):
        return getattr(self.board,name)

    def commit(self,offer,approvals,*,scoped_consents,cancelled):
        return self.board.commit(offer,approvals,scoped_consents=scoped_consents,
                                 cancelled=lambda:bool(self.stop()) or cancelled())
