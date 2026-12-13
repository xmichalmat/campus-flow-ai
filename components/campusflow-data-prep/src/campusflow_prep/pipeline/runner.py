"""End-to-end extraction pipeline: DocumentExtractor -> Normalizer -> CourseParser -> DraftValidator -> CourseRepository."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from campusflow_prep.benchmark.isolation import (
    BenchmarkIsolationGuard,
    extract_scenario_signature,
)
from campusflow_prep.config import AppConfig
from campusflow_prep.extractors.normalizer import DocumentNormalizer
from campusflow_prep.extractors.pdf_extractor import DocumentExtractor
from campusflow_prep.llm.base import LLMProvider
from campusflow_prep.models.course_draft import (
    COURSE_DRAFT_SCHEMA_VERSION,
    CourseDraft,
    ExtractionStatus,
    ReviewStatus,
)
from campusflow_prep.models.document import NormalizedDocument
from campusflow_prep.models.validation import ValidationReport
from campusflow_prep.pipeline.parser import CourseParser, ParseOutcome
from campusflow_prep.pipeline.validator import DraftValidator
from campusflow_prep.security import compute_sha256
from campusflow_prep.storage.repository import CourseRepository, generate_run_id


class RunSummary(BaseModel):
    """Machine-readable summary of a run-isolated extraction execution."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    run_dir: str
    scenario_name: str | None = None
    provider_name: str
    model_id: str
    prompt_version: str
    schema_version: str = COURSE_DRAFT_SCHEMA_VERSION
    requested_temperature: float
    documents_total: int = Field(ge=0)
    documents_succeeded: int = Field(ge=0)
    documents_failed: int = Field(ge=0)
    documents_needs_ocr: int = Field(ge=0)
    documents_malformed: int = Field(ge=0)
    drafts_total: int = Field(ge=0)
    drafts_requiring_review: int = Field(ge=0)
    frozen: bool = False
    input_hashes: dict[str, str] = Field(default_factory=dict)
    failures: list[dict[str, Any]] = Field(default_factory=list)


