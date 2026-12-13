"""P1-D: Model-authored strategy portfolios, deterministic operator compiler, isolated speculative evaluation, D67-portfolio, and causal replay."""
from dataclasses import dataclass, replace
import time

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.planning import Board, fingerprint, measure
from campusflow.phase6_4.solver import Domains, Options, Terms, solve_scope
from campusflow.phase6_6.quality import ExtendedQualityProfile, Floor8FairBoard

from .contract import R67StrategyBranch, R67StrategyPortfolio
from .graph import build_conflict_evidence_graph
from .memory import EpisodeRecord, EpisodicMemory


@dataclass(frozen=True)
class CompiledBranch:
    strategy_id: str
    operator: str
    seed_events: tuple[str, ...]
    compiled_scope: tuple[str, ...]
    compiler_added_events: tuple[str, ...]
    terms: Terms
    exclude_offers: tuple[str, ...]
    evidence_ids: tuple[str, ...]
    tradeoff: str
    attribution: str  # MODEL_AUTHORED_PORTFOLIO | MECHANICAL_COMPILER | DETERMINISTIC


def compile_strategy_branch(
    problem,
    board,
    actor: str,
    branch: R67StrategyBranch,
    evidence_graph: dict,
    *,
    max_scope: int = 12,
    max_owners: int = 3,
    max_extras: int = 8,
    base_attribution: str = "MODEL_AUTHORED_PORTFOLIO",
) -> CompiledBranch:
    """
    Deterministically compile a typed model-authored strategy branch into an explicit candidate scope.
    Never silently inserts missing focus events to rescue an invalid scope; strictly obeys scope/owner caps.
    Logs compiler_added_events separately for transparent attribution.
    """
    forbidden = set(problem.locks) | set(board.protected)
    seed_scope = tuple(sorted(e for e in branch.events if e not in forbidden))
    if not seed_scope or not any(problem.facts[e].course.owner_agent_id == actor for e in seed_scope):
        raise ValueError("Strategy branch must contain an owned event")

    scope_set = set(seed_scope)
    added = []
    # Ranked selectable neighbors from the current revision-bound evidence graph
    graph_peers = [
        n["event_id"]
        for n in sorted(evidence_graph.get("nodes", []), key=lambda x: (-x.get("blocker_score", 0), x["event_id"]))
        if n.get("selectable") and n["event_id"] not in scope_set and n["event_id"] not in forbidden
    ]

    def try_add(eid: str) -> bool:
        if eid in scope_set or eid in forbidden:
            return False
        if len(scope_set) >= max_scope or len(added) >= max_extras:
            return False
        owners = {problem.facts[x].course.owner_agent_id for x in scope_set | {eid}}
        if len(owners) > max_owners:
            return False
        scope_set.add(eid)
        added.append(eid)
        return True

    if branch.operator == "EXPAND_NEIGHBORHOOD":
        for peer in graph_peers[:2]:
            try_add(peer)
    elif branch.operator == "SWAP_BLOCK":
        # Ensure at least one peer is present for a 2-event swap if model passed seed only
        if len(scope_set) == 1 and graph_peers:
            try_add(graph_peers[0])
    elif branch.operator == "PROTECT_AND_REPAIR":
        # Expand around non-protected peers while keeping model-specified protect_events fixed
        for peer in graph_peers:
            if peer not in branch.terms.protect_events and try_add(peer):
                break
    elif branch.operator == "ALT_ROOM_WINDOW":
        # Keep model's scope & constraints (required_room/avoid_slots), optionally add top room collision peer if single-event
        room_peers = [
            ed["dst_event_id"]
            for ed in evidence_graph.get("edges", [])
            if ed["edge_type"] == "ROOM_SLOT_COLLISION" and ed["dst_event_id"] in graph_peers
        ]
        if len(scope_set) == 1 and room_peers:
            try_add(room_peers[0])
    # EXPLICIT_SCOPE: no compiler additions!

    attribution = base_attribution if not added else (
        "DETERMINISTIC" if base_attribution == "DETERMINISTIC" else "MECHANICAL_COMPILER"
    )
    return CompiledBranch(
        strategy_id=branch.strategy_id,
        operator=branch.operator,
        seed_events=seed_scope,
        compiled_scope=tuple(sorted(scope_set)),
        compiler_added_events=tuple(sorted(added)),
        terms=branch.terms,
        exclude_offers=branch.exclude_offers,
        evidence_ids=branch.evidence_ids,
        tradeoff=branch.tradeoff,
        attribution=attribution,
    )


