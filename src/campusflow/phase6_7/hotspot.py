"""P1-E: Quality Opportunity Index, exact scoped CP-SAT quality objective, LNS destroy/repair, and D67-Q / S67-Q / H67-Q."""
from collections import defaultdict
from dataclasses import asdict, dataclass
import time

from ortools.sat.python import cp_model

from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.planning import fingerprint, measure
from campusflow.phase6_4.solver import (
    BuildLimit,
    Domains,
    Options,
    Result,
    Terms,
    encode_attendance,
    enforce_quality,
)
from campusflow.phase6_5.planning import dependencies
from campusflow.phase6_6.quality import ExtendedQualityProfile, Floor8FairBoard, extended_summarize, floor8_pareto_profile

from .contract import R67_SYSTEM_PROMPTS, R67StrategyPortfolio, build_r67_context, decode_r67_response, schema_for_stage
from .graph import build_conflict_evidence_graph


def compute_quality_hotspots(problem, schedule, *, protected=(), exclude_mandatory: bool = True, max_hotspots: int = 12) -> list[dict]:
    """
    Compute per-event heuristic Quality Opportunity Index from exact chronological raw_gap, idle, travel,
    and teacher preference loss. Includes worst individual & small-group pressure, not just raw sums.
    Clearly labeled as heuristic marginal upper estimate (not global proof).
    """
    measured = measure(problem, schedule)
    by_event = {a.event_id: a for a in schedule}
    forbidden = set(problem.locks) | set(protected)
    if exclude_mandatory:
        forbidden |= {e for e, f in problem.facts.items() if f.priority == "P"}
    event_score = defaultdict(lambda: {"student_raw_gap_contrib": 0, "student_idle_contrib": 0, "worst_person_gap": 0, "pref_loss": 0, "affected_students": 0, "group_pressure": 0})

    # Attribute same-day consecutive gaps to the two participating events
    for signature, people in problem.signatures.items():
        day_events = defaultdict(list)
        for e in signature:
            if a := by_event.get(e):
                day_events[a.day].append(a)
        n_students = sum(1 for role, _ in people if role == "student")
        for items in day_events.values():
            items.sort(key=lambda a: problem.periods[a.period].start_minute)
            for x, y in zip(items, items[1:]):
                gap = max(0, problem.periods[y.period].start_minute - problem.periods[x.period].end_minute)
                if gap <= 0:
                    continue
                bx = problem.entities["rooms"][x.room_id].building_id
                by = problem.entities["rooms"][y.room_id].building_id
                travel = problem.travel[bx][by]
                idle = max(0, gap - travel)
                for ev_id in (x.event_id, y.event_id):
                    if ev_id in forbidden:
                        continue
                    rec = event_score[ev_id]
                    rec["student_raw_gap_contrib"] += gap * n_students
                    rec["student_idle_contrib"] += idle * n_students
                    rec["worst_person_gap"] = max(rec["worst_person_gap"], gap)
                    rec["affected_students"] += n_students

    for a in schedule:
        if a.event_id in forbidden:
            continue
        t = problem.entities["teachers"][problem.facts[a.event_id].course.teacher_id]
        if t.preferred_periods and a.period not in t.preferred_periods:
            event_score[a.event_id]["pref_loss"] += 1

    hotspots = []
    for eid, rec in event_score.items():
        # Combine sum of avoidable idle, worst-individual raw gap, and preference loss
        opportunity_score = rec["student_idle_contrib"] + 2 * rec["worst_person_gap"] + 25 * rec["pref_loss"]
        if opportunity_score <= 0:
            continue
        hotspots.append(
            {
                "event_id": eid,
                "owner_agent_id": problem.facts[eid].course.owner_agent_id,
                "opportunity_score_heuristic": opportunity_score,
                "student_idle_contrib": rec["student_idle_contrib"],
                "student_raw_gap_contrib": rec["student_raw_gap_contrib"],
                "worst_person_gap": rec["worst_person_gap"],
                "pref_loss": rec["pref_loss"],
                "estimate_kind": "HEURISTIC_MARGINAL_UPPER_ESTIMATE",
            }
        )
    hotspots.sort(key=lambda h: (-h["opportunity_score_heuristic"], -h["worst_person_gap"], h["event_id"]))
    return hotspots[:max_hotspots]


