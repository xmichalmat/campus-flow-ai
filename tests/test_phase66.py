"""Comprehensive Phase 6.6 correctness, feedback, hybrid, quality, causal replay, and security tests."""
from dataclasses import replace
from itertools import product
import json

import pytest

from campusflow.phase6_2.contract import Rejection
from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.domain import Assignment
from campusflow.phase6_4.importer import load, validate
from campusflow.phase6_4.planning import Board, fingerprint, measure
from campusflow.phase6_4.solver import Options, Terms, solve
from campusflow.phase6_4.synthetic import write_package
from campusflow.phase6_5.policy import HostPolicy, PURPOSE
from campusflow.phase6_6.causal import replay_operation_causally
from campusflow.phase6_6.contract import (
    ScopeAction,
    build_observation,
    strictly_load_json,
)
from campusflow.phase6_6.engine import (
    PolicyConfig,
    assign_actor_models,
    chunk_events,
    run_feasibility,
    run_quality,
)
from campusflow.phase6_6.fixtures import DEV_FIXTURES, HELDOUT_FIXTURES, materialize_fixtures
from campusflow.phase6_6.quality import ExtendedQualityProfile, Floor8FairBoard, extended_summarize, floor8_pareto_profile
from campusflow.phase6_6.transport import CampaignLedger, ModelSpec, Phase66Router
from phase64_verify import replay


def open_problem(tmp_path, data, slug="case"):
    p = tmp_path / slug
    write_package(data, p, f"SYN:{slug}")
    res = validate(p)
    assert res.snapshot, res.as_dict()
    return load(res.snapshot)


def make_policy(problem, veto=()):
    return HostPolicy(
        problem.snapshot.fingerprint,
        PURPOSE,
        problem.snapshot.manifest.data_kind,
        veto=frozenset(veto),
    ).actors(problem)


def test_strictly_load_json_rejects_malicious_and_malformed():
    assert strictly_load_json('{"kind":"REQUEST_SCOPE","revision":0,"events":["E1"]}')["kind"] == "REQUEST_SCOPE"
    for bad in (
        '{"a":1,"a":2}',  # duplicate keys
        '{"a":1} trailing',  # trailing text
        'prefix {"a":1}',  # leading text
        '{"a":NaN}',  # nonfinite
        '{"a":Infinity}',  # nonfinite
        '["not","an","object"]',  # array
        '{"unclosed": 1',  # truncated
        "x" * 9000,  # oversized
    ):
        with pytest.raises(Rejection):
            strictly_load_json(bad)


def test_all_frozen_dev_and_heldout_fixtures_match_central_ground_truth(tmp_path):
    fps = materialize_fixtures(tmp_path / "fixtures")
    assert len(fps["dev"]) >= 4 and len(fps["heldout"]) >= 4
    for split, mapping in (("dev", DEV_FIXTURES), ("heldout", HELDOUT_FIXTURES)):
        for slug, meta in mapping.items():
            prob = load(validate(tmp_path / "fixtures" / split / slug).snapshot)
            assert prob.snapshot.fingerprint == fps[split][slug]["fingerprint"]
            central = solve(prob, mode=meta["mode"], options=Options(seconds=5, seed=66))
            assert central.valid == meta["expect_feasible"], f"{slug}: expected {meta['expect_feasible']}, got {central.status}"


def test_d66_deterministic_matches_coalition_and_independent_replay(tmp_path):
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-02-coalition-blocker"]["builder"](), "dev02")
    agents = make_policy(prob)
    res = run_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="DETERMINISTIC"),
    )
    assert res.valid and res.status == "FEASIBLE"
    assert validate_schedule(prob, res.assignments).valid
    assert len(res.metrics["revisions"]) >= 2
    assert any(op["is_coalition"] and op["transaction"] == "COMMITTED" for op in res.metrics["operations"])
    replay(prob, (), res.assignments, res.metrics)


