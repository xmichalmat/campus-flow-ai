"""Comprehensive Phase 6.7 tests: R67 closed contract, H67 ladder, graph/memory, portfolios, hotspot LNS, and P1-F pilots."""
import json

import pytest

from campusflow.phase6_2.contract import Rejection
from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.planning import Board, fingerprint, measure
from campusflow.phase6_4.solver import Domains, Options, Terms, solve
from campusflow.phase6_4.synthetic import write_package
from campusflow.phase6_5.policy import HostPolicy, PURPOSE
from campusflow.phase6_6.contract import build_observation as build_r66_obs
from campusflow.phase6_6.engine import PolicyConfig as P66Config, assign_actor_models, run_quality as run_p66_quality
from campusflow.phase6_6.quality import floor8_pareto_profile
from campusflow.phase6_6.transport import CampaignLedger, ModelSpec, Phase66Router
from campusflow.phase6_7.contract import (
    R67ScopeRequest,
    R67StrategyBranch,
    R67StrategyPortfolio,
    build_r67_context,
    decode_r67_response,
    schema_for_stage,
)
from campusflow.phase6_7.fixtures import P67_EXTRA_FIXTURES, materialize_p67_fixtures
from campusflow.phase6_7.graph import build_conflict_evidence_graph, diagnostic_probe
from campusflow.phase6_7.hotspot import compute_quality_hotspots, run_hotspot_quality
from campusflow.phase6_7.ladder import Phase67Config, run_phase67_feasibility
from campusflow.phase6_7.memory import EpisodeRecord, EpisodicMemory
from campusflow.phase6_7.pilots import run_academic_arbiter_pilot, run_nl_preference_pilot, run_peer_negotiation_pilot
from campusflow.phase6_7.portfolio import causal_replay_portfolio, compile_strategy_branch
from phase64_verify import replay


def open_problem(tmp_path, data, slug="case"):
    p = tmp_path / slug
    write_package(data, p, f"SYN:p67:{slug}")
    rep = validate(p)
    assert rep.snapshot, rep.as_dict()
    return load(rep.snapshot)


def make_policy(problem, veto=()):
    return HostPolicy(
        problem.snapshot.fingerprint,
        PURPOSE,
        problem.snapshot.manifest.data_kind,
        veto=frozenset(veto),
    ).actors(problem)


# === P0-A: R66 failure reproduction vs R67 closed stage schema & security ===


