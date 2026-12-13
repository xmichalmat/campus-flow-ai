"""Command-line interface for campusflow-data-prep."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from campusflow_prep import RELEASE_LABEL, __version__
from campusflow_prep.adapter.campusflow_v1 import CampusFlowAdapter
from campusflow_prep.adapter.packager import package_dataset_zip, validate_campusflow_package
from campusflow_prep.benchmark.runner import BenchmarkRunner
from campusflow_prep.config import AppConfig, load_config
from campusflow_prep.demo.workflow import run_demo_workflow, run_live_extraction_demo
from campusflow_prep.feasibility.solver import FeasibilityStatus, check_feasibility
from campusflow_prep.extractors.normalizer import DocumentNormalizer
from campusflow_prep.extractors.pdf_extractor import DocumentExtractor
from campusflow_prep.llm.factory import create_provider
from campusflow_prep.models.campusflow import ExternalSchedulingContext
from campusflow_prep.models.course_draft import ValidationStatus
from campusflow_prep.models.document import DocumentStatus
from campusflow_prep.pipeline.runner import ExtractionPipeline
from campusflow_prep.pipeline.validator import DraftValidator
from campusflow_prep.review.service import ReviewService
from campusflow_prep.security import SecurityError
from campusflow_prep.storage.repository import CourseRepository


def _print_json(data: Any) -> None:
    print(json.dumps(data, indent=2, ensure_ascii=False))


def _load_effective_config(args: argparse.Namespace) -> AppConfig:
    cfg_path = Path(args.config) if getattr(args, "config", None) else None
    cfg = load_config(cfg_path)
    if getattr(args, "provider", None):
        cfg.llm.provider = args.provider
        if args.provider == "mock" and not getattr(args, "model", None):
            cfg.llm.model = "mock-deterministic-v1"
    if getattr(args, "model", None):
        cfg.llm.model = args.model
    if getattr(args, "temperature", None) is not None:
        cfg.llm.temperature = args.temperature
    if getattr(args, "runs_dir", None):
        cfg.storage.runs_dir = str(args.runs_dir)
    return cfg


def _cmd_doctor(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    py_ok = sys.version_info >= (3, 11)
    prompt_ok = Path(cfg.prompt.path).exists()
    schema_ok = Path("schemas/course_draft_v1.schema.json").exists()
    ref_ok = Path("docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md").exists()

    report: dict[str, Any] = {
        "package_version": __version__,
        "release_label": RELEASE_LABEL,
        "python_version": py_ver,
        "python_3_11_plus": py_ok,
        "config": cfg.safe_dump(),
        "default_temperature_0_01": cfg.llm.temperature == 0.01,
        "concurrency_1": cfg.execution.concurrency == 1,
        "paid_api_disabled": not cfg.execution.allow_paid_api,
        "cloud_processing_disabled": not cfg.execution.allow_cloud_processing,
        "prompt_file_exists": prompt_ok,
        "course_draft_schema_exists": schema_ok,
        "campusflow_v1_reference_exists": ref_ok,
        "ollama_live_checked": False,
    }
    _print_json(report)
    return 0 if (py_ok and prompt_ok and schema_ok) else 1


def _cmd_inspect(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    extractor = DocumentExtractor(limits=cfg.limits)
    normalizer = DocumentNormalizer(limits=cfg.limits)
    extracted = extractor.extract(Path(args.pdf))
    normalized = normalizer.normalize(extracted)
    out = {
        "document_id": extracted.document_id,
        "filename": extracted.original_filename,
        "sha256": extracted.sha256,
        "file_size_bytes": extracted.file_size_bytes,
        "page_count": extracted.page_count,
        "status": extracted.status.value,
        "status_reason": extracted.status_reason,
        "total_chars": extracted.total_chars,
        "low_text_pages": extracted.low_text_pages,
        "detected_languages": extracted.detected_languages,
        "table_count": sum(len(p.tables) for p in extracted.pages),
        "likely_multi_course": normalized.likely_multi_course,
    }
    _print_json(out)
    return 0 if extracted.status == DocumentStatus.OK else 1


def _cmd_parse(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    provider = create_provider(cfg)
    pipeline = ExtractionPipeline(config=cfg, provider=provider)
    summary, _, _ = pipeline.run(
        [Path(args.pdf)],
        run_id=args.run_id,
        runs_dir=Path(cfg.storage.runs_dir),
    )
    _print_json(summary.model_dump(mode="json"))
    return 0 if summary.documents_failed == 0 else 1


def _cmd_batch(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    provider = create_provider(cfg)
    allowed_root = Path(args.allowed_root) if args.allowed_root else None
    pipeline = ExtractionPipeline(
        config=cfg,
        provider=provider,
        allowed_input_root=allowed_root,
    )
    inputs = [Path(p) for p in args.inputs]
    summary, _, _ = pipeline.run(
        inputs,
        run_id=args.run_id,
        runs_dir=Path(cfg.storage.runs_dir),
        scenario_name=args.scenario,
    )
    _print_json(summary.model_dump(mode="json"))
    return 0 if summary.documents_failed == 0 else 1


def _cmd_list(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    runs_dir = Path(cfg.storage.runs_dir)
    if args.run_id:
        repo = CourseRepository(runs_dir, args.run_id)
        drafts = repo.list_drafts()
        items = [
            {
                "draft_id": d.draft_id,
                "source_filename": d.source_filename,
                "course_code": d.course_code.value,
                "course_name": d.course_name.value,
                "components": len(d.components),
                "extraction_status": d.extraction_status.value,
                "validation_status": d.validation_status.value,
                "review_status": d.review_status.value,
                "readiness_status": d.readiness_status.value,
            }
            for d in drafts
        ]
        _print_json({"run_id": args.run_id, "drafts": items, "failures": repo.load_failures()})
        return 0

    runs = CourseRepository.list_runs(runs_dir)
    _print_json({"runs_dir": str(runs_dir), "runs": runs})
    return 0


def _cmd_review(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    repo = CourseRepository(Path(cfg.storage.runs_dir), args.run_id)
    service = ReviewService(repo)
    pending = service.list_pending_reviews()
    _print_json({"run_id": args.run_id, "pending_reviews": pending})
    return 0


def _cmd_apply_review(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    repo = CourseRepository(Path(cfg.storage.runs_dir), args.run_id)
    service = ReviewService(repo)

    edits: list[dict[str, Any]] = []
    if args.edit_json:
        raw_arg = args.edit_json
        maybe_path = Path(raw_arg)
        if maybe_path.exists() and maybe_path.is_file():
            edits = json.loads(maybe_path.read_text(encoding="utf-8"))
        else:
            edits = json.loads(raw_arg)
        if isinstance(edits, dict):
            edits = [edits]

    draft, report = service.apply_correction(
        args.draft_id,
        reviewer=args.reviewer,
        reason=args.reason,
        edits=edits,
        decision=args.decision,
    )
    _print_json(
        {
            "draft_id": draft.draft_id,
            "review_status": draft.review_status.value,
            "validation_status": report.validation_status.value,
            "readiness_status": report.readiness_status.value,
            "audit_trail_entries": len(draft.audit_trail),
            "issues": [i.model_dump(mode="json") for i in report.issues],
        }
    )
    return 0 if report.validation_status != ValidationStatus.INVALID else 1


def _cmd_validate(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    repo = CourseRepository(Path(cfg.storage.runs_dir), args.run_id)
    drafts = repo.list_drafts()
    docs_by_id = {}
    for d in drafts:
        nd = repo.load_normalized_document(d.source_document_id)
        if nd is not None:
            docs_by_id[d.source_document_id] = nd

    validator = DraftValidator()
    reports = validator.validate_batch(drafts, docs_by_id=docs_by_id)
    any_invalid = False
    for d in drafts:
        rep = reports[d.draft_id]
        d.validation_status = rep.validation_status
        d.readiness_status = rep.readiness_status
        repo.save_draft(d)
        repo.save_validation(rep)
        if rep.validation_status == ValidationStatus.INVALID:
            any_invalid = True

    _print_json(
        {
            "run_id": args.run_id,
            "drafts_validated": len(drafts),
            "valid": sum(
                1 for r in reports.values() if r.validation_status == ValidationStatus.VALID
            ),
            "valid_with_warnings": sum(
                1
                for r in reports.values()
                if r.validation_status == ValidationStatus.VALID_WITH_WARNINGS
            ),
            "invalid": sum(
                1 for r in reports.values() if r.validation_status == ValidationStatus.INVALID
            ),
            "reports": {k: v.model_dump(mode="json") for k, v in reports.items()},
        }
    )
    return 1 if any_invalid else 0


def _cmd_export(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    repo = CourseRepository(Path(cfg.storage.runs_dir), args.run_id)
    drafts = repo.list_drafts()

    context: ExternalSchedulingContext | None = None
    if args.context:
        ctx_path = Path(args.context)
        if not ctx_path.exists():
            print(f"Error: External scheduling context not found: {ctx_path}", file=sys.stderr)
            return 2
        context = ExternalSchedulingContext.model_validate_json(
            ctx_path.read_text(encoding="utf-8")
        )

    adapter = CampusFlowAdapter()
    report = adapter.export(
        drafts,
        context,
        Path(args.output),
        dry_run=bool(args.dry_run),
    )
    _print_json(report.model_dump(mode="json"))
    return 0 if report.status == "ACCEPTED" else 1


def _cmd_benchmark(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    provider = create_provider(cfg)
    runner = BenchmarkRunner(config=cfg, provider=provider)

    if args.benchmark_action == "extract":
        inputs = [Path(p) for p in args.inputs]
        allowed_root = Path(args.allowed_root) if args.allowed_root else None
        if args.max_files is not None:
            # Deterministic sorted subset selection without touching ground truth
            from campusflow_prep.benchmark.isolation import BenchmarkIsolationGuard

            guard = BenchmarkIsolationGuard(allowed_root=allowed_root)
            all_pdfs = guard.collect_authorized_pdfs(inputs)
            inputs = all_pdfs[: args.max_files]
        summary = runner.run_extraction_only(
            inputs,
            allowed_input_root=allowed_root,
            run_id=args.run_id,
            runs_dir=Path(cfg.storage.runs_dir),
            scenario_name=args.scenario,
        )
        _print_json(summary.model_dump(mode="json"))
        return 0 if summary.documents_failed == 0 else 1

    if args.benchmark_action == "evaluate":
        report = runner.evaluate_frozen_run(
            run_id=args.run_id,
            expected_json_path=Path(args.expected),
            runs_dir=Path(cfg.storage.runs_dir),
        )
        _print_json(report.model_dump(mode="json"))
        return 1 if report.promotion_gate_blocked else 0

    return 2


def _cmd_demo(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    provider = None if args.reuse_run_id else create_provider(cfg)
    result = run_demo_workflow(
        input_dir=Path(args.input),
        output_dir=Path(args.output),
        config=cfg,
        provider=provider,
        run_id=args.run_id,
        reuse_run_id=args.reuse_run_id,
        runs_dir=Path(cfg.storage.runs_dir),
        corrections_path=Path(args.corrections) if args.corrections else None,
    )
    _print_json(result.model_dump(mode="json"))
    return 0 if result.status == "ACCEPTED" else 1


def _cmd_validate_package(args: argparse.Namespace) -> int:
    report = validate_campusflow_package(Path(args.target))
    _print_json(report.model_dump(mode="json"))
    return 0 if report.status == "ACCEPTED" else 1


def _cmd_live_demo(args: argparse.Namespace) -> int:
    cfg = _load_effective_config(args)
    provider = create_provider(cfg)
    result = run_live_extraction_demo(
        [Path(p) for p in args.pdfs],
        config=cfg,
        provider=provider,
        run_id=args.run_id,
        runs_dir=Path(cfg.storage.runs_dir),
    )
    _print_json(result)
    return 0 if result["documents_failed"] == 0 else 1


def _cmd_bulk_review(args: argparse.Namespace) -> int:
    from campusflow_prep.bulk import document_review
    try:
        result = document_review(Path(args.runs_dir), args.run_id, Path(args.review_file))
    except (KeyError, ValueError, IndexError, FileNotFoundError):
        _print_json({"status": "REJECTED", "code": "INVALID_OR_STALE_CORRECTION"})
        return 1
    _print_json(result)
    return 0


def _cmd_bulk_build(args: argparse.Namespace) -> int:
    from campusflow_prep.bulk import build_package
    result = build_package(Path(args.runs_dir), Path(args.records), Path(args.tables) if args.tables else None,
                           Path(args.output), Path(args.auto_profile) if args.auto_profile else None)
    _print_json(result)
    return 0 if result["status"] == "ACCEPTED" else 1


def _cmd_check_feasibility(args: argparse.Namespace) -> int:
    result = check_feasibility(
        Path(args.target),
        timeout_seconds=args.timeout,
        prefer_ortools=not args.no_ortools,
    )
    if args.witness_out and result.status == FeasibilityStatus.FEASIBLE and result.assignments:
        witness_path = Path(args.witness_out)
        witness_path.parent.mkdir(parents=True, exist_ok=True)
        witness_payload = {
            "artifact_role": "evaluation_feasibility_witness_only",
            "warning": "Do NOT include this file inside a CampusFlow planning input ZIP or expose it to planning agents.",
            "dataset_id": result.dataset_id,
            "dataset_revision": result.dataset_revision,
            "manifest_sha256": result.manifest_sha256,
            "solver_backend": result.solver_backend,
            "status": result.status.value,
            "hard_violation_count": result.hard_violation_count,
            "assignments": [a.model_dump(mode="json") for a in result.assignments],
        }
        witness_path.write_text(
            json.dumps(witness_payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
    summary = result.model_dump(mode="json", exclude={"assignments"})
    summary["assignments_count"] = len(result.assignments)
    if args.witness_out and result.status == FeasibilityStatus.FEASIBLE:
        summary["witness_path"] = str(args.witness_out)
    _print_json(summary)
    return 0 if result.status == FeasibilityStatus.FEASIBLE else 1


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="campusflow-prep",
        description="CampusFlow Data Preparation CLI (Phase 1 backend MVP).",
    )
    parser.add_argument("--config", help="Path to YAML configuration file.")
    parser.add_argument("--runs-dir", help="Override run storage directory.")

    sub = parser.add_subparsers(dest="command", required=True)

    # doctor
    p_doc = sub.add_parser("doctor", help="Check local environment, config, prompt, and schemas.")
    p_doc.set_defaults(func=_cmd_doctor)

    # inspect
    p_ins = sub.add_parser("inspect", help="Deterministically inspect a PDF without invoking an LLM.")
    p_ins.add_argument("pdf", help="Path to PDF file.")
    p_ins.set_defaults(func=_cmd_inspect)

    # parse
    p_parse = sub.add_parser("parse", help="Extract, parse, validate, and store a single PDF.")
    p_parse.add_argument("pdf", help="Path to PDF file.")
    p_parse.add_argument("--provider", choices=["mock", "ollama", "openai_compatible"])
    p_parse.add_argument("--model", help="Override runtime model ID.")
    p_parse.add_argument("--temperature", type=float, help="Override runtime temperature.")
    p_parse.add_argument("--run-id", help="Explicit unique run ID.")
    p_parse.set_defaults(func=_cmd_parse)

    # batch
    p_batch = sub.add_parser("batch", help="Process a directory or list of PDFs in an isolated run.")
    p_batch.add_argument("inputs", nargs="+", help="PDF files or directories.")
    p_batch.add_argument("--allowed-root", help="Restrict canonical inputs inside this directory.")
    p_batch.add_argument("--scenario", help="Scenario label for metadata.")
    p_batch.add_argument("--provider", choices=["mock", "ollama", "openai_compatible"])
    p_batch.add_argument("--model", help="Override runtime model ID.")
    p_batch.add_argument("--temperature", type=float, help="Override runtime temperature.")
    p_batch.add_argument("--run-id", help="Explicit unique run ID.")
    p_batch.set_defaults(func=_cmd_batch)

    # list
    p_list = sub.add_parser("list", help="List stored runs or drafts within a specific run.")
    p_list.add_argument("--run-id", help="Inspect drafts inside this run ID.")
    p_list.set_defaults(func=_cmd_list)

    # review
    p_rev = sub.add_parser("review", help="List drafts requiring human review in a run.")
    p_rev.add_argument("--run-id", required=True, help="Target run ID.")
    p_rev.set_defaults(func=_cmd_review)

    # apply-review
    p_app = sub.add_parser("apply-review", help="Apply audited manual corrections or decisions.")
    p_app.add_argument("--run-id", required=True)
    p_app.add_argument("--draft-id", required=True)
    p_app.add_argument("--reviewer", required=True)
    p_app.add_argument("--reason", required=True)
    p_app.add_argument("--edit-json", help="JSON string or file containing edit list.")
    p_app.add_argument("--decision", choices=["approve", "reject", "needs_review"])
    p_app.set_defaults(func=_cmd_apply_review)

    # validate
    p_val = sub.add_parser("validate", help="Deterministically validate all drafts in a run.")
    p_val.add_argument("--run-id", required=True)
    p_val.set_defaults(func=_cmd_validate)

    # export
    p_exp = sub.add_parser("export", help="Export validated drafts + external context to campusflowai/1.0.")
    p_exp.add_argument("--run-id", required=True)
    p_exp.add_argument("--context", help="Path to ExternalSchedulingContext JSON.")
    p_exp.add_argument("--output", required=True, help="Output directory for dataset package.")
    p_exp.add_argument("--dry-run", action="store_true", help="Validate without writing files.")
    p_exp.set_defaults(func=_cmd_export)

    # benchmark
    p_bench = sub.add_parser(
        "benchmark",
        help="Isolated two-phase benchmark workflow (extract -> freeze -> evaluate).",
    )
    bsub = p_bench.add_subparsers(dest="benchmark_action", required=True)

    pb_ext = bsub.add_parser(
        "extract",
        help="Phase A: Run extraction with strict ground-truth isolation and freeze predictions.",
    )
    pb_ext.add_argument("inputs", nargs="+", help="Authorized input PDF files or directory.")
    pb_ext.add_argument("--allowed-root", help="Canonical root boundary for input PDFs.")
    pb_ext.add_argument("--max-files", type=int, help="Deterministic sorted limit (e.g., 3-5 for Stage 1).")
    pb_ext.add_argument("--scenario", help="Scenario identifier.")
    pb_ext.add_argument("--provider", choices=["mock", "ollama", "openai_compatible"])
    pb_ext.add_argument("--model", help="Override runtime model ID.")
    pb_ext.add_argument("--temperature", type=float, help="Override runtime temperature.")
    pb_ext.add_argument("--run-id", help="Explicit unique run ID.")
    pb_ext.set_defaults(func=_cmd_benchmark)

    pb_ev = bsub.add_parser(
        "evaluate",
        help="Phase B: Score already-frozen predictions against expected.json.",
    )
    pb_ev.add_argument("--run-id", required=True, help="Frozen run ID.")
    pb_ev.add_argument("--expected", required=True, help="Path to ground_truth/expected.json.")
    pb_ev.set_defaults(func=_cmd_benchmark)

    # demo
    p_demo = sub.add_parser(
        "demo",
        help="Run the complete illustrative workflow (syllabi + supplementary tables -> CampusFlow v1.0 ZIP).",
    )
    p_demo.add_argument("--input", required=True, help="Demo input directory containing syllabi/ and CSV/JSON tables.")
    p_demo.add_argument("--output", required=True, help="Output directory for dataset, ZIP archive, and summary.")
    p_demo.add_argument("--provider", choices=["mock", "ollama", "openai_compatible"])
    p_demo.add_argument("--model", help="Override runtime model ID.")
    p_demo.add_argument("--temperature", type=float, help="Override runtime temperature.")
    p_demo.add_argument("--run-id", help="Explicit unique run ID for extraction.")
    p_demo.add_argument("--reuse-run-id", help="Reuse an already extracted run ID (e.g., to apply manual corrections).")
    p_demo.add_argument("--corrections", help="Optional JSON file with explicit audited manual corrections.")
    p_demo.set_defaults(func=_cmd_demo)

    # validate-package
    p_vpkg = sub.add_parser(
        "validate-package",
        help="Independently validate a CampusFlow v1.0 dataset directory or ZIP archive.",
    )
    p_vpkg.add_argument("target", help="Path to dataset directory or .zip file.")
    p_vpkg.set_defaults(func=_cmd_validate_package)

    # live-demo (Mode A)
    p_live = sub.add_parser(
        "live-demo",
        help="Mode A: Short live extraction over 1-2 representative PDFs with structured diagnostics.",
    )
    p_live.add_argument("pdfs", nargs="+", help="1 or 2 representative PDF files.")
    p_live.add_argument("--provider", choices=["mock", "ollama", "openai_compatible"])
    p_live.add_argument("--model", help="Override runtime model ID.")
    p_live.add_argument("--temperature", type=float, help="Override runtime temperature.")
    p_live.add_argument("--run-id", help="Explicit unique run ID.")
    p_live.set_defaults(func=_cmd_live_demo)

    p_bulk_review = sub.add_parser("bulk-review", help="Review one audited document from an isolated bulk job.")
    p_bulk_review.add_argument("--run-id", required=True)
    p_bulk_review.add_argument("--review-file", required=True)
    p_bulk_review.set_defaults(func=_cmd_bulk_review)

    p_bulk_build = sub.add_parser("bulk-build", help="Build and validate a dataset from selected bulk-job runs.")
    p_bulk_build.add_argument("--records", required=True)
    p_bulk_build.add_argument("--tables", help="Directory with full manual or partial authoritative tables.")
    p_bulk_build.add_argument("--auto-profile", help="Privacy-scoped JSON with approval, source provenance and simulation profile.")
    p_bulk_build.add_argument("--output", required=True)
    p_bulk_build.set_defaults(func=_cmd_bulk_build)

    # check-feasibility (independent H01-H11 verifier)
    p_feas = sub.add_parser(
        "check-feasibility",
        help="Verify whether a validated CampusFlow v1.0 dataset admits a feasible schedule (H01-H11).",
    )
    p_feas.add_argument("target", help="Path to CampusFlow v1.0 dataset directory or .zip file.")
    p_feas.add_argument("--timeout", type=float, default=15.0, help="Bounded solver timeout in seconds.")
    p_feas.add_argument("--witness-out", help="Optional path to save evaluation-only feasibility witness JSON.")
    p_feas.add_argument("--no-ortools", action="store_true", help="Force built-in zero-dependency CSP backend.")
    p_feas.set_defaults(func=_cmd_check_feasibility)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return int(args.func(args))
    except SecurityError as exc:
        print(f"SECURITY ERROR: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
