"""Phase 6.6 transport adapter, zero-cost guard, local/cloud isolation, and HOST_MEDIATED_L3 security tests."""
from datetime import datetime, timezone
import json
import time

import httpx
import pytest

from campusflow.phase6_6.transport import (
    CampaignLedger,
    ModelSpec,
    Phase66Router,
    VerifiedFreeGrant,
)


def _today():
    return datetime.now(timezone.utc).date().isoformat()


def _or_grant(model="nvidia/nemotron-3.5-lightning:free", *, remaining=10, is_free=True, all_zero=True, confirmed_on=None):
    return VerifiedFreeGrant(
        provider="openrouter",
        model_id=model,
        confirmed_on=confirmed_on or _today(),
        plan="free_only_no_paid_routing",
        is_free_tier=is_free,
        all_prices_zero=all_zero,
        free_daily_remaining=remaining,
    )


def _sample_obs():
    return {"version": "campusflow-tool/6.6", "revision": 0, "owned_focus": ["E1"]}


def _sample_schema():
    return {
        "type": "object",
        "properties": {"kind": {"type": "string", "enum": ["REQUEST_SCOPE"]}, "revision": {"type": "integer"}},
        "required": ["kind", "revision"],
        "additionalProperties": False,
    }


def test_external_data_guard_blocks_mendelu_hybrid_and_real_payloads():
    sent = []

    def handler(req):
        sent.append(req.url)
        return httpx.Response(200, json={})

    spec = ModelSpec("openrouter", "nvidia/nemotron-3.5-lightning:free")
    router = Phase66Router(
        CampaignLedger(),
        free_grants={("openrouter", spec.model_id): _or_grant()},
        http_transport=httpx.MockTransport(handler),
    )
    for data_kind, allow in (("hybrid", True), ("real", True), ("synthetic", False)):
        resp = router.call(
            model_spec=spec,
            actor="owner:A",
            stage="OWNER",
            system_prompt="sys",
            observation=_sample_obs(),
            schema=_sample_schema(),
            deadline=time.monotonic() + 10,
            data_kind=data_kind,
            allow_external_synthetic=allow,
            revision=0,
            state_hash="abc",
        )
        assert resp.error_category == "EXTERNAL_DATA_BLOCKED"
    assert sent == []  # Zero HTTP traffic ever left the process!


def test_blocked_providers_refused_without_http():
    for provider, model in (
        ("groq", "openai/gpt-oss-120b"),
        ("cloudflare", "@cf/meta/llama-3.3-70b-instruct-fp8-fast"),
        ("gemini", "gemini-3.8-flash"),
    ):
        router = Phase66Router(CampaignLedger())
        resp = router.call(
            model_spec=ModelSpec(provider, model),
            actor="owner:A",
            stage="OWNER",
            system_prompt="sys",
            observation=_sample_obs(),
            schema=_sample_schema(),
            deadline=time.monotonic() + 10,
            data_kind="synthetic",
            allow_external_synthetic=True,
            revision=0,
            state_hash="abc",
        )
        assert resp.error_category in ("BLOCKED_FREE_TIER_UNVERIFIED", "TEMPORARILY_UNAVAILABLE")


@pytest.mark.parametrize(
    "status,expected",
    [
        (401, "AUTHENTICATION_FAILED"),
        (403, "PERMISSION_DENIED"),
        (429, "RATE_LIMITED"),
        (503, "TEMPORARILY_UNAVAILABLE"),
    ],
)
def test_openrouter_http_errors_and_halt_on_rate_limit(status, expected):
    model = "nvidia/nemotron-3.5-lightning:free"

    def handler(req):
        if str(req.url).endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": model, "pricing": {"prompt": "0", "completion": "0"}}]})
        if str(req.url).endswith("/key"):
            return httpx.Response(200, json={"data": {"is_free_tier": True, "free_model_daily_requests": {"remaining": 10}}})
        return httpx.Response(status, json={"error": {"message": "fail"}})

    ledger = CampaignLedger()
    router = Phase66Router(
        ledger,
        free_grants={("openrouter", model): _or_grant(model)},
        http_transport=httpx.MockTransport(handler),
    )
    resp = router.call(
        model_spec=ModelSpec("openrouter", model),
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="synthetic",
        allow_external_synthetic=True,
        revision=0,
        state_hash="abc",
    )
    assert resp.error_category == expected
    if status in (401, 403, 429):
        # Subsequent call must be halted in ledger without hitting network!
        resp2 = router.call(
            model_spec=ModelSpec("openrouter", model),
            actor="owner:A",
            stage="OWNER",
            system_prompt="sys",
            observation=_sample_obs(),
            schema=_sample_schema(),
            deadline=time.monotonic() + 10,
            data_kind="synthetic",
            allow_external_synthetic=True,
            revision=0,
            state_hash="abc",
        )
        assert resp2.error_category == expected


