"""CampusFlow AI Phase 6.6 — Public-runtime LLM-driven agents & hybrid strategic planning."""
from .contract import (
    ACTION_KINDS,
    ESCALATION_REASONS,
    OBJECTIVES,
    REJECT_REASONS,
    VERSION,
    EvidenceAction,
    EscalateAction,
    ObservationContext,
    RejectOfferAction,
    ScopeAction,
    SelectOfferAction,
    build_observation,
    strictly_load_json,
)
from .quality import (
    ExtendedQualityProfile,
    Floor8FairBoard,
    extended_summarize,
    floor8_pareto_profile,
)

__all__ = [
    "ACTION_KINDS",
    "ESCALATION_REASONS",
    "OBJECTIVES",
    "REJECT_REASONS",
    "VERSION",
    "EvidenceAction",
    "EscalateAction",
    "ObservationContext",
    "RejectOfferAction",
    "ScopeAction",
    "SelectOfferAction",
    "build_observation",
    "strictly_load_json",
    "ExtendedQualityProfile",
    "Floor8FairBoard",
    "extended_summarize",
    "floor8_pareto_profile",
]
