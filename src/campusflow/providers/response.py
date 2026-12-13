from dataclasses import asdict,dataclass
from typing import Any
from .base import ProviderError

class ProviderFailure(ProviderError):
    def __init__(self,category,http_status=None,diagnostic=None):
        self.category=category;self.http_status=http_status;self.diagnostic=diagnostic
        super().__init__(category)

@dataclass(frozen=True)
class LLMResponse:
    requested_provider: str
    requested_model: str
    actual_model: str | None = None
    content: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    reasoning_tokens: int | None = None
    total_tokens: int | None = None
    latency_s: float | None = None
    finish_reason: str | None = None
    error_category: str | None = None
    http_status: int | None = None
    retry_count: int = 0
    reported_cost_usd: float | None = None
    estimated_cost_usd: float | None = None
    cost_method: str | None = None
    usage_available: bool = False
    rate_limit_remaining: int | None = None
    retry_after_s: float | None = None
    temperature: float | None = None
    temperature_note: str | None = None
    diagnostic: str | None = None

    def as_dict(self): return asdict(self)
