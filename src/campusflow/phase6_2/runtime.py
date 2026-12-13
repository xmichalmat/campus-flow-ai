"""Model-authored decisions with bounded corrections and guarded execution."""

import json
import time

from campusflow.coordination.dependencies import state_hash
from campusflow.phase5.proof import digest
from campusflow.phase6.runtime import Choice
from campusflow.phase6_1.actions import Dispute, PeerRequest, Search, Vote
from campusflow.phase6_1.locks import ProtectedBoard
from campusflow.phase6_1.runtime import DENIED, SEARCH_KINDS, TypedAutonomous, TypedGateway

from .contract import REPLIES, SYSTEM, Rejection, ResponseSchema, observation_for

REPAIRABLE_TRANSPORT = {"INVALID_ACTION", "TRUNCATED_JSON"}


def scripted_error(code):
    return Rejection(code, "$", "Return one complete action matching the current schema.",
                     code in REPAIRABLE_TRANSPORT)


def measured_request(inference, actor, action_id, view, deadline, stage, schema, system):
    adapter = ResponseSchema(schema)
    before = len(inference.calls)
    prompt = json.dumps(view, separators=(",", ":"), ensure_ascii=True)
    # This is a conservative prompt-only byte guard, not a tokenizer estimate.
    # Fail closed instead of silently removing revision or authorization fields.
    if len(prompt.encode()) + len(system.encode()) > inference.context * 2:
        return None, Rejection("CONTEXT_LIMIT", "$", "The complete authorization view exceeds the context guard.", False), adapter
    raw, error = inference.request(actor, action_id, view, deadline, stage, schema=adapter, system=system)
    if len(inference.calls) > before:
        inference.calls[-1].update(grammar_version="6.2", prompt_bytes=len(prompt.encode()),
                                   response_bytes=adapter.size, response_sha256=adapter.raw_digest)
    issue = scripted_error(error) if error == "TRUNCATED_JSON" else adapter.error or (scripted_error(error) if error else None)
    return raw, issue, adapter


def visible_response(raw, schema):
    """Retain structured attempted choices, redact arbitrary model prose."""
    if raw is None:
        return None
    known = {"kind", "events", "constraints", "objective", "exclude_offers", "target", "offer", "approve_priority",
             "decision", "supporting_fact_ids", "opposing_fact_ids", "rationale", "reply_to"}
    tokens = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-_:.")

    def clean(value, level=0):
        if level > 3:
            return "[redacted]"
        if isinstance(value, dict):
            return {k: clean(v, level+1) for k, v in value.items()
                    if k in known or k in ("avoid_slots", "protect_events", "required_room", "max_mandatory_moves")}
        if isinstance(value, list):
            return [clean(v, level+1) for v in value[:28]]
        if isinstance(value, str):
            # Model fields in the current schema are typed tokens. Preserve only those
            # or ordinary action-like names, never URLs, free text or arbitrary keys.
            if value.startswith(("sk-", "gsk_", "ghp_", "AIza", "Bearer")):
                return "[redacted]"
            return value if len(value) <= 64 and set(value) <= tokens else "[redacted]"
        return value

    return clean(raw)


class BundleBoard(ProtectedBoard):
    def __init__(self, *args):
        super().__init__(*args)
        self.bundles = {}

    def register_bundle(self, tokens):
        ids = frozenset(tokens)
        grants = [self.unlocks.grants[token] for token in ids]
        if (len(ids) < 2 or any(token in self.bundles for token in ids)
                or len({(g.arbitration_case, g.round_id, g.delegate, g.revision) for g in grants}) != 1
                or any(not self.unlocks.active(g, self.revision) for g in grants)):
            raise ValueError("invalid compound grant")
        self.bundles.update({token: ids for token in ids})

    def covers_bundles(self, grants):
        ids = {grant.grant_id for grant in grants.values()}
        return all(self.bundles.get(token, frozenset()) <= ids for token in ids)

    def bind(self, tx, actor, grants):
        moved = {e: grant for e, grant in grants.items() if e in tx.affected_event_ids}
        return self.covers_bundles(moved) and super().bind(tx, actor, grants)

    def prepare_transaction(self, tx, authorized_scopes, **terms):
        if not self.covers_bundles(self._bindings.get(tx.transaction_id, {})):
            return False, "incomplete compound grant"
        return super().prepare_transaction(tx, authorized_scopes, **terms)