def solve_quality_scoped(
    problem,
    scope: tuple[str, ...],
    fixed: tuple,
    *,
    reference: tuple,
    quality_target: list[int],
    pareto: bool = True,
    options: Options = Options(seconds=4.0, seed=67),
    domains: Domains | None = None,
    deadline: float | None = None,
    terms: Terms = Terms(max_mandatory_moves=0, objective="MIN_DISRUPTION"),
    cancelled=lambda: False,
) -> Result:
    """
    Exact additive CP-SAT scoped quality solver that directly minimizes travel-adjusted student_idle
    (lexicographically weighted: student_idle > teacher_idle > travel > preference) subject to
    exact H01-H11, Pareto non-worsening, mandatory_moves=0, and bounded time/model caps!
    """
    started = time.monotonic()
    deadline = min(deadline, started + options.seconds) if deadline is not None else started + options.seconds
    stats = {"placements": 0, "variables": 0, "constraints": 0, "arcs": 0, "native_calls": 0, "signatures": 0}
    dom = domains or Domains(problem, options.indexed)
    scope = tuple(sorted(scope))
    fixed = tuple(fixed)
    old = {a.event_id: a for a in reference}
    locks = problem.locks
    model = None
    clocks = 0

    def guard(force=False):
        nonlocal clocks
        clocks += 1
        if not force and clocks % 128:
            return
        if cancelled():
            raise BuildLimit("CANCELLED")
        if time.monotonic() >= deadline:
            raise BuildLimit("WALL_LIMIT")
        if model and (len(model.proto.constraints) > options.max_constraints or len(model.proto.variables) > options.max_placements or stats["arcs"] > options.max_arcs):
            raise BuildLimit("MODEL_BUILD_LIMIT")

    try:
        guard(True)
        placements = {}
        for e in scope:
            avail = dom.get(e, guard)
            vals = tuple(
                a
                for a in avail
                if (e not in locks or a == locks[e])
                and (e not in terms.protect_events or a == old[e])
                and a.key not in terms.avoid_slots
                and (terms.required_room is None or a.room_id == terms.required_room)
            )
            if not vals:
                return Result("INFEASIBLE", metrics=stats)
            placements[e] = vals
            stats["placements"] += len(vals)
        model = cp_model.CpModel()
        choices = {e: tuple((a, model.new_bool_var("p")) for a in vals) for e, vals in placements.items()}
        for cs in choices.values():
            model.add_exactly_one(v for _, v in cs)
        by_event = choices | {a.event_id: ((a, 1),) for a in fixed}
        roombins = defaultdict(list)
        sectionbins = defaultdict(list)
        for e, cs in by_event.items():
            f = problem.facts[e]
            for a, v in cs:
                roombins[a.room_id, a.day, a.period].append(v)
                if f.course.distinct_days:
                    sectionbins[f.section.section_id, a.day].append(v)
        for bins in (roombins, sectionbins):
            for vals in bins.values():
                if len(vals) > 1:
                    model.add(sum(vals) <= 1)

        q_exprs = encode_attendance(problem, model, by_event, stats, guard, with_quality=True)
        enforce_quality(model, q_exprs, quality_target, pareto)
        if terms.max_mandatory_moves is not None:
            model.add(
                sum(v for e, cs in choices.items() if problem.facts[e].priority == "P" for a, v in cs if a != old[e])
                <= terms.max_mandatory_moves
            )
        # Directly optimize quality objective (student_idle primary, then teacher_idle, travel, teacher pref)!
        model.minimize(q_exprs[0] * 1000 + q_exprs[1] * 50 + q_exprs[2] * 20 + q_exprs[3] * 5)
        guard(True)
        solver = cp_model.CpSolver()
        solver.parameters.num_search_workers = 1
        solver.parameters.random_seed = options.seed
        solver.parameters.max_memory_in_mb = 1024
        solver.parameters.max_time_in_seconds = max(0.0001, deadline - time.monotonic())
        stats["native_calls"] = 1
        st = solver.solve(model)
        if cancelled():
            return Result("CANCELLED", metrics=stats)
        if st not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
            return Result("INFEASIBLE" if st == cp_model.INFEASIBLE else ("WALL_LIMIT" if time.monotonic() >= deadline else "UNKNOWN"), metrics=stats)
        sol = tuple(sorted((*fixed, *(a for cs in choices.values() for a, v in cs if solver.boolean_value(v))), key=lambda a: a.event_id))
        check = validate_schedule(problem, sol, partial=False)
        if not check.valid:
            return Result("INDEPENDENT_REJECTION", metrics=stats, check=check)
        stats["wall_s"] = time.monotonic() - started
        return Result("OPTIMAL" if st == cp_model.OPTIMAL else "FEASIBLE", sol, stats, check)
    except BuildLimit as exc:
        return Result(str(exc), metrics=stats)


