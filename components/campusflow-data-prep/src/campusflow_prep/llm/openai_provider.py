"""OpenAI-compatible HTTP LLM provider with strict paid/cloud policy enforcement."""

from __future__ import annotations

import os
import time
from typing import Any
from urllib.parse import urlparse

import httpx

from campusflow_prep.config import ExecutionConfig, LLMConfig
from campusflow_prep.llm.base import (
    GenerationParametersRecord,
    GenerationRequest,
    GenerationResponse,
    LLMErrorCategory,
    LLMProvider,
    LLMProviderError,
    ProviderCapabilities,
    TokenUsage,
)

_LOCAL_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


def _is_loopback(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in _LOCAL_HOSTS


class OpenAICompatibleProvider(LLMProvider):
    """Provider for OpenAI-compatible /v1/chat/completions endpoints.

    Enforces execution.allow_paid_api and execution.allow_cloud_processing before
    issuing any request. Credentials are read strictly from environment variables.
    """

    def __init__(
        self,
        config: LLMConfig,
        execution: ExecutionConfig | None = None,
        *,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._config = config
        self._execution = execution or ExecutionConfig()
        self._transport = transport
        self._supports_temperature = (
            config.supports_temperature
            if config.supports_temperature is not None
            else True
        )

    @property
    def provider_name(self) -> str:
        return "openai_compatible"

    @property
    def model_name(self) -> str:
        return self._config.model

    @property
    def capabilities(self) -> ProviderCapabilities:
        is_local = _is_loopback(self._config.base_url)
        return ProviderCapabilities(
            supports_temperature=self._supports_temperature,
            supports_structured_output=True,
            is_local=is_local,
            is_paid=not is_local,
        )

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        if not self.capabilities.is_local:
            if not self._execution.allow_cloud_processing:
                raise LLMProviderError(
                    f"Remote endpoint '{self._config.base_url}' blocked because "
                    "execution.allow_cloud_processing is false.",
                    category=LLMErrorCategory.POLICY_BLOCKED,
                    retryable=False,
                )
            if not self._execution.allow_paid_api:
                raise LLMProviderError(
                    f"Remote endpoint '{self._config.base_url}' blocked because "
                    "execution.allow_paid_api is false.",
                    category=LLMErrorCategory.POLICY_BLOCKED,
                    retryable=False,
                )

        headers: dict[str, str] = {"Content-Type": "application/json"}
        if self._config.api_key_env:
            token = os.environ.get(self._config.api_key_env)
            if not token:
                raise LLMProviderError(
                    f"Environment variable '{self._config.api_key_env}' is not set.",
                    category=LLMErrorCategory.AUTHORIZATION,
                    retryable=False,
                )
            headers["Authorization"] = f"Bearer {token}"

        requested: dict[str, Any] = {
            "temperature": request.temperature,
            "max_output_tokens": request.max_output_tokens,
            "response_format": request.response_format,
        }
        payload: dict[str, Any] = {
            "model": self._config.model,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "max_tokens": request.max_output_tokens,
        }

        unsupported: list[str] = []
        warnings: list[str] = []
        if self._supports_temperature:
            payload["temperature"] = request.temperature
            effective_temp: Any = "unknown"
        else:
            unsupported.append("temperature")
            effective_temp = "unsupported"
            warnings.append(
                "OpenAI-compatible model configured with supports_temperature=false; "
                "temperature was omitted."
            )

        if request.response_format == "json":
            payload["response_format"] = {"type": "json_object"}

        base = self._config.base_url.rstrip("/")
        endpoint = base if base.endswith("/chat/completions") else f"{base}/v1/chat/completions"

        start = time.perf_counter()
        try:
            with httpx.Client(
                timeout=self._config.timeout_seconds,
                transport=self._transport,
            ) as client:
                resp = client.post(endpoint, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMProviderError(
                f"OpenAI-compatible request timed out after {self._config.timeout_seconds}s: {exc}",
                category=LLMErrorCategory.TRANSPORT,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                f"OpenAI-compatible transport error: {exc}",
                category=LLMErrorCategory.TRANSPORT,
                retryable=True,
            ) from exc

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        self._raise_for_status(resp)

        try:
            body = resp.json()
        except ValueError as exc:
            raise LLMProviderError(
                f"Provider returned non-JSON HTTP body: {exc}",
                category=LLMErrorCategory.MALFORMED_OUTPUT,
                retryable=True,
            ) from exc

        choices = body.get("choices")
        if not isinstance(choices, list) or not choices:
            raise LLMProviderError(
                "Response missing non-empty 'choices' array.",
                category=LLMErrorCategory.MALFORMED_OUTPUT,
                retryable=True,
            )
        msg = choices[0].get("message") if isinstance(choices[0], dict) else None
        content = msg.get("content") if isinstance(msg, dict) else None
        if not isinstance(content, str):
            raise LLMProviderError(
                "Response missing string 'choices[0].message.content'.",
                category=LLMErrorCategory.MALFORMED_OUTPUT,
                retryable=True,
            )

        usage_obj = body.get("usage") if isinstance(body.get("usage"), dict) else {}
        usage = TokenUsage(
            prompt_tokens=(
                usage_obj.get("prompt_tokens")
                if isinstance(usage_obj.get("prompt_tokens"), int)
                else None
            ),
            completion_tokens=(
                usage_obj.get("completion_tokens")
                if isinstance(usage_obj.get("completion_tokens"), int)
                else None
            ),
            total_tokens=(
                usage_obj.get("total_tokens")
                if isinstance(usage_obj.get("total_tokens"), int)
                else None
            ),
        )

        return GenerationResponse(
            provider_name=self.provider_name,
            model=str(body.get("model") or self._config.model),
            raw_text=content,
            latency_ms=elapsed_ms,
            parameters=GenerationParametersRecord(
                requested=requested,
                effective={
                    "temperature": effective_temp,
                    "max_output_tokens": "unknown",
                    "response_format": request.response_format,
                },
                unsupported_parameters=unsupported,
            ),
            usage=usage,
            warnings=warnings,
        )

    def _raise_for_status(self, resp: httpx.Response) -> None:
        code = resp.status_code
        if 200 <= code < 300:
            return
        snippet = resp.text[:500]
        if code in (401, 403):
            raise LLMProviderError(
                f"Authorization failed (HTTP {code}).",
                category=LLMErrorCategory.AUTHORIZATION,
                retryable=False,
                status_code=code,
            )
        if code == 429:
            raise LLMProviderError(
                f"Rate limit exceeded (HTTP 429): {snippet}",
                category=LLMErrorCategory.RATE_LIMIT,
                retryable=True,
                status_code=code,
            )
        if code == 400 and ("temperature" in snippet.lower() or "unsupported" in snippet.lower()):
            raise LLMProviderError(
                f"Unsupported parameter rejected by provider (HTTP 400): {snippet}",
                category=LLMErrorCategory.UNSUPPORTED_PARAMETER,
                retryable=False,
                status_code=code,
            )
        raise LLMProviderError(
            f"HTTP error {code}: {snippet}",
            category=LLMErrorCategory.TRANSPORT,
            retryable=code >= 500,
            status_code=code,
        )
