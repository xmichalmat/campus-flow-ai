"""Phase 6.6 model transport adapters, budget/cost ledger, local/cloud isolation, and HOST_MEDIATED_L3."""
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from threading import BoundedSemaphore, Lock
import time

from llm_http_templates import HTTPClient, Renderer
from llm_http_templates.security import TemplateError

from campusflow.phase6.local import MeasuredClient
from campusflow.providers.free_adapters import portable_schema
from campusflow.security import read_dotenv

LOCAL_GATE = BoundedSemaphore(1)  # Sequential local inference on Apple M1 16GB
CLOUD_GATE = BoundedSemaphore(1)  # Conservative sequential external inference
LOCAL_ALLOWLIST = frozenset({"qwen3.5:4b", "qwen3.5:9b", "deepseek-r1:8b"})
OPENROUTER_FREE_ALLOWLIST = frozenset(
    {"nvidia/nemotron-3.5-lightning:free", "google/gemma-4-31b-it:free"}
)
BLOCKED_PROVIDERS = frozenset({"groq", "cloudflare", "gemini"})


@dataclass(frozen=True)
class ModelSpec:
    provider: str  # ollama | openrouter | einfra_host_mediated | mock | groq | cloudflare | gemini
    model_id: str
    requested_temperature: float = 0.01
    transport_mode: str = "AUTONOMOUS_HTTP"  # AUTONOMOUS_HTTP | HOST_MEDIATED_L3 | MOCK
    max_output_tokens: int = 384
    context_size: int = 4096
    thinking_enabled: bool = False


@dataclass(frozen=True)
class VerifiedFreeGrant:
    """Same-day live-verified zero-cost grant for external synthetic inference."""

    provider: str
    model_id: str
    confirmed_on: str
    plan: str
    is_free_tier: bool
    all_prices_zero: bool
    free_daily_remaining: int

    def allows(self, provider: str, model_id: str, today: str | None = None) -> bool:
        today = today or datetime.now(timezone.utc).date().isoformat()
        return (
            self.provider == provider
            and self.model_id == model_id
            and self.confirmed_on == today
            and self.is_free_tier is True
            and self.all_prices_zero is True
            and type(self.free_daily_remaining) is int
            and self.free_daily_remaining > 0
            and provider == "openrouter"
            and model_id in OPENROUTER_FREE_ALLOWLIST
        )


@dataclass(frozen=True)
class TransportResponse:
    request_id: str
    provider: str
    requested_model: str
    actual_model: str | None = None
    transport_mode: str = "AUTONOMOUS_HTTP"
    final_text: str | None = None
    reasoning_text: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None
    reported_cost_usd: float | None = None
    http_status: int | None = None
    finish_reason: str | None = None
    error_category: str | None = None
    error_details: str | None = None
    wall_s: float = 0.0
    load_duration_s: float | None = None
    prompt_eval_duration_s: float | None = None
    eval_duration_s: float | None = None
    requested_temperature: float = 0.01
    effective_temperature_note: str = "requested_via_api"
    retry_after_s: float | None = None


