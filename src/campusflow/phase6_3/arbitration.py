"""Revision-bound evidence and contextual release ranking."""
from dataclasses import asdict, dataclass
import time

from campusflow.phase5.proof import digest
from campusflow.phase6_1.actions import Search
from campusflow.phase6_1.arbitration import PRIORITY
from campusflow.phase6_2.arbitration import ContextualArbitrator, model_packet
from campusflow.phase6_2.coalition import CoalitionRuntime
from campusflow.phase6_2.contract import Rejection, ref_enum, sequence, shape
from campusflow.phase6_2.runtime import measured_request, visible_response

POLICY = {
    "academic": (40, {"credits_ects":30,"program_count":15,"program_student_count":20,
                      "program_teacher_count":10,"program_priority":15,"downstream":10}),
    "direct": (25, {"direct_students":80,"direct_teachers":20}),
    "relocation": (25, {"relocation_cost":70,"inflexibility":30}),
    "fairness": (10, {"prior_relocations":40,"prior_normalized_concession":60}),
}
POLICY_STATUS = {"NO_AUTHORIZED_RELEASE","NO_ADMISSIBLE_REPAIR_PROVEN","MATERIAL_INFORMATION_MISSING",
                 "POLICY_CONFLICT","REQUIRES_HUMAN_AUTHORIZATION","FIVE_UNSUCCESSFUL_OR_RECURRENT"}
OPERATIONAL = {"BUDGET_EXHAUSTED","SEARCH_UNKNOWN","MODEL_UNAVAILABLE"}
SYSTEM = ("Choose a permitted release supported by a directional fact. Include opposing facts if the packet lists any for that choice. "
          "If more information is necessary, select an available diagnostic. Escalation needs a matching verified policy reason. "
          "Ordinary trade-offs and optional missing metadata do not authorize escalation. Return only structured JSON.")


def values(side):
    counts = side.get("program_priority_counts")
    sim = side.get("simulation", {})
    return {**side, "inflexibility": (1 / (1 + side["compatible_placements"]) if side.get("compatible_placements") is not None else None),
            "program_priority": (sum(counts.get(p,0)*(3-i) for p,i in PRIORITY.items())/sum(counts.values())
                                 if counts else None),
            "relocation_cost": sim.get("total_concessions") if side.get("simulated_moves") is not None else None}


def ranking(packet, eligible, policy=POLICY):
    sides = {s["label"]:values(s) for s in packet["sides"] if s["label"] in eligible}
    if not sides:
        return None, {}
    terms = {label:{} for label in sides}
    group_terms = {label:{} for label in sides}
    missing = []
    for group, (weight, fields) in policy.items():
        comparable = {f:w for f,w in fields.items() if all(s.get(f) is not None for s in sides.values())}
        missing.extend(sorted(fields.keys()-comparable.keys()))
        for label,s in sides.items():
            contributions = []
            for field,w in comparable.items():
                total = sum(v[field] for v in sides.values())
                normalized = s[field]/total if total else 0
                component = w/sum(comparable.values())*normalized
                contributions.append(component)
                terms[label][field] = {"raw":s[field],"normalized":normalized,"feature_weight":w,
                                        "within_group_contribution":component}
            if contributions:
                group_terms[label][group] = [weight,sum(contributions)]
    detail = {}
    for label,s in sides.items():
        groups = group_terms[label]
        denominator = sum(v[0] for v in groups.values())
        score = sum(w*v for w,v in groups.values())/denominator if denominator else 0.
        detail[label] = {"event":s["event"],"eligible":True,"priority":s["priority"],
            "admissible_witness":s.get("simulated_moves") is not None, "score":round(score,12),
            "terms":terms[label],"group_contributions":{k:w*v/denominator for k,(w,v) in groups.items()},
            "missing_comparison_fields":missing}
    selected = min(detail, key=lambda a:(-PRIORITY[detail[a]["priority"]],not detail[a]["admissible_witness"],
                                           detail[a]["score"],detail[a]["event"]))
    return selected, detail


@dataclass(frozen=True)
class Fact:
    claim: str
    subject: str
    value: tuple
    category: str
    revision: int
    scope: str
    provenance: str
    supports: tuple
    opposes: tuple = ()
    limitation: str = ""


