"""HTTP settings permissions, optimistic revisions and durable secret lifecycle."""
from pathlib import Path
import stat

from fastapi.testclient import TestClient

from campusflow.http_backend.api import create_app
from campusflow.http_backend.storage import private_read, provision

BASE = "http://127.0.0.1:8000"
P = "/api/v1/settings"


def auth(state, role="decision_maker"):
    return {"Authorization": "Bearer " + private_read(state / f"{role}.token").decode().strip()}


def editable(view, **changes):
    fields = ("local_only", "providers", "assignments", "owner_overrides")
    return {key: view[key] for key in fields} | {"expected_revision": view["revision"]} | changes


def test_settings_credentials_are_revisioned_private_and_write_only(tmp_path):
    state = provision(tmp_path / "state")
    inventory = lambda: {"qwen3.5:4b": "sha-test"}
    key = "test-" + "first-secret-value"
    new_key = "test-" + "replacement-secret-value"
    with TestClient(create_app(state, inventory=inventory), base_url=BASE) as c:
        operator, decision = auth(state, "operator"), auth(state)
        assert c.get(P + "/config").status_code == 401
        assert c.get(P + "/config", headers=auth(state, "observer")).status_code == 403
        view = c.get(P + "/config", headers=operator).json()
        assert set(view["providers"]) == {"ollama", "openrouter", "cloudflare", "gemini", "groq"}
        assert view["local_only"] and not any(view["credentials"].values())
        body = editable(view, secret_updates={"groq": key})
        assert c.post(P + "/config", headers=operator, json=body).status_code == 403
        result = c.post(P + "/config", headers=decision, json=body)
        assert result.status_code == 200 and result.json()["credentials"]["groq"]
        assert key not in result.text
        assert c.post(P + "/config", headers=decision, json=body).json() == {"code": "SETTINGS_REVISION_CHANGED"}
        current = result.json()
        assert not current["providers"]["groq"]["enabled"]
        blank = c.post(P + "/config", headers=decision, json=editable(current, secret_updates={"groq": ""}))
        assert blank.status_code == 200 and blank.json()["credentials"]["groq"]
        assert key.encode() not in (state / "provider-settings.json").read_bytes()
        files = list((state / "provider-secrets").iterdir())
        assert len(files) == 1 and files[0].read_text() == key
        assert stat.S_IMODE(files[0].stat().st_mode) == 0o600
        assert stat.S_IMODE(files[0].parent.stat().st_mode) == 0o700
    with TestClient(create_app(state, inventory=inventory), base_url=BASE) as c:
        persisted = c.get(P + "/config", headers=decision)
        assert persisted.status_code == 200 and key not in persisted.text
        view = persisted.json()
        assert view["revision"] == 2 and view["credentials"]["groq"]
        updated = c.post(P + "/config", headers=decision,
                         json=editable(view, secret_updates={"groq": new_key})).json()
        assert len(list((state / "provider-secrets").iterdir())) == 1
        assert not files[0].exists()
        removed = c.post(P + "/config", headers=decision,
                         json=editable(updated, secret_updates={"groq": None})).json()
        assert not removed["credentials"]["groq"]
        assert not list((state / "provider-secrets").iterdir())


def test_settings_provider_probe_is_honest_and_fail_closed(tmp_path):
    state = provision(tmp_path / "state")
    with TestClient(create_app(state, inventory=lambda: {"qwen3.5:4b": "digest"}), base_url=BASE) as c:
        headers = auth(state)
        view = c.get(P + "/config", headers=headers).json()
        local = c.post(P + "/providers/ollama/test", headers=headers).json()
        assert local["status"] == "MODEL_AVAILABLE" and local["metadata_checked"]
        assert not local["inference_verified"]
        assert c.post(P + "/providers/openrouter/test", headers=headers).json()["status"] == "PROVIDER_DISABLED"
        view["providers"]["cloudflare"]["enabled"] = True
        view["providers"]["ollama"]["base_url"] = "http://192.0.2.5:11434"
        invalid = c.post(P + "/config", headers=headers, json=editable(view))
        assert invalid.status_code == 422 and "192.0.2.5" not in invalid.text
        view["providers"]["ollama"]["base_url"] = "http://127.0.0.1:11434"
        result = c.post(P + "/config", headers=headers, json=editable(view, local_only=False))
        assert result.status_code == 200
        probe = c.post(P + "/providers/cloudflare/test", headers=headers).json()
        assert probe["status"] == "CREDENTIAL_FIELDS_MISSING"
        assert set(probe["missing"]) == {"account_id", "credential"}
        assert not probe["metadata_checked"]
        assert not probe["inference_verified"]