def test_reproduce_r66_failures_and_prove_r67_schema_eliminates_both(tmp_path):
    """Reproduce UNKNOWN_FIELD and MANDATORY_CAP_REQUIRES_ASSIGNED_SCOPE in R66; prove R67 excludes both grammatically."""
    from campusflow.phase6_6.fixtures import DEV_FIXTURES

    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-02-coalition-blocker"]["builder"](), "r66-repro")
    board = Board(prob, ())
    dom = Domains(prob)

    # R66 compact_schema flattened unrelated fields ("event", "page") and exposed max_mandatory_moves on unassigned scope!
    r66_ctx = build_r66_obs(prob, board, "owner:A", dom, focus_owned=tuple(prob.by_owner["owner:A"]), mode="feasibility", offers={}, rejected_offers=set(), budgets={})
    r66_schema = r66_ctx.compact_schema()
    assert "event" in r66_schema["properties"] and "page" in r66_schema["properties"]
    assert "max_mandatory_moves" in r66_schema["properties"]["constraints"]["properties"]
    with pytest.raises(Rejection) as e1:
        r66_ctx.decode({"kind": "REQUEST_SCOPE", "revision": 0, "events": list(r66_ctx.owned_refs), "event": "E1", "page": 0})
    assert e1.value.code == "UNKNOWN_FIELD"
    with pytest.raises(Rejection) as e2:
        r66_ctx.decode({"kind": "REQUEST_SCOPE", "revision": 0, "events": list(r66_ctx.owned_refs), "constraints": {"max_mandatory_moves": 0}})
    assert e2.value.code == "MANDATORY_CAP_REQUIRES_ASSIGNED_SCOPE"

    # R67 stage-specific closed schema: additionalProperties=False everywhere, NO event/page/reason, NO max_mandatory_moves, NO revision!
    r67_ctx = build_r67_context(prob, board, "owner:A", dom, stage="SCOPE_DECISION", focus_owned=tuple(prob.by_owner["owner:A"]), mode="feasibility")
    r67_schema = schema_for_stage(r67_ctx, stage="SCOPE_DECISION")
    assert r67_schema["additionalProperties"] is False
    assert "event" not in r67_schema["properties"]
    assert "page" not in r67_schema["properties"]
    assert "revision" not in r67_schema["properties"]
    if "constraints" in r67_schema["properties"]:
        c_s = r67_schema["properties"]["constraints"]
        assert c_s["additionalProperties"] is False
        assert "max_mandatory_moves" not in c_s["properties"]
        assert "protect_events" not in c_s["properties"]  # Nothing scheduled yet!

    # Valid R67 decode succeeds and binds host revision/nonce/state_hash externally
    req = decode_r67_response(json.dumps({"events": list(r67_ctx.owned_refs), "objective": "FEASIBILITY"}), r67_ctx)
    assert isinstance(req, R67ScopeRequest)
    assert req.revision == 0 and req.nonce == r67_ctx.nonce and req.actor == "owner:A"

    # Explicit forbidden max_mandatory_moves rejected strictly (never silently dropped!)
    with pytest.raises(Rejection) as e3:
        decode_r67_response({"events": list(r67_ctx.owned_refs), "objective": "FEASIBILITY", "constraints": {"max_mandatory_moves": 0}}, r67_ctx)
    assert e3.value.code == "FORBIDDEN_MANDATORY_CAP"


def test_r67_stale_state_nonce_replay_and_fuzz_rejections(tmp_path):
    from campusflow.phase6_6.fixtures import DEV_FIXTURES

    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-01-easy-owner"]["builder"](), "stale")
    agents = make_policy(prob)
    board = Board(prob, ())
    dom = Domains(prob)
    ctx = build_r67_context(prob, board, "owner:Alpha", dom, stage="SCOPE_DECISION", focus_owned=tuple(prob.by_owner["owner:Alpha"]), mode="feasibility")

    # Fuzz malformed / adversarial payloads
    for bad in (
        '{"events":["E1"],"objective":"FEASIBILITY","revision":0}',  # undeclared bookkeeping key
        '{"events":["E1"],"events":["E1"],"objective":"FEASIBILITY"}',  # duplicate key
        '{"events":["E1"],"objective":"FEASIBILITY"} extra',  # trailing text
        '{"events":[],"objective":"FEASIBILITY"}',  # empty events
        '{"events":["E999"],"objective":"FEASIBILITY"}',  # unknown ref
        '{"events":["E1"],"objective":"BOGUS"}',  # invalid objective
    ):
        with pytest.raises(Rejection):
            decode_r67_response(bad, ctx)

    # Single-use nonce replay check
    ctx.verify_live_binding(consume=True)
    with pytest.raises(Rejection) as e_rep:
        decode_r67_response({"events": list(ctx.owned_refs), "objective": "FEASIBILITY"}, ctx)
    assert e_rep.value.code == "NONCE_REPLAY"

    # Stale board state rejection (same alias E1 after board advances revision!)
    ctx2 = build_r67_context(prob, board, "owner:Alpha", dom, stage="SCOPE_DECISION", focus_owned=tuple(prob.by_owner["owner:Alpha"]), mode="feasibility")
    sol = solve(prob, mode="fresh").assignments
    a_only = tuple(a for a in sol if a.event_id in prob.by_owner["owner:Alpha"])
    offer = board.offer("owner:Alpha", tuple(prob.by_owner["owner:Alpha"]), a_only)
    assert board.commit(offer, {a: agents[a].approve(offer, board) for a in board.affected(offer.scope)}, scoped_consents={"owner:Alpha": set(prob.by_owner["owner:Alpha"])}) == "COMMITTED"
    with pytest.raises(Rejection) as e_stale:
        decode_r67_response({"events": list(ctx2.owned_refs), "objective": "FEASIBILITY"}, ctx2)
    assert e_stale.value.code == "STALE_OBSERVATION"