def evidence(packet, eligible):
    revision = packet["revision"]
    scope = digest([packet["episode"],packet["case_id"],revision, packet.get("board_hash"),
                    packet["sides"], sorted(eligible),packet.get("verified_status")])
    result = {}
    choices = tuple(f"RELEASE_{label}" for label in sorted(eligible))

    def add(claim, subject, value, category, provenance, supports, opposes=(), limitation=""):
        key = f"{claim}_{subject}_{scope[:12]}"
        result[key] = Fact(claim,subject,tuple(value),category,revision,scope,provenance,tuple(supports),tuple(opposes),limitation)

    sides = [values(s) for s in packet["sides"] if s["label"] in eligible]
    for s in sides:
        add("PERMITTED",s["label"],(True,),"ELIGIBILITY","Gateway",(f'RELEASE_{s["label"]}',))
    if len(sides)==2:
        a,b = sides
        for group,(_,fields) in POLICY.items():
            for field in fields:
                av,bv = a.get(field),b.get(field)
                if av is None or bv is None or av==bv:
                    continue
                preferred,other = (a,b) if av < bv else (b,a)
                add(f"LOWER_{field.upper()}",preferred["label"],(preferred[field], other[field]),
                    "DIAGNOSTIC" if field=="relocation_cost" else "SUBSTANTIVE_COMPARISON",
                    {"academic":"academic sidecar","direct":"enrollment catalog",
                     "relocation":"bounded solver or static domain","fairness":"committed revisions"}[group],
                    (f'RELEASE_{preferred["label"]}',),(f'RELEASE_{other["label"]}',),
                    "Static domain cardinality is compatibility only." if field=="inflexibility" else "")
        if (a.get("simulated_moves") is not None) != (b.get("simulated_moves") is not None):
            preferred,other=(a,b) if a.get("simulated_moves") is not None else (b,a)
            add("VERIFIED_WITNESS",preferred["label"],(True,),"DIAGNOSTIC","scoped solver",
                (f'RELEASE_{preferred["label"]}',),(f'RELEASE_{other["label"]}',),
                "Witness is valid only in the recorded scope and budget.")
    substantive = any(f.category in ("DIAGNOSTIC","SUBSTANTIVE_COMPARISON") for f in result.values())
    if len(choices)==2 and not substantive:
        add("SYMMETRIC_KNOWN_EVIDENCE","ALL",(True,),"POLICY_STATUS","shared known terms",choices,
            limitation="The deterministic tie policy uses stable event identity. Unknown values stay unknown.")
    verified = packet.get("verified_status",{})
    for reason, source in verified.items():
        if reason in POLICY_STATUS | OPERATIONAL:
            category = "MISSING_INFORMATION" if reason=="MATERIAL_INFORMATION_MISSING" else "POLICY_STATUS"
            add(reason,"ALL",(digest(source),),category,"trusted runtime status",("ESCALATE",))
    return result


def rules_for(facts, eligible):
    rules = {}
    for label in sorted(eligible):
        choice = f"RELEASE_{label}"
        supports = [k for k,f in facts.items() if choice in f.supports and f.category!="ELIGIBILITY"]
        opposing = [k for k,f in facts.items() if choice in f.opposes]
        # A choice with opposing-only evidence is reported as unsupported unless a
        # diagnostic supplies independent support. It remains legally eligible.
        if supports:
            rules[(choice,"RELEASE_EVIDENCE")] = (supports,opposing)
    for k,f in facts.items():
        if "ESCALATE" in f.supports and f.claim in POLICY_STATUS:
            rules[("ESCALATE",f.claim)] = ([k],[])
    return rules


def verify(raw, rules, facts, *, revision, scope):
    decision,reason = raw.get("decision"),raw.get("reason_code")
    if not isinstance(decision,str) or not isinstance(reason,str) or (decision,reason) not in rules:
        code = "INSUFFICIENT_ESCALATION_EVIDENCE" if decision=="ESCALATE" else "UNSUPPORTED_DECISION"
        raise Rejection(code,"decision","Cite substantive evidence under a current allowed decision and reason.")
    if raw.keys()-{"decision","reason_code","supporting_fact_ids","opposing_fact_ids"}:
        raise Rejection("UNKNOWN_FIELD","$","Only declared binding fields are accepted.")
    allowed, opposition = rules[decision,reason]
    for field, pool, required in (("supporting_fact_ids",allowed,True),("opposing_fact_ids",opposition,bool(opposition))):
        supplied = raw.get(field,[])
        current = [k for k in pool if facts[k].revision==revision and facts[k].scope==scope]
        if (not isinstance(supplied,list) or not int(required)<=len(supplied)<=8
                or any(not isinstance(k,str) or k not in current for k in supplied)
                or len(supplied)!=len(set(supplied))):
            raise Rejection("INVALID_EVIDENCE",field,"Use distinct current facts of the required polarity.",
                            valid_refs=tuple(current))
    return decision


