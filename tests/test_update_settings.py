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