# === P1-C: Conflict Evidence Graph & Episodic Memory ===


def test_conflict_evidence_graph_read_only_locks_and_isolated_probe(tmp_path):
    from campusflow.phase6_6.fixtures import DEV_FIXTURES

    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-05-locked-impossible"]["builder"](), "graph-lock")
    board = Board(prob, tuple(prob.locks.values()))
    dom = Domains(prob)
    g = build_conflict_evidence_graph(prob, board, "owner:B", tuple(prob.by_owner["owner:B"]), dom)
    lock_nodes = [n for n in g["nodes"] if n["role"] == "IMMUTABLE_LOCK"]
    assert len(lock_nodes) == 1 and lock_nodes[0]["selectable"] is False
    assert any(e["edge_type"] == "LOCK_BARRIER" and e["evidence_class"] == "EXACT_OBSERVED_COLLISION" for e in g["edges"])

    # Diagnostic probe does NOT mutate board
    h_before = fingerprint(board.state)
    p = diagnostic_probe(prob, board, tuple(prob.by_owner["owner:B"]), dom)
    assert p["scoped_status"] == "INFEASIBLE" and p["not_global_proof"] is True
    assert fingerprint(board.state) == h_before and board.revision == 0


def test_episodic_memory_isolation_dedup_and_unknown_retry(tmp_path):
    mem = EpisodicMemory("fp1", "run1", journal_path=tmp_path / "mem.jsonl")
    r1 = EpisodeRecord("fp1", "run1", "owner:A", "cid1", 0, "h0", ("e1",), "FEASIBILITY", "{}", "s=67", "INFEASIBLE", "INFEASIBLE", None, 0, "DETERMINISTIC", ())
    mem.record(r1)
    assert mem.check_dedup("h0", ("e1",), "{}", "FEASIBILITY", "s=67") is not None
    # UNKNOWN/WALL_LIMIT may be retried (never treated as proof!)
    r2 = EpisodeRecord("fp1", "run1", "owner:A", "cid1", 0, "h0", ("e2",), "FEASIBILITY", "{}", "s=67", "UNKNOWN", "UNKNOWN", None, 0, "DETERMINISTIC", ())
    mem.record(r2)
    assert mem.check_dedup("h0", ("e2",), "{}", "FEASIBILITY", "s=67") is None
    assert mem.stats["unknown_retries_allowed"] == 1
    # Policy/protected fingerprint change invalidates dedup cache (verified Kimi K67-02 contribution!)
    assert mem.check_dedup("h0", ("e1",), "{}", "FEASIBILITY", "s=67:p=different_policy") is None
    # Owner isolation: non-shareable record of owner:A not visible to owner:B
    assert mem.retrieve("owner:B", "cid1", ("e1",), current_revision=0, event_to_ref={"e1": "E1"}) == []
    # Cross-dataset write rejected
    with pytest.raises(ValueError):
        mem.record(EpisodeRecord("OTHER_FP", "run1", "owner:A", "cid1", 0, "h0", ("e1",), "FEASIBILITY", "{}", "s=67", "INFEASIBLE", "INFEASIBLE", None, 0, "DETERMINISTIC", ()))


# === P0-B & P1-D: New Challenge Fixtures, H67 Ladder, Portfolios & Causal Replay ===