def build_hotspot_neighborhoods(problem, board, hotspots: list[dict], indexes, *, exclude_mandatory: bool = True, max_scope: int = 6, max_owners: int = 3) -> list[tuple[str, str, tuple[str, ...]]]:
    """
    Generate deterministic hotspot-directed neighborhoods (single, 2-event swap, 3-event cycle, and LNS cluster)
    for D67-Q and H67-Q using ONLY movable events (never locks, protected reservations, or immovable P events).
    """
    people, rooms, _ = indexes
    forbidden = set(problem.locks) | set(board.protected)
    if exclude_mandatory:
        forbidden |= {e for e, f in problem.facts.items() if f.priority == "P"}
    candidates = []
    seen = set()

    for h in hotspots:
        e = h["event_id"]
        if e in forbidden:
            continue
        actor = problem.facts[e].course.owner_agent_id
        # 1. Single-event local improvement
        if (e,) not in seen:
            seen.add((e,))
            candidates.append(("HOTSPOT_SINGLE", actor, (e,)))
        # Neighbor pool: shared participants or allowed rooms
        nearby = (people[e] | set().union(*(rooms[r] for r in problem.facts[e].section.allowed_room_ids))) - forbidden - {e}
        # Rank neighbors: prioritize same-room or shared-participant movable events
        ranked = sorted(nearby, key=lambda x: (x not in people[e], x))
        # 2. 2-event swaps
        for p1 in ranked[:3]:
            sc = tuple(sorted((e, p1)))
            if sc not in seen and len({problem.facts[x].course.owner_agent_id for x in sc}) <= max_owners:
                seen.add(sc)
                candidates.append(("HOTSPOT_SWAP_2", actor, sc))
        # 3. 3-event cycle / bounded LNS destroy-repair (up to 3-4 movable events!)
        if len(ranked) >= 2:
            sc3 = tuple(sorted((e, ranked[0], ranked[1])))
            if sc3 not in seen and len(sc3) <= max_scope and len({problem.facts[x].course.owner_agent_id for x in sc3}) <= max_owners:
                seen.add(sc3)
                candidates.append(("HOTSPOT_CYCLE_3", actor, sc3))
        if len(ranked) >= 3:
            lns = [e]
            for cand in ranked:
                if len(lns) >= min(4, max_scope):
                    break
                owners = {problem.facts[x].course.owner_agent_id for x in lns + [cand]}
                if len(owners) <= max_owners:
                    lns.append(cand)
            sc_lns = tuple(sorted(lns))
            if len(sc_lns) >= 3 and sc_lns not in seen:
                seen.add(sc_lns)
                candidates.append(("HOTSPOT_LNS", actor, sc_lns))
    return candidates


