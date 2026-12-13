"""CampusFlow AI Phase 6.7 — Reliable Tool Use & Strategic Multi-Agent Intelligence."""
from .contract import (
    R67_VERSION,
    InvocationContext,
    R67OfferChoice,
    R67ScopeRequest,
    R67StrategyBranch,
    R67StrategyPortfolio,
    build_r67_context,
    decode_r67_response,
    schema_for_stage,
)

__all__ = [
    "R67_VERSION",
    "InvocationContext",
    "R67OfferChoice",
    "R67ScopeRequest",
    "R67StrategyBranch",
    "R67StrategyPortfolio",
    "build_r67_context",
    "decode_r67_response",
    "schema_for_stage",
]