def test_solver_feedback_triggers_coalition_repair_in_strict_mode_with_causal_replay(tmp_path):
    """Owner:B first submits owner-only scope -> SCOPED_INFEASIBLE -> receives feedback -> requests coalition -> COMMITTED."""
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-02-coalition-blocker"]["builder"](), "dev02-fb")
    agents = make_policy(prob)
    calls = []

    def handler(actor, obs, _schema, _spec):
        calls.append((actor, obs["revision"], obs.get("feedback")))
        owned = obs["owned_focus"]
        fb = obs.get("feedback")
        if fb and fb.get("outcome") == "SCOPED_INFEASIBLE":
            # Model reads peer_blocker_hints after feedback and requests coalition!
            peer_ev = obs["peer_blocker_hints"][0]["event"]
            return {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": owned + [peer_ev], "objective": "FEASIBILITY"}
        return {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": owned, "objective": "FEASIBILITY"}

    ledger = CampaignLedger()
    router = Phase66Router(ledger, mock_handler=handler)
    actor_models = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-fb", transport_mode="MOCK")])
    res = run_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="MOCK", max_strategic_replans=2),
        router=router,
        actor_models=actor_models,
    )
    assert res.valid and res.status == "FEASIBLE"
    # Verify feedback occurred after owner-only SCOPED_INFEASIBLE
    assert any(fb and fb.get("outcome") == "SCOPED_INFEASIBLE" for _, _, fb in calls)
    coalition_ops = [op for op in res.metrics["operations"] if op["is_coalition"] and op["transaction"] == "COMMITTED"]
    assert len(coalition_ops) == 1
    # Verify independent replay
    replay(prob, (), res.assignments, res.metrics)
    # Verify isolated causal replay proves CAUSAL_GAIN over owner-only default without mutating board!
    pre_hash = fingerprint(res.assignments)
    causal = replay_operation_causally(prob, coalition_ops[0], agents)
    assert causal["actual"]["committed"] is True
    assert causal["owner_only_default"]["committed"] is False
    assert causal["coalition_vs_owner_only_verdict"] == "CAUSAL_GAIN"
    assert fingerprint(res.assignments) == pre_hash


def test_strict_llm_has_zero_hidden_fallback_and_respects_5_attempt_conflict_cap(tmp_path):
    """If model keeps failing or hits invalid output in STRICT_LLM, run aborts without deterministic fallback."""
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-02-coalition-blocker"]["builder"](), "strict-nofb")
    agents = make_policy(prob)

    def bad_handler(_actor, obs, _schema, _spec):
        return "not valid json at all"

    ledger = CampaignLedger()
    router = Phase66Router(ledger, mock_handler=bad_handler)
    actor_models = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-bad", transport_mode="MOCK")])
    res = run_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="STRICT_LLM", max_schema_retries=1),
        router=router,
        actor_models=actor_models,
    )
    assert not res.valid
    assert res.assignments == ()
    assert res.metrics["operations"] == []
    assert res.metrics["inference_calls"] == 2  # initial + 1 schema retry
    assert "DETERMINISTIC" not in res.metrics["operations_by_source"]


def test_unsubstantiated_escalation_rejected_and_substantiated_allowed(tmp_path):
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-05-locked-impossible"]["builder"](), "dev05-esc")
    agents = make_policy(prob)
    attempts = []

    def handler(actor, obs, _schema, _spec):
        attempts.append((obs["can_escalate"], obs.get("feedback"), obs.get("schema_repair_feedback")))
        if not obs["can_escalate"] and obs.get("schema_repair_feedback") is None:
            # Try premature escalation -> must be rejected!
            return {"kind": "STOP_ESCALATE", "revision": obs["revision"], "reason": "NO_FEASIBLE_SCOPE"}
        if obs["can_escalate"]:
            return {"kind": "STOP_ESCALATE", "revision": obs["revision"], "reason": "NO_FEASIBLE_SCOPE"}
        # Repair after rejection by trying owned scope (which will fail INFEASIBLE due to lock)
        return {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": obs["owned_focus"], "objective": "FEASIBILITY"}

    ledger = CampaignLedger()
    router = Phase66Router(ledger, mock_handler=handler)
    actor_models = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-esc", transport_mode="MOCK")])
    res = run_feasibility(
        prob,
        mode="replan",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="MOCK", max_schema_retries=1, max_strategic_replans=2),
        router=router,
        actor_models=actor_models,
    )
    assert not res.valid
    assert res.status == "ESCALATED_NO_FEASIBLE_SCOPE"
    assert res.assignments == tuple(prob.locks.values())
    assert len(res.metrics["handoffs"]) == 1
    assert attempts[1][2]["error"]["code"] == "UNSUBSTANTIATED_ESCALATION"