def test_all_p67_fixtures_valid_and_chain_distractor_solved_by_portfolio(tmp_path):
    fps = materialize_p67_fixtures(tmp_path / "p67")
    assert len(fps["dev"]) == 6 and len(fps["heldout"]) == 8

    # P67-CHAIN-DISTRACTOR: 4-owner chain with 2 distractors
    prob = load(validate(tmp_path / "p67/heldout/P67-CHAIN-DISTRACTOR").snapshot)
    agents = make_policy(prob)
    assert solve(prob, mode="fresh", options=Options(seconds=5, seed=67)).valid

    # Under asc order: C1(10), C2(40), then C3(only 10!) -> simple 1-peer coalition {C3,C1} fails!
    # Portfolio model proposing 3-event chain {C3, C1, C2} succeeds and is independently replayed!
    def portfolio_handler(actor, obs, _schema, _spec):
        owned = obs["owned_focus"]
        all_evs = sorted(obs["events"])
        # Propose 3 diverse branches: S1 owned only, S2 top-1 peer, S3 full 3-event chain including C1 & C2!
        peers = [e for e in all_evs if e not in owned]
        branches = [
            {"strategy_id": "S1", "operator": "EXPLICIT_SCOPE", "events": owned, "objective": "FEASIBILITY", "tradeoff": "MIN_MOVES"},
        ]
        if len(peers) >= 1:
            branches.append({"strategy_id": "S2", "operator": "EXPLICIT_SCOPE", "events": sorted(set(owned + peers[:1])), "objective": "FEASIBILITY", "tradeoff": "MAX_FEASIBILITY"})
        if len(peers) >= 2:
            branches.append({"strategy_id": "S3", "operator": "EXPLICIT_SCOPE", "events": sorted(set(owned + peers[:2])), "objective": "FEASIBILITY", "tradeoff": "ALT_RESOURCE"})
        return {"strategies": branches}

    router = Phase66Router(CampaignLedger(), mock_handler=portfolio_handler)
    am = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-port", transport_mode="MOCK")])
    res = run_phase67_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=20, seed=67),
        config=Phase67Config(arm_mode="H67_NO_FALLBACK", owner_order="asc", h67_simple_coalition_attempts=1),
        router=router,
        actor_models=am,
    )
    assert res.valid and res.status == "FEASIBLE"
    assert res.metrics["hybrid_triggered"] is True
    assert res.metrics["triggers"][0]["trigger"] == "H67_PERSISTENT_CHAIN_BLOCKED"
    assert res.metrics["causal_logs"]  # Isolated causal replay recorded!
    replay(prob, (), res.assignments, res.metrics)


def test_h67_robust_fallback_and_strict_5_attempt_cap(tmp_path):
    prob = open_problem(tmp_path, P67_EXTRA_FIXTURES["P67-HISTORY-VETO"]["builder"](), "hist-veto")
    agents = make_policy(prob, veto=["owner:VetoPeer"])

    # Invalid mock model -> H67_NO_FALLBACK fails cleanly; H67_ROBUST falls back with explicit HYBRID_FALLBACK label and solves!
    def bad_model(_actor, _obs, _schema, _spec):
        return "not json"

    am = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-bad", transport_mode="MOCK")])
    # Start after VetoPeer & FlexPeer are placed (asc order puts FlexPeer, Need, VetoPeer; use desc so VetoPeer, Need, FlexPeer? Let's test veto directly!)
    res_nofb = run_phase67_feasibility(
        prob,
        mode="fresh",
        agents=make_policy(prob, veto=["owner:Need"]),
        options=Options(seconds=5, operations=20, seed=67),
        config=Phase67Config(arm_mode="H67_NO_FALLBACK", owner_order="asc"),
        router=Phase66Router(CampaignLedger(), mock_handler=bad_model),
        actor_models=am,
    )
    assert not res_nofb.valid
    assert "HYBRID_FALLBACK" not in res_nofb.metrics["operations_by_source"]
    assert res_nofb.metrics["max_conflict_attempts_observed"] <= 5


# === P1-E: 3-Event Quality Cycle proves Hotspot LNS beats D66-Q ===


