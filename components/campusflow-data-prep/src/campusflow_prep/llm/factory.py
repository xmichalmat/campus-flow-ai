"""Factory for constructing the configured runtime LLMProvider without silent fallback."""

from __future__ import annotations

import httpx

from campusflow_prep.config import AppConfig
from campusflow_prep.llm.base import LLMProvider
from campusflow_prep.llm.mock_provider import MockProvider
from campusflow_prep.llm.ollama_provider import OllamaProvider
from campusflow_prep.llm.openai_provider import OpenAICompatibleProvider


def create_provider(
    config: AppConfig,
    *,
    transport: httpx.BaseTransport | None = None,
) -> LLMProvider:
    """Instantiate the exact provider configured in AppConfig. Never silently switches providers."""
    provider_kind = config.llm.provider
    if provider_kind == "mock":
        return MockProvider(config=config.llm)
    if provider_kind == "ollama":
        return OllamaProvider(
            config=config.llm,
            execution=config.execution,
            transport=transport,
        )
    if provider_kind == "openai_compatible":
        return OpenAICompatibleProvider(
            config=config.llm,
            execution=config.execution,
            transport=transport,
        )
    raise ValueError(f"Unsupported LLM provider: {provider_kind}")
