"""Current provider metadata and zero-cost fixed-prompt connection verification."""
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from hashlib import sha256
import hmac
import json
import re
from time import monotonic
from urllib.parse import quote

from campusflow.providers.free_adapters import FreeAdapter
from campusflow.providers.response import ProviderFailure

SOURCES = {
    "openrouter": ["https://openrouter.ai/docs/guides/routing/provider-selection",
                   "https://openrouter.ai/docs/api/api-reference/api-keys/get-current-api-key",
                   "https://openrouter.ai/collections/free-models"],
    "groq": ["https://console.groq.com/docs/rate-limits", "https://console.groq.com/docs/billing-faqs"],
    "cloudflare": ["https://developers.cloudflare.com/workers-ai/platform/pricing/",
                   "https://developers.cloudflare.com/changelog/post/2026-07-28-models-require-workers-paid/"],
    "gemini": ["https://ai.google.dev/gemini-api/docs/pricing", "https://ai.google.dev/gemini-api/docs/billing"],
}
REMEDIATION = {
    "openrouter": "Ověřte přesný model :free, nulové ceny zvoleného směrování a kladnou bezplatnou kvótu klíče.",
    "groq": "V konzoli Groq ověřte Free tarif organizace klíče a kvótu modelu. API inventář nepotvrzuje tarif ani účtování.",
    "cloudflare": "Ověřte Workers Free pro konkrétní účet a dostupnost modelu v tomto tarifu. Nepoužívejte AI Gateway kredity.",
    "gemini": "V AI Studio ověřte přiřazení klíče k projektu, stav bez placeného účtování, bezplatnost modelu a kvótu projektu.",
}
NO_BILLING_EVIDENCE = {
    "groq": "GROQ_ORGANIZATION_TIER_UNVERIFIED",
    "cloudflare": "CLOUDFLARE_WORKERS_PLAN_UNVERIFIED",
    "gemini": "GEMINI_PROJECT_BILLING_UNVERIFIED",
}
OPENROUTER_MAX_PRICE = {key: 0 for key in ("prompt", "completion", "request", "image", "audio")}
TTL = timedelta(minutes=10)
DOMAIN = b"campusflow-provider-metadata-v1\0"


def utc_now():
    return datetime.now(timezone.utc)


def price_zero(pricing):
    if not isinstance(pricing, dict) or not {"prompt", "completion"} <= pricing.keys():
        return False
    try:
        return all(type(value) in (str, int, float) and Decimal(str(value)).is_finite()
                   and Decimal(str(value)) == 0 for value in pricing.values())
    except InvalidOperation:
        return False


def openrouter_metadata(adapter, deadline):
    model = adapter.model
    if not model.endswith(":free") or model.count("/") != 1:
        raise ProviderFailure("PAID_ROUTING_BLOCKED")
    key_document, _, _ = adapter.request("GET", "/key", deadline)
    key = key_document.get("data", {})
    if not isinstance(key, dict) or type(key.get("is_free_tier")) is not bool:
        raise ProviderFailure("INVALID_RESPONSE", 200)
    listing, _, _ = adapter.request("GET", "/models", deadline)
    models = listing.get("data", [])
    selected = next((item for item in models if item.get("id") == model), None)
    if selected is None:
        raise ProviderFailure("MODEL_UNAVAILABLE", 200)
    if not price_zero(selected.get("pricing")):
        return {"status": "OPENROUTER_PRICE_UNVERIFIED", "available": True}
    if key["is_free_tier"] is not True:
        return {"status": "OPENROUTER_ACCOUNT_TIER_UNVERIFIED", "available": True}
    quota = key.get("free_model_daily_requests")
    remaining = quota.get("remaining") if isinstance(quota, dict) else None
    if type(remaining) is not int:
        return {"status": "OPENROUTER_QUOTA_UNVERIFIED", "available": True}
    if remaining <= 0:
        return {"status": "RATE_LIMITED", "available": True, "remaining_requests": 0}
    endpoint_path = "/models/" + "/".join(quote(part, safe=":") for part in model.split("/")) + "/endpoints"
    listing, _, _ = adapter.request("GET", endpoint_path, deadline)
    data = listing.get("data", {})
    if data.get("id") != model:
        return {"status": "OPENROUTER_ROUTE_UNVERIFIED", "available": True, "remaining_requests": remaining}
    routes = sorted({item["tag"] for item in data.get("endpoints", [])
              if isinstance(item.get("tag"), str) and re.fullmatch(r"[A-Za-z0-9._/-]{1,120}", item["tag"])
              and price_zero(item.get("pricing"))})
    if not routes:
        return {"status": "OPENROUTER_ROUTE_UNVERIFIED", "available": True, "remaining_requests": remaining}
    return {"status": "ZERO_COST_ELIGIBLE", "available": True, "remaining_requests": remaining,
            "route": routes[0], "provider_account": {name: key.get(name) for name in ("organization_id", "workspace_id")}}


def metadata(adapter, deadline):
    provider = adapter.provider
    if provider == "openrouter":
        return openrouter_metadata(adapter, deadline)
    payload = adapter.inventory(deadline)
    status = NO_BILLING_EVIDENCE[provider]
    if provider == "cloudflare" and adapter.model == "@cf/zai-org/glm-4.7-flash":
        status = "CLOUDFLARE_MODEL_REQUIRES_PAID_PLAN"
    return {"status": status, "available": bool(payload.get("available"))}