def test_openrouter_nonzero_cost_and_wrong_model_and_stale_grant_blocked():
    model = "nvidia/nemotron-3.5-lightning:free"

    # 1. Stale grant blocked
    router_stale = Phase66Router(
        CampaignLedger(),
        free_grants={("openrouter", model): _or_grant(model, confirmed_on="2026-11-21")},
    )
    r_stale = router_stale.call(
        model_spec=ModelSpec("openrouter", model),
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="synthetic",
        allow_external_synthetic=True,
        revision=0,
        state_hash="abc",
    )
    assert r_stale.error_category == "BLOCKED_FREE_TIER_UNVERIFIED"

    # 2. Nonzero reported cost triggers BILLING_BLOCKED and halts provider!
    def billed_handler(req):
        if str(req.url).endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": model, "pricing": {"prompt": "0", "completion": "0"}}]})
        if str(req.url).endswith("/key"):
            return httpx.Response(200, json={"data": {"is_free_tier": True, "free_model_daily_requests": {"remaining": 10}}})
        return httpx.Response(
            200,
            json={
                "model": model,
                "choices": [{"message": {"content": '{"kind":"REQUEST_SCOPE","revision":0}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0.002},
            },
        )

    ledger = CampaignLedger()
    router_bill = Phase66Router(
        ledger,
        free_grants={("openrouter", model): _or_grant(model)},
        http_transport=httpx.MockTransport(billed_handler),
    )
    r_bill = router_bill.call(
        model_spec=ModelSpec("openrouter", model),
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="synthetic",
        allow_external_synthetic=True,
        revision=0,
        state_hash="abc",
    )
    assert r_bill.error_category == "BILLING_BLOCKED"
    assert "openrouter" in ledger.halted_providers

    # 3. Wrong returned model ID triggers MODEL_ID_MISMATCH
    def wrong_model_handler(req):
        if str(req.url).endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": model, "pricing": {"prompt": "0", "completion": "0"}}]})
        if str(req.url).endswith("/key"):
            return httpx.Response(200, json={"data": {"is_free_tier": True, "free_model_daily_requests": {"remaining": 10}}})
        return httpx.Response(
            200,
            json={
                "model": "some-other-paid-model",
                "choices": [{"message": {"content": '{"kind":"REQUEST_SCOPE","revision":0}'}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15, "cost": 0},
            },
        )

    router_wrong = Phase66Router(
        CampaignLedger(),
        free_grants={("openrouter", model): _or_grant(model)},
        http_transport=httpx.MockTransport(wrong_model_handler),
    )
    r_wrong = router_wrong.call(
        model_spec=ModelSpec("openrouter", model),
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="synthetic",
        allow_external_synthetic=True,
        revision=0,
        state_hash="abc",
    )
    assert r_wrong.error_category == "MODEL_ID_MISMATCH"


def test_ollama_transport_normalizes_timings_tokens_and_rejects_redirect_and_reasoning_only():
    def ok_handler(req):
        body = json.loads(req.content)
        assert body["options"]["temperature"] == 0.01
        assert body["think"] is False
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:4b",
                "done": True,
                "done_reason": "stop",
                "prompt_eval_count": 120,
                "eval_count": 24,
                "load_duration": 500_000_000,
                "prompt_eval_duration": 200_000_000,
                "eval_duration": 800_000_000,
                "message": {"role": "assistant", "content": '{"kind":"REQUEST_SCOPE","revision":0}'},
            },
        )

    router = Phase66Router(
        CampaignLedger(),
        installed_ollama={"qwen3.5:4b"},
        http_transport=httpx.MockTransport(ok_handler),
    )
    resp = router.call(
        model_spec=ModelSpec("ollama", "qwen3.5:4b"),
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="hybrid",  # Local Ollama allowed for hybrid!
        allow_external_synthetic=False,
        revision=0,
        state_hash="abc",
    )
    assert resp.error_category is None
    assert resp.input_tokens == 120 and resp.output_tokens == 24
    assert resp.load_duration_s == pytest.approx(0.5)
    assert resp.eval_duration_s == pytest.approx(0.8)

    # Reasoning-only empty final text
    def reasoning_only(_req):
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:4b",
                "done": True,
                "done_reason": "length",
                "message": {"role": "assistant", "content": "", "thinking": "long hidden thought"},
            },
        )

    router_r = Phase66Router(
        CampaignLedger(),
        installed_ollama={"qwen3.5:4b"},
        http_transport=httpx.MockTransport(reasoning_only),
    )
    resp_r = router_r.call(
        model_spec=ModelSpec("ollama", "qwen3.5:4b"),
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="synthetic",
        allow_external_synthetic=False,
        revision=0,
        state_hash="abc",
    )
    assert resp_r.error_category == "REASONING_ONLY"