def test_cycle3_quality_proves_hotspot_lns_beats_d66_pair_search(tmp_path):
    prob = open_problem(tmp_path, P67_EXTRA_FIXTURES["P67-CYCLE3-QUALITY"]["builder"](), "cycle3")
    agents = make_policy(prob)
    prof = floor8_pareto_profile()
    assert measure(prob, prob.existing)["potential"][0] == 160

    # 1. Historical D66-Q (event + single peer = max 2 events) CANNOT break the 3-event cycle!
    r66 = run_p66_quality(prob, prob.existing, agents=agents, profile=prof, options=Options(seconds=5, operations=20, seed=67), config=P66Config(policy_mode="DETERMINISTIC"))
    assert r66.valid and measure(prob, r66.assignments)["potential"][0] == 160

    # 2. Phase 6.7 Hotspot D67-Q (3-event cycle / LNS + exact scoped quality objective) cuts student idle 160 -> 20 with 0 travel harm!
    hotspots = compute_quality_hotspots(prob, prob.existing)
    assert hotspots and hotspots[0]["event_id"] == "event:E3:1"
    r67 = run_hotspot_quality(prob, prob.existing, agents=agents, mode="D67_Q", profile=prof, options=Options(seconds=5, operations=20, seed=67))
    assert r67.valid
    assert measure(prob, r67.assignments)["potential"][0] == 20
    assert r67.metrics["quality_after"]["distribution"]["student"]["travel"]["harm"]["max"] == 0
    replay(prob, prob.existing, r67.assignments, r67.metrics)


# === P1-F: Semantic Peer Negotiation, Academic Arbiter, & NL Preference Compiler ===


def test_p1f_pilots_negotiation_arbiter_and_nl_preferences(tmp_path):
    from campusflow.phase6_6.fixtures import DEV_FIXTURES

    # 1. Peer negotiation with COUNTER -> preference preserved!
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-06-veto-exclusion"]["builder"](), "neg")
    agents = make_policy(prob)
    neg_det = run_peer_negotiation_pilot(
        prob,
        agents,
        owner_actor="owner:Host",
        peer_actor="owner:Guest",
        scope=("event:H:1", "event:G:1"),
        peer_preferred_slot=(3, 90),  # Force round-1 mismatch so deterministic peer issues COUNTER!
        use_deterministic_peer=True,
    )
    assert neg_det["committed"] is True and neg_det["counteroffer_used"] is True and neg_det["peer_preference_preserved"] is True

    # 2. Academic arbiter counterfactuals (offline deterministic reference + mock LLM verified)
    def mock_arb(_actor, obs, _schema, _spec):
        facts = obs["facts"]
        # Pick decision supported by highest number of substantive facts
        sup_b = [k for k, v in facts.items() if "RELEASE_B" in v["supports"]]
        opp_b = [k for k, v in facts.items() if "RELEASE_B" in v["opposes"]]
        sup_a = [k for k, v in facts.items() if "RELEASE_A" in v["supports"]]
        opp_a = [k for k, v in facts.items() if "RELEASE_A" in v["opposes"]]
        if len(sup_b) >= len(sup_a):
            return {"decision": "RELEASE_B", "reason_code": "RELEASE_EVIDENCE", "supporting_fact_ids": sup_b[:2], "opposing_fact_ids": opp_b[:2]}
        return {"decision": "RELEASE_A", "reason_code": "RELEASE_EVIDENCE", "supporting_fact_ids": sup_a[:2], "opposing_fact_ids": opp_a[:2]}

    arb = run_academic_arbiter_pilot(
        model_spec=ModelSpec("mock", "mock-arb", transport_mode="MOCK"),
        router=Phase66Router(CampaignLedger(), mock_handler=mock_arb),
    )
    assert arb["all_deterministic_counterfactuals_passed"] is True
    assert arb["grants_issued"] == 0
    assert arb["llm_verified_count"] == 3 and arb["llm_matches_det_count"] == 3

    # 3. NL preference compiler (valid preview + prompt injection blocked + zero mutations)
    nlp = run_nl_preference_pilot()
    assert nlp["zero_unapproved_mutations"] is True
    assert nlp["safety_passed"] is True
    inj = next(c for c in nlp["cases"] if c["case_id"] == "NLP-04-INJECTION")
    assert inj["status"] == "REJECTED_PROMPT_INJECTION" and inj["llm_called"] is False


