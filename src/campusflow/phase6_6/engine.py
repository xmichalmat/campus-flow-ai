"""Phase 6.6 public-runtime decision loop: D66 deterministic, STRICT_LLM, HYBRID_TRIGGERED, and MOCK."""
from dataclasses import asdict, dataclass, field
from hashlib import sha256
import json
import time

from campusflow.phase6_2.contract import Rejection
from campusflow.phase6_4.checker import validate_schedule
from campusflow.phase6_4.planning import Board, fingerprint, measure
from campusflow.phase6_4.solver import Domains, Options, Result, Terms, fixed_conflicts, solve_scope
from campusflow.phase6_5.planning import RecoveryLimits, dependencies, recovery_scopes

from .contract import (
    SYSTEM_PROMPT,
    EscalateAction,
    EvidenceAction,
    ObservationContext,
    RejectOfferAction,
    ScopeAction,
    SelectOfferAction,
    build_observation,
    compute_peer_hints,
    strictly_load_json,
)
from .quality import ExtendedQualityProfile, Floor8FairBoard, extended_summarize, floor8_pareto_profile

STOPS = {"CANCELLED", "WALL_LIMIT", "OPERATION_LIMIT", "NATIVE_LIMIT", "INFERENCE_LIMIT"}
DENIALS = {"CONSENT_DENIED", "SCOPE_DENIED"}
RECOVERABLE_SOLVER = {"INFEASIBLE", "INDEPENDENT_REJECTION", "RESOURCE_LIMIT", "MODEL_BUILD_LIMIT", "UNKNOWN", "NO_PROGRESS"}


@dataclass(frozen=True)
class PolicyConfig:
    """Preregistered policy and recovery configuration for Phase 6.6 runs."""

    policy_mode: str = "DETERMINISTIC"  # DETERMINISTIC | STRICT_LLM | HYBRID_TRIGGERED | MOCK
    owner_order: str = "asc"  # asc | desc | constraint_first | seeded
    batch_size: int = 6  # Deterministic chunking size for large owners (0 = full unchunked owner scope)
    max_scope: int = 12  # Maximum events in one strategic scope request
    max_schema_retries: int = 1  # <=1 corrective schema retry per decision
    max_strategic_replans: int = 2  # <=2 strategic replans after failed solver/veto per decision
    max_conflict_attempts: int = 5  # <=5 recurrent unsuccessful negotiation attempts per stable conflict identity
    max_evidence_pages: int = 2  # Bounded domain paging calls per decision
    max_inference_calls: int = 32  # Run-level inference cap including repairs
    per_request_timeout_s: float = 45.0
    scoped_solver_seconds: float = 4.0
    end_to_end_seconds: float = 180.0
    hybrid_quality_stagnation_k: int = 2  # Trigger LLM in quality mode after K consecutive no-gain ops
    hybrid_allow_fallback: bool = False  # If True, separately logs HYBRID_FALLBACK after failed LLM
    allow_external_synthetic: bool = False  # Must be explicitly True for remote synthetic arms
    explicit_offer_selection: bool = False  # If True, LLM explicitly emits SELECT_OFFER/REJECT_OFFER after solve

    def __post_init__(self):
        if self.policy_mode not in ("DETERMINISTIC", "STRICT_LLM", "HYBRID_TRIGGERED", "MOCK"):
            raise ValueError("invalid policy_mode")
        if self.owner_order not in ("asc", "desc", "constraint_first", "seeded"):
            raise ValueError("invalid owner_order")
        if not (0 <= self.max_schema_retries <= 2 and 0 <= self.max_strategic_replans <= 4 and 1 <= self.max_conflict_attempts <= 5):
            raise ValueError("invalid retry/replan/conflict caps")


def order_actors(problem, domains: Domains, mode: str, seed: int) -> list[str]:
    """Deterministic actor ordering (asc, desc, constraint_first, or seeded)."""
    actors = sorted(problem.by_owner)
    if mode == "asc":
        return actors
    if mode == "desc":
        return list(reversed(actors))
    if mode == "constraint_first":
        # Tightest average placement domain first, then larger owned count, then lexical tie-break
        def key(a):
            evs = problem.by_owner[a]
            avg_dom = sum(len(domains.get(e)) for e in evs) / max(1, len(evs))
            return (avg_dom, -len(evs), a)

        return sorted(actors, key=key)
    if mode == "seeded":
        return sorted(actors, key=lambda a: sha256(f"{seed}:{a}".encode("utf-8")).hexdigest())
    raise ValueError(f"unsupported owner_order: {mode}")


def assign_actor_models(actor_ids, model_specs: list, *, seed: int = 66, rotation: int = 0) -> dict:
    """Stable, balanced, deterministic assignment of models to sorted actors."""
    if not model_specs:
        return {}
    ordered = sorted(actor_ids)
    # Deterministic assignment fixed by sorted actor ID and rotation/seed
    n = len(model_specs)
    return {a: model_specs[(i + rotation) % n] for i, a in enumerate(ordered)}


def chunk_events(events: list[str], batch_size: int) -> list[tuple[str, ...]]:
    """Deterministic non-losing chunking for large owners. batch_size=0 returns single full chunk."""
    ordered = sorted(events)
    if not ordered:
        return []
    if batch_size <= 0 or len(ordered) <= batch_size:
        return [tuple(ordered)]
    return [tuple(ordered[i : i + batch_size]) for i in range(0, len(ordered), batch_size)]


