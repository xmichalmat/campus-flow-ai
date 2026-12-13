"""Shared pytest fixtures for Stage 0 offline verification."""

from __future__ import annotations

from pathlib import Path

import pytest

from campusflow_prep.config import AppConfig, ExecutionConfig, LLMConfig


@pytest.fixture(scope="session")
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture()
def mock_app_config(tmp_path: Path) -> AppConfig:
    return AppConfig(
        llm=LLMConfig(
            provider="mock",
            model="mock-deterministic-v1",
            temperature=0.01,
            max_retries=2,
        ),
        execution=ExecutionConfig(
            concurrency=1,
            allow_paid_api=False,
            allow_cloud_processing=False,
        ),
    )