class EvidenceArbitrator(ContextualArbitrator):
    def __init__(self,*args,**kwargs):
        super().__init__(*args,**kwargs)
        self.diagnostic = None

    def decide(self, packet, eligible, deadline):
        best, breakdown = ranking(packet, eligible)
        selected = best
        proposed = None
        problem = None
        source = "MECHANICAL_SINGLE_ELIGIBLE" if len(eligible)==1 else "D63"
        facts = evidence(packet,eligible)
        attempts = 0
        if not eligible:
            selected = None
            source = "VERIFIED_POLICY_HANDOFF" if any(f.claim in POLICY_STATUS for f in facts.values()) else "OPERATIONAL_HANDOFF"
        elif self.inference and len(eligible)>1:
            used_diagnostics = set()
            feedback = None
            selected = None
            for index in range(self.corrections+2):
                allowed = rules_for(facts,eligible)
                offered = sorted(set(packet.get("diagnostic_options",[]))-used_diagnostics) if self.diagnostic else []
                shapes = [shape({"decision":ref_enum([d]),"reason_code":ref_enum([r]),
                                 "supporting_fact_ids":sequence(s,1,8),"opposing_fact_ids":sequence(o,int(bool(o)),8)},
                                {"decision","reason_code","supporting_fact_ids"}|({"opposing_fact_ids"} if o else set()))
                          for (d,r),(s,o) in allowed.items()]
                if offered:
                    shapes.append(shape({"decision":ref_enum(["REQUEST_EVIDENCE"]),"side":ref_enum(offered)},{"decision","side"}))
                view = {**model_packet(packet,eligible),"version":"campusflow-arbitration/6.3",
                        "facts":{k:{n:v for n,v in asdict(f).items() if n not in ("scope","revision")} for k,f in facts.items()},
                        "allowed":[[d,r] for d,r in allowed],"diagnostics":offered,"feedback":feedback}
                raw, problem, adapter = measured_request(self.inference,"ARBITRATOR",f'{packet["case_id"]}.{index}',view,
                                                          deadline,"arbitration",{"oneOf":shapes},SYSTEM)
                if isinstance(raw,dict):
                    proposed = visible_response(raw,{})
                    for field in ("reason_code","side"):
                        if field in raw:
                            value=raw[field]
                            pool=POLICY_STATUS | {"RELEASE_EVIDENCE","A","B"}
                            proposed[field]=value if isinstance(value,str) and value in pool else "[invalid]"
                if problem is None:
                    if raw.get("decision")=="REQUEST_EVIDENCE" and raw.keys()=={"decision","side"} and raw["side"] in offered:
                        label = raw["side"]
                        used_diagnostics.update(offered)  # one bounded diagnostic per decision
                        self.diagnostic(packet,label)
                        facts = evidence(packet,eligible)
                        self.feedback.append({"case_id":packet["case_id"],"request":label,"source":"MOCK" if self.inference.transport else "LLM_FIRST_PASS","status":"DIAGNOSTIC","digest":adapter.raw_digest})
                        continue
                    try:
                        decision = verify(raw,allowed,facts,revision=packet["revision"],scope=next(iter(facts.values())).scope)
                        selected = decision[-1] if decision.startswith("RELEASE_") else None
                    except Rejection as failure:
                        problem = failure
                self.feedback.append({"case_id":packet["case_id"],"request_index":index,"view_hash":digest(view),
                                      "revision":packet["revision"],"response_digest":adapter.raw_digest,
                                      "decision":proposed,"error":problem.code if problem else None})
                if problem is None:
                    source = "MOCK" if self.inference.transport else "LLM_CORRECTED" if attempts else "LLM_FIRST_PASS"
                    break
                if attempts>=self.corrections or not problem.repairable:
                    source = "ARBITRATION_FALLBACK" if self.safe_fallback else "STRICT_ABORT"
                    selected = best if self.safe_fallback else None
                    break
                attempts += 1
                feedback = problem.feedback(packet["revision"],self.corrections-attempts)
        record = {"case_id":packet["case_id"],"revision":packet["revision"],"packet":packet,
                  "selected_label":selected,"deterministic_label":best,"eligible":sorted(eligible),"source":source,
                  "error":problem.code if problem else None,"decision":proposed,"score":breakdown,
                  "facts":{k:asdict(f) for k,f in facts.items()},"diagnostic_calls":len(used_diagnostics) if self.inference and len(eligible)>1 else 0}
        self.history.append(record)
        return selected,record


