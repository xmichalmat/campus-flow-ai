"""Tests for runtime LLM configuration (temperature=0.01), provider abstractions,
unsupported parameter reporting, policy guards, and timeout/retry handling."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from campusflow_prep.config import AppConfig, ExecutionConfig, LLMConfig, load_config
from campusflow_prep.llm.base import (
    GenerationRequest,
    LLMErrorCategory,
    LLMProviderError,
)
from campusflow_prep.llm.mock_provider import MockProvider
from campusflow_prep.llm.ollama_provider import OllamaProvider
from campusflow_prep.llm.openai_provider import OpenAICompatibleProvider
from campusflow_prep.models.document import DocumentStatus, NormalizedDocument
from campusflow_prep.pipeline.parser import CourseParser


def test_default_yaml_configuration_matches_policy() -> None:
    cfg = load_config(Path("config/default.yaml"))
    assert cfg.llm.provider == "ollama"
    assert cfg.llm.base_url == "http://127.0.0.1:11434"
    assert cfg.llm.model == "qwen3.5:9b"
    assert cfg.llm.temperature == 0.01
    assert cfg.llm.timeout_seconds == 120
    assert cfg.llm.max_retries == 2
    assert cfg.execution.concurrency == 1
    assert cfg.execution.allow_paid_api is False
    assert cfg.execution.allow_cloud_processing is False


def test_mock_provider_records_requested_effective_and_unsupported_temperature() -> None:
    req = GenerationRequest(system_prompt="sys", user_prompt="user", temperature=0.01)

    p_supported = MockProvider(supports_temperature=True, confirm_effective_temperature=True)
    resp = p_supported.generate(req)
    assert resp.parameters.requested["temperature"] == 0.01
    assert resp.parameters.effective["temperature"] == 0.01
    assert resp.parameters.unsupported_parameters == []

    p_unknown = MockProvider(supports_temperature=True, confirm_effective_temperature=False)
    resp_u = p_unknown.generate(req)
    assert resp_u.parameters.requested["temperature"] == 0.01
    assert resp_u.parameters.effective["temperature"] == "unknown"

    p_unsupported = MockProvider(supports_temperature=False)
    resp_no = p_unsupported.generate(req)
    assert resp_no.parameters.requested["temperature"] == 0.01
    assert resp_no.parameters.effective["temperature"] == "unsupported"
    assert "temperature" in resp_no.parameters.unsupported_parameters
    assert len(resp_no.warnings) >= 1


def test_ollama_provider_sends_temperature_0_01_and_records_unknown_effective() -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": "qwen3.5:9b",
                "message": {"role": "assistant", "content": '{"ok": true}'},
                "prompt_eval_count": 120,
                "eval_count": 45,
            },
        )

    provider = OllamaProvider(
        LLMConfig(provider="ollama", model="qwen3.5:9b", temperature=0.01),
        transport=httpx.MockTransport(handler),
    )
    resp = provider.generate(
        GenerationRequest(system_prompt="sys", user_prompt="usr", temperature=0.01)
    )
    assert captured["url"] == "http://127.0.0.1:11434/api/chat"
    assert captured["body"]["options"]["temperature"] == 0.01  # type: ignore[index]
    assert captured["body"]["format"] == "json"  # type: ignore[index]
    assert resp.parameters.requested["temperature"] == 0.01
    assert resp.parameters.effective["temperature"] == "unknown"
    assert resp.usage.prompt_tokens == 120
    assert resp.usage.completion_tokens == 45
    assert resp.usage.total_tokens == 165


def test_ollama_404_reports_model_unavailable_without_downloading() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(404, text="model 'qwen3.5:9b' not found")

    provider = OllamaProvider(
        LLMConfig(provider="ollama", model="qwen3.5:9b"),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        provider.generate(GenerationRequest(system_prompt="s", user_prompt="u"))
    assert exc_info.value.category == LLMErrorCategory.MODEL_UNAVAILABLE
    assert exc_info.value.retryable is False


def test_openai_compatible_blocks_paid_cloud_by_default() -> None:
    provider = OpenAICompatibleProvider(
        LLMConfig(
            provider="openai_compatible",
            base_url="https://api.example-cloud.invalid",
            model="gpt-x",
            temperature=0.01,
        ),
        execution=ExecutionConfig(allow_paid_api=False, allow_cloud_processing=False),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        provider.generate(GenerationRequest(system_prompt="s", user_prompt="u"))
    assert exc_info.value.category == LLMErrorCategory.POLICY_BLOCKED
    assert exc_info.value.retryable is False


def test_openai_compatible_local_mock_transport_handles_rate_limit_and_auth() -> None:
    def rate_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, text="rate limit exceeded")

    provider_429 = OpenAICompatibleProvider(
        LLMConfig(provider="openai_compatible", base_url="http://127.0.0.1:8000", model="local-m"),
        transport=httpx.MockTransport(rate_handler),
    )
    with pytest.raises(LLMProviderError) as exc_info:
        provider_429.generate(GenerationRequest(system_prompt="s", user_prompt="u"))
    assert exc_info.value.category == LLMErrorCategory.RATE_LIMIT
    assert exc_info.value.retryable is True

    def auth_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, text="invalid api key")

    provider_401 = OpenAICompatibleProvider(
        LLMConfig(provider="openai_compatible", base_url="http://127.0.0.1:8000", model="local-m"),
        transport=httpx.MockTransport(auth_handler),
    )
    with pytest.raises(LLMProviderError) as exc_info2:
        provider_401.generate(GenerationRequest(system_prompt="s", user_prompt="u"))
    assert exc_info2.value.category == LLMErrorCategory.AUTHORIZATION
    assert exc_info2.value.retryable is False


def test_parser_retries_on_timeout_then_succeeds() -> None:
    doc = NormalizedDocument(
        document_id="doc_111",
        original_filename="test.pdf",
        sha256="b" * 64,
        page_count=1,
        status=DocumentStatus.OK,
        normalized_text="[[PAGE 1]]\nCourse Code: SYN-101\nCourse Name: Test Course\nCredits: 4",
    )
    valid_json = json.dumps(
        {
            "schema_version": "course_draft/1.0",
            "source_document_id": "doc_111",
            "source_filename": "test.pdf",
            "source_sha256": "b" * 64,
            "extraction_status": "extracted",
            "status_reason": None,
            "courses": [],
            "warnings": [],
        }
    )
    provider = MockProvider(
        scripted_responses=[
            LLMProviderError("timeout #1", category=LLMErrorCategory.TRANSPORT, retryable=True),
            LLMProviderError("rate limit", category=LLMErrorCategory.RATE_LIMIT, retryable=True),
            valid_json,
        ]
    )
    cfg = AppConfig(llm=LLMConfig(provider="mock", max_retries=2, temperature=0.01))
    parser = CourseParser(provider=provider, config=cfg)
    outcome = parser.parse(doc)

    assert outcome.error_category is None
    assert outcome.attempts == 3
    assert outcome.retries == 2
    assert outcome.parameters.requested["temperature"] == 0.01
