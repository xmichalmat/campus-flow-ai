"""P0-B & Unified Phase 6.7 Runner: D67-single, D67-portfolio, R67-single, S67-portfolio, H66, H67-no-fallback, H67."""
from dataclasses import dataclass, field
from hashlib import sha256
import json
from pathlib import Path
import time

from campusflow.phase6_2.contract import Rejection
from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.planning import Board, fingerprint, measure
from campusflow.phase6_4.solver import Domains, Options, Result, Terms, fixed_conflicts, solve_scope
from campusflow.phase6_5.planning import RecoveryLimits, dependencies, recovery_scopes
from campusflow.phase6_6.engine import chunk_events, order_actors

from .contract import (
    R67_SYSTEM_PROMPTS,
    R67OfferChoice,
    R67ScopeRequest,
    R67StrategyBranch,
    R67StrategyPortfolio,
    build_r67_context,
    decode_r67_response,
    schema_for_stage,
)
from .graph import build_conflict_evidence_graph
from .memory import EpisodeRecord, EpisodicMemory
from .portfolio import (
    CompiledBranch,
    build_deterministic_portfolio,
    causal_replay_portfolio,
    compile_strategy_branch,
    evaluate_branch_isolated,
    rank_speculative_candidates,
)

STOPS = {"CANCELLED", "WALL_LIMIT", "OPERATION_LIMIT", "NATIVE_LIMIT", "INFERENCE_LIMIT"}
DENIALS = {"CONSENT_DENIED", "SCOPE_DENIED"}
RECOVERABLE = {"INFEASIBLE", "INDEPENDENT_REJECTION", "RESOURCE_LIMIT", "MODEL_BUILD_LIMIT", "UNKNOWN", "NO_PROGRESS"}


@dataclass(frozen=True)
class Phase67Config:
    """Preregistered Phase 6.7 policy configuration."""

    arm_mode: str = "D67_SINGLE"
    # D67_SINGLE | D67_PORTFOLIO | R67_SINGLE | S67_PORTFOLIO | H66 | H67_NO_FALLBACK | H67_ROBUST
    owner_order: str = "constraint_first"  # constraint_first | asc | desc | seeded
    batch_size: int = 6
    max_scope: int = 12
    max_owners: int = 3
    max_extras: int = 8
    max_strategies: int = 3
    max_schema_retries: int = 2  # <=2 schema-repair calls per decision (P0-A)
    max_strategic_replans: int = 2
    max_conflict_attempts: int = 5  # Non-negotiable 5-attempt stable conflict identity cap
    h67_simple_coalition_attempts: int = 2  # H67 tries top 1-2 deterministic blocker scopes before triggering LLM
    use_graph: bool = True
    use_memory: bool = True
    defer_unresolved: bool = False  # Optional bounded defer mode vs fail-fast
    model_offer_selection: bool = False  # If True, model picks among verified offers in OFFER_DECISION
    max_inference_calls: int = 32
    per_request_timeout_s: float = 45.0
    scoped_solver_seconds: float = 4.0
    end_to_end_seconds: float = 180.0
    allow_external_synthetic: bool = False
    run_id: str = "p67-run"

    def __post_init__(self):
        valid = {"D67_SINGLE", "D67_PORTFOLIO", "R67_SINGLE", "S67_PORTFOLIO", "H66", "H67_NO_FALLBACK", "H67_ROBUST"}
        if self.arm_mode not in valid:
            raise ValueError(f"invalid arm_mode: {self.arm_mode}")
        if not (0 <= self.max_schema_retries <= 2 and 1 <= self.max_conflict_attempts <= 5):
            raise ValueError("invalid retry/conflict caps")


