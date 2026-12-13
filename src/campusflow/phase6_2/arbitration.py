"""Anonymous contextual arbitration with verified reasons and attributed retries."""

import time

from campusflow.phase5.proof import digest
from campusflow.phase6_1.arbitration import ArbitrationRuntime, PRIORITY

from .academic import AcademicContext, fact_ledger
from .contract import Rejection, ref_enum, sequence, shape
from .runtime import ReliableRuntime, measured_request, visible_response

SYSTEM = (
    "Choose a permitted anonymous release or ESCALATE. Use only ledger IDs. "
    "A supporting fact must list your decision under supports; an opposing fact must list it under opposes. "
    "Include one supporting fact for the chosen side. If ledger has a directional comparison for that side, "
    "cite it when helpful. Consider previous concessions and relocation evidence. Eligibility is fixed. Return only JSON."
)


def model_packet(packet, eligible):
    allowed = [f"RELEASE_{s}" for s in sorted(eligible)] + ["ESCALATE"]
    excluded = {"event", "course", "section", "fact_id", "simulation_id", "assignment", "verified_argument",
                "simulation", "source", "consent_ceiling", "delegated_for"}
    sides = [{k: v for k, v in side.items() if k not in excluded} for side in packet["sides"]]
    return {"version": "campusflow-arbitration/6.2", "revision": packet["revision"],
            "sides": sides, "allowed": allowed, "facts": packet["fact_ledger"],
            "overlap": packet.get("program_overlap"), "prior_attempts": packet["prior_attempts"]}


def decision_schema(ledger, allowed):
    variants = []
    for decision in allowed:
        support = [k for k, f in ledger.items() if decision in f["supports"]]
        oppose = [k for k, f in ledger.items() if decision in f["opposes"]]
        variants.append(shape(
            {"decision": ref_enum([decision]), "supporting_fact_ids": sequence(support, 1, 6),
             "opposing_fact_ids": sequence(oppose, 0, 6)}, {"decision", "supporting_fact_ids"}))
    return {"oneOf": variants}


def verify_decision(raw, packet, allowed):
    decision = raw.get("decision")
    if decision not in allowed:
        raise Rejection("INELIGIBLE_RELEASE", "decision", "Choose a release permitted by the delegation gateway.",
                        valid_refs=tuple(allowed))
    if raw.keys() - {"decision", "supporting_fact_ids", "opposing_fact_ids"}:
        raise Rejection("UNKNOWN_FIELD", "$", "Use ledger IDs in the declared evidence fields.")
    ledger = packet["fact_ledger"]
    for field, relationship, minimum in (("supporting_fact_ids", "supports", 1), ("opposing_fact_ids", "opposes", 0)):
        values = raw.get(field, [])
        valid = tuple(k for k, f in ledger.items() if decision in f[relationship] and f["revision"] == packet["revision"])
        if (not isinstance(values, list) or not minimum <= len(values) <= 6 or
                any(not isinstance(x, str) or x not in valid for x in values) or len(set(values)) != len(values)):
            raise Rejection("UNVERIFIED_FACT_REFERENCE", field, "Cite current facts with the declared direction.",
                            valid_refs=valid)
    support = raw["supporting_fact_ids"]
    side = decision.removeprefix("RELEASE_")
    if decision.startswith("RELEASE_") and not any(ledger[k]["subject"] == side for k in support):
        raise Rejection("MISSING_SELECTED_SIDE_EVIDENCE", "supporting_fact_ids", "Cite evidence specific to the selected side.",
                        valid_refs=tuple(k for k, f in ledger.items() if f["subject"] == side and decision in f["supports"]))
    cited = [{"role": role, "id": k, **ledger[k]}
             for role, field in (("supporting", "supporting_fact_ids"), ("opposing", "opposing_fact_ids"))
             for k in raw.get(field, [])]
    return decision, cited