class EvidenceRuntime(CoalitionRuntime):
    def __init__(self,*args,arbitrator=None,on_demand=False,**kwargs):
        super().__init__(*args,arbitrator=arbitrator or EvidenceArbitrator(),**kwargs)
        if isinstance(self.arbitrator,EvidenceArbitrator) and on_demand:
            self.arbitrator.diagnostic = self.request_evidence

    def fact(self,e,label,kinds):
        row = super().fact(e,label,kinds)
        programs = row["study_programs"]
        downstream = None
        if self.academic.sidecar and self.academic.sidecar.prerequisites:
            graph = self.academic.sidecar.prerequisites
            seen = {row["course"]}
            while expanded := {c for c,requires in graph.items() if seen.intersection(requires)}-seen:
                seen.update(expanded)
            downstream = len(seen)-1
        return {**row,"program_count":len(programs) if programs is not None else None,"downstream":downstream}

    def packet(self,episode,pair,kinds):
        from campusflow.coordination.dependencies import state_hash
        packet,eligible = super().packet(episode,pair,kinds)
        packet["board_hash"] = state_hash(self.gateway.board.assignments)
        statuses = {}
        if not eligible and not any(s["delegated_for"] for s in packet["sides"]):
            statuses["NO_AUTHORIZED_RELEASE"] = {"pair":pair,"policy":self.gateway.unlocks.policy_hash}
        scoped=[s for s in packet["sides"] if s["delegated_for"]]
        if (not eligible and self.bundle_cap==1 and scoped and all(
                s.get("simulation",{}).get("status")=="INFEASIBLE" for s in scoped)):
            statuses["NO_ADMISSIBLE_REPAIR_PROVEN"]={"scopes":[[s["event"]] for s in scoped],
                "scope_policy":"singletons only", "max_operations":self.config.solver_operations}
        if not eligible and any(s.get("simulation",{}).get("status")=="UNKNOWN" for s in packet["sides"]):
            statuses["SEARCH_UNKNOWN"] = {"solver_limit":self.config.solver_operations,"scope":pair}
        packet["verified_status"] = statuses
        packet["diagnostic_options"] = sorted(s["label"] for s in packet["sides"] if s["label"] in eligible
            and "simulation" not in s and self.simulations<self.max_simulations
            and len(self.gateway.solver_log)<self.config.solver_operations)
        return packet,eligible

    def dossier(self,episode,pair,kinds,reason,packet=None):
        if packet and reason in ("NO_AUTHORIZED_RELEASE","NO_NEW_ADMISSIBLE_REPAIR"):
            for candidate in ("NO_AUTHORIZED_RELEASE","NO_ADMISSIBLE_REPAIR_PROVEN","SEARCH_UNKNOWN"):
                if candidate in packet.get("verified_status",{}):
                    reason=candidate
                    break
        super().dossier(episode,pair,kinds,reason,packet)
        if self.dossiers and self.dossiers[-1]["episode"]==episode.key:
            dossier=self.dossiers[-1]
            dossier["verified_handoff"]={"revision":dossier["revision"],"reason":dossier["reason"],
                "failures":episode.failures,"distinct_failed_rounds":len(episode.signatures),
                "kind":"operational" if dossier["reason"] in OPERATIONAL|{"ARBITRATOR_INCONCLUSIVE"} else "policy_or_protocol"}

    def request_evidence(self,packet,label):
        g = self.gateway
        side = next(s for s in packet["sides"] if s["label"]==label)
        if (g.board.revision!=packet["revision"] or not side["delegated_for"] or self.simulations>=self.max_simulations
                or time.monotonic()>=self.deadline or "simulation" in side):
            return
        event=side["event"]
        self.simulations+=1
        result=g.search(g.rules.utility.owner[event],packet["case_id"]+"-diag-"+label,
                        Search(kind="REQUEST_LOCAL_OPTIONS",events=(event,)),simulation=True,simulate_scope=(event,))
        side["simulation"]=result
        side["simulated_moves"]=result.get("moves") if result.get("verified_candidate_hash") and not result.get("consent_blockers") else None