class Phase67Runner:
    """Unified Phase 6.7 execution engine with strict invariants, orthogonal attribution, and stable 5-attempt cap."""

    def __init__(
        self,
        problem,
        board,
        agents: dict,
        options: Options,
        config: Phase67Config,
        *,
        recovery: RecoveryLimits = RecoveryLimits(),
        router=None,
        actor_models: dict | None = None,
        memory_journal_path: Path | None = None,
        cancelled=lambda: False,
        started: float | None = None,
    ):
        self.problem = problem
        self.board = board
        self.agents = agents
        self.options = options
        self.config = config
        self.recovery = recovery
        self.router = router
        self.actor_models = dict(actor_models or {})
        self.cancelled = cancelled
        self.started = time.monotonic() if started is None else started
        self.deadline = self.started + config.end_to_end_seconds
        self.domains = Domains(problem, options.indexed)
        self.indexes = dependencies(problem)
        self.memory = EpisodicMemory(problem.snapshot.fingerprint, config.run_id, journal_path=memory_journal_path)

        # Stable conflict identity counter: (actor, frozenset(target_unscheduled_events)) -> attempts count
        # Does NOT reset by renaming scope, model, or revision!
        self.conflict_attempts: dict[tuple, int] = {}
        self.conflict_transitions: list[dict] = []
        self.confirmed_failed_scopes: dict[tuple, list[tuple[str, ...]]] = {}

        self.operations: list[dict] = []
        self.portfolio_logs: list[dict] = []
        self.causal_logs: list[dict] = []
        self.triggers: list[dict] = []
        self.handoffs: list[dict] = []
        self.deferred_batches: list[dict] = []
        self.inference_events: list[dict] = []
        self.native_calls = 0
        self.inference_calls = 0
        self.solver_only_s = 0.0
        self.inference_wall_s = 0.0
        self.first_valid_s = 0.0 if board.quality else None
        self._inv_seq = 0

    def guard(self) -> str | None:
        if self.cancelled():
            return "CANCELLED"
        if time.monotonic() >= self.deadline:
            return "WALL_LIMIT"
        if len(self.operations) >= self.options.operations:
            return "OPERATION_LIMIT"
        if self.native_calls >= self.recovery.native:
            return "NATIVE_LIMIT"
        return None

    @staticmethod
    def stable_conflict_key(actor: str, target_events: tuple[str, ...]) -> tuple:
        return (actor, tuple(sorted(target_events)))

    def conflict_id_str(self, key: tuple) -> str:
        return sha256(f"{key[0]}:{','.join(key[1])}".encode()).hexdigest()[:16]

    def remaining_conflict_attempts(self, key: tuple) -> int:
        return max(0, self.config.max_conflict_attempts - self.conflict_attempts.get(key, 0))

    def charge_conflict_attempt(self, key: tuple, *, reason: str, source: str, scope: tuple[str, ...]) -> int:
        self.conflict_attempts[key] = self.conflict_attempts.get(key, 0) + 1
        cnt = self.conflict_attempts[key]
        self.conflict_transitions.append(
            {
                "conflict_id": self.conflict_id_str(key),
                "actor": key[0],
                "attempt_number": cnt,
                "revision": self.board.revision,
                "reason": reason,
                "source": source,
                "scope_size": len(scope),
            }
        )
        return cnt

    def _solver_cfg_sig(self) -> str:
        prot = ",".join(sorted(self.board.protected))
        vetos = ",".join(sorted(a for a, ag in self.agents.items() if a in getattr(getattr(ag, "policy", None), "veto", ())))
        return f"s={self.options.seed}:t={self.config.scoped_solver_seconds}:p={sha256(f'{prot}|{vetos}'.encode()).hexdigest()[:12]}"

    def _commit_speculative_candidate(
        self,
        actor: str,
        candidate: dict,
        *,
        stage: str,
        decision_source: str,
        repair_status: str = "NONE",
        trigger_reason: str | None = None,
        compiler_used: bool = False,
        model_spec=None,
        request_id: str | None = None,
        conflict_key: tuple | None = None,
    ) -> dict:
        """Atomically commit a verified speculative candidate onto the live Board with fresh HostPolicy approvals."""
        if stop := self.guard():
            return {"outcome": stop, "committed": False}

        board = self.board
        base = board.state
        base_hash = fingerprint(base)
        scope = tuple(sorted(candidate["scope"]))
        owners = {self.problem.facts[e].course.owner_agent_id for e in scope}

        op_index = len(self.operations)
        row = {
            "op_index": op_index,
            "stage": stage,
            "decision_source": decision_source,
            "repair_status": repair_status,
            "trigger_reason": trigger_reason,
            "compiler_used": compiler_used,
            "approval_source": "SIMULATED_POLICY",
            "actor": actor,
            "model_id": model_spec.model_id if model_spec else None,
            "provider": model_spec.provider if model_spec else None,
            "request_id": request_id,
            "scope": list(scope),
            "scope_size": len(scope),
            "is_coalition": len(owners) > 1,
            "base_revision": board.revision,
            "base_hash": base_hash,
            "solver_status": candidate.get("solver_status"),
            "native_calls": candidate.get("native_calls", 0),
            "transaction": None,
            "missing_before": len(self.problem.facts) - len(base),
        }
        self.operations.append(row)

        if not candidate.get("admissible") or candidate.get("assignments") is None:
            outcome = candidate.get("speculative_tx") or candidate.get("solver_status") or "INFEASIBLE"
            row["transaction"] = outcome
            return {"outcome": outcome, "committed": False, "op_index": op_index}

        # Re-obtain fresh consents & approvals on live board (atomic CAS!)
        consents = {a: self.agents[a].scope_consent(scope, board) for a in owners}
        if actor not in owners or any(e not in consents[self.problem.facts[e].course.owner_agent_id] for e in scope):
            row["transaction"] = "SCOPE_DENIED"
            return {"outcome": "SCOPE_DENIED", "committed": False, "op_index": op_index}

        proposal = board.offer(actor, scope, candidate["assignments"])
        old = {a.event_id: a for a in base}
        changed = {a.event_id for a in proposal.assignments if old.get(a.event_id) != a}
        required = board.affected(changed) | owners
        approvals = {a: self.agents[a].approve(proposal, board) for a in required}
        tx_status = board.commit(
            proposal,
            approvals,
            scoped_consents=consents,
            cancelled=lambda: self.cancelled() or time.monotonic() >= self.deadline,
        )
        row.update(
            transaction=tx_status,
            revision_after=board.revision,
            last_hash=fingerprint(board.state),
            missing_after=len(self.problem.facts) - len(board.state),
            final_consents={a: v is not None for a, v in sorted(approvals.items())},
        )
        if tx_status == "COMMITTED" and len(board.state) == len(self.problem.facts) and self.first_valid_s is None:
            self.first_valid_s = time.monotonic() - self.started

        if self.config.use_memory and conflict_key is not None:
            self.memory.record(
                EpisodeRecord(
                    dataset_fp=self.problem.snapshot.fingerprint,
                    run_id=self.config.run_id,
                    actor=actor,
                    conflict_id=self.conflict_id_str(conflict_key),
                    revision=row["base_revision"],
                    state_hash=base_hash,
                    scope=scope,
                    objective=candidate["terms"].objective if candidate.get("terms") else "FEASIBILITY",
                    terms_key=EpisodicMemory.terms_signature(candidate["terms"]) if candidate.get("terms") else "{}",
                    solver_cfg_key=self._solver_cfg_sig(),
                    solver_status=str(candidate.get("solver_status") or "NONE"),
                    tx_status=tx_status,
                    veto_reason=tx_status if tx_status in DENIALS else None,
                    gain_delta=row["missing_before"] - row["missing_after"],
                    source=decision_source,
                    evidence_ids=(),
                    candidate_hash=candidate.get("candidate_hash"),
                    shareable=tx_status in ("INFEASIBLE", "SCOPE_DENIED", "CONSENT_DENIED"),
                )
            )

        return {"outcome": tx_status, "committed": tx_status == "COMMITTED", "op_index": op_index}

    def _run_branch_eval(self, actor: str, branch: CompiledBranch, conflict_key: tuple) -> dict:
        """Evaluate one compiled branch with memory dedup check and native call accounting."""
        base_hash = fingerprint(self.board.state)
        terms_key = EpisodicMemory.terms_signature(branch.terms)
        if self.config.use_memory:
            dup = self.memory.check_dedup(base_hash, branch.compiled_scope, terms_key, branch.terms.objective, self._solver_cfg_sig())
            if dup is not None:
                return {
                    "strategy_id": branch.strategy_id,
                    "operator": branch.operator,
                    "attribution": branch.attribution,
                    "scope": list(branch.compiled_scope),
                    "compiler_added_events": list(branch.compiler_added_events),
                    "solver_status": "MEMORY_DEDUP_SKIPPED",
                    "speculative_tx": "DUPLICATE_REQUEST",
                    "admissible": False,
                    "native_calls": 0,
                    "wall_s": 0.0,
                    "missing_after": len(self.problem.facts) - len(self.board.state),
                    "changed_count": 0,
                    "assignments": None,
                    "terms": branch.terms,
                }
        t0 = time.monotonic()
        ev = evaluate_branch_isolated(
            self.problem,
            self.board.state,
            self.board.revision,
            actor,
            branch,
            self.agents,
            self.domains,
            options=self.options,
            deadline=min(self.deadline, time.monotonic() + self.config.scoped_solver_seconds),
            cancelled=self.cancelled,
        )
        self.solver_only_s += time.monotonic() - t0
        self.native_calls += ev.get("native_calls", 0)
        if not ev["admissible"] and ev.get("solver_status") == "INFEASIBLE":
            self.confirmed_failed_scopes.setdefault(conflict_key, []).append(branch.compiled_scope)
        if self.config.use_memory and not ev["admissible"]:
            self.memory.record(
                EpisodeRecord(
                    dataset_fp=self.problem.snapshot.fingerprint,
                    run_id=self.config.run_id,
                    actor=actor,
                    conflict_id=self.conflict_id_str(conflict_key),
                    revision=self.board.revision,
                    state_hash=base_hash,
                    scope=branch.compiled_scope,
                    objective=branch.terms.objective,
                    terms_key=terms_key,
                    solver_cfg_key=self._solver_cfg_sig(),
                    solver_status=str(ev.get("solver_status") or "NONE"),
                    tx_status=str(ev.get("speculative_tx") or "FAILED"),
                    veto_reason=ev.get("speculative_tx") if ev.get("speculative_tx") in DENIALS else None,
                    gain_delta=0,
                    source=branch.attribution,
                    evidence_ids=branch.evidence_ids,
                    shareable=True,
                )
            )
        return ev

    def _query_r67_model(self, actor: str, ctx, stage: str, *, trigger_reason: str | None = None):
        """Invoke LLM with R67 closed stage schema, host-bound context, and <=max_schema_retries repairs."""
        model_spec = self.actor_models.get(actor)
        if self.router is None or model_spec is None:
            return None, "MODEL_UNAVAILABLE", "NONE", None, None

        schema = schema_for_stage(ctx, stage=stage)
        sys_prompt = R67_SYSTEM_PROMPTS[stage]
        last_fb = None
        last_req_id = None
        seen_invalid_digests = set()

        for attempt_idx in range(self.config.max_schema_retries + 1):
            if self.inference_calls >= self.config.max_inference_calls:
                return None, "INFERENCE_LIMIT", "NONE", last_req_id, model_spec
            if time.monotonic() >= self.deadline:
                return None, "WALL_LIMIT", "NONE", last_req_id, model_spec
            if self.cancelled():
                return None, "CANCELLED", "NONE", last_req_id, model_spec

            try:
                ctx.verify_live_binding(consume=False)
            except Rejection as exc:
                return None, exc.code, "NONE", last_req_id, model_spec

            obs_payload = dict(ctx.observation)
            if last_fb is not None:
                obs_payload["schema_repair_feedback"] = last_fb

            self.inference_calls += 1
            t0 = time.monotonic()
            resp = self.router.call(
                model_spec=model_spec,
                actor=actor,
                stage=stage,
                system_prompt=sys_prompt,
                observation=obs_payload,
                schema=schema,
                deadline=min(self.deadline, time.monotonic() + self.config.per_request_timeout_s),
                data_kind=self.problem.snapshot.manifest.data_kind,
                allow_external_synthetic=self.config.allow_external_synthetic,
                revision=ctx.revision,
                state_hash=ctx.state_hash,
                trigger_reason=trigger_reason,
            )
            self.inference_wall_s += time.monotonic() - t0
            last_req_id = resp.request_id

            err = None
            decoded = None
            err_class = None
            if resp.error_category:
                err_class = "TRANSPORT_FAILURE"
                err = Rejection(
                    resp.error_category,
                    "$",
                    resp.error_details or "Transport failure.",
                    repairable=resp.error_category in ("INVALID_JSON", "TRUNCATED_JSON", "MISSING_FINAL_RESPONSE"),
                )
            else:
                try:
                    decoded = decode_r67_response(resp.final_text or "", ctx)
                except Rejection as exc:
                    err = exc
                    err_class = "STALE_RESPONSE" if exc.code in ("STALE_OBSERVATION", "NONCE_REPLAY") else "SCHEMA_FAILURE"

            raw_digest = sha256((resp.final_text or "").encode("utf-8")).hexdigest()[:16] if resp.final_text else None
            self.inference_events.append(
                {
                    "request_id": resp.request_id,
                    "observation_id": ctx.observation_id,
                    "nonce": ctx.nonce,
                    "actor": actor,
                    "stage": stage,
                    "attempt_index": attempt_idx,
                    "model_id": model_spec.model_id,
                    "actual_model": resp.actual_model,
                    "provider": model_spec.provider,
                    "revision": ctx.revision,
                    "trigger_reason": trigger_reason,
                    "error_class": err_class,
                    "error_code": err.code if err else None,
                    "decoded_kind": decoded.kind if decoded else None,
                    "wall_s": resp.wall_s,
                    "input_tokens": resp.input_tokens,
                    "output_tokens": resp.output_tokens,
                }
            )

            if err is None and decoded is not None:
                ctx.verify_live_binding(consume=True)
                repair_status = "REPAIRED" if attempt_idx > 0 else "FIRST_PASS"
                return decoded, "OK", repair_status, last_req_id, model_spec

            # Stop immediately on repeated identical invalid reply (P0-A invariant)
            if raw_digest and raw_digest in seen_invalid_digests:
                return None, "REPEATED_INVALID_RESPONSE", "FAILED", last_req_id, model_spec
            if raw_digest:
                seen_invalid_digests.add(raw_digest)

            if not err.repairable or attempt_idx >= self.config.max_schema_retries:
                return None, err.code, "FAILED", last_req_id, model_spec

            last_fb = err.feedback(ctx.revision, self.config.max_schema_retries - attempt_idx)

        return None, "SCHEMA_RETRY_EXHAUSTED", "FAILED", last_req_id, model_spec

    def _run_llm_episode(
        self,
        actor: str,
        focus_owned: tuple[str, ...],
        conflict_key: tuple,
        *,
        use_portfolio: bool,
        batch_meta: dict,
        initial_feedback: dict | None = None,
        trigger_reason: str | None = None,
    ) -> dict:
        """Execute a bounded R67-single or S67-portfolio LLM decision & replanning episode."""
        replans = 0
        feedback = initial_feedback
        cid = self.conflict_id_str(conflict_key)

        while True:
            if stop := self.guard():
                return {"status": stop, "committed": False}
            if self.remaining_conflict_attempts(conflict_key) <= 0:
                self.handoffs.append({"actor": actor, "conflict_id": cid, "revision": self.board.revision, "reason": "FIVE_ATTEMPT_LIMIT"})
                return {"status": "CONFLICT_ATTEMPT_LIMIT", "committed": False}

            graph = (
                build_conflict_evidence_graph(
                    self.problem,
                    self.board,
                    actor,
                    focus_owned,
                    self.domains,
                    indexes=self.indexes,
                    confirmed_failed_scopes=self.confirmed_failed_scopes.get(conflict_key),
                )
                if self.config.use_graph
                else None
            )
            # Without graph, still expose basic heuristic peer hints so scope expansion stays possible in ablation
            peer_cands = None
            if graph is None:
                from campusflow.phase6_6.contract import compute_peer_hints

                peer_cands = [e for e, _, _ in compute_peer_hints(self.problem, self.board, self.domains, focus_owned, indexes=self.indexes, max_peers=6)]

            stage = "PORTFOLIO_DECISION" if use_portfolio else "SCOPE_DECISION"
            self._inv_seq += 1
            budgets = {
                "solver_ops_left": max(0, self.options.operations - len(self.operations)),
                "inference_left": max(0, self.config.max_inference_calls - self.inference_calls),
                "conflict_attempts_left": self.remaining_conflict_attempts(conflict_key),
                "replans_left": max(0, self.config.max_strategic_replans - replans),
            }
            ctx_pre = build_r67_context(
                self.problem,
                self.board,
                actor,
                self.domains,
                stage=stage,
                focus_owned=focus_owned,
                mode="feasibility",
                evidence_graph=graph,
                peer_candidates=peer_cands,
                budgets=budgets,
                feedback=feedback,
                max_scope=self.config.max_scope,
                max_strategies=self.config.max_strategies,
                invocation_seq=self._inv_seq,
                batch_meta=batch_meta,
            )
            mem_hints = (
                self.memory.retrieve(actor, cid, focus_owned, current_revision=self.board.revision, event_to_ref=ctx_pre.event_to_ref, k=5)
                if self.config.use_memory
                else []
            )
            ctx = (
                build_r67_context(
                    self.problem,
                    self.board,
                    actor,
                    self.domains,
                    stage=stage,
                    focus_owned=focus_owned,
                    mode="feasibility",
                    evidence_graph=graph,
                    memory_summary=mem_hints,
                    peer_candidates=peer_cands,
                    budgets=budgets,
                    feedback=feedback,
                    max_scope=self.config.max_scope,
                    max_strategies=self.config.max_strategies,
                    invocation_seq=self._inv_seq,
                    batch_meta=batch_meta,
                )
                if mem_hints
                else ctx_pre
            )

            decoded, status, repair_status, req_id, model_spec = self._query_r67_model(
                actor, ctx, stage, trigger_reason=trigger_reason
            )
            if decoded is None:
                return {"status": status, "committed": False, "request_id": req_id}

            # Compile into 1..3 CompiledBranches
            compiled: list[CompiledBranch] = []
            if isinstance(decoded, R67ScopeRequest):
                compiled.append(
                    CompiledBranch(
                        strategy_id="S1",
                        operator="EXPLICIT_SCOPE",
                        seed_events=decoded.scope,
                        compiled_scope=decoded.scope,
                        compiler_added_events=(),
                        terms=decoded.terms,
                        exclude_offers=decoded.exclude_offers,
                        evidence_ids=decoded.evidence_ids,
                        tradeoff="MAX_FEASIBILITY",
                        attribution="MOCK" if model_spec.provider == "mock" else ("LLM_FEEDBACK_REPLAN" if replans > 0 else "LLM_FIRST_PASS"),
                    )
                )
            elif isinstance(decoded, R67StrategyPortfolio):
                g_for_comp = graph or build_conflict_evidence_graph(self.problem, self.board, actor, focus_owned, self.domains, indexes=self.indexes)
                base_attr = "MOCK" if model_spec.provider == "mock" else "MODEL_AUTHORED_PORTFOLIO"
                for br in decoded.strategies:
                    try:
                        compiled.append(
                            compile_strategy_branch(
                                self.problem,
                                self.board,
                                actor,
                                br,
                                g_for_comp,
                                max_scope=self.config.max_scope,
                                max_owners=self.config.max_owners,
                                max_extras=self.config.max_extras,
                                base_attribution=base_attr,
                            )
                        )
                    except ValueError:
                        continue

            if not compiled:
                return {"status": "NO_COMPILABLE_STRATEGY", "committed": False}

            # Capture exact pre-state for causal replay on synthetic fixtures
            pre_state = self.board.state
            pre_rev = self.board.revision

            # Speculatively evaluate all branches in portfolio (each branch counts native calls!)
            evals = []
            for br in compiled:
                if self.guard():
                    break
                evals.append(self._run_branch_eval(actor, br, conflict_key))

            winner = rank_speculative_candidates(evals, quality=False)
            self.portfolio_logs.append(
                {
                    "actor": actor,
                    "revision": pre_rev,
                    "stage": stage,
                    "trigger_reason": trigger_reason,
                    "request_id": req_id,
                    "model_id": model_spec.model_id,
                    "branches": [{k: v for k, v in e.items() if k not in ("assignments", "consents", "owners", "terms")} for e in evals],
                    "selected_strategy_id": winner["strategy_id"] if winner else None,
                    "selector": "DETERMINISTIC_RANKER",
                }
            )
            if self.problem.snapshot.manifest.data_kind == "synthetic" and (use_portfolio or len(compiled[0].compiled_scope) > len(focus_owned)):
                self.causal_logs.append(
                    causal_replay_portfolio(
                        self.problem,
                        pre_state,
                        pre_rev,
                        actor,
                        focus_owned,
                        compiled,
                        self.agents,
                        self.domains,
                        options=self.options,
                        max_scope=self.config.max_scope,
                    )
                )

            if winner is not None:
                src = winner["attribution"]
                if repair_status == "REPAIRED" and src == "LLM_FIRST_PASS":
                    src = "LLM_REPAIRED"
                tx_res = self._commit_speculative_candidate(
                    actor,
                    winner,
                    stage="COALITION" if len({self.problem.facts[e].course.owner_agent_id for e in winner["scope"]}) > 1 else "OWNER",
                    decision_source=src,
                    repair_status=repair_status,
                    trigger_reason=trigger_reason,
                    compiler_used=bool(winner.get("compiler_added_events")),
                    model_spec=model_spec,
                    request_id=req_id,
                    conflict_key=conflict_key,
                )
                if tx_res["committed"]:
                    return {"status": "COMMITTED", "committed": True, "source": src}
                fail_outcome = tx_res["outcome"]
            else:
                fail_outcome = evals[-1].get("speculative_tx", "INFEASIBLE") if evals else "INFEASIBLE"
                # Record failed operation cleanly
                self._commit_speculative_candidate(
                    actor,
                    evals[-1] if evals else {"scope": list(focus_owned), "admissible": False, "solver_status": "INFEASIBLE"},
                    stage="PORTFOLIO_FAILED" if use_portfolio else "OWNER",
                    decision_source=compiled[0].attribution,
                    repair_status=repair_status,
                    trigger_reason=trigger_reason,
                    model_spec=model_spec,
                    request_id=req_id,
                    conflict_key=conflict_key,
                )

            if fail_outcome in STOPS:
                return {"status": fail_outcome, "committed": False}

            if fail_outcome != "DUPLICATE_REQUEST":
                self.charge_conflict_attempt(conflict_key, reason=fail_outcome, source=compiled[0].attribution, scope=compiled[0].compiled_scope)

            if replans >= self.config.max_strategic_replans or self.remaining_conflict_attempts(conflict_key) <= 0:
                return {"status": fail_outcome, "committed": False}

            replans += 1
            feedback = {
                "outcome": "SCOPED_INFEASIBLE" if fail_outcome == "INFEASIBLE" else fail_outcome,
                "failed_scopes": [[ctx.event_to_ref[e] for e in b.compiled_scope if e in ctx.event_to_ref] for b in compiled],
                "remaining_replans": self.config.max_strategic_replans - replans,
                "remaining_conflict_attempts": self.remaining_conflict_attempts(conflict_key),
                "note": "Scoped attempt(s) did not commit (NOT global proof). Include different blocking peer events from evidence_graph or try a distinct operator/tradeoff.",
            }

    def run_feasibility(self) -> Result:
        """Execute feasibility across ordered actors under the configured Phase 6.7 arm_mode."""
        actors = order_actors(self.problem, self.domains, self.config.owner_order, self.options.seed)
        status = "FEASIBLE"
        first_failed = None

        for actor in actors:
            if stop := self.guard():
                status = stop
                break
            all_missing = sorted(set(self.problem.by_owner[actor]) - {a.event_id for a in self.board.state})
            if not all_missing:
                continue

            batches = chunk_events(all_missing, self.config.batch_size)
            stop_run = False
            for b_idx, batch in enumerate(batches):
                if stop := self.guard():
                    status = stop
                    stop_run = True
                    break
                still_missing = tuple(sorted(set(batch) - {a.event_id for a in self.board.state}))
                if not still_missing:
                    continue
                ckey = self.stable_conflict_key(actor, still_missing)
                batch_meta = {"batch_index": b_idx, "batch_total": len(batches), "chunked": len(batches) > 1}

                res_batch = self._solve_batch(actor, still_missing, ckey, batch_meta)
                if not res_batch["committed"]:
                    first_failed = first_failed or actor
                    if res_batch["status"] in STOPS or not self.config.defer_unresolved:
                        status = res_batch["status"]
                        stop_run = True
                        break
                    # Bounded defer mode: record unresolved batch and continue to next owner
                    self.deferred_batches.append({"actor": actor, "events": list(still_missing), "status": res_batch["status"]})
            if stop_run:
                break

        # If any deferred batches exist, schedule is incomplete (never claim FEASIBLE!)
        if self.deferred_batches and status == "FEASIBLE":
            status = "INCOMPLETE_DEFERRED"

        final = self.build_result(status)
        if final.valid and final.status not in {"CANCELLED"}:
            final.status = "FEASIBLE"
        elif not final.valid and final.status == "FEASIBLE":
            final.status = "INCOMPLETE_PARTIAL_SCOPE"
        final.metrics["first_failed_owner"] = first_failed
        return final

    def _solve_batch(self, actor: str, still_missing: tuple[str, ...], ckey: tuple, batch_meta: dict) -> dict:
        mode = self.config.arm_mode

        # 1. Pure strict LLM modes: R67_SINGLE or S67_PORTFOLIO (zero deterministic prelude/fallback!)
        if mode in ("R67_SINGLE", "S67_PORTFOLIO"):
            return self._run_llm_episode(
                actor,
                still_missing,
                ckey,
                use_portfolio=(mode == "S67_PORTFOLIO"),
                batch_meta=batch_meta,
            )

        # 2. Deterministic owner-only first for D67_SINGLE, D67_PORTFOLIO, H66, H67_NO_FALLBACK, H67_ROBUST
        owner_branch = CompiledBranch(
            strategy_id="D0",
            operator="EXPLICIT_SCOPE",
            seed_events=still_missing,
            compiled_scope=still_missing,
            compiler_added_events=(),
            terms=Terms(objective="FEASIBILITY"),
            exclude_offers=(),
            evidence_ids=(),
            tradeoff="MIN_MOVES",
            attribution="DETERMINISTIC",
        )
        ev0 = self._run_branch_eval(actor, owner_branch, ckey)
        tx0 = self._commit_speculative_candidate(actor, ev0, stage="OWNER", decision_source="DETERMINISTIC", conflict_key=ckey)
        if tx0["committed"]:
            return {"status": "COMMITTED", "committed": True}
        if tx0["outcome"] in STOPS:
            return {"status": tx0["outcome"], "committed": False}

        # Owner-only failed -> charge conflict attempt #1
        self.charge_conflict_attempt(ckey, reason=tx0["outcome"], source="DETERMINISTIC", scope=still_missing)
        graph = build_conflict_evidence_graph(
            self.problem,
            self.board,
            actor,
            still_missing,
            self.domains,
            indexes=self.indexes,
            confirmed_failed_scopes=self.confirmed_failed_scopes.get(ckey),
        )

        # 3. D67_SINGLE: deterministic coalition recovery up to 5-attempt stable cap
        if mode == "D67_SINGLE":
            return self._deterministic_recovery(actor, still_missing, ckey, source="DETERMINISTIC", trigger_reason=None)

        # 4. D67_PORTFOLIO: matched deterministic 3-branch portfolio using exact same graph & evaluator
        if mode == "D67_PORTFOLIO":
            d_branches = build_deterministic_portfolio(
                self.problem,
                self.board,
                actor,
                still_missing,
                graph,
                mode="feasibility",
                max_branches=self.config.max_strategies,
                max_scope=self.config.max_scope,
                max_owners=self.config.max_owners,
            )
            evals = [self._run_branch_eval(actor, b, ckey) for b in d_branches if not self.guard()]
            winner = rank_speculative_candidates(evals, quality=False)
            if winner:
                tx = self._commit_speculative_candidate(actor, winner, stage="COALITION", decision_source="DETERMINISTIC", conflict_key=ckey)
                if tx["committed"]:
                    return {"status": "COMMITTED", "committed": True}
            self.charge_conflict_attempt(ckey, reason="PORTFOLIO_NO_CANDIDATE", source="DETERMINISTIC", scope=still_missing)
            # Continue remaining recovery attempts within 5-attempt cap
            return self._deterministic_recovery(actor, still_missing, ckey, source="DETERMINISTIC", trigger_reason=None)

        # 5. H66 control: trigger LLM IMMEDIATELY after failed owner-only (before deterministic coalition), NO fallback
        if mode == "H66":
            trig = "H66_OWNER_BLOCKED"
            self.triggers.append({"actor": actor, "revision": self.board.revision, "trigger": trig, "initial_outcome": tx0["outcome"]})
            return self._run_llm_episode(
                actor,
                still_missing,
                ckey,
                use_portfolio=False,
                batch_meta=batch_meta,
                initial_feedback={"outcome": tx0["outcome"], "note": "Deterministic owner-only failed; propose coalition scope."},
                trigger_reason=trig,
            )

        # 6. H67_NO_FALLBACK and H67_ROBUST escalation ladder:
        #    Step A: Bounded simple deterministic coalition (top 1-2 blocker scopes, each counts as attempt!)
        simple_scopes = list(recovery_scopes(self._recovery_shim(), set(still_missing), self.indexes))[: self.config.h67_simple_coalition_attempts]
        last_det_outcome = tx0["outcome"]
        for scope, _blockers in simple_scopes:
            if stop := self.guard():
                return {"status": stop, "committed": False}
            if self.remaining_conflict_attempts(ckey) <= 0:
                break
            if len(scope) > self.config.max_scope:
                continue
            br = CompiledBranch(
                strategy_id="D_COAL",
                operator="EXPLICIT_SCOPE",
                seed_events=scope,
                compiled_scope=scope,
                compiler_added_events=(),
                terms=Terms(objective="FEASIBILITY"),
                exclude_offers=(),
                evidence_ids=(),
                tradeoff="MIN_MOVES",
                attribution="DETERMINISTIC",
            )
            ev = self._run_branch_eval(actor, br, ckey)
            tx = self._commit_speculative_candidate(actor, ev, stage="COALITION", decision_source="DETERMINISTIC", conflict_key=ckey)
            if tx["committed"]:
                return {"status": "COMMITTED", "committed": True}
            last_det_outcome = tx["outcome"]
            if last_det_outcome in STOPS:
                return {"status": last_det_outcome, "committed": False}
            if last_det_outcome != "DUPLICATE_REQUEST":
                self.charge_conflict_attempt(ckey, reason=last_det_outcome, source="DETERMINISTIC", scope=scope)

        #    Step B: Persistent conflict -> trigger LLM strategy portfolio!
        if self.remaining_conflict_attempts(ckey) <= 0:
            self.handoffs.append({"actor": actor, "conflict_id": self.conflict_id_str(ckey), "revision": self.board.revision, "reason": "FIVE_ATTEMPT_LIMIT"})
            return {"status": "CONFLICT_ATTEMPT_LIMIT", "committed": False}

        trig = "H67_VETO_PERSISTENT" if last_det_outcome in DENIALS else "H67_PERSISTENT_CHAIN_BLOCKED"
        self.triggers.append({"actor": actor, "revision": self.board.revision, "trigger": trig, "after_simple_coalitions": len(simple_scopes)})
        llm_res = self._run_llm_episode(
            actor,
            still_missing,
            ckey,
            use_portfolio=True,
            batch_meta=batch_meta,
            initial_feedback={
                "outcome": last_det_outcome,
                "note": "Owner-only and simple 1-peer deterministic coalitions failed. Propose a 1..3 strategy portfolio exploring deeper peers or alternative rooms/constraints from evidence_graph.",
            },
            trigger_reason=trig,
        )
        if llm_res["committed"] or llm_res["status"] in STOPS:
            return llm_res

        #    Step C: H67_NO_FALLBACK stops here; H67_ROBUST may run explicit separately labeled HYBRID_FALLBACK within remaining 5-attempt cap!
        if mode == "H67_NO_FALLBACK":
            return llm_res

        fb_res = self._deterministic_recovery(actor, still_missing, ckey, source="HYBRID_FALLBACK", trigger_reason=trig)
        if not fb_res["committed"]:
            self.handoffs.append({"actor": actor, "conflict_id": self.conflict_id_str(ckey), "revision": self.board.revision, "reason": f"HANDOFF_{fb_res['status']}"})
        return fb_res

    def _deterministic_recovery(self, actor: str, still_missing: tuple[str, ...], ckey: tuple, *, source: str, trigger_reason: str | None) -> dict:
        last_outcome = "LOCAL_STAGNATION"
        for scope, _blockers in recovery_scopes(self._recovery_shim(), set(still_missing), self.indexes):
            if stop := self.guard():
                return {"status": stop, "committed": False}
            if self.remaining_conflict_attempts(ckey) <= 0:
                return {"status": "CONFLICT_ATTEMPT_LIMIT", "committed": False}
            if len(scope) > self.config.max_scope:
                continue
            br = CompiledBranch(
                strategy_id="D_REC",
                operator="EXPLICIT_SCOPE",
                seed_events=scope,
                compiled_scope=scope,
                compiler_added_events=(),
                terms=Terms(objective="FEASIBILITY"),
                exclude_offers=(),
                evidence_ids=(),
                tradeoff="MIN_MOVES",
                attribution=source,
            )
            ev = self._run_branch_eval(actor, br, ckey)
            if ev.get("speculative_tx") == "DUPLICATE_REQUEST":
                continue
            tx = self._commit_speculative_candidate(actor, ev, stage="COALITION", decision_source=source, trigger_reason=trigger_reason, conflict_key=ckey)
            last_outcome = tx["outcome"]
            if tx["committed"]:
                return {"status": "COMMITTED", "committed": True}
            if last_outcome in STOPS | DENIALS:
                return {"status": last_outcome, "committed": False}
            self.charge_conflict_attempt(ckey, reason=last_outcome, source=source, scope=scope)
        return {"status": self.guard() or ("CONFLICT_ATTEMPT_LIMIT" if self.remaining_conflict_attempts(ckey) <= 0 else last_outcome), "committed": False}

    def _recovery_shim(self):
        return type(
            "_Shim",
            (),
            {
                "p": self.problem,
                "board": self.board,
                "domains": self.domains,
                "limits": self.recovery,
                "guard": self.guard,
            },
        )()

    def build_result(self, status: str) -> Result:
        final = validate_schedule(self.problem, self.board.state)
        by_src = {}
        commits_by_src = {}
        for op in self.operations:
            s = op["decision_source"]
            by_src[s] = by_src.get(s, 0) + 1
            if op.get("transaction") == "COMMITTED":
                commits_by_src[s] = commits_by_src.get(s, 0) + 1
        metrics = {
            "arm_mode": self.config.arm_mode,
            "owner_order": self.config.owner_order,
            "batch_size": self.config.batch_size,
            "use_graph": self.config.use_graph,
            "use_memory": self.config.use_memory,
            "operations": self.operations,
            "logical_requests": len(self.operations),
            "native_calls": self.native_calls,
            "inference_calls": self.inference_calls,
            "inference_events": self.inference_events,
            "revisions": self.board.history,
            "first_valid_s": self.first_valid_s,
            "wall_s": time.monotonic() - self.started,
            "solver_only_s": self.solver_only_s,
            "inference_wall_s": self.inference_wall_s,
            "missing": list(final.missing),
            "operations_by_source": by_src,
            "commits_by_source": commits_by_src,
            "triggers": self.triggers,
            "hybrid_triggered": bool(self.triggers),
            "handoffs": self.handoffs,
            "deferred_batches": self.deferred_batches,
            "conflict_transitions": self.conflict_transitions,
            "max_conflict_attempts_observed": max(self.conflict_attempts.values(), default=0),
            "memory_stats": dict(self.memory.stats),
            "portfolio_logs": self.portfolio_logs,
            "causal_logs": self.causal_logs,
        }
        return Result(status, self.board.state, metrics, final)