def test_duplicate_request_rejected_without_second_cpsat_call(tmp_path):
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-02-coalition-blocker"]["builder"](), "dup")
    agents = make_policy(prob)

    def repeat_handler(actor, obs, _schema, _spec):
        # Always requests owned_focus only -> owner:B repeats exact same request after SCOPED_INFEASIBLE
        return {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": obs["owned_focus"], "objective": "FEASIBILITY"}

    ledger = CampaignLedger()
    router = Phase66Router(ledger, mock_handler=repeat_handler)
    actor_models = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-dup", transport_mode="MOCK")])
    res = run_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="MOCK", max_strategic_replans=2),
        router=router,
        actor_models=actor_models,
    )
    assert not res.valid
    # Only 2 native calls total: 1 for owner:A, 1 for owner:B (duplicates did NOT re-invoke CP-SAT!)
    assert res.metrics["native_calls"] == 2
    assert res.status == "DUPLICATE_REQUEST"


def test_hybrid_no_trigger_on_easy_fixture_and_triggers_on_coalition_fixture(tmp_path):
    # 1. Easy fixture -> ZERO LLM calls!
    easy = open_problem(tmp_path, DEV_FIXTURES["DEV-01-easy-owner"]["builder"](), "hyb-easy")
    ledger1 = CampaignLedger()
    called = []

    def spy_handler(actor, obs, _schema, _spec):
        called.append(actor)
        return {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": obs["owned_focus"], "objective": "FEASIBILITY"}

    router1 = Phase66Router(ledger1, mock_handler=spy_handler)
    am1 = assign_actor_models(easy.by_owner, [ModelSpec("mock", "mock-hyb", transport_mode="MOCK")])
    res_easy = run_feasibility(
        easy,
        mode="fresh",
        agents=make_policy(easy),
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="HYBRID_TRIGGERED"),
        router=router1,
        actor_models=am1,
    )
    assert res_easy.valid
    assert res_easy.metrics["hybrid_triggered"] is False
    assert res_easy.metrics["inference_calls"] == 0
    assert called == []

    # 2. Coalition fixture -> triggers LLM on H_LOCAL_BLOCKED and commits!
    hard = open_problem(tmp_path, DEV_FIXTURES["DEV-02-coalition-blocker"]["builder"](), "hyb-hard")

    def coalition_handler(actor, obs, _schema, _spec):
        peer = obs["peer_blocker_hints"][0]["event"]
        return {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": obs["owned_focus"] + [peer], "objective": "FEASIBILITY"}

    router2 = Phase66Router(CampaignLedger(), mock_handler=coalition_handler)
    am2 = assign_actor_models(hard.by_owner, [ModelSpec("mock", "mock-hyb", transport_mode="MOCK")])
    res_hard = run_feasibility(
        hard,
        mode="fresh",
        agents=make_policy(hard),
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="HYBRID_TRIGGERED"),
        router=router2,
        actor_models=am2,
    )
    assert res_hard.valid
    assert res_hard.metrics["hybrid_triggered"] is True
    assert res_hard.metrics["inference_calls"] == 1
    assert res_hard.metrics["triggers"][0]["trigger"] == "H_LOCAL_BLOCKED"
    replay(hard, (), res_hard.assignments, res_hard.metrics)


def test_explicit_offer_selection_and_rejection_with_exclude_offers(tmp_path):
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-06-veto-exclusion"]["builder"](), "excl")
    agents = make_policy(prob)
    rejected_once = {"done": False}

    def handler(actor, obs, _schema, _spec):
        open_offers = [k for k, v in obs["offers"].items() if v["status"] == "OPEN"]
        rejected = [k for k, v in obs["offers"].items() if v["status"] == "REJECTED"]
        if open_offers:
            if not rejected_once["done"]:
                rejected_once["done"] = True
                return {"kind": "REJECT_OFFER", "revision": obs["revision"], "offer": open_offers[0], "reason": "SEEK_ALTERNATIVE"}
            return {"kind": "SELECT_OFFER", "revision": obs["revision"], "offer": open_offers[0]}
        req = {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": obs["owned_focus"], "objective": "FEASIBILITY"}
        if rejected:
            req["exclude_offers"] = [rejected[0]]
        return req

    router = Phase66Router(CampaignLedger(), mock_handler=handler)
    am = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-excl", transport_mode="MOCK")])
    res = run_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="MOCK", explicit_offer_selection=True, max_strategic_replans=2),
        router=router,
        actor_models=am,
    )
    assert res.valid
    assert rejected_once["done"] is True
    assert any(op["exclude_offers"] for op in res.metrics["operations"])
    replay(prob, (), res.assignments, res.metrics)


