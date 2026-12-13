"""Runtime configuration loading and validation."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field


class LLMConfig(BaseModel):
    """Provider-independent LLM runtime configuration."""

    model_config = ConfigDict(extra="forbid")

    provider: Literal["ollama", "openai_compatible", "mock"] = "ollama"
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3.5:9b"
    temperature: float = Field(default=0.01, ge=0.0, le=2.0)
    timeout_seconds: float = Field(default=120.0, gt=0.0, le=600.0)
    max_retries: int = Field(default=2, ge=0, le=10)
    max_output_tokens: int = Field(default=4096, ge=64, le=65536)
    api_key_env: str | None = None
    supports_temperature: bool | None = None


class ExecutionConfig(BaseModel):
    """Execution guardrails and safety flags."""

    model_config = ConfigDict(extra="forbid")

    concurrency: int = Field(default=1, ge=1, le=8)
    allow_paid_api: bool = False
    allow_cloud_processing: bool = False


class LimitsConfig(BaseModel):
    """Deterministic resource limits for untrusted document processing."""

    model_config = ConfigDict(extra="forbid")

    max_file_size_bytes: int = Field(default=26_214_400, ge=1024)
    max_pages: int = Field(default=100, ge=1, le=2000)
    max_output_chars: int = Field(default=200_000, ge=1000)
    min_chars_per_page_for_text: int = Field(default=25, ge=1)


class StorageConfig(BaseModel):
    """Run-isolated persistence paths."""

    model_config = ConfigDict(extra="forbid")

    runs_dir: str = "data/output/runs"


class PromptConfig(BaseModel):
    """Versioned runtime prompt reference."""

    model_config = ConfigDict(extra="forbid")

    path: str = "prompts/course_extraction_v1.md"
    version: str = "1.0.0"


class AppConfig(BaseModel):
    """Top-level application configuration."""

    model_config = ConfigDict(extra="forbid")

    llm: LLMConfig = Field(default_factory=LLMConfig)
    execution: ExecutionConfig = Field(default_factory=ExecutionConfig)
    limits: LimitsConfig = Field(default_factory=LimitsConfig)
    storage: StorageConfig = Field(default_factory=StorageConfig)
    prompt: PromptConfig = Field(default_factory=PromptConfig)

    def safe_dump(self) -> dict[str, Any]:
        """Return a JSON-serializable dict with no secret values."""
        return self.model_dump(mode="json")


def load_config(config_path: Path | None = None) -> AppConfig:
    """Load YAML configuration, falling back to default.yaml or built-in defaults."""
    candidate = config_path
    if candidate is None:
        default_file = Path("config/default.yaml")
        if default_file.exists():
            candidate = default_file
    if candidate is None:
        return AppConfig()
    if not candidate.exists():
        raise FileNotFoundError(f"Configuration file not found: {candidate}")
    raw = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"Configuration file must contain a YAML mapping: {candidate}")
    return AppConfig.model_validate(raw)
