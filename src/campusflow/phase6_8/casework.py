"""Bounded case recovery on the H68 board and its signed resource ledger."""
from collections import Counter
from dataclasses import replace
from datetime import datetime, timezone
from time import monotonic

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.planning import fingerprint, measure
from campusflow.phase6_4.solver import Terms, solve_scope
from campusflow.phase6_5.planning import recovery_scopes

from .engine import assignments, commit, digest, scope_key

ROUND_LIMIT = 5
DIAGNOSTIC_LIMIT = 8
DIAGNOSTIC_SECONDS = 32
CANDIDATE_LIMIT = 3


class CaseWorkError(ValueError):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def same_board(row, revision, board_hash):
    return row and (row["revision"], row["board_hash"]) == (revision, board_hash)


def case_pending(row):
    decisions = row.get("human_actions", [])
    return row["status"]=="HUMAN_HANDOFF" or bool(row["status"]=="PAUSED" and row.get("cases")
        and decisions and decisions[-1]["action"]=="DEFER")


def exhausted_handoff(row):
    state = row.get("runtime")
    return state and case_pending(row) and any(
        base_failures(state,members_for(state,case["lineage"]))>=ROUND_LIMIT
        or any(item["status"]=="OPEN" for item in rounds_for(state,members_for(state,case["lineage"])))
        for case in row.get("cases",[]))


def members_for(state, lineage):
    return next((tuple(ids) for ids in state.get("lineage_groups", {}).values() if lineage in ids), (lineage,))


def base_failures(state, members):
    return max(state["lines"][key]["failures"] for key in members)


def rounds_for(state, members):
    return [item for item in state.get("recovery_rounds", []) if set(item["members"]).intersection(members)]


def case_rows(runtime):
    rows = []
    for key, line in runtime.s["lines"].items():
        missing = runtime.missing(line)
        if not missing:
            continue
        shared = members_for(runtime.s, key)
        rounds = rounds_for(runtime.s, shared)
        initial = base_failures(runtime.s, shared)
        attempts = rounds[-1]["failures"] if rounds else initial
        rows.append({"lineage":key, "actor":line["actor"], "unassigned":list(missing),
                     "failed_attempts":initial+sum(r["failures"] for r in rounds),
                     "remaining_attempts":max(0, ROUND_LIMIT-attempts) if not rounds or rounds[-1]["status"]=="OPEN" else 0,
                     "legal_actions":["DEFER","ABORT"]})
    return rows


def interrupted(runtime, item):
    """Settle a previously reserved call exactly once after signed replay."""
    state = runtime.s
    key = item.get("case_probe")
    if key:
        state["case_probes"][key]["status"] = "INTERRUPTED"
        if item.get("round_id"):
            round_row = next(row for row in state["recovery_rounds"] if row["round_id"] == item["round_id"])
            round_row["failures"] += 1
    if item.get("panel_role"):
        entry = state["case_panels"][item["panel_group"]]
        entry["votes"].append({"role":item["panel_role"],"source":"UNAVAILABLE","status":"INTERRUPTED"})
        entry["status"] = "INTERRUPTED"