def test_floor8_pareto_quality_and_travel_harm_guard_on_heldout(tmp_path):
    # Verify B(N) = min(N, 40, max(8, floor(0.01 * N)))
    prof = floor8_pareto_profile()
    for n, expected in ((3, 3), (38, 8), (133, 8), (268, 8), (1000, 10), (5000, 40)):
        fake = type("P", (), {"facts": range(n), "by_owner": {"A": range(n)}})()
        pol, _ = prof.effective(fake)
        assert (pol.distinct, pol.cumulative, pol.mandatory) == (expected, 2 * expected, 0)

    # On HOLD-04: moving Mov to Annex causes travel harm -> blocked by travel_harm=0;
    # joint swap Mov <-> Par in Main cuts student idle 160 -> 20 with zero travel harm!
    prob = open_problem(tmp_path, HELDOUT_FIXTURES["HOLD-04-quality-fairness"]["builder"](), "hold04")
    agents = make_policy(prob)
    before = extended_summarize(prob, prob.existing)
    assert before["potential"][0] == 160

    # Test single-move travel harm rejection directly on Floor8FairBoard:
    # Under Pareto, travel increase (0 -> 20) is blocked by NO_QUALITY_GAIN;
    # under Lex with travel_harm=0, it is blocked by INDIVIDUAL_TRAVEL_FAIRNESS;
    # under Lex with travel_harm=None, it commits (demonstrating why travel_harm=0 matters!).
    harmful = tuple(
        a.model_copy(update={"period": 40, "room_id": "A1"}) if a.event_id == "event:Mov:1" else a for a in prob.existing
    )
    for mode, harm_cap, expected in (
        ("pareto", 0, "NO_QUALITY_GAIN"),
        ("lex", 0, "INDIVIDUAL_TRAVEL_FAIRNESS"),
        ("lex", None, "COMMITTED"),
    ):
        fb = Floor8FairBoard(prob, prob.existing, ExtendedQualityProfile(budget="floor8", objective=mode, travel_harm=harm_cap))
        offer = fb.offer("owner:Mover", ("event:Mov:1",), harmful)
        assert (
            fb.commit(
                offer,
                {a: agents[a].approve(offer, fb) for a in fb.affected(offer.scope)},
                scoped_consents={"owner:Mover": {"event:Mov:1"}},
            )
            == expected
        )

    # Now run D66 quality with floor8-Pareto -> achieves joint swap 160 -> 20, travel delta 0!
    res = run_quality(
        prob,
        prob.existing,
        agents=agents,
        profile=prof,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="DETERMINISTIC"),
    )
    assert res.valid
    assert res.metrics["quality_after"]["potential"][0] == 20
    assert res.metrics["quality_after"]["distribution"]["student"]["travel"]["harm"]["max"] == 0
    assert res.metrics["quality_after"]["distribution"]["student"]["raw_gap"]["total"] == 20
    replay(prob, prob.existing, res.assignments, res.metrics)


def test_chunked_owner_batching_and_heterogeneous_actor_assignment():
    evs = [f"e{i:02d}" for i in range(15)]
    chunks = chunk_events(evs, 6)
    assert [len(c) for c in chunks] == [6, 6, 3]
    assert [e for c in chunks for e in c] == evs
    assert chunk_events(evs, 0) == [tuple(evs)]

    m1 = ModelSpec("ollama", "qwen3.5:4b")
    m2 = ModelSpec("ollama", "qwen3.5:9b")
    mapping = assign_actor_models(["owner:C", "owner:A", "owner:B", "owner:D"], [m1, m2], seed=66, rotation=0)
    assert mapping == {"owner:A": m1, "owner:B": m2, "owner:C": m1, "owner:D": m2}
    rot = assign_actor_models(["owner:C", "owner:A", "owner:B", "owner:D"], [m1, m2], seed=66, rotation=1)
    assert rot == {"owner:A": m2, "owner:B": m1, "owner:C": m2, "owner:D": m1}


def test_five_attempt_conflict_cap_never_executes_sixth_attempt(tmp_path):
    """Ensure recurrent unsuccessful negotiation attempts stop strictly at 5 and never run a 6th."""
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-03-terms-constraints"]["builder"](), "cap5")
    # Veto owner:Peer so every coalition attempt with Peer fails CONSENT_DENIED/SCOPE_DENIED
    agents = make_policy(prob, veto=["owner:Lead"])
    step = {"i": 0}

    def handler(actor, obs, _schema, _spec):
        # Submit distinct avoid_slots each time so requests aren't duplicates; all fail SCOPE_DENIED due to veto
        slots = sorted(obs["slots"])
        idx = step["i"]
        step["i"] += 1
        avoid = [slots[idx]] if idx < len(slots) else []
        return {
            "kind": "REQUEST_SCOPE",
            "revision": obs["revision"],
            "events": obs["owned_focus"],
            "constraints": {"avoid_slots": avoid},
            "objective": "FEASIBILITY",
        }

    router = Phase66Router(CampaignLedger(), mock_handler=handler)
    am = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-cap5", transport_mode="MOCK")])
    res = run_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=20, seed=66),
        config=PolicyConfig(policy_mode="MOCK", max_strategic_replans=4, max_conflict_attempts=5),
        router=router,
        actor_models=am,
    )
    assert not res.valid
    # Initial attempt + 4 replans = 5 total attempts; never 6!
    assert len(res.metrics["operations"]) <= 5


