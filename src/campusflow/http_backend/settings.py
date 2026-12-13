"""Revisioned local application configuration. Secrets are never part of a public DTO."""
import json
import os
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Annotated, Literal
from uuid import uuid4

from pydantic import Field, SecretStr, StringConstraints, model_validator

from campusflow.providers.free_adapters import CREDENTIALS, FreeAdapter
from campusflow.providers.response import ProviderFailure
from llm_http_templates.renderer import Renderer

from .contracts import Fingerprint, Strict
from .provider_verification import REMEDIATION, SOURCES, ProviderVerification
from .storage import fsync_directory, private_directory, private_read, write_once

Provider = Literal["ollama", "openrouter", "cloudflare", "gemini", "groq"]
Role = Literal["default", "QUALITY_STRATEGY", "PEER", "PREFERENCE", "PDF_EXTRACTION"]
ROLES = ("default", "QUALITY_STRATEGY", "PEER", "PREFERENCE", "PDF_EXTRACTION")
ModelId = Annotated[str, StringConstraints(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$|^@cf/[A-Za-z0-9._/-]+$")]
OwnerId = Annotated[str, StringConstraints(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/@+-]*$")]
AccountId = Annotated[str, StringConstraints(pattern=r"^[a-fA-F0-9]{32}$")]
SecretRef = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
Revision = Annotated[int, Field(ge=0)]
LOCAL_URL = "http://127.0.0.1:11434"
PROVIDERS = Renderer().registry


class SettingsError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


class ProviderProfile(Strict):
    enabled: bool
    model: ModelId
    account_id: AccountId | None = None
    base_url: Literal["http://127.0.0.1:11434", "http://localhost:11434"] | None = None


class Selection(Strict):
    provider: Provider
    model: ModelId | None = None


class EditableSettings(Strict):
    local_only: bool
    providers: Annotated[dict[Provider, ProviderProfile], Field(max_length=5)]
    assignments: dict[Role, Selection]
    owner_overrides: Annotated[dict[Fingerprint, Annotated[dict[OwnerId, Selection], Field(max_length=128)]], Field(max_length=128)] = Field(default_factory=dict)

    @model_validator(mode="after")
    def consistent(self):
        if self.providers.keys() != PROVIDERS.keys() or set(self.assignments) != set(ROLES):
            raise ValueError("provider and role inventory must be complete")
        for provider, profile in self.providers.items():
            if (provider != "cloudflare" and profile.account_id is not None
                    or provider != "ollama" and profile.base_url is not None):
                raise ValueError("provider fields do not match")
        return self


class SettingsUpdate(EditableSettings):
    expected_revision: Revision
    secret_updates: dict[Provider, SecretStr | None] = Field(default_factory=dict)


class StoredSettings(EditableSettings):
    revision: Revision = 0
    secret_refs: dict[Provider, SecretRef] = Field(default_factory=dict)
    legacy_owners: dict[str, Selection] = Field(default_factory=dict)


class SettingsView(EditableSettings):
    revision: Revision
    credentials: dict[Provider, bool]
    available_local_models: list[str]
    requested_temperature: float = 0.01


class ProviderCheck(Strict):
    status: str
    models: list[str] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    metadata_checked: bool = False
    inference_verified: bool = False
    model: str | None = None
    plan: str | None = None
    verified_at: str | None = None
    expires_at: str | None = None
    sources: list[str] = Field(default_factory=list)
    next_step: str | None = None
    remaining_requests: int | None = None
    synthetic_probe_used: bool = False
    actual_model: str | None = None
    total_tokens: int | None = None
    reported_cost_usd: float | None = None


class ProviderTestRequest(Strict):
    synthetic_inference: bool = False
    attested_zero_charge: bool = False


def write_private_json(path, value):
    """Replace only the target entry after syncing private staged content."""
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        temporary = Path(stream.name)
        try:
            stream.write(value.model_dump_json().encode())
            stream.flush()
            os.fsync(stream.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    fsync_directory(path.parent)


class Settings:
    def __init__(self, state, host_models, *, journal=None, key=None):
        self.verification = ProviderVerification(journal, key) if journal is not None else None
        self.path = state / "provider-settings.json"
        self.secret_dir = private_directory(state / "provider-secrets")
        try:
            raw = private_read(self.path)
        except FileNotFoundError:
            default = host_models["default"]
            providers = {name: ProviderProfile(enabled=name == "ollama",
                model=default if name == "ollama" else row["default_model"],
                base_url=LOCAL_URL if name == "ollama" else None) for name, row in PROVIDERS.items()}
            self.value = StoredSettings(local_only=True, providers=providers,
                assignments={role: Selection(provider="ollama",
                    model=host_models.get(role, "qwen3.5:9b" if role == "PDF_EXTRACTION" else default))
                    for role in ROLES},
                legacy_owners={name: Selection(provider="ollama", model=model)
                               for name, model in host_models.items() if name not in ROLES})
        else:
            self.value = StoredSettings.model_validate_json(raw)
        for ref in self.value.secret_refs.values():
            private_read(self.secret_dir / ref)

    def effective(self, role, fingerprint=None, owner=None):
        value = self.value
        scoped = value.owner_overrides.get(fingerprint, {})
        selection = ((scoped.get(owner) or value.legacy_owners.get(owner)) if role == "default" else None)
        selection = selection or value.assignments[role]
        return selection.provider, selection.model or value.providers[selection.provider].model

    def secret(self, provider):
        ref = self.value.secret_refs.get(provider)
        return private_read(self.secret_dir / ref).decode() if ref is not None else None

    def view(self, inventory):
        value = self.value
        return SettingsView(**value.model_dump(include=set(EditableSettings.model_fields) | {"revision"}),
            credentials={name: name in value.secret_refs for name in PROVIDERS},
            available_local_models=sorted(inventory) if value.providers["ollama"].enabled else [])

    def check(self, provider, inventory, *, model=None):
        profile = self.value.providers[provider]
        if not profile.enabled:
            return ProviderCheck(status="PROVIDER_DISABLED")
        if provider == "ollama":
            available = sorted(inventory)
            return ProviderCheck(status=("MODEL_AVAILABLE" if (model or profile.model) in inventory else
                "MODEL_UNAVAILABLE" if available else "PROVIDER_UNAVAILABLE"), models=available, metadata_checked=True)
        if self.value.local_only:
            return ProviderCheck(status="LOCAL_ONLY")
        missing = []
        if provider not in self.value.secret_refs:
            missing.append("credential")
        if provider == "cloudflare" and not profile.account_id:
            missing.append("account_id")
        if missing:
            return ProviderCheck(status="CREDENTIAL_FIELDS_MISSING", missing=missing, model=model or profile.model,
                                 sources=SOURCES[provider], next_step=REMEDIATION[provider])
        if provider == "openrouter" and not (model or profile.model).endswith(":free"):
            return ProviderCheck(status="PAID_ROUTING_BLOCKED")
        if self.verification and self.verification.current(self.provider_binding(provider, model or profile.model)):
            return ProviderCheck(status="EXTERNAL_DATA_AUTHORIZATION_REQUIRED", model=model or profile.model)
        return ProviderCheck(status="FREE_TIER_UNVERIFIED", model=model or profile.model)

    def provider_binding(self, provider, model):
        return self.verification.binding(provider, model, self.value.secret_refs.get(provider), self.secret(provider),
                                         self.value.providers[provider].account_id)

    def probe_external(self, provider, *, transport=None, principal=None, test=None):
        """Bounded explicit inventory and optional separately approved fixed synthetic probe."""
        gate = self.check(provider, {})
        if gate.status not in {"FREE_TIER_UNVERIFIED", "EXTERNAL_DATA_AUTHORIZATION_REQUIRED"}:
            return gate
        profile = self.value.providers[provider]
        environment = {CREDENTIALS[provider]: self.secret(provider)}
        if provider == "cloudflare":
            environment["CLOUDFLARE_ACCOUNT_ID"] = profile.account_id
        common = {"model": profile.model, "sources": SOURCES[provider], "next_step": REMEDIATION[provider]}
        if self.verification is None:
            return ProviderCheck(status="FREE_TIER_UNVERIFIED", **common)
        try:
            adapter = FreeAdapter(provider, profile.model, transport=transport, environment=environment, metadata_only=True)
            binding = self.provider_binding(provider, profile.model)
            details = {}
            if test and test.synthetic_inference:
                if not test.attested_zero_charge or not principal or principal.role != "decision_maker":
                    return ProviderCheck(status="SYNTHETIC_PROBE_ATTESTATION_REQUIRED", **common)
                entry, details = self.verification.test(adapter, binding, principal)
            else:
                entry = self.verification.refresh(adapter, binding)
        except ProviderFailure as error:
            return ProviderCheck(status=error.category, **common, metadata_checked=error.http_status is not None,
                                 synthetic_probe_used=self.verification.journal.provider_attempt(provider))
        except (ValueError, TypeError, KeyError, AttributeError):
            return ProviderCheck(status="INVALID_RESPONSE", **common)
        evidence = entry["evidence"]
        return ProviderCheck(status="INFERENCE_VERIFIED" if details else evidence["status"],
            models=[profile.model] if evidence["available"] else [], **common,
            metadata_checked=True, inference_verified=bool(details), plan=entry["plan"],
            verified_at=entry["verified_at"], expires_at=entry["expires_at"] if entry["plan"] else None,
            remaining_requests=evidence.get("remaining_requests"),
            synthetic_probe_used=self.verification.journal.provider_attempt(provider), **details)

    def update(self, body):
        old = self.value
        if body.expected_revision != old.revision:
            raise SettingsError(409, "SETTINGS_REVISION_CHANGED")
        changed_secrets = {name: None if value is None else value.get_secret_value().strip()
                           for name, value in body.secret_updates.items()}
        for provider, value in changed_secrets.items():
            if provider == "ollama" or value and not re.fullmatch(r"[!-~]{1,2048}", value):
                raise SettingsError(422, "INVALID_PROVIDER_CREDENTIAL")
        references = dict(old.secret_refs)
        new_refs = []
        try:
            for provider, value in changed_secrets.items():
                if value is None:
                    references.pop(provider, None)
                elif value:
                    reference = uuid4().hex
                    write_once(self.secret_dir / reference, value.encode())
                    new_refs.append(reference)
                    references[provider] = reference
            candidate = StoredSettings(**body.model_dump(include=set(EditableSettings.model_fields)),
                                       revision=old.revision + 1, secret_refs=references,
                                       legacy_owners=old.legacy_owners)
            write_private_json(self.path, candidate)
        except BaseException:
            # On an uncertain fsync result retain the private candidates; never unlink a referenced secret.
            if not self.path.exists():
                for reference in new_refs:
                    (self.secret_dir / reference).unlink(missing_ok=True)
            raise
        self.value = candidate
        for obsolete in set(old.secret_refs.values()) - set(references.values()):
            (self.secret_dir / obsolete).unlink(missing_ok=True)
        fsync_directory(self.secret_dir)
        return candidate
