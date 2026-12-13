"""Versioned bargaining envelopes and a finite action catalogue."""
from typing import Literal
from pydantic import Field
from campusflow.domain.models import StrictModel


class Message(StrictModel):
    schema_version: Literal['campusflow-bargaining/1'] = 'campusflow-bargaining/1'
    message_id: str
    run_id: str
    correlation_id: str
    base_revision: int
    sender: str
    recipients: tuple[str, ...]
    kind: Literal['REQUEST_INFORMATION','REQUEST_BLOCKERS','REQUEST_LOCAL_OPTIONS',
                  'REQUEST_COALITION_SOLVE','REQUEST_PRIORITY_EXCEPTION','OFFER','CONDITIONAL_OFFER',
                  'REJECT','COUNTEROFFER','CONSENT','VETO','PREPARE','COMMIT','ABORT','DECISION']
    transaction_id: str | None = None
    event_ids: tuple[str, ...] = ()
    conditions: tuple[str, ...] = ()
    reason: Literal['HARD_VIOLATION','UNAUTHORIZED_OWNER','SOFT_CEILING','STALE_REVISION',
                    'INCOMPLETE_CONSENT','TIMEOUT','INVALID_ACTION','PRIORITY_PERMISSION',
                    'SCOPE_EXHAUSTED','UNAVAILABLE'] | None = None
    detail: dict = Field(default_factory=dict)


class ModelAction(StrictModel):
    action_id: str = Field(min_length=1,max_length=64)


def select_action(raw, choices):
    parsed = ModelAction.model_validate_json(raw)
    if parsed.action_id not in choices:
        raise ValueError('unknown action')
    return parsed.action_id
