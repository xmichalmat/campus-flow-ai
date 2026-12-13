"""Local Ollama LLM provider implementation (never auto-downloads models)."""

from __future__ import annotations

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


class OllamaProvider(LLMProvider):
    """HTTP client for local Ollama /api/chat with explicit parameter and error reporting."""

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
        return "ollama"

    @property
    def model_name(self) -> str:
        return self._config.model

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_temperature=self._supports_temperature,
            supports_structured_output=True,
            is_local=_is_loopback(self._config.base_url),
            is_paid=False,
        )

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        if not self.capabilities.is_local and not self._execution.allow_cloud_processing:
            raise LLMProviderError(
                f"Non-local Ollama endpoint '{self._config.base_url}' blocked because "
                "execution.allow_cloud_processing is false.",
                category=LLMErrorCategory.POLICY_BLOCKED,
                retryable=False,
            )

        requested: dict[str, Any] = {
            "temperature": request.temperature,
            "max_output_tokens": request.max_output_tokens,
            "response_format": request.response_format,
        }
        options: dict[str, Any] = {"num_predict": request.max_output_tokens}
        unsupported: list[str] = []
        warnings: list[str] = []

        if self._supports_temperature:
            options["temperature"] = request.temperature
            # Ollama /api/chat does not echo back applied sampling parameters in responses.
            effective_temp: Any = "unknown"
        else:
            unsupported.append("temperature")
            effective_temp = "unsupported"
            warnings.append(
                "Ollama model configured with supports_temperature=false; temperature was omitted."
            )

        payload: dict[str, Any] = {
            "model": self._config.model,
            "stream": False,
            "think": False,
            "messages": [
                {"role": "system", "content": request.system_prompt},
                {"role": "user", "content": request.user_prompt},
            ],
            "options": options,
        }
        if request.response_format == "json":
            payload["format"] = "json"

        endpoint = self._config.base_url.rstrip("/") + "/api/chat"
        start = time.perf_counter()

        try:
            with httpx.Client(
                timeout=self._config.timeout_seconds,
                transport=self._transport,
            ) as client:
                resp = client.post(endpoint, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMProviderError(
                f"Ollama request timed out after {self._config.timeout_seconds}s: {exc}",
                category=LLMErrorCategory.TRANSPORT,
                retryable=True,
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                f"Ollama transport error: {exc}",
                category=LLMErrorCategory.TRANSPORT,
                retryable=True,
            ) from exc

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        self._raise_for_status(resp)

        try:
            body = resp.json()
        except ValueError as exc:
            raise LLMProviderError(
                f"Ollama returned non-JSON HTTP body: {exc}",
                category=LLMErrorCategory.MALFORMED_OUTPUT,
                retryable=True,
            ) from exc

        message = body.get("message")
        content = message.get("content") if isinstance(message, dict) else None
        if not isinstance(content, str):
            raise LLMProviderError(
                "Ollama response missing string 'message.content'.",
                category=LLMErrorCategory.MALFORMED_OUTPUT,
                retryable=True,
            )

        prompt_tok = body.get("prompt_eval_count")
        comp_tok = body.get("eval_count")
        total_tok = (
            (prompt_tok + comp_tok)
            if isinstance(prompt_tok, int) and isinstance(comp_tok, int)
            else None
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
            usage=TokenUsage(
                prompt_tokens=prompt_tok if isinstance(prompt_tok, int) else None,
                completion_tokens=comp_tok if isinstance(comp_tok, int) else None,
                total_tokens=total_tok,
            ),
            warnings=warnings,
        )

    def _raise_for_status(self, resp: httpx.Response) -> None:
        code = resp.status_code
        if 200 <= code < 300:
            return
        text_snippet = resp.text[:500]
        if code in (401, 403):
            raise LLMProviderError(
                f"Ollama authorization error ({code}): {text_snippet}",
                category=LLMErrorCategory.AUTHORIZATION,
                retryable=False,
                status_code=code,
            )
        if code == 404:
            raise LLMProviderError(
                f"Ollama model '{self._config.model}' not available (HTTP 404). "
                "Automatic model downloads are disabled.",
                category=LLMErrorCategory.MODEL_UNAVAILABLE,
                retryable=False,
                status_code=code,
            )
        if code == 429:
            raise LLMProviderError(
                f"Ollama rate-limited request (HTTP 429): {text_snippet}",
                category=LLMErrorCategory.RATE_LIMIT,
                retryable=True,
                status_code=code,
            )
        if code == 400 and "temperature" in text_snippet.lower():
            raise LLMProviderError(
                f"Ollama rejected temperature parameter (HTTP 400): {text_snippet}",
                category=LLMErrorCategory.UNSUPPORTED_PARAMETER,
                retryable=False,
                status_code=code,
            )
        raise LLMProviderError(
            f"Ollama HTTP error {code}: {text_snippet}",
            category=LLMErrorCategory.TRANSPORT,
            retryable=code >= 500,
            status_code=code,
        )