class CampaignLedger:
    """Thread-safe, append-only ledger enforcing campaign caps, per-provider caps, rate holds, and zero spend."""

    def __init__(
        self,
        *,
        max_local_calls: int = 600,
        max_external_calls: int = 96,
        max_per_provider: int = 24,
        max_tokens_per_provider: int = 200_000,
        log_path: Path | None = None,
    ):
        self.max_local_calls = max_local_calls
        self.max_external_calls = max_external_calls
        self.max_per_provider = max_per_provider
        self.max_tokens_per_provider = max_tokens_per_provider
        self.log_path = Path(log_path) if log_path else None
        self.lock = Lock()
        self.local_calls = 0
        self.external_calls = 0
        self.provider_calls: dict[str, int] = {}
        self.provider_tokens: dict[str, int] = {}
        self.halted_providers: dict[str, str] = {}
        self.records: list[dict] = []
        self._seq = 0
        if self.log_path is not None and self.log_path.is_file():
            for line in self.log_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                self.records.append(rec)
                self._seq += 1
                prov = rec.get("provider")
                if prov == "ollama":
                    self.local_calls += 1
                    self.provider_calls[prov] = self.provider_calls.get(prov, 0) + 1
                elif prov and prov != "mock":
                    self.external_calls += 1
                    self.provider_calls[prov] = self.provider_calls.get(prov, 0) + 1
                    tok = (rec.get("input_tokens") or 0) + (rec.get("output_tokens") or 0)
                    self.provider_tokens[prov] = self.provider_tokens.get(prov, 0) + tok
                    if rec.get("error_category") in ("BILLING_BLOCKED", "RATE_LIMITED", "AUTHENTICATION_FAILED", "PERMISSION_DENIED"):
                        self.halted_providers[prov] = rec["error_category"]

    def next_request_id(self, prefix: str = "r66") -> str:
        with self.lock:
            self._seq += 1
            return f"{prefix}-{self._seq:04d}"

    def reserve(self, provider: str, estimated_tokens: int = 0) -> str | None:
        if provider == "mock":
            return None
        with self.lock:
            if provider in self.halted_providers:
                return self.halted_providers[provider]
            if provider == "ollama":
                if self.local_calls >= self.max_local_calls:
                    return "LOCAL_CAMPAIGN_BUDGET"
                self.local_calls += 1
                self.provider_calls[provider] = self.provider_calls.get(provider, 0) + 1
                return None
            # External provider (openrouter, einfra_host_mediated, etc.)
            if self.external_calls >= self.max_external_calls:
                return "EXTERNAL_CAMPAIGN_BUDGET"
            if self.provider_calls.get(provider, 0) >= self.max_per_provider:
                return "PROVIDER_CALL_BUDGET"
            if self.provider_tokens.get(provider, 0) + estimated_tokens > self.max_tokens_per_provider:
                return "PROVIDER_TOKEN_BUDGET"
            self.external_calls += 1
            self.provider_calls[provider] = self.provider_calls.get(provider, 0) + 1
            self.provider_tokens[provider] = self.provider_tokens.get(provider, 0) + max(0, estimated_tokens)
            return None

    def halt_provider(self, provider: str, reason: str):
        if provider == "mock":
            return
        with self.lock:
            self.halted_providers[provider] = reason

    def record(self, entry: dict):
        with self.lock:
            self.records.append(entry)
            if self.log_path is not None:
                self.log_path.parent.mkdir(parents=True, exist_ok=True)
                with self.log_path.open("a", encoding="utf-8") as stream:
                    stream.write(json.dumps(entry, sort_keys=True, ensure_ascii=False) + "\n")