def build_deterministic_portfolio(
    problem,
    board,
    actor: str,
    focus_owned: tuple[str, ...],
    evidence_graph: dict,
    *,
    mode: str = "feasibility",
    max_branches: int = 3,
    max_scope: int = 12,
    max_owners: int = 3,
) -> list[CompiledBranch]:
    """
    Matched D67-portfolio deterministic comparator using the EXACT same ConflictEvidenceGraph,
    same operators, same 3-branch candidate cap, and same scope/owner limits as S67-portfolio.
    """
    forbidden = set(problem.locks) | set(board.protected)
    focus = tuple(sorted(e for e in focus_owned if e not in forbidden))
    if not focus:
        return []
    objective = "FEASIBILITY" if mode == "feasibility" else "MIN_DISRUPTION"
    base_terms = Terms(objective=objective, max_mandatory_moves=0 if mode == "quality" else None)

    ranked_peers = [
        n["event_id"]
        for n in sorted(evidence_graph.get("nodes", []), key=lambda x: (-x.get("blocker_score", 0), x["event_id"]))
        if n.get("selectable") and n["event_id"] not in set(focus) and n["event_id"] not in forbidden
    ]

    candidate_scopes = []
    # Branch 1: focus + top-1 highest-ranked collision peer
    if ranked_peers:
        candidate_scopes.append(("S1", "EXPLICIT_SCOPE", tuple(sorted(set(focus) | {ranked_peers[0]})), "MIN_MOVES"))
    # Branch 2: focus + top-2 peers (multi-peer chain)
    if len(ranked_peers) >= 2:
        s2 = tuple(sorted(set(focus) | {ranked_peers[0], ranked_peers[1]}))
        if len(s2) <= max_scope and len({problem.facts[e].course.owner_agent_id for e in s2}) <= max_owners:
            candidate_scopes.append(("S2", "EXPAND_NEIGHBORHOOD", s2, "MAX_FEASIBILITY"))
    # Branch 3: focus + second peer alone (distractor-avoiding alternative!) or top-3 chain
    if len(ranked_peers) >= 2:
        s3_alt = tuple(sorted(set(focus) | {ranked_peers[1]}))
        if len(s3_alt) <= max_scope and len({problem.facts[e].course.owner_agent_id for e in s3_alt}) <= max_owners:
            candidate_scopes.append(("S3", "SWAP_BLOCK", s3_alt, "ALT_RESOURCE"))
    if not candidate_scopes:
        candidate_scopes.append(("S1", "EXPLICIT_SCOPE", focus, "MIN_MOVES"))

    out = []
    seen = set()
    for sid, op, scope, tr in candidate_scopes[:max_branches]:
        if scope in seen or len(scope) > max_scope:
            continue
        if len({problem.facts[e].course.owner_agent_id for e in scope}) > max_owners:
            continue
        seen.add(scope)
        out.append(
            CompiledBranch(
                strategy_id=sid,
                operator=op,
                seed_events=scope,
                compiled_scope=scope,
                compiler_added_events=(),
                terms=base_terms,
                exclude_offers=(),
                evidence_ids=(),
                tradeoff=tr,
                attribution="DETERMINISTIC",
            )
        )
    return out


