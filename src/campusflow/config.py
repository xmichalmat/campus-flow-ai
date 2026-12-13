from pathlib import Path
from typing import Literal
import tomllib
from pydantic import Field, model_validator
from campusflow.domain.models import StrictModel

class RunConfig(StrictModel):
    mode: str = 'multi-rule'
    seed: int = 42
    max_rounds: int = Field(default=20,ge=0,le=1000)
    max_candidates: int = Field(default=3,ge=1,le=10)
    max_combinations_per_round: int = Field(default=12,ge=1,le=1000)
    wall_timeout_s: float = Field(default=120.0,gt=0,le=3600,allow_inf_nan=False)
    allow_priority_exception: bool = False
    workers: int = Field(default=1,ge=1,le=32)

class LLMConfig(StrictModel):
    provider: Literal['mock','ollama','openai','groq','gemini','cloudflare','openrouter'] = 'mock'
    model: str = ''
    base_url: str = 'http://127.0.0.1:11434'
    allow_remote: bool = False
    temperature: float = Field(default=0.05,ge=0,le=0.05,allow_inf_nan=False)
    max_output_tokens: int = Field(default=512,ge=1,le=4096)
    max_calls: int = Field(default=40,ge=0)
    max_total_tokens: int = Field(default=30000,ge=0)
    max_concurrency: Literal[1] = 1
    request_timeout_s: float = Field(default=20.0,gt=0,allow_inf_nan=False)
    fallback: Literal['abort','rule'] = 'abort'
    # Required provider/model-supported prompt-token upper bound for cloud preflight.
    max_input_tokens: int = Field(default=8192,ge=1)

    @model_validator(mode='after')
    def safe_endpoint(self):
        from urllib.parse import urlparse
        url=urlparse(self.base_url)
        if url.username or url.password or url.query or url.fragment:
            raise ValueError('endpoint cannot contain credentials/query/fragment')
        return self

class CloudConfig(StrictModel):
    enabled: bool = False
    budget_usd: float = Field(default=0.0,ge=0,allow_inf_nan=False)
    input_usd_per_million: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    output_usd_per_million: float | None = Field(default=None,ge=0,allow_inf_nan=False)
    price_date: str = ''
    input_limit_source: str = ''

class FreeTierConfig(StrictModel):
    enabled: bool = False
    max_cost_usd: float = Field(default=0.0,ge=0,le=0,allow_inf_nan=False)
    allow_paid_models: Literal[False] = False
    allow_paid_fallback: Literal[False] = False
    local_model: str = ''
    openrouter_reasoning_enabled: bool = True
    confirmations_path: str = 'report-evidence/providers/account-confirmations.json'
    session_path: str = 'report-evidence/providers/session-ledger.json'
    max_attempts_per_provider: int = Field(default=15,ge=1,le=15)
    max_cloud_attempts: int = Field(default=60,ge=1,le=60)
    max_retries: int = Field(default=2,ge=0,le=2)
    fallback: Literal['abort','rule','local'] = 'abort'

class SearchConfig(StrictModel):
    acceptance: Literal['STRICT','IMPROVING'] = 'STRICT'
    max_coalition_size: int = Field(default=3,ge=1,le=5)
    max_mutable_events: int = Field(default=16,ge=1,le=32)
    dependency_depth: int = Field(default=2,ge=0,le=5)
    stage_timeout_s: float = Field(default=4.0,gt=0,le=60,allow_inf_nan=False)
    max_solver_calls: int = Field(default=80,ge=1,le=1000)
    max_tool_calls: int = Field(default=100,ge=1,le=1000)
    max_strategy_steps: int = Field(default=4,ge=1,le=12)
    max_repeated_states: int = Field(default=1,ge=1,le=5)
    cache: bool = True
    hints: bool = True
    decision_gate: bool = True

class Config(StrictModel):
    run: RunConfig = RunConfig()
    llm: LLMConfig = LLMConfig()
    cloud: CloudConfig = CloudConfig()
    agents: dict[str,dict[str,str]] = {}
    free_tier: FreeTierConfig = FreeTierConfig()
    search: SearchConfig = SearchConfig()


def load_config(path=None):
    value=tomllib.loads(Path(path).read_text()) if path else {}
    config=Config.model_validate(value)
    for aid,overrides in config.agents.items():
        if aid not in ['S1','S2','S3','S4','S5'] or set(overrides)-{'provider','model'}:
            raise ValueError('agent overrides support only provider/model for S1-S5')
    return config