def run_phase67_feasibility(
    problem,
    *,
    mode: str,
    agents: dict | None = None,
    options: Options = Options(seed=67),
    config: Phase67Config = Phase67Config(),
    recovery: RecoveryLimits = RecoveryLimits(),
    protected=(),
    router=None,
    actor_models: dict | None = None,
    memory_journal_path: Path | None = None,
    cancelled=lambda: False,
) -> Result:
    started = time.monotonic()
    if agents is None or set(agents) != set(problem.by_owner):
        return Result("BLOCKED_CONSENT_POLICY")
    if mode == "fresh" and problem.locks:
        return Result("FRESH_BLOCKED_BY_LOCKS")
    if mode not in ("fresh", "replan") or (mode == "replan" and problem.existing is None):
        return Result("UNSUPPORTED_MODE_OR_MISSING_SCHEDULE")
    if fixed_conflicts(problem, problem.locks):
        return Result("LOCK_CONFLICT")
    board = Board(problem, tuple(problem.locks.values()), protected=protected)
    runner = Phase67Runner(
        problem,
        board,
        agents,
        options,
        config,
        recovery=recovery,
        router=router,
        actor_models=actor_models,
        memory_journal_path=memory_journal_path,
        cancelled=cancelled,
        started=started,
    )
    return runner.run_feasibility()
