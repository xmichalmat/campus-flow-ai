"""Isolated causal replay harness for Phase 6.6 strategic requests and solver-feedback ablations."""
from dataclasses import replace

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.planning import Board, fingerprint, measure
from campusflow.phase6_4.solver import Domains, Options, Terms, solve_scope

from .quality import ExtendedQualityProfile, Floor8FairBoard


def _eval_isolated(problem, pre_state, actor, scope, terms, agents, *, quality_profile=None, protected=(), options=Options(seconds=5, operations=12, seed=66), excluded=()):
    """Evaluate a single scope request on a completely fresh isolated Board without mutating any live state."""
    if quality_profile is not None:
        board = Floor8FairBoard(problem, pre_state, quality_profile, protected=protected)
    else:
        board = Board(problem, pre_state, protected=protected)
    scope = tuple(sorted(scope))
    owners = {problem.facts[e].course.owner_agent_id for e in scope}
    consents = {a: agents[a].scope_consent(scope, board) for a in owners}
    if actor not in owners or any(e not in consents[problem.facts[e].course.owner_agent_id] for e in scope):
        return {
            "scope": list(scope),
            "solver_status": None,
            "transaction": "SCOPE_DENIED",
            "committed": False,
            "missing_after": len(problem.facts) - len(pre_state),
            "potential_after": measure(problem, pre_state)["potential"] if quality_profile else None,
        }
    eff_terms = terms
    if quality_profile is not None and eff_terms.max_mandatory_moves is None:
        eff_terms = replace(eff_terms, max_mandatory_moves=0)
    fixed = tuple(a for a in pre_state if a.event_id not in scope)
    res = solve_scope(
        problem,
        scope,
        fixed,
        options=options,
        domains=Domains(problem, True),
        terms=eff_terms,
        reference=pre_state,
        excluded=excluded,
        quality_target=measure(problem, pre_state)["potential"] if quality_profile else None,
        pareto=bool(quality_profile and quality_profile.objective == "pareto"),
    )
    if not res.assignments:
        return {
            "scope": list(scope),
            "solver_status": res.status,
            "transaction": res.status,
            "committed": False,
            "missing_after": len(problem.facts) - len(pre_state),
            "potential_after": measure(problem, pre_state)["potential"] if quality_profile else None,
        }
    if quality_profile is None and len(res.assignments) <= len(pre_state):
        return {
            "scope": list(scope),
            "solver_status": res.status,
            "transaction": "NO_PROGRESS",
            "committed": False,
            "missing_after": len(problem.facts) - len(pre_state),
            "potential_after": None,
        }
    proposal = board.offer(actor, scope, res.assignments)
    old = {a.event_id: a for a in pre_state}
    changed = {a.event_id for a in proposal.assignments if old.get(a.event_id) != a}
    required = board.affected(changed) | owners
    approvals = {a: agents[a].approve(proposal, board) for a in required}
    tx_status = board.commit(proposal, approvals, scoped_consents=consents)
    check = validate_schedule(problem, board.state, partial=quality_profile is None)
    return {
        "scope": list(scope),
        "solver_status": res.status,
        "transaction": tx_status,
        "committed": tx_status == "COMMITTED",
        "valid_after": check.valid,
        "complete_after": check.complete,
        "changed_count": len(changed),
        "missing_before": len(problem.facts) - len(pre_state),
        "missing_after": len(problem.facts) - len(board.state),
        "potential_before": measure(problem, pre_state)["potential"] if quality_profile else None,
        "potential_after": measure(problem, board.state)["potential"] if quality_profile else None,
        "final_hash": fingerprint(board.state),
    }


def _classify_gain(actual: dict, control: dict, *, quality: bool) -> str:
    if actual["committed"] and not control["committed"]:
        return "CAUSAL_GAIN"
    if not actual["committed"] and control["committed"]:
        return "WORSE"
    if not actual["committed"] and not control["committed"]:
        return "EQUAL"
    if not quality:
        if actual["missing_after"] < control["missing_after"]:
            return "CAUSAL_GAIN"
        if actual["missing_after"] > control["missing_after"]:
            return "WORSE"
        return "EQUAL"
    ap, cp = actual.get("potential_after"), control.get("potential_after")
    if ap is None or cp is None:
        return "INCONCLUSIVE"
    if ap < cp:
        return "CAUSAL_GAIN"
    if ap > cp:
        return "WORSE"
    return "EQUAL"


def replay_operation_causally(
    problem,
    op: dict,
    agents: dict,
    *,
    quality_profile: ExtendedQualityProfile | None = None,
    protected=(),
    options: Options = Options(seconds=5, operations=12, seed=66),
) -> dict:
    """
    Causally replay a single recorded operation from its exact pre-state:
    - actual request
    - owner-only default scope
    - neutralization of each non-default term (one at a time)
    Never modifies any live board.
    """
    raw_pre = op.get("causal_pre_state")
    if raw_pre is None:
        return {"status": "SKIPPED_NO_PRE_STATE", "op_index": op.get("op_index")}
    pre_state = tuple(Assignment.model_validate(a) for a in raw_pre)
    actor = op["actor"]
    scope = tuple(sorted(op["scope"]))
    t = op.get("terms") or {}
    terms = Terms(
        avoid_slots=frozenset(tuple(x) for x in t.get("avoid_slots", [])),
        protect_events=frozenset(t.get("protect_events", [])),
        required_room=t.get("required_room"),
        max_mandatory_moves=t.get("max_mandatory_moves"),
        objective=t.get("objective", "FEASIBILITY" if quality_profile is None else "MIN_DISRUPTION"),
    )
    is_quality = quality_profile is not None
    actual = _eval_isolated(problem, pre_state, actor, scope, terms, agents, quality_profile=quality_profile, protected=protected, options=options)

    # Owner-only control: restrict scope to actor's owned events in scope (or unscheduled owned events)
    owned_in_scope = tuple(sorted(e for e in scope if problem.facts[e].course.owner_agent_id == actor))
    default_terms = Terms(objective="MIN_DISRUPTION" if is_quality else "FEASIBILITY", max_mandatory_moves=0 if is_quality else None)
    owner_only = _eval_isolated(
        problem,
        pre_state,
        actor,
        owned_in_scope,
        default_terms,
        agents,
        quality_profile=quality_profile,
        protected=protected,
        options=options,
    )

    ablations = {}
    neutral_ref = Terms(objective="MIN_DISRUPTION" if is_quality else "FEASIBILITY")
    for field_name in ("avoid_slots", "protect_events", "required_room", "max_mandatory_moves", "objective"):
        nv = getattr(neutral_ref, field_name)
        if getattr(terms, field_name) != nv:
            ablated_terms = replace(terms, **{field_name: nv})
            ablated_res = _eval_isolated(
                problem,
                pre_state,
                actor,
                scope,
                ablated_terms,
                agents,
                quality_profile=quality_profile,
                protected=protected,
                options=options,
            )
            ablations[field_name] = {
                "result": ablated_res,
                "verdict": _classify_gain(actual, ablated_res, quality=is_quality),
            }

    return {
        "op_index": op.get("op_index"),
        "actor": actor,
        "decision_source": op.get("decision_source"),
        "model_id": op.get("model_id"),
        "is_coalition": op.get("is_coalition"),
        "pre_state_hash": fingerprint(pre_state),
        "actual": actual,
        "owner_only_default": owner_only,
        "coalition_vs_owner_only_verdict": _classify_gain(actual, owner_only, quality=is_quality),
        "term_ablations": ablations,
    }