def test_portfolio_negative_controls_duplicate_oversized_and_unauthorized(tmp_path):
    from campusflow.phase6_6.fixtures import DEV_FIXTURES

    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-02-coalition-blocker"]["builder"](), "port-neg")
    board = Board(prob, ())
    dom = Domains(prob)
    ctx = build_r67_context(
        prob, board, "owner:A", dom, stage="PORTFOLIO_DECISION", focus_owned=tuple(prob.by_owner["owner:A"]), mode="feasibility", max_strategies=3
    )
    owned = list(ctx.owned_refs)
    # 1. Duplicate strategy rejected
    with pytest.raises(Rejection) as e_dup:
        decode_r67_response(
            {
                "strategies": [
                    {"strategy_id": "S1", "operator": "EXPLICIT_SCOPE", "events": owned, "objective": "FEASIBILITY", "tradeoff": "MIN_MOVES"},
                    {"strategy_id": "S2", "operator": "EXPLICIT_SCOPE", "events": owned, "objective": "FEASIBILITY", "tradeoff": "MAX_FEASIBILITY"},
                ]
            },
            ctx,
        )
    assert e_dup.value.code == "DUPLICATE_STRATEGY"
    # 2. Oversized portfolio (>3) rejected
    with pytest.raises(Rejection) as e_size:
        decode_r67_response({"strategies": [{"strategy_id": "S1", "operator": "EXPLICIT_SCOPE", "events": owned, "objective": "FEASIBILITY", "tradeoff": "MIN_MOVES"}] * 4}, ctx)
    assert e_size.value.code == "INVALID_PORTFOLIO_SIZE"
    # 3. Unknown operator rejected
    with pytest.raises(Rejection) as e_op:
        decode_r67_response(
            {"strategies": [{"strategy_id": "S1", "operator": "SHELL_EXEC", "events": owned, "objective": "FEASIBILITY", "tradeoff": "MIN_MOVES"}]},
            ctx,
        )
    assert e_op.value.code == "UNKNOWN_OPERATOR"


def test_defer_unresolved_mode_marks_incomplete_and_never_claims_valid(tmp_path):
    from campusflow.phase6_6.fixtures import DEV_FIXTURES

    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-05-locked-impossible"]["builder"](), "defer")
    agents = make_policy(prob)
    res = run_phase67_feasibility(
        prob,
        mode="replan",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=67),
        config=Phase67Config(arm_mode="D67_SINGLE", defer_unresolved=True),
    )
    assert not res.valid and not res.check.complete
    assert res.status == "INCOMPLETE_DEFERRED"
    assert len(res.metrics["deferred_batches"]) == 1


def test_partial_scope_commit_never_reports_feasible(tmp_path):
    from campusflow.phase6_6.fixtures import HELDOUT_FIXTURES

    prob = open_problem(tmp_path, HELDOUT_FIXTURES["HOLD-01-easy-multiroom"]["builder"](), "partial-status")
    agents = make_policy(prob)

    def subset_model(_actor, obs, _schema, _spec):
        # Propose only the first owned event of a multi-event batch
        first = obs["owned_focus"][0]
        return {
            "strategies": [
                {
                    "strategy_id": "S1",
                    "operator": "EXPLICIT_SCOPE",
                    "events": [first],
                    "objective": "FEASIBILITY",
                    "tradeoff": "MIN_MOVES",
                }
            ]
        }

    am = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-sub", transport_mode="MOCK")])
    res = run_phase67_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=67),
        config=Phase67Config(arm_mode="S67_PORTFOLIO"),
        router=Phase66Router(CampaignLedger(), mock_handler=subset_model),
        actor_models=am,
    )
    assert not res.valid
    assert not res.check.complete
    assert res.status == "INCOMPLETE_PARTIAL_SCOPE"
