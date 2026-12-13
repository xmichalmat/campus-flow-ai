"""Common LLM provider interface, parameter tracking, usage, and error taxonomy."""

from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, ConfigDict, Field


class LLMErrorCategory(StrEnum):
    """Explicit classification of runtime LLM and validation errors."""

    TRANSPORT = "transport"
    AUTHORIZATION = "authorization"
    RATE_LIMIT = "rate_limit"
    UNSUPPORTED_PARAMETER = "unsupported_parameter"
    MALFORMED_OUTPUT = "malformed_output"
    SEMANTIC_VALIDATION = "semantic_validation"
    POLICY_BLOCKED = "policy_blocked"
    MODEL_UNAVAILABLE = "model_unavailable"


class LLMProviderError(Exception):
    """Structured error raised by LLMProvider implementations."""

    def __init__(
        self,
        message: str,
        *,
        category: LLMErrorCategory,
        retryable: bool = False,
        status_code: int | None = None,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.category = category
        self.retryable = retryable
        self.status_code = status_code
        self.details = details or {}


class ProviderCapabilities(BaseModel):
    """Declared runtime provider capabilities."""

    model_config = ConfigDict(extra="forbid")

    supports_temperature: bool = True
    supports_structured_output: bool = True
    is_local: bool = True
    is_paid: bool = False


class GenerationParametersRecord(BaseModel):
    """Explicit record of requested vs. effective generation parameters."""

    model_config = ConfigDict(extra="forbid")

    requested: dict[str, Any] = Field(default_factory=dict)
    effective: dict[str, Any] = Field(default_factory=dict)
    unsupported_parameters: list[str] = Field(default_factory=list)


class TokenUsage(BaseModel):
    """Token counts when exposed by the provider (None = unknown)."""

    model_config = ConfigDict(extra="forbid")

    prompt_tokens: int | None = None
    completion_tokens: int | None = None
    total_tokens: int | None = None


class GenerationRequest(BaseModel):
    """Provider-independent structured extraction request."""

    model_config = ConfigDict(extra="forbid")

    system_prompt: str
    user_prompt: str
    temperature: float = Field(default=0.01, ge=0.0, le=2.0)
    max_output_tokens: int = Field(default=4096, ge=64, le=65536)
    response_format: str = "json"
    json_schema: dict[str, Any] | None = None


class GenerationResponse(BaseModel):
    """Provider-independent response with full audit metadata."""

    model_config = ConfigDict(extra="forbid")

    provider_name: str
    model: str
    raw_text: str
    latency_ms: float = Field(ge=0.0)
    parameters: GenerationParametersRecord
    usage: TokenUsage = Field(default_factory=TokenUsage)
    warnings: list[str] = Field(default_factory=list)


class LLMProvider(ABC):
    """Common interface isolating all provider-specific behavior."""

    @property
    @abstractmethod
    def provider_name(self) -> str:
        """Stable identifier of the provider (e.g., 'mock', 'ollama', 'openai_compatible')."""

    @property
    @abstractmethod
    def model_name(self) -> str:
        """Configured runtime model identifier."""

    @property
    @abstractmethod
    def capabilities(self) -> ProviderCapabilities:
        """Declared provider capabilities."""

    @abstractmethod
    def generate(self, request: GenerationRequest) -> GenerationResponse:
        """Execute a single bounded generation call without silent provider fallback."""