class CaseWork:
    def __init__(self, runtime, lineage):
        self.runtime = runtime
        self.s = runtime.s
        self.p = runtime.p
        self.board = runtime.board
        self.lineage = lineage
        self.members = members_for(self.s, lineage)
        self.group = digest(self.members)
        self.base = fingerprint(self.board.state)
        self.revision = self.board.revision
        self.owner = self.s["lines"][lineage]["actor"]
        self.rounds = rounds_for(self.s, self.members)
        self.targets = sorted({event for key in self.members for event in runtime.missing(self.s["lines"][key])})
        self.excluded = frozenset(getattr(runtime, "excluded", ()))
        self.other_missing = {event for key, line in self.s["lines"].items() if key not in self.members
                              for event in runtime.missing(line)}
        self.aliases = {owner:f"O{i}" for i,owner in enumerate(sorted(self.p.by_owner),1)}
        self.s.setdefault("case_packets", {})
        self.s.setdefault("case_probes", {})
        self.s.setdefault("recovery_rounds", [])
        self.s.setdefault("case_panels", {})

    def budget(self):
        cfg = self.runtime.config
        return {"operations":max(0,cfg.operations-self.s["operations"]), "calls":max(0,cfg.calls-self.s["calls"]),
                "seconds":max(0,round(self.runtime.deadline-monotonic(),2)),
                "operation_cap":cfg.operations, "call_cap":cfg.calls, "seconds_cap":cfg.seconds}

    def scope_actors(self, scope):
        return {self.p.facts[event].course.owner_agent_id for event in scope}

    def scope_allowed(self, scope, actor):
        changed = set(scope)
        owners = self.scope_actors(scope)
        if (not changed or len(changed)>12 or actor not in owners or len(owners)>3 or
                changed & (self.p.locks.keys() | self.board.protected | self.other_missing | self.excluded)):
            return False
        if len(owners)>1 and changed.intersection(getattr(self.runtime,"peer_preferences",{})):
            return False  # configured semantic peer negotiation has its own exact consent path
        return all(event in self.runtime.agents[self.p.facts[event].course.owner_agent_id].scope_consent(scope,self.board)
                   for event in scope)

    def plan_specs(self):
        direct, expanded = [], []
        for key in self.members:
            line = self.s["lines"][key]
            focus = self.runtime.missing(line)
            if not focus:
                continue
            singles = sorted(focus,key=lambda event:(-len(self.runtime.domains.get(event)),event))
            batches = list(dict.fromkeys([focus, *((event,) for event in singles)]))
            for batch in batches:
                direct.append((key,line["actor"],batch,(),batch))
                expanded.extend((key,line["actor"],scope,reasons,batch)
                                for scope,reasons in recovery_scopes(self.runtime,set(batch),self.runtime.indexes))
        requests = []
        emitted = set()
        base = [*direct,*expanded]
        variants = ((key,actor,scope,reasons,avoid) for key,actor,scope,reasons,batch in base
                    for avoid in self.restrictions(batch)[1:])
        for key,actor,scope,reasons,avoid in [*((key,a,s,r,()) for key,a,s,r,_ in base),*variants]:
            canonical = scope_key(self.base,scope,Terms(avoid_slots=frozenset(avoid),objective="FEASIBILITY"))
            if canonical in emitted or not self.scope_allowed(scope,actor):
                continue
            emitted.add(canonical)
            requests.append({"key":canonical,"lineage":key,"actor":actor,"scope":list(scope),
                             "avoid":[list(slot) for slot in avoid],"blockers":list(reasons),
                             "seconds":self.runtime.config.solver_seconds})
            if len(requests)>=64:
                break
        return requests

    def restrictions(self, batch):
        # A restricted domain must still have a legal slot and actually differ.
        options = [()]
        slots = {a.key for event in batch for a in self.runtime.domains.get(event)}
        for slot in sorted(slots)[:4]:
            if all(any(a.key!=slot for a in self.runtime.domains.get(event)) for event in batch):
                options.append((slot,))
        return options

    def untested(self, requests, *, extra_time=False):
        prior = self.s.get("probe_history", {}) | self.s["case_probes"]
        keys = {key for line in self.s["lines"].values() for key in line["seen"]}
        allowed = []
        proofs = [row for row in prior.values() if row["status"]=="INFEASIBLE" and row["board_hash"]==self.base
                  and row.get("objective","FEASIBILITY") in {"FEASIBILITY","MIN_DISRUPTION"}]
        for spec in requests:
            key = spec["key"]
            previous = prior.get(key)
            avoid = set(map(tuple,spec["avoid"]))
            if any(set(proof["scope"])==set(spec["scope"]) and set(map(tuple,proof["avoid"]))<=avoid
                   for proof in proofs):
                continue
            if key not in keys and previous is None:
                allowed.append(spec)
                continue
            if not extra_time or not previous or previous["status"] not in {"UNKNOWN","WALL_LIMIT"}:
                continue
            seconds = min(10, max(spec["seconds"] * 2, previous.get("solver_limit",0) * 2))
            if seconds > previous.get("solver_limit",0) and self.budget()["seconds"] > seconds:
                allowed.append(spec | {"seconds":seconds,"repeat_unknown":True})
        return allowed

    def describe_event(self, event):
        fact = self.p.facts[event]
        return {"event_id":event,"name":fact.course.name,"section":fact.section.section_id,
                "owner":self.aliases[fact.course.owner_agent_id],"students":len(fact.students),
                "teachers":1,"placements":len(self.runtime.domains.get(event)),
                "locked":event in self.p.locks or event in self.board.protected}

    def blockers(self):
        assignments_by_cell = {(a.room_id,a.day,a.period):a.event_id for a in self.board.state}
        placed = {a.event_id:a for a in self.board.state}
        by_person, _, by_section = self.runtime.indexes
        output = {}
        for event in self.targets:
            fact = self.p.facts[event]
            placements = self.runtime.domains.get(event)
            slots = {a.key for a in placements}
            days = {day for day,_ in slots}
            def add(other, rule):
                if other != event:
                    output.setdefault(other,set()).add(rule)
            for candidate in placements:
                known = assignments_by_cell.get((candidate.room_id,candidate.day,candidate.period))
                if known:
                    add(known,"H05")
            for other in (by_person[event] | by_section[fact.section.section_id]) & placed.keys():
                previous = placed[other]
                peer = self.p.facts[other]
                if previous.key in slots and peer.course.teacher_id == fact.course.teacher_id:
                    add(other,"H06")
                if previous.key in slots and set(fact.students).intersection(peer.students):
                    add(other,"H07")
                if fact.course.distinct_days and peer.section.section_id==fact.section.section_id and previous.day in days:
                    add(other,"H09")
        return [(event,sorted(rules)) for event,rules in sorted(output.items())]

    def _probe(self, spec, *, deadline, round_row=None):
        rt = self.runtime
        if rt.guard() or monotonic()>=deadline:
            return None
        scope = spec["scope"]
        if not self.scope_allowed(scope,spec["actor"]):
            return None
        base = self.board.state
        terms = Terms(avoid_slots=frozenset(map(tuple,spec["avoid"])),objective="FEASIBILITY")
        key = spec["key"]
        history = self.s["case_probes"]
        attempt = {"status":"RESERVED","revision":self.board.revision,"board_hash":fingerprint(base),
                   "scope":scope,"avoid":spec["avoid"],"solver_limit":spec["seconds"],"native":None,
                   "group":self.group,"source":"ROUND" if round_row else "DIAGNOSTIC"}
        if key in history:
            attempt["previous"] = history[key]
        history[key] = attempt
        rt.s["operations"]+=1
        rt.s["inflight"]={"stage":"CASE_SOLVE","case_probe":key,"seconds":spec["seconds"],
                           "round_id":round_row["round_id"] if round_row else None}
        rt.save()
        began = monotonic()
        result = solve_scope(self.p,scope,(a for a in base if a.event_id not in scope),
            options=replace(rt.options,seconds=spec["seconds"]),terms=terms,domains=rt.domains,
            deadline=deadline,cancelled=lambda:bool(rt.stop()))
        check = validate_schedule(self.p,result.assignments,partial=True) if result.assignments else None
        improves = check and not check.violations and len(result.assignments)>len(base)
        status = result.status
        if rt.stop():
            status = rt.stop()
        elif round_row and improves:
            status = commit(self.board,rt.agents,self.board.offer(spec["actor"],scope,result.assignments),
                            lambda:bool(rt.stop()) or monotonic()>=deadline)
        elif result.assignments and not improves:
            status = "NO_PROGRESS" if check and not check.violations else "INDEPENDENT_REJECTION"
        attempt.update(status=status,native=result.metrics.get("native_calls",0),elapsed_seconds=round(monotonic()-began,4))
        if round_row and status not in {"COMMITTED","CANCELLED","PAUSED"}:
            round_row["failures"] += 1
        if not round_row and improves and not rt.stop():
            witness = self.candidate(spec,attempt,result.assignments)
            witness["assignments"] = [a.model_dump() for a in result.assignments]
            attempt["witness"] = witness
        rt.s["inflight"] = None
        rt.event("RECOVERY_PROBE" if round_row else "DIAGNOSTIC_PROBE",source="HOST",lineage=self.lineage,
                 status=status,scope_size=len(scope),native=attempt["native"],wall_s=attempt["elapsed_seconds"],
                 round_id=round_row["round_id"] if round_row else None,request_signature=key)
        rt.save()
        return attempt,result.assignments if improves and not rt.stop() else ()

    def candidate(self, spec, outcome, values):
        before = {a.event_id:a for a in self.board.state}
        changed = [a for a in values if a != before.get(a.event_id)]
        transitions = [{"event_id":a.event_id,"before":before[a.event_id].model_dump() if a.event_id in before else None,
                        "after":a.model_dump()} for a in sorted(changed,key=lambda a:a.event_id)]
        bm,am = (measure(self.p,x)["potential"] for x in (self.board.state,values))
        ids = {a.event_id for a in changed}
        changes_owners = Counter(self.p.facts[e].course.owner_agent_id for e in ids if e in before)
        priorities = Counter(self.p.facts[event].priority for event in ids)
        return {"candidate_id":digest([self.group,self.revision,self.base,fingerprint(values)]),
                "kind":"VERIFIED_COMPLETE" if len(values)==len(self.p.facts) else "VERIFIED_PARTIAL",
                "board_hash":self.base,"revision":self.revision,"scope":spec["scope"],"actor":spec["actor"],
                "before_after":transitions,"newly_assigned":len(values)-len(before),"remaining":len(self.p.facts)-len(values),
                "moves":sum(a.event_id in before for a in changed),
                "students":len(set().union(*(self.p.facts[e].students for e in ids))),
                "teachers":len({self.p.facts[e].course.teacher_id for e in ids}),
                "priority_counts":priorities,"ects":None,
                "gap_delta":am[0]+am[1]-bm[0]-bm[1],"travel_delta":am[2]-bm[2],
                "owner_moves":{self.aliases[k]:v for k,v in changes_owners.items()},
                "required_owners":sorted(self.aliases[k] for k in self.scope_actors(spec["scope"])|self.board.affected(ids)),
                "consent":"PENDING_EXACT_APPROVALS","hard_violations":0,"solver_status":outcome["status"],
                "source":spec["key"],"native_calls":outcome["native"],"elapsed_seconds":outcome["elapsed_seconds"],
                "assignment_hash":fingerprint(values),"executable":True}

    def exclusion(self, event):
        rt = self.runtime
        fact = self.p.facts[event]
        dependent = sorted(rt.indexes[2][fact.section.section_id])
        before = {a.event_id:a for a in self.board.state}
        owners = self.scope_actors(dependent) | self.board.affected(dependent)
        blockers = []
        if set(dependent)&self.excluded:
            blockers.append("ALREADY_DEFERRED")
        if set(dependent)&(self.p.locks.keys()|self.board.protected):
            blockers.append("IMMUTABLE_OR_PROTECTED")
        if len(dependent)>12:
            blockers.append("SCOPE_LIMIT")
        if not blockers and any(e not in rt.agents[self.p.facts[e].course.owner_agent_id].scope_consent(dependent,self.board) for e in dependent):
            blockers.append("SCOPE_DENIED")
        if not blockers and set(dependent)&getattr(rt,"peer_preferences",{}).keys():
            blockers.append("SEMANTIC_CONSENT_REQUIRED")
        all_deferred = sorted(self.excluded | set(dependent))
        retained = tuple(a for a in before.values() if a.event_id not in all_deferred)
        check = validate_schedule(self.p,retained,partial=True)
        if check.violations:
            blockers.append("RETAINED_BOARD_INVALID")
        remaining = sorted(set(check.missing)-set(all_deferred))
        return {"proposal_id":digest([self.group,self.revision,self.base,dependent]),"events":dependent,
                "cumulative_deferred":all_deferred,
                "section":fact.section.section_id,"name":fact.course.name,"owner":self.aliases[fact.course.owner_agent_id],
                "assigned_events":sorted(before.keys()&set(dependent)),"students":len(fact.students),"teachers":1,
                "original_total":len(self.p.facts),"active_total":len(self.p.facts)-len(all_deferred),"assigned":len(retained),
                "remaining_active":remaining,"required_manual":len(all_deferred),"active_valid":not blockers and not remaining,
                "will_continue":bool(not blockers and remaining),
                "required_owners":sorted(self.aliases[k] for k in owners),"eligible":not blockers,"blockers":blockers,
                "ects":None}

    def diagnose(self):
        existing = self.s["case_packets"].get(self.group)
        if (same_board(existing,self.revision,self.base) and existing["status"]=="READY"
                and existing.get("round_count")==len(self.rounds)):
            return existing
        requests = self.plan_specs()
        choices = self.untested(requests)
        board_probes = [row for row in self.s["case_probes"].values() if row["source"]=="DIAGNOSTIC" and row["board_hash"]==self.base]
        spent_seconds = sum(row.get("elapsed_seconds",row["solver_limit"]) for row in board_probes)
        cutoff = min(self.runtime.deadline,monotonic()+max(0,DIAGNOSTIC_SECONDS-spent_seconds))
        prior = [row for row in board_probes if row.get("group")==self.group or
                 (row.get("group") is None and set(row["scope"]).intersection(self.targets))]
        retained = list({row["witness"]["assignment_hash"]:row["witness"] for row in prior if row.get("witness")}.values())[:CANDIDATE_LIMIT]
        seen_witnesses = {item["assignment_hash"] for item in retained}
        visible_keys = ("status","revision","board_hash","scope","avoid","solver_limit","native","elapsed_seconds")
        attempts = [{key:row.get(key) for key in visible_keys} for row in prior]
        # Save at least one operation for a human-authorized round when both paths fit.
        limit = min(max(0,DIAGNOSTIC_LIMIT-len(board_probes)), max(0,self.budget()["operations"]-1),
                    max(0,len(choices)-1) if len(choices)>1 else len(choices))
        if len(retained)>=CANDIDATE_LIMIT:
            limit = 0
        for spec in choices[:limit]:
            result = self._probe(spec,deadline=cutoff)
            if result is None:
                break
            attempt,values = result
            attempts.append({key:attempt.get(key) for key in visible_keys})
            if values and (key:=fingerprint(values)) not in seen_witnesses:
                seen_witnesses.add(key)
                retained.append(attempt["witness"])
            if len(retained)>=CANDIDATE_LIMIT:
                break
        next_requests = self.untested(requests,extra_time=True)[:ROUND_LIMIT]
        next_round = None if not next_requests or self.runtime.guard() else {"plan_id":digest([self.group,self.revision,self.base,next_requests]),
                    "allowance":ROUND_LIMIT,"scopes":[{k:spec[k] for k in ("scope","avoid","seconds")} for spec in next_requests],
                    "requests":next_requests}
        blockers = self.blockers()
        options,selections = [],set()
        for event in [*self.targets,*(event for event,_ in blockers)][:24]:
            preview = self.exclusion(event)
            if preview["proposal_id"] not in selections:
                selections.add(preview["proposal_id"])
                options.append(preview)
        group_owners = self.scope_actors(self.targets+[event for event,_ in blockers])
        parties = {self.aliases[k] for k in group_owners}
        parties.update(owner for c in retained for owner in c["required_owners"])
        packet = {"status":"CANCELLED" if self.runtime.stop() else "READY","group":self.group,"members":list(self.members),
                  "revision":self.revision,"board_hash":self.base,"round_count":len(self.rounds),
                  "targets":[self.describe_event(e) for e in self.targets],
                  "blockers":[self.describe_event(e)|{"rules":rules} for e,rules in blockers],"parties":sorted(parties),
                  "attempts":attempts,"candidates":retained,"exclusions":options,"next_round":next_round,
                  "global_budget":self.budget(),"rounds":[{k:v for k,v in r.items() if k != "requests"} for r in self.rounds],
                  "scope_limit":{"owners":3,"events":12,"diagnostic_probes":DIAGNOSTIC_LIMIT,"diagnostic_seconds":DIAGNOSTIC_SECONDS},
                  "outcome":"ALTERNATIVES_FOUND" if retained else "NO_WITNESS_IN_SEARCHED_SCOPE"}
        packet["packet_id"] = digest(packet)
        self.s["case_packets"][self.group]=packet
        self.runtime.event("CASE_DIAGNOSIS",source="HOST",lineage=self.lineage,status=packet["status"],
                           alternatives=len(retained),scope_size=len(self.targets))
        self.runtime.save()
        return packet

    def packet(self):
        result = self.s["case_packets"].get(self.group)
        if not same_board(result,self.revision,self.base) or result["status"]!="READY":
            raise CaseWorkError("CASE_DIAGNOSIS_REQUIRED")
        return result

    def round(self, plan_id, receipt, *, continuation=False):
        if continuation:
            current = next((item for item in reversed(self.rounds) if item["status"]=="OPEN"),None)
            if not current or current["round_id"]!=plan_id:
                raise CaseWorkError("STALE_RECOVERY_PLAN")
        else:
            if any(row["status"]=="OPEN" for row in self.rounds):
                raise CaseWorkError("RECOVERY_ROUND_ALREADY_OPEN")
            plan = self.packet()["next_round"]
            if not plan:
                raise CaseWorkError("NO_NEW_LEGAL_STRATEGY")
            if plan["plan_id"]!=plan_id or self.runtime.guard() or not self.untested(plan["requests"],extra_time=True):
                raise CaseWorkError("STALE_RECOVERY_PLAN")
            current = {"round_id":digest([plan_id,receipt["request_id"],receipt["actor"]]),"plan_id":plan_id,
                       "members":list(self.members),"round_number":len(self.rounds)+1,"board_hash":self.base,
                       "revision":self.revision,"failures":0,"status":"OPEN","cursor":0,
                       "allowance":ROUND_LIMIT,"requests":plan["requests"],"authorization":receipt}
            self.s["recovery_rounds"].append(current)
            self.runtime.event("RECOVERY_ROUND_GRANTED",source="HUMAN",lineage=self.lineage,status="AUTHORIZED",
                               round_id=current["round_id"],request_id=receipt["request_id"])
            self.runtime.save()
        if (current["revision"],current["board_hash"])!=(self.revision,self.base):
            raise CaseWorkError("STALE_RECOVERY_PLAN")
        status = "NO_NEW_LEGAL_STRATEGY"
        while current["cursor"]<len(current["requests"]) and current["failures"]<ROUND_LIMIT and not self.runtime.guard():
            spec = current["requests"][current["cursor"]]
            current["cursor"] += 1
            previous = (self.s["case_probes"].get(spec["key"]) or self.s.get("probe_history",{}).get(spec["key"]))
            if previous and (not spec.get("repeat_unknown") or spec["seconds"]<=previous["solver_limit"]):
                continue
            if not self.untested([spec],extra_time=True):
                continue
            result = self._probe(spec,deadline=self.runtime.deadline,round_row=current)
            if result:
                status = result[0]["status"]
                if status in {"COMMITTED","PAUSED","CANCELLED"}:
                    break
            elif self.runtime.guard():
                current["cursor"] -= 1
                break
        if self.runtime.guard():
            status = self.runtime.guard() if status != "COMMITTED" else status
        if status not in {"CANCELLED","PAUSED"} or current["cursor"]>=len(current["requests"]):
            current["status"] = "COMMITTED" if status=="COMMITTED" else "CLOSED"
        self.runtime.event("RECOVERY_ROUND_END",source="HOST",lineage=self.lineage,status=status,round_id=current["round_id"],
                           failures=current["failures"])
        self.runtime.save()
        return {"status":status,"round_id":current["round_id"],"failures":current["failures"]}

    def apply(self, candidate_id):
        if monotonic()>=self.runtime.deadline:
            raise CaseWorkError("WALL_LIMIT")
        candidate = next((item for item in self.packet()["candidates"] if item["candidate_id"]==candidate_id),None)
        if not candidate or not self.scope_allowed(candidate["scope"],candidate["actor"]):
            raise CaseWorkError("CANDIDATE_STALE_OR_SCOPE_DENIED")
        values = assignments(candidate["assignments"])
        checked = validate_schedule(self.p,values,partial=True)
        if (fingerprint(values)!=candidate["assignment_hash"] or checked.violations or len(values)<=len(self.board.state)):
            raise CaseWorkError("CANDIDATE_INDEPENDENT_REJECTION")
        result = commit(self.board,self.runtime.agents,self.board.offer(candidate["actor"],candidate["scope"],values),
                        lambda:bool(self.runtime.stop()))
        self.runtime.event("CASE_CANDIDATE",source="HUMAN",lineage=self.lineage,status=result,candidate_id=candidate_id)
        self.runtime.save()
        return {"status":result}

    def approve_exclusion(self, proposal_id, selected):
        packet = self.packet()
        proposed = next((item for item in packet["exclusions"] if item["proposal_id"]==proposal_id),None)
        if not proposed or not selected or len(selected)!=len(set(selected)) or set(selected)!=set(proposed["events"]):
            raise CaseWorkError("EXCLUSION_SCOPE_MISMATCH")
        exact = self.exclusion(proposed["events"][0])
        if exact!=proposed or not exact["eligible"]:
            raise CaseWorkError("EXCLUSION_NOT_ELIGIBLE")
        retained = tuple(a for a in self.board.state if a.event_id not in selected)
        owner = self.p.facts[selected[0]].course.owner_agent_id
        offer = self.board.offer(owner,selected,retained)
        # This is an exact review-scope offer. Board.commit deliberately disallows
        # removal on the original schedule; the separately signed child is read-only.
        affected = self.scope_actors(selected)|self.board.affected(selected)
        approvals = {a:getattr(self.runtime.agents[a],"approve_scope_review",lambda *_:None)(offer,self.board) for a in affected}
        if any(value!=offer.offer_id for value in approvals.values()):
            raise CaseWorkError("EXCLUSION_CONSENT_DENIED")
        return exact | {"offer":offer.offer_id,"approvals":sorted(self.aliases[a] for a in approvals)}, retained


def visible_packet(packet):
    if packet is None:
        return None
    public = dict(packet)
    public["candidates"] = [{k:v for k,v in c.items() if k not in {"assignments","actor"}} for c in packet["candidates"]]
    if packet["next_round"] is not None:
        public["next_round"] = {k:v for k,v in packet["next_round"].items() if k!="requests"}
    public["rounds"] = [{**r,"authorization":{k:v for k,v in r["authorization"].items() if k!="actor"}} for r in packet["rounds"]]
    return public


def authorization(principal, *, request_id, case_id, seq, revision, board_hash, action, reference, reason="", reason_code=None):
    return {"actor":principal.actor,"role":principal.role,"case_id":case_id,"request_id":request_id,"seq":seq,
            "revision":revision,"board_hash":board_hash,"action":action,"reference":reference,
            "reason_code":reason_code,"reason":reason,
            "at":datetime.now(timezone.utc).isoformat()}