def run_hotspot_quality(
    problem,
    initial,
    *,
    agents: dict,
    mode: str = "D67_Q",  # D67_Q | S67_Q | H67_Q
    profile: ExtendedQualityProfile | None = None,
    options: Options = Options(seconds=60.0, operations=32, seed=67),
    scoped_seconds: float = 4.0,
    max_scope: int = 6,
    max_owners: int = 3,
    max_inference_calls: int = 12,
    router=None,
    actor_models: dict | None = None,
    protected=(),
    allow_external_synthetic: bool = False,
    cancelled=lambda: False,
) -> Result:
    """
    Execute hotspot-directed quality optimization (D67-Q deterministic, S67-Q LLM-selected, H67-Q hybrid)
    under exact Floor8FairBoard invariants with full quality-vs-time trajectory logging.
    """
    started = time.monotonic()
    deadline = started + options.seconds
    if not validate_schedule(problem, initial).valid:
        return Result("NO_VALID_START")
    eff_prof = profile or floor8_pareto_profile()
    board = Floor8FairBoard(problem, initial, eff_prof, protected=protected)
    domains = Domains(problem, options.indexed)
    indexes = dependencies(problem)

    init_meas = measure(problem, initial)
    trajectory = [{"op": 0, "wall_s": 0.0, "native_calls": 0, "potential": list(init_meas["potential"]), "source": "START"}]
    operations = []
    seen_scopes = set()
    native_calls = 0
    inference_calls = 0
    solver_only_s = 0.0
    inference_wall_s = 0.0
    triggers = []
    operator_gains = defaultdict(int)
    status = "LOCAL_STAGNATION"

    def try_scope(actor: str, scope: tuple[str, ...], *, op_name: str, source: str, terms: Terms = Terms(max_mandatory_moves=0)):
        nonlocal native_calls, solver_only_s
        scope = tuple(sorted(scope))
        key = (board.revision, fingerprint(board.state), scope)
        if key in seen_scopes:
            return "DUPLICATE_REQUEST"
        seen_scopes.add(key)
        owners = {problem.facts[e].course.owner_agent_id for e in scope}
        consents = {a: agents[a].scope_consent(scope, board) for a in owners}
        op_row = {
            "op_index": len(operations),
            "operator": op_name,
            "decision_source": source,
            "actor": actor,
            "scope": list(scope),
            "scope_size": len(scope),
            "base_revision": board.revision,
            "native_calls": 0,
            "transaction": None,
        }
        operations.append(op_row)
        if actor not in owners or any(e not in consents[problem.facts[e].course.owner_agent_id] for e in scope):
            op_row["transaction"] = "SCOPE_DENIED"
            return "SCOPE_DENIED"
        base = board.state
        pot_before = measure(problem, base)["potential"]
        t0 = time.monotonic()
        sres = solve_quality_scoped(
            problem,
            scope,
            tuple(a for a in base if a.event_id not in scope),
            reference=base,
            quality_target=pot_before,
            pareto=(eff_prof.objective == "pareto"),
            options=options,
            domains=domains,
            deadline=min(deadline, time.monotonic() + scoped_seconds),
            terms=terms,
            cancelled=cancelled,
        )
        solver_only_s += time.monotonic() - t0
        native_calls += sres.metrics.get("native_calls", 0)
        op_row["native_calls"] = sres.metrics.get("native_calls", 0)
        op_row["solver_status"] = sres.status
        if not sres.assignments:
            op_row["transaction"] = sres.status
            return sres.status
        proposal = board.offer(actor, scope, sres.assignments)
        old = {a.event_id: a for a in base}
        changed = {a.event_id for a in proposal.assignments if old.get(a.event_id) != a}
        required = board.affected(changed) | owners
        approvals = {a: agents[a].approve(proposal, board) for a in required}
        tx = board.commit(proposal, approvals, scoped_consents=consents, cancelled=lambda: cancelled() or time.monotonic() >= deadline)
        op_row["transaction"] = tx
        if tx == "COMMITTED":
            pot_after = measure(problem, board.state)["potential"]
            operator_gains[op_name] += max(0, pot_before[0] - pot_after[0])
            trajectory.append(
                {
                    "op": len(operations),
                    "wall_s": round(time.monotonic() - started, 4),
                    "native_calls": native_calls,
                    "potential": list(pot_after),
                    "source": source,
                    "operator": op_name,
                }
            )
        return tx

    def invoke_llm_hotspot(hotspots_now: list[dict], *, trigger_reason: str | None = None):
        nonlocal inference_calls, inference_wall_s
        if router is None or not actor_models or inference_calls >= max_inference_calls:
            return False
        top = hotspots_now[0]
        actor = top["owner_agent_id"]
        model_spec = actor_models.get(actor) or next(iter(actor_models.values()))
        focus = tuple(h["event_id"] for h in hotspots_now if h["owner_agent_id"] == actor)[:2]
        if not focus:
            return False
        graph = build_conflict_evidence_graph(problem, board, actor, focus, domains, indexes=indexes, max_nodes=14, max_depth=1)
        ctx = build_r67_context(
            problem,
            board,
            actor,
            domains,
            stage="PORTFOLIO_DECISION",
            focus_owned=focus,
            mode="quality",
            evidence_graph=graph,
            hotspots=hotspots_now,
            budgets={"ops_left": max(0, options.operations - len(operations)), "inference_left": max(0, max_inference_calls - inference_calls)},
            max_scope=max_scope,
            max_strategies=3,
            invocation_seq=inference_calls + 1,
        )
        inference_calls += 1
        t0 = time.monotonic()
        resp = router.call(
            model_spec=model_spec,
            actor=actor,
            stage="PORTFOLIO_DECISION",
            system_prompt=R67_SYSTEM_PROMPTS["PORTFOLIO_DECISION"],
            observation=ctx.observation,
            schema=schema_for_stage(ctx, stage="PORTFOLIO_DECISION"),
            deadline=min(deadline, time.monotonic() + 45.0),
            data_kind=problem.snapshot.manifest.data_kind,
            allow_external_synthetic=allow_external_synthetic,
            revision=ctx.revision,
            state_hash=ctx.state_hash,
            trigger_reason=trigger_reason,
        )
        inference_wall_s += time.monotonic() - t0
        if resp.error_category:
            return False
        try:
            portfolio = decode_r67_response(resp.final_text or "", ctx)
        except Exception:
            return False
        if not isinstance(portfolio, R67StrategyPortfolio):
            return False
        improved = False
        src = "MOCK" if model_spec.provider == "mock" else ("HYBRID_TRIGGERED_LLM" if trigger_reason else "MODEL_AUTHORED_PORTFOLIO")
        for br in portfolio.strategies:
            if len(operations) >= options.operations or time.monotonic() >= deadline:
                break
            tx = try_scope(actor, br.events, op_name=br.operator, source=src, terms=br.terms)
            if tx == "COMMITTED":
                improved = True
                break
        return improved

    # Main optimization loop (bounded by options.operations and deadline)
    rounds = 0
    while len(operations) < options.operations and time.monotonic() < deadline and not cancelled():
        rounds += 1
        hotspots = compute_quality_hotspots(problem, board.state, protected=protected, exclude_mandatory=(eff_prof.mandatory == 0), max_hotspots=10)
        if not hotspots:
            status = "NO_HOTSPOTS_REMAINING"
            break

        if mode == "S67_Q":
            if inference_calls >= max_inference_calls:
                status = "INFERENCE_LIMIT"
                break
            gained = invoke_llm_hotspot(hotspots)
            if not gained and rounds >= 3:
                status = "LOCAL_STAGNATION"
                break
        else:
            # D67_Q or H67_Q: try deterministic hotspot-ranked neighborhoods first
            neighborhoods = build_hotspot_neighborhoods(problem, board, hotspots, indexes, exclude_mandatory=(eff_prof.mandatory == 0), max_scope=max_scope, max_owners=max_owners)
            any_committed = False
            no_gain_streak = 0
            for op_name, actor, sc in neighborhoods:
                if len(operations) >= options.operations or time.monotonic() >= deadline or cancelled():
                    status = "CANCELLED" if cancelled() else ("WALL_LIMIT" if time.monotonic() >= deadline else "OPERATION_LIMIT")
                    break
                tx = try_scope(actor, sc, op_name=op_name, source="DETERMINISTIC")
                if tx == "COMMITTED":
                    any_committed = True
                    no_gain_streak = 0
                    break  # Recompute hotspots after every real improvement!
                if tx != "DUPLICATE_REQUEST":
                    no_gain_streak += 1
                if mode == "H67_Q" and no_gain_streak >= 3 and inference_calls < max_inference_calls:
                    trig = "H67_QUALITY_HOTSPOT_STAGNATION"
                    triggers.append({"revision": board.revision, "trigger": trig, "no_gain_streak": no_gain_streak, "top_hotspot_score": hotspots[0]["opportunity_score_heuristic"]})
                    if invoke_llm_hotspot(hotspots, trigger_reason=trig):
                        any_committed = True
                        no_gain_streak = 0
                        break
            if status in ("CANCELLED", "WALL_LIMIT", "OPERATION_LIMIT"):
                break
            if not any_committed:
                status = "LOCAL_STAGNATION"
                break

    if len(operations) >= options.operations:
        status = "OPERATION_LIMIT"
    elif time.monotonic() >= deadline:
        status = "WALL_LIMIT"

    final = validate_schedule(problem, board.state)
    before_q = extended_summarize(problem, initial)
    after_q = extended_summarize(problem, board.state, init_meas) if final.valid else None
    metrics = {
        "quality_mode": mode,
        "operations": operations,
        "logical_requests": len(operations),
        "native_calls": native_calls,
        "inference_calls": inference_calls,
        "revisions": board.history,
        "wall_s": time.monotonic() - started,
        "solver_only_s": solver_only_s,
        "inference_wall_s": inference_wall_s,
        "trajectory": trajectory,
        "operator_gains": dict(operator_gains),
        "triggers": triggers,
        "hybrid_triggered": bool(triggers),
        "quality_before": before_q,
        "quality_after": after_q,
        "effective_policy": asdict(board.quality) | {
            "effective_distinct": board.quality.distinct,
            "budget": eff_prof.budget,
            "objective": eff_prof.objective,
            "travel_harm": eff_prof.travel_harm,
        },
    }
    return Result(status, board.state, metrics, final)