class ContextualArbitrator:
    def __init__(self, inference=None, *, corrections=2, safe_fallback=False, first_eligible=False):
        if corrections not in (0, 1, 2):
            raise ValueError("invalid correction budget")
        self.inference = inference
        self.corrections = corrections
        self.safe_fallback = safe_fallback
        self.first_eligible = first_eligible
        self.history = []
        self.feedback = []

    def preference(self, packet, eligible):
        ranked = [s for s in packet["sides"] if s["label"] in eligible]
        if not ranked:
            return None

        def key(side):
            priority = -PRIORITY[side["priority"]]
            if self.first_eligible:
                return priority, side["event"]
            sim = side.get("simulation", {})
            return (priority, tuple(sim.get("moves", (0, 0, 0))), sim.get("total_concessions", 0),
                    side["prior_relocations"], side["prior_normalized_concession"],
                    -side["compatible_placements"], side["event"])

        return min(ranked, key=key)["label"]

    def decide(self, packet, eligible, deadline):
        best = self.preference(packet, eligible)
        selected = best
        proposed = None
        cited = []
        error = None
        source = "ARBITRATION_POLICY"
        if self.inference and len(eligible) > 1:
            view = model_packet(packet, eligible)
            grammar = decision_schema(packet["fact_ledger"], view["allowed"])
            feedback = None
            previous = set()
            for attempt in range(self.corrections + 1):
                payload = {**view, **({"tool_feedback": feedback} if feedback else {})}
                proposed, error, adapter = measured_request(
                    self.inference, "ARBITRATOR", f'{packet["case_id"]}.{attempt}', payload,
                    deadline, "arbitration", grammar, SYSTEM)
                if error is None:
                    try:
                        decision, cited = verify_decision(proposed, packet, view["allowed"])
                    except Rejection as failure:
                        error = failure
                if error is None:
                    selected = decision.removeprefix("RELEASE_") if decision.startswith("RELEASE_") else None
                    source = "MOCK" if self.inference.transport else "LLM_CORRECTED" if attempt else "LLM_FIRST_PASS"
                sanitized = visible_response(proposed, grammar)
                key = digest(proposed) if proposed is not None else adapter.raw_digest
                feedback = None if error is None else {
                    **error.feedback(packet["revision"], self.corrections-attempt), "prior_response": sanitized}
                self.feedback.append({"case_id": packet["case_id"], "attempt": attempt, "observation_hash": digest(view),
                                      "revision": packet["revision"], "error": feedback, "selected": sanitized,
                                      "response_sha256": adapter.raw_digest, "accepted": error is None})
                if error is None or not error.repairable or key and key in previous:
                    break
                if key:
                    previous.add(key)
            if error is not None:
                source = "ARBITRATION_FALLBACK" if self.safe_fallback else "STRICT_ABORT"
                selected = best if self.safe_fallback else None
        result = {"case_id": packet["case_id"], "revision": packet["revision"], "source": source,
                  "eligible": sorted(eligible), "deterministic_label": best, "selected_label": selected,
                  "model_decision": visible_response(proposed, {}) if proposed is not None else None,
                  "error": error.code if error else None, "verified_citations": cited, "packet": packet}
        self.history.append(result)
        return selected, result


class ContextualRuntime(ArbitrationRuntime, ReliableRuntime):
    def __init__(self, case, config, deadline, *, sidecar=None, arbitrator=None, **kwargs):
        self.academic = AcademicContext(case.campus, sidecar, case.campus_sha)
        super().__init__(case, config, deadline, arbitrator=arbitrator or ContextualArbitrator(), **kwargs)

    def fact(self, e, label, kinds):
        result = super().fact(e, label, kinds)
        g = self.gateway
        course = g.campus.course(e)
        owner = course.owner_agent_id
        prior = sum(t["costs"].get(owner, 0) for t in g.commits)
        domain = g.cache.get(g.campus, e, g.graph.version)
        result.update(self.academic.course(course.course_id), direct_teachers=len({course.teacher_id} & g.campus.teachers.keys()),
                      compatible_slots=len({(p.day, p.period) for p in domain}),
                      compatible_rooms=len({p.room_id for p in domain}),
                      prior_normalized_concession=prior/max(1, g.rules.ceilings[owner]),
                      owner_statement={"value": None, "reason": "No authenticated owner statement supplied."})
        return result

    def packet(self, episode, pair, kinds):
        packet, eligible = super().packet(episode, pair, kinds)
        for side in packet["sides"]:
            sim = side.get("simulation", {})
            side["simulated_moves"] = sim.get("moves") if sim.get("verified_candidate_hash") and not sim.get("consent_blockers") else None
        packet["fact_ledger"] = fact_ledger(packet["sides"], eligible, packet["revision"])
        if len(pair) == 2:
            packet["program_overlap"] = self.academic.overlap(*(self.gateway.campus.course(e).course_id for e in pair))
        return packet, eligible