def evaluate_branch_isolated(
    problem,
    base_state: tuple,
    base_revision: int,
    actor: str,
    branch: CompiledBranch,
    agents: dict,
    domains: Domains,
    *,
    quality_profile: ExtendedQualityProfile | None = None,
    protected=(),
    options: Options = Options(seconds=4.0, seed=67),
    deadline: float | None = None,
    excluded_assignments: tuple = (),
    cancelled=lambda: False,
) -> dict:
    """
    Speculatively evaluate one compiled strategy branch on an isolated Board/Floor8FairBoard clone.
    NEVER mutates live board or consumes live grants.
    """
    t0 = time.monotonic()
    iso_board = (
        Floor8FairBoard(problem, base_state, quality_profile, protected=protected)
        if quality_profile is not None
        else Board(problem, base_state, protected=protected)
    )
    iso_board.revision = base_revision  # Match revision for exact HostPolicy verification without mutating live board
    scope = branch.compiled_scope
    owners = {problem.facts[e].course.owner_agent_id for e in scope}
    consents = {a: agents[a].scope_consent(scope, iso_board) for a in owners}
    if actor not in owners or any(e not in consents[problem.facts[e].course.owner_agent_id] for e in scope):
        return {
            "strategy_id": branch.strategy_id,
            "operator": branch.operator,
            "attribution": branch.attribution,
            "scope": list(scope),
            "compiler_added_events": list(branch.compiler_added_events),
            "solver_status": None,
            "speculative_tx": "SCOPE_DENIED",
            "admissible": False,
            "native_calls": 0,
            "wall_s": time.monotonic() - t0,
            "missing_after": len(problem.facts) - len(base_state),
            "changed_count": 0,
            "potential_after": measure(problem, base_state)["potential"] if quality_profile else None,
            "assignments": None,
        }

    eff_terms = branch.terms
    if quality_profile is not None and eff_terms.max_mandatory_moves is None:
        eff_terms = replace(eff_terms, max_mandatory_moves=0)

    fixed = tuple(a for a in base_state if a.event_id not in scope)
    res = solve_scope(
        problem,
        scope,
        fixed,
        options=options,
        domains=domains,
        deadline=deadline,
        terms=eff_terms,
        reference=base_state,
        excluded=excluded_assignments,
        quality_target=measure(problem, base_state)["potential"] if quality_profile else None,
        pareto=bool(quality_profile and quality_profile.objective == "pareto"),
        cancelled=cancelled,
    )
    native = res.metrics.get("native_calls", 0)
    if not res.assignments:
        return {
            "strategy_id": branch.strategy_id,
            "operator": branch.operator,
            "attribution": branch.attribution,
            "scope": list(scope),
            "compiler_added_events": list(branch.compiler_added_events),
            "solver_status": res.status,
            "speculative_tx": res.status,
            "admissible": False,
            "native_calls": native,
            "wall_s": time.monotonic() - t0,
            "missing_after": len(problem.facts) - len(base_state),
            "changed_count": 0,
            "potential_after": measure(problem, base_state)["potential"] if quality_profile else None,
            "assignments": None,
        }

    if quality_profile is None and len(res.assignments) <= len(base_state):
        return {
            "strategy_id": branch.strategy_id,
            "operator": branch.operator,
            "attribution": branch.attribution,
            "scope": list(scope),
            "compiler_added_events": list(branch.compiler_added_events),
            "solver_status": res.status,
            "speculative_tx": "NO_PROGRESS",
            "admissible": False,
            "native_calls": native,
            "wall_s": time.monotonic() - t0,
            "missing_after": len(problem.facts) - len(base_state),
            "changed_count": 0,
            "potential_after": None,
            "assignments": None,
        }

    # Test approvals & commit on the ISOLATED clone only!
    proposal = iso_board.offer(actor, scope, res.assignments)
    old = {a.event_id: a for a in base_state}
    changed = {a.event_id for a in proposal.assignments if old.get(a.event_id) != a}
    required = iso_board.affected(changed) | owners
    approvals = {a: agents[a].approve(proposal, iso_board) for a in required}
    tx_status = iso_board.commit(proposal, approvals, scoped_consents=consents, cancelled=cancelled)
    admissible = tx_status == "COMMITTED"
    pot_before = measure(problem, base_state)["potential"] if quality_profile else None
    pot_after = measure(problem, iso_board.state)["potential"] if (quality_profile and admissible) else pot_before
    return {
        "strategy_id": branch.strategy_id,
        "operator": branch.operator,
        "attribution": branch.attribution,
        "scope": list(scope),
        "compiler_added_events": list(branch.compiler_added_events),
        "solver_status": res.status,
        "speculative_tx": "ADMISSIBLE_SPECULATIVE" if admissible else tx_status,
        "admissible": admissible,
        "native_calls": native,
        "wall_s": time.monotonic() - t0,
        "missing_before": len(problem.facts) - len(base_state),
        "missing_after": len(problem.facts) - len(iso_board.state),
        "changed_count": len(changed),
        "relocated_existing": len(changed & set(old)),
        "potential_before": list(pot_before) if pot_before else None,
        "potential_after": list(pot_after) if pot_after else None,
        "candidate_hash": fingerprint(iso_board.state) if admissible else None,
        "assignments": iso_board.state if admissible else None,
        "consents": consents,
        "owners": owners,
        "terms": eff_terms,
    }


def rank_speculative_candidates(candidates: list[dict], *, quality: bool) -> dict | None:
    """Deterministically rank verified admissible speculative candidates (never picks inadmissible)."""
    admissible = [c for c in candidates if c.get("admissible")]
    if not admissible:
        return None
    if quality:
        return min(
            admissible,
            key=lambda c: (
                tuple(c["potential_after"]),
                c["changed_count"],
                len(c["scope"]),
                c["strategy_id"],
            ),
        )
    return min(
        admissible,
        key=lambda c: (
            c["missing_after"],
            c["relocated_existing"],
            len(c["scope"]),
            c["strategy_id"],
        ),
    )