class ExtractionPipeline:
    """Runs the complete extraction, deterministic validation, and run-isolated persistence flow."""

    def __init__(
        self,
        config: AppConfig,
        provider: LLMProvider,
        *,
        allowed_input_root: Path | None = None,
    ) -> None:
        self.config = config
        self.provider = provider
        self.extractor = DocumentExtractor(limits=config.limits)
        self.normalizer = DocumentNormalizer(limits=config.limits)
        self.parser = CourseParser(provider=provider, config=config)
        self.validator = DraftValidator()
        self.isolation_guard = BenchmarkIsolationGuard(allowed_root=allowed_input_root)

    def run(
        self,
        inputs: list[Path],
        *,
        run_id: str | None = None,
        runs_dir: Path | None = None,
        scenario_name: str | None = None,
        freeze: bool = True,
    ) -> tuple[RunSummary, list[CourseDraft], dict[str, ValidationReport]]:
        """Execute sequential extraction over authorized PDFs and persist under a unique run_id."""
        authorized_pdfs = self.isolation_guard.collect_authorized_pdfs(inputs)
        if not authorized_pdfs:
            raise ValueError("No authorized PDF files found in inputs.")

        detected_scenario = scenario_name or extract_scenario_signature(authorized_pdfs[0])
        effective_run_id = run_id or generate_run_id(
            prefix=(detected_scenario or "run").replace("/", "_")
        )
        target_runs_dir = runs_dir or Path(self.config.storage.runs_dir)

        input_hashes = {pdf.name: compute_sha256(pdf) for pdf in authorized_pdfs}

        repo = CourseRepository(target_runs_dir, effective_run_id)
        repo.initialize(
            metadata={
                "scenario_name": detected_scenario,
                "provider": self.provider.provider_name,
                "model": self.provider.model_name,
                "prompt_version": self.config.prompt.version,
                "schema_version": COURSE_DRAFT_SCHEMA_VERSION,
                "requested_temperature": self.config.llm.temperature,
                "concurrency": self.config.execution.concurrency,
                "config": self.config.safe_dump(),
                "input_files": [
                    {"filename": pdf.name, "sha256": input_hashes[pdf.name]}
                    for pdf in authorized_pdfs
                ],
            }
        )

        all_drafts: list[CourseDraft] = []
        docs_by_id: dict[str, NormalizedDocument] = {}
        failures: list[dict[str, Any]] = []
        succeeded = 0
        failed = 0
        needs_ocr = 0
        malformed = 0

        # Deterministic concurrency=1 sequential execution
        for pdf_path in authorized_pdfs:
            extracted = self.extractor.extract(
                pdf_path,
                allowed_root=self.isolation_guard.allowed_root,
            )
            normalized = self.normalizer.normalize(extracted)
            repo.save_extracted_document(extracted, normalized)
            docs_by_id[normalized.document_id] = normalized

            outcome: ParseOutcome = self.parser.parse(normalized)
            telemetry = {
                "provider_name": outcome.provider_name,
                "model_id": outcome.model_id,
                "prompt_version": outcome.prompt_version,
                "schema_version": outcome.schema_version,
                "attempts": outcome.attempts,
                "retries": outcome.retries,
                "latency_ms": outcome.latency_ms,
                "parameters": outcome.parameters.model_dump(mode="json"),
                "usage": outcome.usage.model_dump(mode="json"),
                "error_category": (
                    outcome.error_category.value if outcome.error_category else None
                ),
                "error_message": outcome.error_message,
                "injection_warnings": outcome.injection_warnings,
            }
            repo.save_frozen_prediction(outcome.bundle, telemetry)

            ext_status = outcome.bundle.extraction_status
            if ext_status == ExtractionStatus.NEEDS_OCR:
                needs_ocr += 1
                failed += 1
                failures.append(
                    {
                        "document_id": outcome.document_id,
                        "filename": outcome.filename,
                        "sha256": outcome.sha256,
                        "status": ext_status.value,
                        "reason": outcome.bundle.status_reason,
                    }
                )
            elif ext_status == ExtractionStatus.MALFORMED:
                malformed += 1
                failed += 1
                failures.append(
                    {
                        "document_id": outcome.document_id,
                        "filename": outcome.filename,
                        "sha256": outcome.sha256,
                        "status": ext_status.value,
                        "reason": outcome.bundle.status_reason,
                    }
                )
            elif ext_status == ExtractionStatus.FAILED:
                failed += 1
                failures.append(
                    {
                        "document_id": outcome.document_id,
                        "filename": outcome.filename,
                        "sha256": outcome.sha256,
                        "status": ext_status.value,
                        "error_category": (
                            outcome.error_category.value
                            if outcome.error_category
                            else None
                        ),
                        "reason": outcome.bundle.status_reason or outcome.error_message,
                    }
                )
            else:
                succeeded += 1

            for draft in outcome.bundle.courses:
                all_drafts.append(draft)

        # Deterministic batch validation (includes duplicate & conflict detection)
        validation_reports = self.validator.validate_batch(
            all_drafts, docs_by_id=docs_by_id
        )

        review_count = 0
        for draft in all_drafts:
            rep = validation_reports[draft.draft_id]
            draft.validation_status = rep.validation_status
            draft.readiness_status = rep.readiness_status
            if rep.requires_manual_review and draft.review_status == ReviewStatus.UNREVIEWED:
                draft.review_status = ReviewStatus.NEEDS_REVIEW
            if rep.requires_manual_review:
                review_count += 1
            repo.save_draft(draft)
            repo.save_validation(rep)

        repo.save_failures(failures)
        if freeze:
            repo.freeze_predictions()

        summary = RunSummary(
            run_id=repo.run_id,
            run_dir=str(repo.run_dir),
            scenario_name=detected_scenario,
            provider_name=self.provider.provider_name,
            model_id=self.provider.model_name,
            prompt_version=self.config.prompt.version,
            requested_temperature=self.config.llm.temperature,
            documents_total=len(authorized_pdfs),
            documents_succeeded=succeeded,
            documents_failed=failed,
            documents_needs_ocr=needs_ocr,
            documents_malformed=malformed,
            drafts_total=len(all_drafts),
            drafts_requiring_review=review_count,
            frozen=repo.is_frozen,
            input_hashes=input_hashes,
            failures=failures,
        )
        return summary, all_drafts, validation_reports