class Phase66Router:
    """Unified, guarded transport router for Ollama, verified OpenRouter free tier, HOST_MEDIATED_L3, and Mock."""

    def __init__(
        self,
        ledger: CampaignLedger,
        *,
        installed_ollama: dict[str, str] | set[str] | None = None,
        free_grants: dict[tuple[str, str], VerifiedFreeGrant] | None = None,
        dotenv_path: Path = Path(".env"),
        warm_local: bool = True,
        http_transport=None,
        mock_handler=None,
        host_mediated_dir: Path | None = None,
        host_mediated_responder=None,
        experiment_label: str = "phase66",
        use_installed_local_models: bool = False,
    ):
        self.ledger = ledger
        self.installed_ollama = set(installed_ollama or ())
        self.free_grants = dict(free_grants or {})
        self.dotenv_path = Path(dotenv_path)
        self.warm_local = warm_local
        self.http_transport = http_transport
        self.mock_handler = mock_handler
        self.host_mediated_dir = Path(host_mediated_dir) if host_mediated_dir else None
        self.host_mediated_responder = host_mediated_responder
        self.experiment_label = experiment_label
        self._active_local_model: str | None = None
        self.use_installed_local_models = use_installed_local_models

    def _log_response(self, resp: TransportResponse, *, actor: str, stage: str, data_kind: str, revision: int, prompt_bytes: int, trigger_reason: str | None):
        entry = {
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "experiment": self.experiment_label,
            "request_id": resp.request_id,
            "actor": actor,
            "stage": stage,
            "data_kind": data_kind,
            "revision": revision,
            "trigger_reason": trigger_reason,
            "provider": resp.provider,
            "requested_model": resp.requested_model,
            "actual_model": resp.actual_model,
            "transport_mode": resp.transport_mode,
            "requested_temperature": resp.requested_temperature,
            "effective_temperature_note": resp.effective_temperature_note,
            "prompt_bytes": prompt_bytes,
            "response_bytes": len((resp.final_text or "").encode("utf-8")),
            "response_sha256": sha256((resp.final_text or "").encode("utf-8")).hexdigest() if resp.final_text else None,
            "input_tokens": resp.input_tokens,
            "output_tokens": resp.output_tokens,
            "reasoning_tokens": resp.reasoning_tokens,
            "total_tokens": resp.total_tokens,
            "reported_cost_usd": resp.reported_cost_usd,
            "http_status": resp.http_status,
            "finish_reason": resp.finish_reason,
            "error_category": resp.error_category,
            "error_details": resp.error_details,
            "wall_s": round(resp.wall_s, 4),
            "load_duration_s": round(resp.load_duration_s, 4) if resp.load_duration_s is not None else None,
            "prompt_eval_duration_s": round(resp.prompt_eval_duration_s, 4) if resp.prompt_eval_duration_s is not None else None,
            "eval_duration_s": round(resp.eval_duration_s, 4) if resp.eval_duration_s is not None else None,
        }
        self.ledger.record(entry)

    def call(
        self,
        *,
        model_spec: ModelSpec,
        actor: str,
        stage: str,
        system_prompt: str,
        observation: dict,
        schema: dict,
        deadline: float,
        data_kind: str,
        allow_external_synthetic: bool,
        revision: int,
        state_hash: str,
        trigger_reason: str | None = None,
    ) -> TransportResponse:
        req_id = self.ledger.next_request_id()
        started = time.monotonic()
        user_payload = json.dumps(observation, separators=(",", ":"), ensure_ascii=True)
        prompt_bytes = len(system_prompt.encode("utf-8")) + len(user_payload.encode("utf-8"))

        def fail(cat: str, detail: str | None = None, *, http_status: int | None = None, actual: str | None = None):
            r = TransportResponse(
                request_id=req_id,
                provider=model_spec.provider,
                requested_model=model_spec.model_id,
                actual_model=actual,
                transport_mode=model_spec.transport_mode,
                http_status=http_status,
                error_category=cat,
                error_details=detail,
                wall_s=time.monotonic() - started,
                requested_temperature=model_spec.requested_temperature,
            )
            self._log_response(r, actor=actor, stage=stage, data_kind=data_kind, revision=revision, prompt_bytes=prompt_bytes, trigger_reason=trigger_reason)
            return r

        # 1. Local/Cloud data privacy boundary check (NEVER allow MENDELU / non-synthetic to remote!)
        is_local = model_spec.provider in ("ollama", "mock")
        if not is_local:
            if data_kind != "synthetic" or not allow_external_synthetic:
                return fail("EXTERNAL_DATA_BLOCKED", "External transport strictly forbids non-synthetic or unauthorized institutional payloads.")

        # 2. Mock transport (tests only)
        if model_spec.provider == "mock":
            if self.mock_handler is None:
                return fail("MOCK_UNAVAILABLE", "No mock handler configured.")
            try:
                raw_out = self.mock_handler(actor, observation, schema, model_spec)
                text = raw_out if isinstance(raw_out, str) else json.dumps(raw_out, separators=(",", ":"))
            except Exception as exc:
                return fail("MOCK_ERROR", type(exc).__name__)
            resp = TransportResponse(
                request_id=req_id,
                provider="mock",
                requested_model=model_spec.model_id,
                actual_model=model_spec.model_id,
                transport_mode="MOCK",
                final_text=text,
                http_status=200,
                finish_reason="stop",
                wall_s=time.monotonic() - started,
                requested_temperature=model_spec.requested_temperature,
                effective_temperature_note="mock_deterministic",
            )
            self._log_response(resp, actor=actor, stage=stage, data_kind=data_kind, revision=revision, prompt_bytes=prompt_bytes, trigger_reason=trigger_reason)
            return resp

        # 3. Blocked providers check (Groq, Cloudflare, Gemini without verified free-tier / recovery)
        if model_spec.provider in BLOCKED_PROVIDERS:
            cat = "TEMPORARILY_UNAVAILABLE" if model_spec.provider == "gemini" else "BLOCKED_FREE_TIER_UNVERIFIED"
            return fail(cat, f"Provider {model_spec.provider} is blocked under zero-cost / eligibility gates.")

        # 4. Context size conservative bound
        est_tokens = (prompt_bytes // 3) + model_spec.max_output_tokens
        if prompt_bytes > model_spec.context_size * 3:
            return fail("CONTEXT_LIMIT", f"Prompt bytes {prompt_bytes} exceed context guard.")

        # 5. Reserve campaign budget BEFORE dispatch
        budget_err = self.ledger.reserve(model_spec.provider, estimated_tokens=est_tokens)
        if budget_err:
            return fail(budget_err, f"Ledger denied dispatch: {budget_err}")

        # 6. HOST_MEDIATED_L3 transport for e-INFRA Kimi synthetic pilot
        if model_spec.provider == "einfra_host_mediated":
            return self._call_host_mediated(
                req_id=req_id,
                model_spec=model_spec,
                actor=actor,
                stage=stage,
                system_prompt=system_prompt,
                observation=observation,
                schema=schema,
                deadline=deadline,
                data_kind=data_kind,
                revision=revision,
                state_hash=state_hash,
                prompt_bytes=prompt_bytes,
                started=started,
                trigger_reason=trigger_reason,
            )

        # 7. Local Ollama transport
        if model_spec.provider == "ollama":
            approved = self.installed_ollama if self.use_installed_local_models else LOCAL_ALLOWLIST
            if (model_spec.model_id not in approved or model_spec.model_id.lower().endswith(":cloud")
                    or self.http_transport is None and model_spec.model_id not in self.installed_ollama):
                return fail("MODEL_UNAVAILABLE", f"Ollama model {model_spec.model_id} not allowlisted or not installed.")
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not LOCAL_GATE.acquire(timeout=max(0.01, remaining)):
                return fail("QUEUE_TIMEOUT", "Local inference queue timeout.")
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return fail("TIMEOUT", "Deadline exceeded before Ollama call.")
                renderer = Renderer()
                renderer.models["ollama"] = sorted(approved)
                if "keep_alive" not in renderer.registry["ollama"]["allowed_body_fields"]:
                    renderer.registry["ollama"]["allowed_body_fields"].append("keep_alive")
                keep_alive = "5m" if self.warm_local and (self._active_local_model in (None, model_spec.model_id)) else 0
                messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_payload}]
                values = {
                    "MODEL": model_spec.model_id,
                    "MESSAGES_JSON": messages,
                    "BASE_URL": "http://127.0.0.1:11434",
                    "TEMPERATURE_JSON": model_spec.requested_temperature,
                    "MAX_TOKENS_JSON": model_spec.max_output_tokens,
                    "CONTEXT_SIZE_JSON": model_spec.context_size,
                    "THINKING_JSON": model_spec.thinking_enabled,
                    "FORMAT_JSON": portable_schema(schema),
                    "TIMEOUT_S": max(0.5, min(60.0, remaining)),
                }
                req = renderer.render("ollama", values, env={})
                req = replace(req, body={**req.body, "keep_alive": keep_alive})
                auth = {"free_tier_only": True, "max_cost_usd": 0, "allow_local": True}
                client = MeasuredClient(auth, renderer=renderer, env={}, transport=self.http_transport)
                raw = client.call(req)
                timing = getattr(client, "timing", {})
                self._active_local_model = model_spec.model_id if keep_alive != 0 else None
                err = raw.error_category
                if not err and raw.actual_model and raw.actual_model != model_spec.model_id:
                    err = "MODEL_ID_MISMATCH"
                if err == "MISSING_FINAL_RESPONSE" and raw.reasoning_text:
                    err = "REASONING_ONLY"
                resp = TransportResponse(
                    request_id=req_id,
                    provider="ollama",
                    requested_model=model_spec.model_id,
                    actual_model=raw.actual_model,
                    transport_mode="AUTONOMOUS_HTTP",
                    final_text=raw.final_text,
                    reasoning_text=raw.reasoning_text,
                    input_tokens=raw.input_tokens,
                    output_tokens=raw.output_tokens,
                    reasoning_tokens=raw.reasoning_tokens,
                    total_tokens=raw.total_tokens,
                    reported_cost_usd=0.0,
                    http_status=raw.http_status,
                    finish_reason=raw.finish_reason,
                    error_category=err,
                    error_details=raw.error_details,
                    wall_s=time.monotonic() - started,
                    load_duration_s=timing.get("load_duration_s"),
                    prompt_eval_duration_s=timing.get("prompt_eval_duration_s"),
                    eval_duration_s=timing.get("eval_duration_s"),
                    requested_temperature=model_spec.requested_temperature,
                    effective_temperature_note="ollama_options_temperature",
                )
                self._log_response(resp, actor=actor, stage=stage, data_kind=data_kind, revision=revision, prompt_bytes=prompt_bytes, trigger_reason=trigger_reason)
                return resp
            except (TemplateError, ValueError, OSError) as exc:
                return fail("REQUEST_POLICY", type(exc).__name__)
            finally:
                LOCAL_GATE.release()

        # 8. OpenRouter verified zero-cost free-only transport
        if model_spec.provider == "openrouter":
            grant = self.free_grants.get(("openrouter", model_spec.model_id))
            if grant is None or not grant.allows("openrouter", model_spec.model_id):
                return fail("BLOCKED_FREE_TIER_UNVERIFIED", "Same-day verified free-tier OpenRouter grant is required.")
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not CLOUD_GATE.acquire(timeout=max(0.01, remaining)):
                return fail("QUEUE_TIMEOUT", "Cloud inference queue timeout.")
            try:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return fail("TIMEOUT", "Deadline exceeded before OpenRouter call.")
                env = read_dotenv(self.dotenv_path) if self.http_transport is None else {"OPENROUTER_API_KEY": "mock-key"}
                if not env.get("OPENROUTER_API_KEY"):
                    return fail("MISSING_CONFIGURATION", "OPENROUTER_API_KEY absent.")
                renderer = Renderer()
                # Refresh in-memory copy ONLY after verified same-day free grant
                renderer.registry["openrouter"]["review_by"] = grant.confirmed_on
                renderer.models["openrouter"] = sorted(OPENROUTER_FREE_ALLOWLIST)
                if "provider" not in renderer.registry["openrouter"]["allowed_body_fields"]:
                    renderer.registry["openrouter"]["allowed_body_fields"].append("provider")
                schema_hint = json.dumps(schema, separators=(",", ":"))
                messages = [
                    {"role": "system", "content": system_prompt + " JSON Schema: " + schema_hint},
                    {"role": "user", "content": user_payload},
                ]
                values = {
                    "MODEL": model_spec.model_id,
                    "MESSAGES_JSON": messages,
                    "REASONING_ENABLED_JSON": False,
                    "MAX_TOKENS_JSON": model_spec.max_output_tokens,
                    "TEMPERATURE_JSON": model_spec.requested_temperature,
                    "TIMEOUT_S": max(1.0, min(30.0, remaining)),
                }
                req = renderer.render("openrouter", values, env=env)
                req = replace(
                    req,
                    body={
                        **req.body,
                        "provider": {"allow_fallbacks": False, "max_price": {"prompt": 0, "completion": 0}},
                    },
                )
                auth = {
                    "free_tier_only": True,
                    "max_cost_usd": 0,
                    "allow_paid_models": False,
                    "allow_paid_fallback": False,
                    "allow_local": False,
                    "confirmed_on": grant.confirmed_on,
                    "accounts": {"openrouter": grant.plan},
                }
                client = HTTPClient(auth, transport=self.http_transport, renderer=renderer, env=env)
                raw = client.call(req)
                err = raw.error_category
                if raw.reported_cost_usd is not None and raw.reported_cost_usd != 0:
                    err = "BILLING_BLOCKED"
                    self.ledger.halt_provider("openrouter", "BILLING_BLOCKED")
                if err in ("RATE_LIMITED", "AUTHENTICATION_FAILED", "PERMISSION_DENIED", "BILLING_BLOCKED"):
                    self.ledger.halt_provider("openrouter", err)
                if not err and raw.actual_model and raw.actual_model not in (model_spec.model_id, model_spec.model_id.removesuffix(":free")):
                    err = "MODEL_ID_MISMATCH"
                if err == "MISSING_FINAL_RESPONSE" and raw.reasoning_text:
                    err = "REASONING_ONLY"
                # Extract bare JSON if wrapped cleanly in whitespace; strict validation still happens in contract.strictly_load_json
                resp = TransportResponse(
                    request_id=req_id,
                    provider="openrouter",
                    requested_model=model_spec.model_id,
                    actual_model=raw.actual_model,
                    transport_mode="AUTONOMOUS_HTTP",
                    final_text=raw.final_text,
                    reasoning_text=raw.reasoning_text,
                    input_tokens=raw.input_tokens,
                    output_tokens=raw.output_tokens,
                    reasoning_tokens=raw.reasoning_tokens,
                    total_tokens=raw.total_tokens,
                    reported_cost_usd=raw.reported_cost_usd,
                    http_status=raw.http_status,
                    finish_reason=raw.finish_reason,
                    error_category=err,
                    error_details=raw.error_details,
                    wall_s=time.monotonic() - started,
                    requested_temperature=model_spec.requested_temperature,
                    effective_temperature_note="openrouter_temperature_param",
                    retry_after_s=raw.retry_after_s,
                )
                self._log_response(resp, actor=actor, stage=stage, data_kind=data_kind, revision=revision, prompt_bytes=prompt_bytes, trigger_reason=trigger_reason)
                return resp
            except (TemplateError, ValueError, OSError) as exc:
                return fail("REQUEST_POLICY", type(exc).__name__)
            finally:
                CLOUD_GATE.release()

        return fail("PROVIDER_UNSUPPORTED", f"Unsupported provider {model_spec.provider}")

    def _call_host_mediated(
        self,
        *,
        req_id: str,
        model_spec: ModelSpec,
        actor: str,
        stage: str,
        system_prompt: str,
        observation: dict,
        schema: dict,
        deadline: float,
        data_kind: str,
        revision: int,
        state_hash: str,
        prompt_bytes: int,
        started: float,
        trigger_reason: str | None,
    ) -> TransportResponse:
        """
        HOST_MEDIATED_L3: worker emits revision+nonce+hash-bound request; host orchestrator forwards
        unchanged via registered MCP tool and writes back raw response; worker consumes once.
        """
        obs_json = json.dumps(observation, sort_keys=True, separators=(",", ":"))
        nonce = sha256(f"{req_id}:{revision}:{state_hash}:{obs_json}".encode("utf-8")).hexdigest()[:24]
        envelope = {
            "protocol": "HOST_MEDIATED_L3/v1",
            "request_id": req_id,
            "nonce": nonce,
            "revision": revision,
            "state_hash": state_hash,
            "observation_sha256": sha256(obs_json.encode("utf-8")).hexdigest(),
            "model_id": model_spec.model_id,
            "requested_temperature": model_spec.requested_temperature,
            "data_kind": data_kind,
            "system_prompt": system_prompt,
            "observation": observation,
            "schema": schema,
        }

        raw_reply = None
        if self.host_mediated_responder is not None:
            raw_reply = self.host_mediated_responder(envelope)
        elif self.host_mediated_dir is not None:
            self.host_mediated_dir.mkdir(parents=True, exist_ok=True)
            req_file = self.host_mediated_dir / f"pending-{nonce}.json"
            resp_file = self.host_mediated_dir / f"response-{nonce}.json"
            consumed_file = self.host_mediated_dir / f"consumed-{nonce}.json"
            if not req_file.exists():
                req_file.write_text(json.dumps(envelope, indent=2, sort_keys=True) + "\n")
            if consumed_file.exists():
                raw_reply = {"error_category": "REPLAYED_NONCE", "error_details": "Host-mediated response already consumed."}
            elif resp_file.exists():
                raw_reply = json.loads(resp_file.read_text())
                resp_file.rename(consumed_file)
            else:
                raw_reply = {"error_category": "PENDING_HOST_MEDIATION", "error_details": str(req_file.name)}
        else:
            raw_reply = {"error_category": "HOST_MEDIATION_UNCONFIGURED"}

        # Verify nonce, revision, and state_hash binding!
        err = raw_reply.get("error_category")
        if not err:
            if (
                raw_reply.get("nonce") != nonce
                or raw_reply.get("revision") != revision
                or raw_reply.get("state_hash") != state_hash
                or raw_reply.get("observation_sha256") != envelope["observation_sha256"]
            ):
                err = "HOST_MEDIATION_BINDING_MISMATCH"
        resp = TransportResponse(
            request_id=req_id,
            provider="einfra_host_mediated",
            requested_model=model_spec.model_id,
            actual_model=raw_reply.get("reported_model"),
            transport_mode="HOST_MEDIATED_L3",
            final_text=None if err else raw_reply.get("raw_response_text"),
            input_tokens=raw_reply.get("input_tokens"),
            output_tokens=raw_reply.get("output_tokens"),
            reported_cost_usd=None,
            http_status=None,
            finish_reason=raw_reply.get("finish_reason"),
            error_category=err,
            error_details=raw_reply.get("error_details"),
            wall_s=(raw_reply.get("duration_ms", 0) / 1000.0) if raw_reply.get("duration_ms") else (time.monotonic() - started),
            requested_temperature=model_spec.requested_temperature,
            effective_temperature_note="einfra_gateway_enforced_0.0",
        )
        self._log_response(resp, actor=actor, stage=stage, data_kind=data_kind, revision=revision, prompt_bytes=prompt_bytes, trigger_reason=trigger_reason)
        return resp