class ReliableGateway(TypedGateway):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.receipts = {}
        self.disputes = {}
        self.board = BundleBoard(self.case, self.config, self.rules, self.unlocks, self.deadline)

    def scopes(self, actor, events):
        scopes, grants = super().scopes(actor, events)
        return (scopes, grants) if self.board.covers_bundles(grants) else (None, {})

    def preflight(self, request, context, agent, message):
        actor = agent.agent_id
        a = context.affordances[request.kind]
        if isinstance(request, Dispute):
            chosen = set(request.events)
            if (not chosen & agent.owned or not any(chosen <= set(c.event_ids) for c in self.graph.check.conflicts)
                    or not any(self.lock_policy.classes[e] == "PROTECTED" for e in chosen)
                    or len(chosen) == 1 and not any(chosen == set(c.event_ids) for c in self.graph.check.conflicts)):
                raise Rejection("UNAUTHORIZED_DISPUTE", "events", "Request arbitration for a verified conflict with your own event.",
                                valid_refs=tuple(a["events"]))
            if (self.board.revision, tuple(sorted(chosen))) in self.disputes:
                raise Rejection("DUPLICATE_REQUEST", "events", "Arbitration for this conflict is already pending.", False)
        if isinstance(request, Search) and request.kind in SEARCH_KINDS:
            scope, grants = self.scopes(actor, request.events)
            if (not scope or request.kind == "REQUEST_COALITION_SOLVE" and (len(scope) < 2 or not self.expand)
                    or request.kind == "REQUEST_LOCAL_OPTIONS" and len(scope) != 1):
                raise Rejection("UNAUTHORIZED_SCOPE", "events", "Use an owned scope and authorized peer events.",
                                valid_refs=tuple(a["events"]))
            if not agent.job or agent.job.pending or agent.job.waiting:
                raise Rejection("UNAUTHORIZED_SCOPE", "events", "The job cannot search in its current state.", False)
            if set(request.constraints.protect_events) & grants.keys():
                raise Rejection("INVALID_TERMS", "constraints.protect_events", "A released event cannot be fixed by this repair.")
            room = request.constraints.required_room
            if room and any(not any(p.room_id == room for p in self.cache.get(self.campus, e, self.graph.version))
                            for e in request.events):
                allowed = {r for r in context.terms["rooms"] if all(any(
                    p.room_id == context.refs[r] for p in self.cache.get(self.campus, e, self.graph.version))
                    for e in request.events)}
                raise Rejection("INVALID_TERMS", "constraints.required_room", "The whole scope must be compatible with this room.",
                                valid_refs=tuple(sorted(allowed)))
        if isinstance(request, PeerRequest):
            if request.kind in REPLIES:
                if (message is None or self.asked.get(request.reply_to) != message or message.revision != self.board.revision
                        or message.recipient != actor or request.target != message.sender):
                    raise Rejection("STALE_MESSAGE", "reply_to", "This addressed request is no longer pending.", False)
                if request.events != message.events:
                    raise Rejection("UNAUTHORIZED_REPLY", "events", "Reply using the incoming event list in order.",
                                    required_scope=tuple(context.observation["incoming"]["events"]))
                allowed = agent.owned & self.rules.mutable
                if request.kind == "AUTHORIZE_SCOPE":
                    allowed |= {e for e, grant in self.unlocks.eligible(self.board.revision, request.target).items()
                                if grant.owner == actor}
                    if message.kind != "INVITE_COALITION":
                        raise Rejection("UNAUTHORIZED_REPLY", "kind", "Only a coalition invitation can authorize scope.")
                if not set(request.events) <= allowed:
                    # Declining an invitation is permissible even when the owner cannot grant it.
                    if request.kind != "DECLINE_SCOPE" or not set(request.events) <= agent.owned:
                        raise Rejection("UNAUTHORIZED_REPLY", "kind", "This reply cannot grant the requested scope.",
                                        valid_refs=("DECLINE_SCOPE",))
            elif (not agent.job or request.target == actor or not self.messages
                    or any(self.rules.utility.owner.get(e) != request.target or e not in agent.job.blockers
                           for e in request.events)):
                raise Rejection("UNAUTHORIZED_PEER", "target", "Select the owner of the requested blocker events.",
                                valid_refs=tuple(a["targets"]))
        if isinstance(request, Vote):
            option = self.options.get(request.offer)
            if not option or option.transaction.base_revision != self.board.revision:
                raise Rejection("STALE_OFFER", "offer", "Select a current offer.", valid_refs=tuple(a["offers"]))
            if request.kind in ("ACCEPT", "REJECT", "EVALUATE_OFFER"):
                prepared = self.board.prepared.get(request.offer)
                if (not message or message.offer != request.offer or message.recipient != actor or
                        not prepared or prepared["status"] != "PREPARED" or actor not in option.transaction.required_approvals):
                    raise Rejection("STALE_OFFER", "offer", "The addressed offer is no longer open.", False)
            elif (option.proposer != actor or option.proposed or not agent.job or agent.job.pending or
                  (agent.job.previous is not None) != (request.kind == "COUNTER_PROPOSE")):
                raise Rejection("UNAUTHORIZED_OFFER", "offer", "The offer must be a fresh candidate of this actor.",
                                valid_refs=tuple(a["offers"]))

    def perform(self, context, agent, action_id, raw, message, *, execute=True):
        if agent.agent_id != context.actor:
            raise Rejection("WRONG_ACTOR", "actor", "This observation belongs to another actor.", False)
        key = (context.actor, action_id)
        signature = digest([context.snapshot, raw])
        if execute and key in self.receipts:
            old_signature, record = self.receipts[key]
            if old_signature != signature:
                raise Rejection("IDEMPOTENCY_CONFLICT", "$", "An executed decision cannot be changed.", False)
            return record
        if (context.revision != self.board.revision or context.state != state_hash(self.board.assignments)
                or time.monotonic() >= self.deadline):
            raise Rejection("STALE_OBSERVATION", "revision", "Refresh the board observation or stop at the deadline.", False)
        request, binding = context.decode(raw)
        self.preflight(request, context, agent, message)
        if not execute:
            return request, binding, None
        a = context.affordances[request.kind]
        if isinstance(request, Dispute):
            pair = tuple(sorted(request.events))
            self.disputes[self.board.revision, pair] = action_id
            result = {"status": "ARBITRATION_ROUTED", "pair": pair}
        elif request.kind == "DECLINE_SCOPE" and any(e not in self.rules.mutable for e in request.events):
            # Phase 6.1 requires mutability even to decline. Explicit refusal needs only ownership.
            from campusflow.phase6.protocol import Action as Legacy
            action = Legacy.validate_python({"kind": request.kind, "target": request.target, "events": request.events,
                                             "reply_to": request.reply_to, "actor": agent.agent_id,
                                             "revision": context.revision, "action_id": action_id})
            pending = self.asked.pop(request.reply_to)
            sent = self.route(action, request.target, "DECLINE_SCOPE", request.events, correlation=pending.correlation_id)
            self.action_actors[action_id] = agent.agent_id
            self.executed.add(action_id)
            result = {"status": "SENT", "message": sent.message_id}
        elif request.kind == "ACCEPT" and a.get("requires_ack") and not request.approve_priority:
            refusal = request.model_copy(update={"kind": "REJECT"})
            result = self.dispatch_typed(refusal, agent, action_id, context.revision, ("REJECT",), message)
            result["priority_refused"] = True
        else:
            result = self.dispatch_typed(request, agent, action_id, context.revision, tuple(context.affordances), message)
        if result["status"] in DENIED:
            code = result["status"]
            raise Rejection(code, "$", "The current gateway rejected this action.",
                            code not in {"INVALID_OR_STALE_ACTION", "UNAUTHORIZED_ACTION"})
        if result.get("solver_index") is not None:
            result["domain_sizes"] = self.solver_log[result["solver_index"]]["domain_sizes"]
        record = (request, binding, result)
        self.receipts[key] = (signature, record)
        return record