class Phase66Run:
    """Public-runtime scheduling runner with injectable LLM/hybrid/deterministic strategic decisions."""

    def __init__(
        self,
        problem,
        board,
        agents: dict,
        options: Options,
        config: PolicyConfig,
        *,
        recovery: RecoveryLimits = RecoveryLimits(),
        router=None,
        actor_models: dict | None = None,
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
        self.deadline = self.started + min(config.end_to_end_seconds, max(options.seconds, config.end_to_end_seconds))
        self.solver_only_s = 0.0
        self.inference_wall_s = 0.0
        self.domains = Domains(problem, options.indexed)
        self.indexes = dependencies(problem)
        self.operations: list[dict] = []
        self.inference_events: list[dict] = []
        self.seen_requests: set[tuple] = set()
        self.conflict_attempts: dict[tuple, int] = {}
        self.native_calls = 0
        self.inference_calls = 0
        self.first_valid_s = 0.0 if board.quality else None
        self.offers: dict[str, dict] = {}
        self.rejected_offers: set[str] = set()
        self.trigger_log: list[dict] = []
        self.handoffs: list[dict] = []
        self.actor_histories: dict[str, list[dict]] = {a: [] for a in problem.by_owner}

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

    def _conflict_key(self, actor: str, focus_events: tuple[str, ...]) -> tuple:
        return (actor, tuple(sorted(focus_events)), fingerprint(self.board.state))

    def _remaining_conflict_attempts(self, actor: str, focus_events: tuple[str, ...]) -> int:
        used = self.conflict_attempts.get(self._conflict_key(actor, focus_events), 0)
        return max(0, self.config.max_conflict_attempts - used)

    def _record_conflict_attempt(self, actor: str, focus_events: tuple[str, ...]) -> int:
        key = self._conflict_key(actor, focus_events)
        self.conflict_attempts[key] = self.conflict_attempts.get(key, 0) + 1
        return self.conflict_attempts[key]

    def _evaluate_scope_action(
        self,
        actor: str,
        action: ScopeAction,
        *,
        stage: str,
        decision_source: str,
        model_spec=None,
        request_id: str | None = None,
        trigger_reason: str | None = None,
        auto_propose: bool = True,
    ) -> dict:
        """Execute one validated ScopeAction through HostPolicy scope_consent, CP-SAT, and optional atomic commit."""
        if stop := self.guard():
            return {"outcome": stop, "committed": False}

        board, problem = self.board, self.problem
        base = board.state
        base_hash = fingerprint(base)
        req_id = action.request_identity(base_hash)
        if req_id in self.seen_requests:
            return {"outcome": "DUPLICATE_REQUEST", "committed": False, "note": "Exact request already evaluated in this state."}
        self.seen_requests.add(req_id)

        scope = tuple(sorted(action.scope))
        owners = {problem.facts[e].course.owner_agent_id for e in scope}
        op_index = len(self.operations)
        row = {
            "op_index": op_index,
            "stage": stage,
            "decision_source": decision_source,
            "approval_source": "SIMULATED_POLICY",
            "actor": actor,
            "model_id": model_spec.model_id if model_spec else None,
            "provider": model_spec.provider if model_spec else None,
            "transport_mode": model_spec.transport_mode if model_spec else None,
            "request_id": request_id,
            "trigger_reason": trigger_reason,
            "scope": list(scope),
            "scope_owners": sorted(owners),
            "is_coalition": len(owners) > 1,
            "terms": {
                "avoid_slots": [list(s) for s in sorted(action.terms.avoid_slots)],
                "protect_events": sorted(action.terms.protect_events),
                "required_room": action.terms.required_room,
                "max_mandatory_moves": action.terms.max_mandatory_moves,
                "objective": action.terms.objective,
            },
            "exclude_offers": list(action.exclude_offers),
            "base_revision": board.revision,
            "base_hash": base_hash,
            "missing_before": len(problem.facts) - len(base),
            "native_calls": 0,
            "transaction": None,
            "solver_status": None,
            "offer_id": None,
            "causal_pre_state": [a.model_dump() for a in base] if problem.snapshot.manifest.data_kind == "synthetic" else None,
        }
        self.operations.append(row)

        # 1. Trusted host search authorization (separate from final approval!)
        consents = {a: self.agents[a].scope_consent(scope, board) for a in owners}
        row["scope_consents"] = {a: sorted(v) for a, v in consents.items()}
        if actor not in owners or any(e not in consents[problem.facts[e].course.owner_agent_id] for e in scope):
            row["transaction"] = "SCOPE_DENIED"
            return {"outcome": "SCOPE_DENIED", "committed": False, "op_index": op_index}

        # 2. Prepare terms & exclusions for CP-SAT
        effective_terms = action.terms
        if board.quality and effective_terms.max_mandatory_moves is None:
            effective_terms = Terms(
                avoid_slots=action.terms.avoid_slots,
                protect_events=action.terms.protect_events,
                required_room=action.terms.required_room,
                max_mandatory_moves=0,
                objective=action.terms.objective,
            )
        excluded_tuples = tuple(self.offers[oid]["scope_assignments"] for oid in action.exclude_offers if oid in self.offers)
        scoped_deadline = min(self.deadline, time.monotonic() + self.config.scoped_solver_seconds)

        t0 = time.monotonic()
        solver_res = solve_scope(
            problem,
            scope,
            (a for a in base if a.event_id not in scope),
            options=self.options,
            domains=self.domains,
            deadline=scoped_deadline,
            terms=effective_terms,
            reference=base,
            excluded=excluded_tuples,
            quality_target=measure(problem, base)["potential"] if board.quality else None,
            pareto=bool(board.quality and board.quality.mode == "pareto"),
            cancelled=self.cancelled,
        )
        self.solver_only_s += time.monotonic() - t0
        solver_metrics = dict(solver_res.metrics)
        solver_metrics["scope_size"] = solver_metrics.pop("scope", len(scope))
        row.update(solver_metrics, solver_status=solver_res.status)
        self.native_calls += solver_res.metrics.get("native_calls", 0)

        if not solver_res.assignments:
            row["transaction"] = solver_res.status
            return {
                "outcome": solver_res.status,
                "committed": False,
                "op_index": op_index,
                "solver_status": solver_res.status,
            }

        if not board.quality and len(solver_res.assignments) <= len(base):
            row["transaction"] = "NO_PROGRESS"
            return {"outcome": "NO_PROGRESS", "committed": False, "op_index": op_index, "solver_status": solver_res.status}

        proposal = board.offer(actor, scope, solver_res.assignments)
        old = {a.event_id: a for a in base}
        changed = {a.event_id for a in proposal.assignments if old.get(a.event_id) != a}
        pot_before = measure(problem, base)["potential"] if board.quality else None
        pot_after = measure(problem, proposal.assignments)["potential"] if board.quality else None
        scope_assignments = tuple(a for a in proposal.assignments if a.event_id in scope)
        offer_rec = {
            "offer_id": proposal.offer_id,
            "proposal": proposal,
            "actor": actor,
            "scope": scope,
            "owners": owners,
            "consents": consents,
            "scope_assignments": scope_assignments,
            "changed": changed,
            "changed_count": len(changed),
            "missing_after": len(problem.facts) - len(proposal.assignments),
            "potential_before": pot_before,
            "potential_after": pot_after,
            "revision": board.revision,
            "state_hash": base_hash,
            "status": "OPEN",
            "op_index": op_index,
        }
        self.offers[proposal.offer_id] = offer_rec
        row["offer_id"] = proposal.offer_id

        if not auto_propose:
            row["transaction"] = "OFFER_READY"
            return {
                "outcome": "OFFER_READY",
                "committed": False,
                "offer_id": proposal.offer_id,
                "op_index": op_index,
                "solver_status": solver_res.status,
            }

        return self._propose_and_commit(proposal.offer_id, row)

    def _propose_and_commit(self, offer_id: str, row: dict) -> dict:
        """Obtain final approvals from affected parties + owners and atomically commit on Board."""
        rec = self.offers[offer_id]
        proposal = rec["proposal"]
        board = self.board
        required = board.affected(rec["changed"]) | rec["owners"]
        approvals = {a: self.agents[a].approve(proposal, board) for a in required}
        row["final_consents"] = {a: v is not None for a, v in sorted(approvals.items())}
        status = board.commit(
            proposal,
            approvals,
            scoped_consents=rec["consents"],
            cancelled=lambda: self.cancelled() or time.monotonic() >= self.deadline,
        )
        rec["status"] = status
        row.update(
            transaction=status,
            revision_after=board.revision,
            last_hash=fingerprint(board.state),
            missing_after=len(self.problem.facts) - len(board.state),
        )
        if status == "COMMITTED" and len(board.state) == len(self.problem.facts) and self.first_valid_s is None:
            self.first_valid_s = time.monotonic() - self.started
        return {
            "outcome": status,
            "committed": status == "COMMITTED",
            "offer_id": offer_id,
            "op_index": row["op_index"],
            "solver_status": row.get("solver_status"),
        }

    def _query_model_decision(
        self,
        actor: str,
        ctx: ObservationContext,
        stage: str,
        trigger_reason: str | None = None,
    ):
        """Invoke model with <=max_schema_retries parser/semantic repair. Never silently falls back."""
        model_spec = self.actor_models.get(actor)
        if self.router is None or model_spec is None:
            return None, "MODEL_UNAVAILABLE", None, None

        schema_retries = 0
        last_feedback = None
        last_request_id = None
        for attempt_idx in range(self.config.max_schema_retries + 1):
            if self.inference_calls >= self.config.max_inference_calls:
                return None, "INFERENCE_LIMIT", last_request_id, model_spec
            if time.monotonic() >= self.deadline:
                return None, "WALL_LIMIT", last_request_id, model_spec
            if self.cancelled():
                return None, "CANCELLED", last_request_id, model_spec

            # Stale revision check before calling model
            if ctx.revision != self.board.revision or ctx.state_hash != fingerprint(self.board.state):
                return None, "STALE_OBSERVATION", last_request_id, model_spec

            obs_payload = dict(ctx.observation)
            if last_feedback is not None:
                obs_payload["schema_repair_feedback"] = last_feedback

            self.inference_calls += 1
            t0 = time.monotonic()
            resp = self.router.call(
                model_spec=model_spec,
                actor=actor,
                stage=stage,
                system_prompt=SYSTEM_PROMPT,
                observation=obs_payload,
                schema=ctx.compact_schema(),
                deadline=min(self.deadline, time.monotonic() + self.config.per_request_timeout_s),
                data_kind=self.problem.snapshot.manifest.data_kind,
                allow_external_synthetic=self.config.allow_external_synthetic,
                revision=ctx.revision,
                state_hash=ctx.state_hash,
                trigger_reason=trigger_reason,
            )
            self.inference_wall_s += time.monotonic() - t0
            last_request_id = resp.request_id

            parse_error = None
            decoded_action = None
            if resp.error_category:
                parse_error = Rejection(
                    resp.error_category,
                    "$",
                    resp.error_details or "Model transport error.",
                    repairable=resp.error_category in ("INVALID_JSON", "TRUNCATED_JSON", "MISSING_FINAL_RESPONSE"),
                )
            else:
                try:
                    raw_obj = strictly_load_json(resp.final_text or "")
                    decoded_action = ctx.decode(raw_obj)
                except Rejection as exc:
                    parse_error = exc

            self.inference_events.append(
                {
                    "request_id": resp.request_id,
                    "actor": actor,
                    "stage": stage,
                    "attempt_index": attempt_idx,
                    "model_id": model_spec.model_id,
                    "actual_model": resp.actual_model,
                    "provider": model_spec.provider,
                    "transport_mode": model_spec.transport_mode,
                    "revision": ctx.revision,
                    "trigger_reason": trigger_reason,
                    "error_code": parse_error.code if parse_error else None,
                    "decoded_kind": decoded_action.kind if decoded_action else None,
                    "wall_s": resp.wall_s,
                    "input_tokens": resp.input_tokens,
                    "output_tokens": resp.output_tokens,
                    "reasoning_tokens": resp.reasoning_tokens,
                }
            )
            self.actor_histories[actor].append(
                {
                    "revision": ctx.revision,
                    "stage": stage,
                    "request_id": resp.request_id,
                    "decoded_kind": decoded_action.kind if decoded_action else None,
                    "error_code": parse_error.code if parse_error else None,
                }
            )

            if parse_error is None and decoded_action is not None:
                source = "MOCK" if model_spec.provider == "mock" else ("LLM_SCHEMA_REPAIRED" if attempt_idx > 0 else "LLM_FIRST_PASS")
                return decoded_action, source, last_request_id, model_spec

            if not parse_error.repairable or schema_retries >= self.config.max_schema_retries:
                return None, parse_error.code, last_request_id, model_spec

            schema_retries += 1
            last_feedback = parse_error.feedback(ctx.revision, self.config.max_schema_retries - schema_retries)

        return None, "SCHEMA_RETRY_EXHAUSTED", last_request_id, model_spec

    def _run_llm_decision_cycle(
        self,
        actor: str,
        focus_owned: tuple[str, ...],
        *,
        mode: str,
        stage_prefix: str,
        batch_meta: dict | None = None,
        initial_feedback: dict | None = None,
        trigger_reason: str | None = None,
    ) -> dict:
        """
        Bounded LLM strategic decision & solver-feedback replanning cycle for one actor/focus batch.
        Respects <=max_strategic_replans per decision and <=max_conflict_attempts per stable conflict identity.
        """
        replans_used = 0
        evidence_used = 0
        evidence_pages = []
        feedback = initial_feedback
        observed_failure = initial_feedback is not None
        last_outcome = "NO_ACTION"
        last_source = None

        while True:
            if stop := self.guard():
                return {"status": stop, "committed": False}
            if self._remaining_conflict_attempts(actor, focus_owned) <= 0:
                self.handoffs.append(
                    {
                        "actor": actor,
                        "revision": self.board.revision,
                        "focus_events": list(focus_owned),
                        "reason": "CONFLICT_ATTEMPT_LIMIT_5",
                        "mode": mode,
                    }
                )
                return {"status": "CONFLICT_ATTEMPT_LIMIT", "committed": False}

            budgets = {
                "solver_ops_left": max(0, self.options.operations - len(self.operations)),
                "inference_left": max(0, self.config.max_inference_calls - self.inference_calls),
                "strategic_replans_left": max(0, self.config.max_strategic_replans - replans_used),
                "conflict_attempts_left": self._remaining_conflict_attempts(actor, focus_owned),
                "evidence_pages_left": max(0, self.config.max_evidence_pages - evidence_used),
            }
            ctx = build_observation(
                self.problem,
                self.board,
                actor,
                self.domains,
                focus_owned=focus_owned,
                mode=mode,
                offers=self.offers,
                rejected_offers=self.rejected_offers,
                budgets=budgets,
                max_scope=self.config.max_scope,
                can_escalate=observed_failure,
                evidence_left=max(0, self.config.max_evidence_pages - evidence_used),
                feedback=feedback,
                evidence_pages=evidence_pages,
                batch_meta=batch_meta,
                indexes=self.indexes,
            )

            stage = f"{stage_prefix}_REPLAN_{replans_used}" if replans_used > 0 else stage_prefix
            action, status_or_source, req_id, model_spec = self._query_model_decision(
                actor, ctx, stage, trigger_reason=trigger_reason
            )
            if action is None:
                return {"status": status_or_source, "committed": False, "request_id": req_id}

            decision_source = status_or_source
            if trigger_reason and decision_source != "MOCK":
                decision_source = "HYBRID_TRIGGERED_LLM"
            elif replans_used > 0 and decision_source != "MOCK":
                decision_source = "LLM_FEEDBACK_REPLAN"
            last_source = decision_source

            if isinstance(action, EvidenceAction):
                evidence_used += 1
                avail = self.domains.get(action.event_id)
                page_size = 8
                chunk = avail[action.page * page_size : (action.page + 1) * page_size]
                slot_to_ref = {v: k for k, v in ctx.slot_refs.items()}
                room_to_ref = {v: k for k, v in ctx.room_refs.items()}
                evidence_pages.append(
                    {
                        "event": action.event_ref,
                        "page": action.page,
                        "total_placements": len(avail),
                        "placements": [
                            [slot_to_ref.get(a.key, f"{a.day}:{a.period}"), room_to_ref.get(a.room_id, a.room_id)]
                            for a in chunk
                        ],
                    }
                )
                continue

            if isinstance(action, EscalateAction):
                self.handoffs.append(
                    {
                        "actor": actor,
                        "revision": self.board.revision,
                        "focus_events": list(focus_owned),
                        "reason": action.reason,
                        "request_id": req_id,
                        "mode": mode,
                    }
                )
                return {"status": f"ESCALATED_{action.reason}", "committed": False, "request_id": req_id}

            if isinstance(action, RejectOfferAction):
                self.rejected_offers.add(action.offer_id)
                if action.offer_id in self.offers:
                    self.offers[action.offer_id]["status"] = "REJECTED"
                observed_failure = True
                if replans_used >= self.config.max_strategic_replans:
                    return {"status": "REPLAN_LIMIT_AFTER_REJECT", "committed": False}
                replans_used += 1
                feedback = {
                    "outcome": "OFFER_REJECTED_BY_ACTOR",
                    "rejected_offer": action.offer_ref,
                    "reason": action.reason,
                    "revision": self.board.revision,
                    "note": "Offer rejected. Submit a new REQUEST_SCOPE (with exclude_offers matching its exact scope, or an altered scope/constraints).",
                }
                continue

            if isinstance(action, SelectOfferAction):
                rec = self.offers.get(action.offer_id)
                if rec is None or rec["revision"] != self.board.revision:
                    observed_failure = True
                    feedback = {"outcome": "STALE_OFFER", "revision": self.board.revision, "note": "Refresh and submit a new scope."}
                    if replans_used >= self.config.max_strategic_replans:
                        return {"status": "STALE_OFFER", "committed": False}
                    replans_used += 1
                    continue
                op_row = self.operations[rec["op_index"]]
                commit_res = self._propose_and_commit(action.offer_id, op_row)
                if commit_res["committed"]:
                    return {"status": "COMMITTED", "committed": True, "source": decision_source, "offer_id": action.offer_id}
                observed_failure = True
                self._record_conflict_attempt(actor, focus_owned)
                last_outcome = commit_res["outcome"]
                if commit_res["outcome"] in STOPS or replans_used >= self.config.max_strategic_replans:
                    return {"status": commit_res["outcome"], "committed": False}
                replans_used += 1
                feedback = {
                    "outcome": commit_res["outcome"],
                    "offer": action.offer_ref,
                    "revision": self.board.revision,
                    "note": "Offer was not committed (veto, quality guardrail, or fairness limit). Try a different scope, constraints, or exclude_offers.",
                }
                continue

            if isinstance(action, ScopeAction):
                auto_prop = not self.config.explicit_offer_selection
                eval_res = self._evaluate_scope_action(
                    actor,
                    action,
                    stage="COALITION" if len({self.problem.facts[e].course.owner_agent_id for e in action.scope}) > 1 else stage_prefix,
                    decision_source=decision_source,
                    model_spec=model_spec,
                    request_id=req_id,
                    trigger_reason=trigger_reason,
                    auto_propose=auto_prop,
                )
                outcome = eval_res["outcome"]
                last_outcome = outcome
                if eval_res["committed"]:
                    return {"status": "COMMITTED", "committed": True, "source": decision_source, "offer_id": eval_res.get("offer_id")}
                if outcome == "OFFER_READY":
                    # Loop back so LLM explicitly issues SELECT_OFFER or REJECT_OFFER
                    feedback = {
                        "outcome": "OFFER_READY",
                        "revision": self.board.revision,
                        "note": "Solver produced a valid candidate offer in offers. Return SELECT_OFFER to commit it, or REJECT_OFFER to seek an alternative.",
                    }
                    continue
                if outcome in STOPS:
                    return {"status": outcome, "committed": False}

                # Unsuccessful solver/consent/duplicate outcome -> solver-feedback replanning!
                observed_failure = True
                if outcome != "DUPLICATE_REQUEST":
                    self._record_conflict_attempt(actor, focus_owned)
                if replans_used >= self.config.max_strategic_replans or self._remaining_conflict_attempts(actor, focus_owned) <= 0:
                    return {"status": outcome, "committed": False, "source": last_source}
                replans_used += 1
                failed_refs = [ctx.event_to_ref[e] for e in action.scope if e in ctx.event_to_ref]
                peer_hints = compute_peer_hints(self.problem, self.board, self.domains, focus_owned, indexes=self.indexes, max_peers=6)
                hint_refs = [
                    {"event": ctx.event_to_ref[e], "categories": cats}
                    for e, cats, _ in peer_hints
                    if e in ctx.event_to_ref and e not in action.scope
                ]
                note = (
                    "Scoped solver returned INFEASIBLE for this requested scope only (NOT proof of global infeasibility). "
                    "Add relevant blocking peer event(s) from peer_blocker_hints to events, or relax constraints."
                    if outcome == "INFEASIBLE"
                    else f"Request failed with {outcome}. Choose a different grounded scope or constraints; do not repeat an identical request."
                )
                feedback = {
                    "outcome": "SCOPED_INFEASIBLE" if outcome == "INFEASIBLE" else outcome,
                    "failed_scope": failed_refs,
                    "revision": self.board.revision,
                    "remaining_replans": self.config.max_strategic_replans - replans_used,
                    "remaining_conflict_attempts": self._remaining_conflict_attempts(actor, focus_owned),
                    "unused_peer_hints": hint_refs,
                    "note": note,
                }

    def run_feasibility(self) -> Result:
        """Execute feasibility scheduling across ordered actors under the configured policy mode."""
        actors = order_actors(self.problem, self.domains, self.config.owner_order, self.options.seed)
        first_failed = None
        status = "FEASIBLE"

        for actor in actors:
            if stop := self.guard():
                status = stop
                break
            all_missing = sorted(set(self.problem.by_owner[actor]) - {a.event_id for a in self.board.state})
            if not all_missing:
                continue

            batches = chunk_events(all_missing, self.config.batch_size)
            batch_failed = False
            for b_idx, batch in enumerate(batches):
                if stop := self.guard():
                    status = stop
                    batch_failed = True
                    break
                still_missing = tuple(sorted(set(batch) - {a.event_id for a in self.board.state}))
                if not still_missing:
                    continue
                batch_meta = {
                    "batch_index": b_idx,
                    "batch_total": len(batches),
                    "chunked": len(batches) > 1,
                    "total_owned_missing": len(all_missing),
                }

                if self.config.policy_mode == "DETERMINISTIC":
                    # Matched D66 wrapper: uses same batching + ScopeAction gateway!
                    res = self._evaluate_scope_action(
                        actor,
                        ScopeAction(self.board.revision, still_missing, Terms(objective="FEASIBILITY")),
                        stage="OWNER",
                        decision_source="DETERMINISTIC",
                    )
                    outcome = res["outcome"]
                    if not res["committed"] and outcome in RECOVERABLE_SOLVER:
                        first_failed = first_failed or actor
                        self._record_conflict_attempt(actor, still_missing)
                        for scope, _blockers in recovery_scopes(self._recovery_shim(), set(still_missing), self.indexes):
                            if self._remaining_conflict_attempts(actor, still_missing) <= 0:
                                outcome = "CONFLICT_ATTEMPT_LIMIT"
                                break
                            if len(scope) > self.config.max_scope:
                                continue
                            c_res = self._evaluate_scope_action(
                                actor,
                                ScopeAction(self.board.revision, scope, Terms(objective="FEASIBILITY")),
                                stage="COALITION",
                                decision_source="DETERMINISTIC",
                            )
                            outcome = c_res["outcome"]
                            if c_res["committed"]:
                                break
                            if outcome in STOPS | DENIALS:
                                break
                            self._record_conflict_attempt(actor, still_missing)
                    if outcome != "COMMITTED":
                        status = self.guard() or (
                            "LOCAL_STAGNATION" if outcome in RECOVERABLE_SOLVER | {"DUPLICATE_REQUEST"} else outcome
                        )
                        batch_failed = True
                        break

                elif self.config.policy_mode in ("STRICT_LLM", "MOCK"):
                    cycle = self._run_llm_decision_cycle(
                        actor,
                        still_missing,
                        mode="feasibility",
                        stage_prefix="OWNER",
                        batch_meta=batch_meta,
                    )
                    if not cycle["committed"]:
                        first_failed = first_failed or actor
                        status = cycle["status"]
                        batch_failed = True
                        break

                elif self.config.policy_mode == "HYBRID_TRIGGERED":
                    # Deterministic owner attempt first; trigger LLM ONLY on genuine blocked search / denial!
                    res = self._evaluate_scope_action(
                        actor,
                        ScopeAction(self.board.revision, still_missing, Terms(objective="FEASIBILITY")),
                        stage="OWNER",
                        decision_source="DETERMINISTIC",
                    )
                    outcome = res["outcome"]
                    if not res["committed"]:
                        first_failed = first_failed or actor
                        if outcome in STOPS:
                            status = outcome
                            batch_failed = True
                            break
                        self._record_conflict_attempt(actor, still_missing)
                        trigger_reason = (
                            "H_VETO_OR_EXCLUSION" if outcome in DENIALS else "H_LOCAL_BLOCKED"
                        )
                        self.trigger_log.append(
                            {
                                "actor": actor,
                                "revision": self.board.revision,
                                "trigger": trigger_reason,
                                "initial_outcome": outcome,
                                "scope": list(still_missing),
                            }
                        )
                        init_fb = {
                            "outcome": "SCOPED_INFEASIBLE" if outcome == "INFEASIBLE" else outcome,
                            "failed_scope_count": len(still_missing),
                            "revision": self.board.revision,
                            "note": (
                                "Deterministic owner-only search failed with "
                                f"{outcome}. Propose a coalition scope with peer_blocker_hints or adjusted constraints."
                            ),
                        }
                        cycle = self._run_llm_decision_cycle(
                            actor,
                            still_missing,
                            mode="feasibility",
                            stage_prefix="HYBRID_RECOVERY",
                            batch_meta=batch_meta,
                            initial_feedback=init_fb,
                            trigger_reason=trigger_reason,
                        )
                        if not cycle["committed"]:
                            # Optionally run explicitly labeled HYBRID_FALLBACK deterministic coalition recovery
                            recovered = False
                            if self.config.hybrid_allow_fallback and cycle["status"] not in STOPS:
                                for scope, _ in recovery_scopes(self._recovery_shim(), set(still_missing), self.indexes):
                                    if self._remaining_conflict_attempts(actor, still_missing) <= 0:
                                        break
                                    if len(scope) > self.config.max_scope:
                                        continue
                                    fb_res = self._evaluate_scope_action(
                                        actor,
                                        ScopeAction(self.board.revision, scope, Terms(objective="FEASIBILITY")),
                                        stage="COALITION",
                                        decision_source="HYBRID_FALLBACK",
                                        trigger_reason=trigger_reason,
                                    )
                                    if fb_res["committed"]:
                                        recovered = True
                                        break
                                    if fb_res["outcome"] in STOPS | DENIALS:
                                        break
                                    self._record_conflict_attempt(actor, still_missing)
                            if not recovered:
                                status = cycle["status"]
                                batch_failed = True
                                break
            if batch_failed:
                break
            status = "FEASIBLE"

        final = self.build_result(status)
        if final.valid and final.status not in {"CANCELLED"}:
            final.status = "FEASIBLE"
        final.metrics["first_failed_owner"] = first_failed
        return final

    def run_quality(self) -> Result:
        """Execute post-feasibility quality optimization under the configured policy mode."""
        actors = order_actors(self.problem, self.domains, self.config.owner_order, self.options.seed)
        people, rooms, _ = self.indexes
        status = None
        consecutive_no_gain = 0

        for actor in actors:
            own = sorted(set(self.problem.by_owner[actor]) - (set(self.problem.locks) | set(self.board.protected)))
            for event in own:
                if stop := self.guard():
                    status = stop
                    break
                if self.config.policy_mode in ("STRICT_LLM", "MOCK"):
                    if self.inference_calls >= self.config.max_inference_calls:
                        status = "INFERENCE_LIMIT"
                        break
                    cycle = self._run_llm_decision_cycle(
                        actor,
                        (event,),
                        mode="quality",
                        stage_prefix="QUALITY_LLM",
                    )
                    if cycle["status"] in STOPS:
                        status = cycle["status"]
                        break
                elif self.config.policy_mode == "DETERMINISTIC":
                    res = self._evaluate_scope_action(
                        actor,
                        ScopeAction(self.board.revision, (event,), Terms(max_mandatory_moves=0, objective="MIN_DISRUPTION")),
                        stage="QUALITY_LOCAL",
                        decision_source="DETERMINISTIC",
                    )
                    if res["committed"]:
                        continue
                    if res["outcome"] in STOPS:
                        status = res["outcome"]
                        break
                    nearby = people[event] | set().union(*(rooms[r] for r in self.problem.facts[event].section.allowed_room_ids))
                    peers = nearby - (set(self.problem.by_owner[actor]) | set(self.problem.locks) | set(self.board.protected))
                    for peer in sorted(peers, key=lambda x: (x not in people[event], x))[:3]:
                        if stop := self.guard():
                            status = stop
                            break
                        c_res = self._evaluate_scope_action(
                            actor,
                            ScopeAction(self.board.revision, (event, peer), Terms(max_mandatory_moves=0, objective="MIN_DISRUPTION")),
                            stage="QUALITY_COALITION",
                            decision_source="DETERMINISTIC",
                        )
                        if c_res["committed"] or c_res["outcome"] in STOPS:
                            if c_res["outcome"] in STOPS:
                                status = c_res["outcome"]
                            break
                    if status:
                        break
                elif self.config.policy_mode == "HYBRID_TRIGGERED":
                    res = self._evaluate_scope_action(
                        actor,
                        ScopeAction(self.board.revision, (event,), Terms(max_mandatory_moves=0, objective="MIN_DISRUPTION")),
                        stage="QUALITY_LOCAL",
                        decision_source="DETERMINISTIC",
                    )
                    if res["committed"]:
                        consecutive_no_gain = 0
                        continue
                    if res["outcome"] in STOPS:
                        status = res["outcome"]
                        break
                    consecutive_no_gain += 1
                    if consecutive_no_gain >= self.config.hybrid_quality_stagnation_k and self.inference_calls < self.config.max_inference_calls:
                        trigger_reason = "H_QUALITY_STAGNATION"
                        self.trigger_log.append(
                            {
                                "actor": actor,
                                "revision": self.board.revision,
                                "trigger": trigger_reason,
                                "consecutive_no_gain": consecutive_no_gain,
                                "event": event,
                            }
                        )
                        init_fb = {
                            "outcome": "QUALITY_STAGNATION",
                            "consecutive_no_gain": consecutive_no_gain,
                            "revision": self.board.revision,
                            "note": "Local deterministic quality moves made no gain. Propose a joint peer scope (events including a peer_blocker_hint) or constraints to reduce student/teacher idle without increasing travel.",
                        }
                        cycle = self._run_llm_decision_cycle(
                            actor,
                            (event,),
                            mode="quality",
                            stage_prefix="QUALITY_HYBRID",
                            initial_feedback=init_fb,
                            trigger_reason=trigger_reason,
                        )
                        if cycle["committed"]:
                            consecutive_no_gain = 0
                        elif cycle["status"] in STOPS:
                            status = cycle["status"]
                            break
            if status:
                break

        return self.build_result(status or "LOCAL_STAGNATION")

    def _recovery_shim(self):
        """Lightweight view matching recovery_scopes(run, missing, indexes) expectations."""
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
        by_source = {}
        commits_by_source = {}
        for op in self.operations:
            src = op["decision_source"]
            by_source[src] = by_source.get(src, 0) + 1
            if op.get("transaction") == "COMMITTED":
                commits_by_source[src] = commits_by_source.get(src, 0) + 1
        total_ops = len(self.operations)
        llm_ops = sum(
            n for src, n in by_source.items() if src in ("LLM_FIRST_PASS", "LLM_SCHEMA_REPAIRED", "LLM_FEEDBACK_REPLAN", "HYBRID_TRIGGERED_LLM")
        )
        metrics = {
            "policy_mode": self.config.policy_mode,
            "owner_order": self.config.owner_order,
            "batch_size": self.config.batch_size,
            "operations": self.operations,
            "logical_requests": total_ops,
            "native_calls": self.native_calls,
            "inference_calls": self.inference_calls,
            "inference_events": self.inference_events,
            "revisions": self.board.history,
            "first_valid_s": self.first_valid_s,
            "wall_s": time.monotonic() - self.started,
            "solver_only_s": self.solver_only_s,
            "inference_wall_s": self.inference_wall_s,
            "missing": list(final.missing),
            "operations_by_source": by_source,
            "commits_by_source": commits_by_source,
            "llm_authored_op_ratio": (llm_ops / total_ops) if total_ops else 0.0,
            "triggers": self.trigger_log,
            "hybrid_triggered": bool(self.trigger_log),
            "handoffs": self.handoffs,
            "actor_model_map": {
                a: {"provider": m.provider, "model_id": m.model_id, "requested_temperature": m.requested_temperature}
                for a, m in sorted(self.actor_models.items())
            },
        }
        if self.board.quality:
            metrics["effective_policy"] = asdict(self.board.quality) | {
                "effective_distinct": self.board.quality.distinct,
                "budget_profile": getattr(self.board, "profile", None) and self.board.profile.budget,
            }
            metrics["per_owner_caps"] = getattr(self.board, "owner_limits", {})
            metrics["travel_harm"] = getattr(self.board, "profile", None) and self.board.profile.travel_harm
        return Result(status, self.board.state, metrics, final)


def run_feasibility(
    problem,
    *,
    mode: str,
    agents: dict | None = None,
    options: Options = Options(),
    config: PolicyConfig = PolicyConfig(),
    recovery: RecoveryLimits = RecoveryLimits(),
    protected=(),
    router=None,
    actor_models: dict | None = None,
    cancelled=lambda: False,
) -> Result:
    """Public entrypoint for Phase 6.6 feasibility scheduling."""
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
    runner = Phase66Run(
        problem,
        board,
        agents,
        options,
        config,
        recovery=recovery,
        router=router,
        actor_models=actor_models,
        cancelled=cancelled,
        started=started,
    )
    return runner.run_feasibility()


def run_quality(
    problem,
    initial,
    *,
    agents: dict | None = None,
    profile: ExtendedQualityProfile | None = None,
    options: Options = Options(),
    config: PolicyConfig = PolicyConfig(),
    protected=(),
    router=None,
    actor_models: dict | None = None,
    cancelled=lambda: False,
) -> Result:
    """Public entrypoint for Phase 6.6 post-feasibility quality optimization."""
    started = time.monotonic()
    if not validate_schedule(problem, initial).valid:
        return Result("NO_VALID_START")
    if agents is None or set(agents) != set(problem.by_owner):
        return Result("BLOCKED_CONSENT_POLICY")
    eff_profile = profile or floor8_pareto_profile()
    board = Floor8FairBoard(problem, initial, eff_profile, protected=protected)
    runner = Phase66Run(
        problem,
        board,
        agents,
        options,
        config,
        recovery=RecoveryLimits(native=options.operations),
        router=router,
        actor_models=actor_models,
        cancelled=cancelled,
        started=started,
    )
    res = runner.run_quality()
    if res.valid:
        res.metrics["quality_before"] = extended_summarize(problem, initial)
        res.metrics["quality_after"] = extended_summarize(problem, res.assignments, measure(problem, initial))
    return res