def causal_replay_portfolio(
    problem,
    pre_state: tuple,
    base_revision: int,
    actor: str,
    focus_owned: tuple[str, ...],
    model_branches: list[CompiledBranch],
    agents: dict,
    domains: Domains,
    *,
    quality_profile: ExtendedQualityProfile | None = None,
    protected=(),
    options: Options = Options(seconds=4.0, seed=67),
    max_scope: int = 12,
) -> dict:
    """
    Isolated causal replay from the exact same pre-state comparing:
    (a) Model-authored portfolio (up to 3 branches)
    (b) Matched D67-portfolio deterministic comparator (same graph, same 3-branch cap, same evaluator)
    (c) D67-single (top-1 deterministic blocker)
    (d) Owner-only default scope
    Never mutates live board or consumes grants.
    """
    mode = "quality" if quality_profile is not None else "feasibility"
    graph = build_conflict_evidence_graph(
        problem,
        Board(problem, pre_state, protected=protected) if quality_profile is None else Floor8FairBoard(problem, pre_state, quality_profile, protected=protected),
        actor,
        focus_owned,
        domains,
    )

    def eval_list(branches):
        evals = [
            evaluate_branch_isolated(
                problem,
                pre_state,
                base_revision,
                actor,
                b,
                agents,
                domains,
                quality_profile=quality_profile,
                protected=protected,
                options=options,
            )
            for b in branches
        ]
        winner = rank_speculative_candidates(evals, quality=quality_profile is not None)
        return {
            "branches_tested": len(evals),
            "admissible_count": sum(1 for e in evals if e["admissible"]),
            "native_calls": sum(e["native_calls"] for e in evals),
            "winner": {k: v for k, v in winner.items() if k not in ("assignments", "consents", "owners", "terms")} if winner else None,
        }

    model_res = eval_list(model_branches)
    d67_branches = build_deterministic_portfolio(
        problem,
        Board(problem, pre_state, protected=protected) if quality_profile is None else Floor8FairBoard(problem, pre_state, quality_profile, protected=protected),
        actor,
        focus_owned,
        graph,
        mode=mode,
        max_branches=3,
        max_scope=max_scope,
    )
    d67_port_res = eval_list(d67_branches)
    d67_single_res = eval_list(d67_branches[:1])
    owner_branch = CompiledBranch(
        strategy_id="O0",
        operator="EXPLICIT_SCOPE",
        seed_events=tuple(sorted(focus_owned)),
        compiled_scope=tuple(sorted(focus_owned)),
        compiler_added_events=(),
        terms=Terms(objective="MIN_DISRUPTION" if quality_profile else "FEASIBILITY", max_mandatory_moves=0 if quality_profile else None),
        exclude_offers=(),
        evidence_ids=(),
        tradeoff="MIN_MOVES",
        attribution="DETERMINISTIC",
    )
    owner_res = eval_list([owner_branch])

    def compare(a_win, b_win):
        if a_win and not b_win:
            return "CAUSAL_GAIN"
        if not a_win and b_win:
            return "WORSE"
        if not a_win and not b_win:
            return "EQUAL"
        if quality_profile is not None:
            ap, bp = tuple(a_win["potential_after"]), tuple(b_win["potential_after"])
            return "CAUSAL_GAIN" if ap < bp else ("WORSE" if ap > bp else "EQUAL")
        if a_win["missing_after"] < b_win["missing_after"]:
            return "CAUSAL_GAIN"
        if a_win["missing_after"] > b_win["missing_after"]:
            return "WORSE"
        if a_win["relocated_existing"] < b_win["relocated_existing"]:
            return "CAUSAL_GAIN"
        if a_win["relocated_existing"] > b_win["relocated_existing"]:
            return "WORSE"
        return "EQUAL"

    return {
        "pre_state_hash": fingerprint(pre_state),
        "actor": actor,
        "mode": mode,
        "model_portfolio": model_res,
        "d67_portfolio": d67_port_res,
        "d67_single": d67_single_res,
        "owner_only": owner_res,
        "verdict_vs_owner_only": compare(model_res["winner"], owner_res["winner"]),
        "verdict_vs_d67_single": compare(model_res["winner"], d67_single_res["winner"]),
        "verdict_vs_d67_portfolio": compare(model_res["winner"], d67_port_res["winner"]),
    }