def test_saved_assignments_bind_to_runtime_and_disabled_ollama_is_not_probed(tmp_path):

    state = provision(tmp_path / "state")
    inventory = {"qwen3.5:4b": "digest-4b", "qwen3.5:9b": "digest-9b"}
    inventory_reads = []
    def models():
        inventory_reads.append(True)
        return inventory

    with TestClient(create_app(state, inventory=models), base_url=BASE) as c:
        headers = auth(state)
        p = Path("components/campusflow-data-prep/data/demo/output/campusflow_dataset_v1.zip")
        upload = c.post("/api/v1/datasets/import", files={"file": (p.name, p.read_bytes())}, headers=headers)
        fingerprint = upload.json()["fingerprint"]
        view = c.get(P + "/config", headers=headers).json()
        view["assignments"]["QUALITY_STRATEGY"]["model"] = "qwen3.5:9b"
        view["owner_overrides"][fingerprint] = {"O1": {"provider": "ollama", "model": "qwen3.5:9b"}}
        assert c.post(P + "/config", headers=headers, json=editable(view)).status_code == 200
        m = c.app.state.manager
        binding = m.runtime_binding(fingerprint)
        m.activate_runtime(binding)
        owner = sorted(m.problem(fingerprint).entities["agents"])[0]
        assert m.facade.models[owner].model_id == "qwen3.5:9b"
        assert m.facade.models["QUALITY_STRATEGY"].model_id == "qwen3.5:9b"
        assert m.facade.models["default"].model_id == "qwen3.5:4b"
        view = c.get(P + "/config", headers=headers).json()
        view["providers"]["ollama"]["enabled"] = False
        view["providers"]["openrouter"]["enabled"] = True
        view["local_only"] = False
        view["assignments"] = {name: {"provider": "openrouter", "model": None} for name in view["assignments"]}
        view["owner_overrides"] = {}
        reads = len(inventory_reads)
        assert c.post(P + "/config", headers=headers, json=editable(view)).status_code == 200
        assert c.get("/api/v1/health").json()["status"] == "ok"
        ready = c.get("/api/v1/ready")
        assert ready.status_code == 503 and ready.json()["api_ready"] and not ready.json()["planning_ready"]
        assert len(inventory_reads) == reads
        from campusflow.http_backend.manager import APIError
        import pytest
        with pytest.raises(APIError) as stale:
            m.captured({"captured": {"mode": "fresh", "dataset": fingerprint, **binding}})
        assert stale.value.code == "MODEL_CONFIGURATION_CHANGED"


def test_cloud_metadata_uses_fixed_hosts_and_never_qualifies_inference(tmp_path):
    import httpx
    from campusflow.http_backend.settings import Settings, SettingsUpdate

    state = provision(tmp_path / "state")
    settings = Settings(state, {"default": "qwen3.5:4b"})
    providers = settings.view({}).model_dump()["providers"]
    clouds = {
        "openrouter": "openrouter.ai",
        "cloudflare": "api.cloudflare.com",
        "gemini": "generativelanguage.googleapis.com",
        "groq": "api.groq.com",
    }
    for provider in clouds:
        providers[provider]["enabled"] = True
    providers["cloudflare"]["account_id"] = "0"*32
    settings.update(SettingsUpdate.model_validate(editable(settings.view({}).model_dump(),
        local_only=False, providers=providers, secret_updates={p: "fixture-credential" for p in clouds})))

    for provider, host in clouds.items():
        expected_model = providers[provider]["model"]
        calls = []
        def http(req):
            calls.append(req.url.path)
            assert req.url.host == host and req.url.scheme == "https"
            assert req.method == "GET" and not req.url.userinfo
            assert req.headers.get("authorization") or req.headers.get("x-goog-api-key")
            if provider == "cloudflare":
                return httpx.Response(200, json={"result": [{"name": expected_model}]})
            if provider == "gemini":
                return httpx.Response(200, json={"name": "models/"+expected_model, "supportedGenerationMethods":["generateContent"]})
            if req.url.path.endswith("/key"):
                return httpx.Response(200, json={"data":{"is_free_tier": True,
                    "free_model_daily_requests":{"remaining":10}}})
            return httpx.Response(200, json={"data":[{"id":expected_model,"pricing":{"prompt":"0","completion":"0"}}]})
        reply = settings.probe_external(provider, transport=httpx.MockTransport(http))
        assert reply.status == "METADATA_AVAILABLE_FREE_TIER_UNVERIFIED"
        assert reply.metadata_checked and not reply.inference_verified and calls

    limited = settings.probe_external("groq", transport=httpx.MockTransport(
        lambda _: httpx.Response(429, json={"error":{"message":"provider error body suppressed"}})))
    assert limited.status == "RATE_LIMITED" and not limited.inference_verified
    assert "suppressed" not in limited.model_dump_json()