def encode_choice(request, context):
    reverse = {value: ref for ref, value in context.refs.items()}
    raw = {"kind": request.kind}
    if hasattr(request, "events"):
        raw["events"] = [reverse[e] for e in request.events]
    if request.kind in SEARCH_KINDS:
        raw["exclude_offers"] = [reverse[o] for o in request.exclude_offers]
        raw["objective"] = request.objective
    if isinstance(request, PeerRequest) and request.kind not in REPLIES:
        raw["target"] = reverse[request.target]
    if isinstance(request, Vote):
        raw["offer"] = reverse[request.offer]
        if request.kind == "ACCEPT":
            raw["approve_priority"] = request.approve_priority
    return raw


class ReliableRuntime(TypedAutonomous):
    def __init__(self, case, config, deadline, *, corrections=2, mode="STRICT_REPAIR", full=False,
                 inference=None, delegations=(), steps=480, **features):
        if corrections not in (0, 1, 2) or mode not in ("STRICT_REPAIR", "SAFE_FALLBACK"):
            raise ValueError("invalid correction policy")
        super().__init__(case, config, deadline, inference=inference, strict=mode=="STRICT_REPAIR",
                         delegations=delegations, steps=steps, **features)
        self.gateway = ReliableGateway(case, config, deadline, delegations, **features)
        for agent in self.agents.values():
            agent.inbox = self.gateway.bus.inboxes[agent.agent_id]
        self.corrections = corrections
        self.mode = mode
        self.full = full
        self.correction_trace = []

    def step(self, agent, message):
        if self.abort:
            return False
        choices = self.choices(agent, message)
        if not choices:
            return False
        g = self.gateway
        work = agent.job
        preferred = self.convert(choices[0], agent)
        if (self.inference and preferred.kind in ("PROPOSE", "COUNTER_PROPOSE") and g.counteroffers and work
                and not g.board._bindings.get(preferred.offer) and len(g.solver_log) < self.config.solver_operations):
            scope = tuple(sorted(e for es in g.options[preferred.offer].scope.values() for e in es))
            choices.append(Choice("REQUEST_ALTERNATIVES", {"events": scope}))
        context = observation_for(self, agent, message, choices, full=self.full)
        if not context.affordances:
            return False
        action_id = f"a{self.used_steps+1}"
        self.used_steps += 1
        source = "DETERMINISTIC"
        issue = None
        request = binding = result = raw = None
        history = []
        forced = len(choices) == 1 and (preferred.kind == "REPLY_INFO" or
                                       preferred.kind == "REJECT" and message is not None)
        if self.inference and not forced:
            stage = "strategy"
            previous = set()
            feedback = None
            for index in range(self.corrections + 1):
                if context.revision != g.board.revision:
                    issue = Rejection("STALE_OBSERVATION", "revision", "Refresh before a new decision.", False)
                    break
                view = {**context.observation, **({"tool_feedback": feedback} if feedback else {})}
                before = len(self.inference.calls)
                raw, issue, adapter = measured_request(self.inference, agent.agent_id,
                    f"{action_id}.{index}", view, self.deadline, stage, context.schema(), SYSTEM)
                call_id = self.inference.calls[-1]["request_id"] if len(self.inference.calls) > before else None
                if issue is None:
                    try:
                        request, binding, result = g.perform(context, agent, action_id, raw, message)
                    except Rejection as error:
                        issue = error
                safe = visible_response(raw, context.schema())
                attempt_fingerprint = digest(raw) if raw is not None else adapter.raw_digest
                repeated = bool(attempt_fingerprint and attempt_fingerprint in previous)
                if attempt_fingerprint:
                    previous.add(attempt_fingerprint)
                feedback = None if issue is None else {
                    **issue.feedback(context.revision, self.corrections-index), "prior_response": safe}
                row = {"action_id": action_id, "actor": agent.agent_id, "attempt": index,
                       "snapshot": context.snapshot, "revision": context.revision, "request_id": call_id,
                       "raw_response": safe, "response_sha256": adapter.raw_digest, "error": feedback,
                       "accepted": issue is None, "repeated": repeated}
                history.append(row)
                self.correction_trace.append(row)
                if issue is None:
                    source = "MOCK" if self.inference.transport else "LLM_CORRECTED" if index else "LLM_FIRST_PASS"
                    break
                if repeated or not issue.repairable:
                    break
        if not self.inference or forced or issue is not None and not self.strict:
            source = "FORCED_SINGLE_ACTION" if forced else "FALLBACK" if self.inference else "DETERMINISTIC"
            try:
                request, binding, result = g.perform(context, agent, action_id, encode_choice(preferred, context), message)
            except Rejection as error:
                issue = error
        if result is None:
            code = issue.code if issue else "NO_ADMISSIBLE_ACTION"
            if self.strict and self.inference:
                source = "STRICT_ABORT"
                self.abort = f"INCONCLUSIVE_{code}"
            result = {"status": self.abort or code}
        item = {"initiator_agent": agent.agent_id, "action_id": action_id,
                "parent_action_id": message.parent_action_id if message else work.last_action if work else None,
                "causal_message_id": message.message_id if message else None, "revision": context.revision,
                "source": source, "error": issue.code if issue else None,
                "observation": context.observation, "observation_hash": context.snapshot,
                "reference_map": context.refs, "attempts": len(history),
                "mechanical_bindings": binding or {}, "binding_source": "MECHANICAL_BINDING" if binding else None,
                "selected": visible_response(raw, context.schema()),
                "canonical": request.model_dump(mode="json") if request else None,
                "executed": request.model_dump(mode="json") if request else None, "result": result}
        self.actions.append(item)
        agent.memory.append({"kind": request.kind if request else preferred.kind, "status": result["status"],
                             **{k: result[k] for k in ("candidate_count_lower_bound", "reduction", "consent_blockers",
                                                     "domain_sizes", "moves") if k in result}})
        if result.get("message"):
            agent.outbox.append(result["message"])
        if agent.job:
            agent.job.last_action = action_id
        return True
