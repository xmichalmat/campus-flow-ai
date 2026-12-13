"""Two-phase isolated benchmark runner: Phase A (extraction + freeze) -> Phase B (optional post-freeze scoring)."""

from __future__ import annotations

import json
from pathlib import Path

from campusflow_prep.benchmark.evaluator import BenchmarkEvaluator, EvaluationReport
from campusflow_prep.config import AppConfig
from campusflow_prep.llm.base import LLMProvider
from campusflow_prep.pipeline.runner import ExtractionPipeline, RunSummary
from campusflow_prep.storage.repository import CourseRepository


class BenchmarkRunner:
    """Strictly separates extraction (zero ground-truth access) from post-freeze evaluation."""

    def __init__(self, config: AppConfig, provider: LLMProvider) -> None:
        self.config = config
        self.provider = provider

    def run_extraction_only(
        self,
        input_paths: list[Path],
        *,
        allowed_input_root: Path | None = None,
        run_id: str | None = None,
        runs_dir: Path | None = None,
        scenario_name: str | None = None,
    ) -> RunSummary:
        """Phase A: Extract authorized input PDFs and freeze predictions without touching ground truth."""
        pipeline = ExtractionPipeline(
            config=self.config,
            provider=self.provider,
            allowed_input_root=allowed_input_root,
        )
        summary, _, _ = pipeline.run(
            input_paths,
            run_id=run_id,
            runs_dir=runs_dir,
            scenario_name=scenario_name,
            freeze=True,
        )
        return summary

    def evaluate_frozen_run(
        self,
        run_id: str,
        expected_json_path: Path,
        *,
        runs_dir: Path | None = None,
    ) -> EvaluationReport:
        """Phase B: Score already-frozen predictions against ground truth and save metrics."""
        target_runs_dir = runs_dir or Path(self.config.storage.runs_dir)
        repo = CourseRepository(target_runs_dir, run_id)
        evaluator = BenchmarkEvaluator()
        report = evaluator.evaluate_run(repo, expected_json_path)

        metrics_path = repo.run_dir / "evaluation_metrics.json"
        metrics_path.write_text(
            json.dumps(report.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return report
