"""Trusted-host consent for a single immutable hybrid dataset."""
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import hmac
import json
from uuid import uuid4

from campusflow.phase6_5.policy import PURPOSE

from .contracts import SimulationCandidate, SimulationReceipt

DURATION = timedelta(hours=24)
DOMAIN = b"campusflow-local-simulation-consent-v1\0"


def candidate(snapshot):
    manifest = snapshot.manifest
    return SimulationCandidate(fingerprint=snapshot.fingerprint, dataset_id=manifest.dataset_id,
        name=manifest.name, revision=manifest.revision, data_kind=manifest.data_kind,
        purpose=PURPOSE, scope="local-only").model_dump()


def now():
    return datetime.now(timezone.utc)


class SimulationGrants:
    def __init__(self, journal, key):
        self.journal = journal
        self.key = key

    def sign(self, claims):
        payload = json.dumps(claims, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(self.key, DOMAIN + payload, sha256).hexdigest()

    def read(self, expected, *, import_id=None):
        try:
            envelope = self.journal.simulation_receipt(fingerprint=expected["fingerprint"], import_id=import_id)
            if envelope is None:
                return "REQUIRED", None
            claims = envelope["claims"]
            if (not hmac.compare_digest(self.sign(claims), envelope["signature"])
                    or claims["candidate"] != expected
                    or claims["decision"] != "affirmative-local-only"
                    or import_id is not None and claims["import_id"] != import_id):
                return "REQUIRED", None
            receipt = SimulationReceipt.model_validate({key: claims[key] for key in SimulationReceipt.model_fields})
            if receipt.revoked_at:
                return "REVOKED", claims
            if not datetime.fromisoformat(receipt.authorized_at) <= now() < datetime.fromisoformat(receipt.expires_at):
                return "EXPIRED", claims
            return "AUTHORIZED", claims
        except (ValueError, KeyError, TypeError):
            return "REQUIRED", None

    def authorize(self, expected, import_id, principal):
        issued = now()
        claims = {"candidate": expected, "import_id": import_id, "grant_id": uuid4().hex,
                  "authorized_by": principal.actor, "decision": "affirmative-local-only",
                  "authorized_at": issued.isoformat(), "expires_at": (issued + DURATION).isoformat(),
                  "revoked_at": None}
        self.journal.save_simulation_receipt(claims, {"claims": claims, "signature": self.sign(claims)})

    def revoke(self, claims):
        claims = claims | {"revoked_at": now().isoformat()}
        self.journal.save_simulation_receipt(claims, {"claims": claims, "signature": self.sign(claims)}, revoke=True)