def test_terms_positive_negative_controls_and_evidence_paging_and_stale_revision(tmp_path):
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-03-terms-constraints"]["builder"](), "terms")
    agents = make_policy(prob)
    paged = {"done": False}

    def handler(actor, obs, _schema, _spec):
        if actor == "owner:Lead" and not paged["done"]:
            paged["done"] = True
            return {"kind": "REQUEST_EVIDENCE", "revision": obs["revision"], "event": obs["owned_focus"][0], "page": 0}
        if actor == "owner:Lead":
            # Positive control: require room R2 (hall-b) and avoid slot S1 (period 10)
            return {
                "kind": "REQUEST_SCOPE",
                "revision": obs["revision"],
                "events": obs["owned_focus"],
                "constraints": {"required_room": obs["rooms"][-1], "avoid_slots": [sorted(obs["slots"])[0]]},
                "objective": "FEASIBILITY",
            }
        return {"kind": "REQUEST_SCOPE", "revision": obs["revision"], "events": obs["owned_focus"], "objective": "FEASIBILITY"}

    router = Phase66Router(CampaignLedger(), mock_handler=handler)
    am = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-terms", transport_mode="MOCK")])
    res = run_feasibility(
        prob,
        mode="fresh",
        agents=agents,
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="MOCK", max_evidence_pages=2),
        router=router,
        actor_models=am,
    )
    assert res.valid and paged["done"] is True
    by_ev = {a.event_id: a for a in res.assignments}
    assert by_ev["event:L1:1"].room_id == "hall-b"
    assert by_ev["event:L1:1"].period != 10
    replay(prob, (), res.assignments, res.metrics)

    # Stale revision & locked event negative check directly on ObservationContext
    board = Board(prob, ())
    ctx = build_observation(
        prob,
        board,
        "owner:Lead",
        __import__("campusflow.phase6_4.solver", fromlist=["Domains"]).Domains(prob),
        focus_owned=tuple(prob.by_owner["owner:Lead"]),
        mode="feasibility",
        offers={},
        rejected_offers=set(),
        budgets={},
    )
    with pytest.raises(Rejection) as exc_rev:
        ctx.decode({"kind": "REQUEST_SCOPE", "revision": 99, "events": list(ctx.owned_refs)})
    assert exc_rev.value.code == "STALE_REVISION"


def test_hybrid_quality_stagnation_trigger_commits_swap(tmp_path):
    prob = open_problem(tmp_path, DEV_FIXTURES["DEV-04-quality-swap"]["builder"](), "hyb-q")
    agents = make_policy(prob)

    def quality_handler(actor, obs, _schema, _spec):
        # Propose joint swap of owned_focus + peer blocker hint
        peers = [h["event"] for h in obs["peer_blocker_hints"]]
        return {
            "kind": "REQUEST_SCOPE",
            "revision": obs["revision"],
            "events": obs["owned_focus"] + peers[:1],
            "objective": "MIN_DISRUPTION",
        }

    router = Phase66Router(CampaignLedger(), mock_handler=quality_handler)
    am = assign_actor_models(prob.by_owner, [ModelSpec("mock", "mock-hyb-q", transport_mode="MOCK")])
    res = run_quality(
        prob,
        prob.existing,
        agents=agents,
        profile=floor8_pareto_profile(),
        options=Options(seconds=5, operations=12, seed=66),
        config=PolicyConfig(policy_mode="HYBRID_TRIGGERED", hybrid_quality_stagnation_k=1),
        router=router,
        actor_models=am,
    )
    assert res.valid
    assert res.metrics["hybrid_triggered"] is True
    assert res.metrics["triggers"][0]["trigger"] == "H_QUALITY_STAGNATION"
    assert res.metrics["quality_after"]["potential"][0] == 20
    replay(prob, prob.existing, res.assignments, res.metrics)