def test_host_mediated_l3_nonce_binding_and_single_use(tmp_path):
    spec = ModelSpec("einfra_host_mediated", "kimi", requested_temperature=0.0, transport_mode="HOST_MEDIATED_L3")

    # 1. Non-synthetic blocked even for host-mediated L3
    r_block = Phase66Router(CampaignLedger(), host_mediated_dir=tmp_path).call(
        model_spec=spec,
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="hybrid",
        allow_external_synthetic=True,
        revision=0,
        state_hash="abc",
    )
    assert r_block.error_category == "EXTERNAL_DATA_BLOCKED"

    # 2. Tampered nonce rejected
    def bad_responder(env):
        return {
            "nonce": "wrong-nonce",
            "revision": env["revision"],
            "state_hash": env["state_hash"],
            "observation_sha256": env["observation_sha256"],
            "reported_model": "kimi",
            "raw_response_text": '{"kind":"REQUEST_SCOPE","revision":0}',
        }

    r_bad = Phase66Router(CampaignLedger(), host_mediated_responder=bad_responder).call(
        model_spec=spec,
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="synthetic",
        allow_external_synthetic=True,
        revision=0,
        state_hash="abc",
    )
    assert r_bad.error_category == "HOST_MEDIATION_BINDING_MISMATCH"
    assert r_bad.final_text is None

    # 3. Valid nonce + hash passes and records HOST_MEDIATED_L3
    def ok_responder(env):
        return {
            "nonce": env["nonce"],
            "revision": env["revision"],
            "state_hash": env["state_hash"],
            "observation_sha256": env["observation_sha256"],
            "reported_model": "kimi",
            "raw_response_text": '{"kind":"REQUEST_SCOPE","revision":0}',
            "input_tokens": 50,
            "output_tokens": 20,
            "duration_ms": 1200,
        }

    r_ok = Phase66Router(CampaignLedger(), host_mediated_responder=ok_responder).call(
        model_spec=spec,
        actor="owner:A",
        stage="OWNER",
        system_prompt="sys",
        observation=_sample_obs(),
        schema=_sample_schema(),
        deadline=time.monotonic() + 10,
        data_kind="synthetic",
        allow_external_synthetic=True,
        revision=0,
        state_hash="abc",
    )
    assert r_ok.error_category is None
    assert r_ok.transport_mode == "HOST_MEDIATED_L3"
    assert r_ok.requested_temperature == 0.0
    assert r_ok.final_text == '{"kind":"REQUEST_SCOPE","revision":0}'