def openrouter_probe(adapter, route, deadline):
    """The only modern cloud inference path accepts no caller-supplied content."""
    body = {
        "model": adapter.model,
        "messages": [{"role": "user", "content": 'Reply with exactly this JSON object: {"check":"ok"}'}],
        "max_tokens": 32,
        "reasoning": {"enabled": False},
        "provider": {"only": [route], "order": [route], "allow_fallbacks": False, "max_price": OPENROUTER_MAX_PRICE},
    }
    data, status, _ = adapter.request("POST", "/chat/completions", deadline, payload=body)
    usage = data.get("usage", {})
    cost = usage.get("cost")
    if cost is not None and (type(cost) not in (int, float) or cost != 0):
        raise ProviderFailure("BILLING_BLOCKED", status)
    try:
        answer = json.loads(data["choices"][0]["message"]["content"])
    except (KeyError, IndexError, TypeError, ValueError):
        raise ProviderFailure("INVALID_RESPONSE", status) from None
    if answer != {"check": "ok"}:
        raise ProviderFailure("INVALID_RESPONSE", status)
    allowed_names = {adapter.model, adapter.model.removesuffix(":free")}
    if data.get("model") not in allowed_names:
        raise ProviderFailure("MODEL_IDENTITY_MISMATCH", status)
    return {"actual_model": data["model"], "reported_cost_usd": cost,
            "total_tokens": usage.get("total_tokens") if type(usage.get("total_tokens")) is int else None}


class ProviderVerification:
    def __init__(self, journal, key):
        self.journal = journal
        self.key = key

    def sign(self, value):
        return hmac.new(self.key, DOMAIN + json.dumps(value, sort_keys=True, separators=(",", ":")).encode(), sha256).hexdigest()

    def binding(self, provider, model, credential_reference, secret, account_id):
        # Keeping an opaque keyed binding also detects a credential file replaced outside Settings.
        opaque = self.sign({"reference": credential_reference, "secret": secret, "account": account_id})
        return {"provider": provider, "model": model, "identity": opaque}

    def current(self, binding):
        try:
            envelope = self.journal.provider_evidence(binding["provider"])
            if envelope is None:
                return None
            entry = envelope["entry"]
            if (not hmac.compare_digest(self.sign(entry), envelope["signature"]) or entry["binding"] != binding
                    or entry["evidence"]["status"] != "ZERO_COST_ELIGIBLE"
                    or not datetime.fromisoformat(entry["verified_at"]) <= utc_now() < datetime.fromisoformat(entry["expires_at"])):
                return None
            return entry
        except (ValueError, KeyError, TypeError):
            return None

    def refresh(self, adapter, binding):
        # A failed refresh retires the previous receipt, including quota exhaustion.
        self.journal.put_provider_evidence(binding["provider"], None)
        details = metadata(adapter, monotonic() + 10)
        account = details.pop("provider_account", None)
        if account:
            details["account_binding"] = self.sign(account)
        checked = utc_now()
        entry = {"binding": binding, "evidence": details, "verified_at": checked.isoformat(),
                 "expires_at": (checked + TTL).isoformat(), "sources": SOURCES[adapter.provider],
                 "plan": "openrouter_free_no_paid_route" if details["status"] == "ZERO_COST_ELIGIBLE" else None}
        if details["status"] == "ZERO_COST_ELIGIBLE":
            self.journal.put_provider_evidence(adapter.provider, {"entry": entry, "signature": self.sign(entry)})
        return entry

    def test(self, adapter, binding, principal):
        if adapter.provider != "openrouter":
            raise ProviderFailure(NO_BILLING_EVIDENCE[adapter.provider])
        if self.journal.provider_attempt(adapter.provider):
            raise ProviderFailure("SYNTHETIC_PROBE_ALREADY_USED")
        entry = self.refresh(adapter, binding)
        evidence = entry["evidence"]
        if evidence["status"] != "ZERO_COST_ELIGIBLE":
            raise ProviderFailure(evidence["status"])
        if not self.journal.reserve_provider_attempt(adapter.provider, adapter.model, principal.actor):
            raise ProviderFailure("SYNTHETIC_PROBE_ALREADY_USED")
        try:
            result = openrouter_probe(adapter, evidence["route"], monotonic() + 20)
        except ProviderFailure as error:
            self.journal.finish_provider_attempt(adapter.provider, error.category)
            if error.category in {"AUTHENTICATION_FAILED", "PERMISSION_DENIED", "RATE_LIMITED", "BILLING_BLOCKED", "MODEL_IDENTITY_MISMATCH"}:
                self.journal.put_provider_evidence(adapter.provider, None)
            raise
        except (ValueError, KeyError, TypeError, AttributeError):
            self.journal.finish_provider_attempt(adapter.provider, "INVALID_RESPONSE")
            raise ProviderFailure("INVALID_RESPONSE") from None
        self.journal.finish_provider_attempt(adapter.provider, "INFERENCE_VERIFIED")
        return entry, result
