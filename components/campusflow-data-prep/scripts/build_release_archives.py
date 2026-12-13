"""Deterministic builder & sanitizer for Release 1.0.0-demo archives:
- Archive A: reports/cf-data-prep-integration-handoff.zip
- Archive B: reports/cf-data-prep-final-evidence.zip
- Release manifest: reports/release-manifest.json
"""

from __future__ import annotations

import json
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from campusflow_prep import RELEASE_LABEL, __version__
from campusflow_prep.security import compute_sha256

FORBIDDEN_DIR_SEGMENTS = (
    "ground_truth",
    ".venv",
    ".git",
    "__pycache__",
    ".pytest_cache",
)
FORBIDDEN_FILENAMES = (
    "expected.json",
    "source_mapping.json",
    "reference_schedule.json",
    "reference_solution.json",
    ".env",
    ".ds_store",
)


def _is_forbidden(rel_posix: str, *, allow_witness: bool = False) -> bool:
    p = Path(rel_posix)
    low = rel_posix.lower()
    parts_low = [part.lower() for part in p.parts]
    if any(seg in FORBIDDEN_DIR_SEGMENTS for seg in parts_low):
        return True
    if p.name.lower() in FORBIDDEN_FILENAMES or p.name.lower().startswith(".env."):
        return True
    if low.startswith("data/mock/") or low == "data/mock":
        return True
    if not allow_witness and "witness" in low:
        return True
    if not allow_witness and p.name.lower() == "evaluation_metrics.json":
        return True
    if low.endswith((".pyc", ".pyo", ".egg-info")):
        return True
    return False


def _collect_tree(root: Path, rel_dir: str, *, allow_witness: bool = False) -> list[str]:
    base = root / rel_dir
    out: list[str] = []
    for p in sorted(base.rglob("*")):
        if not p.is_file():
            continue
        rel = p.relative_to(root).as_posix()
        if _is_forbidden(rel, allow_witness=allow_witness):
            continue
        out.append(rel)
    return out


def _write_deterministic_zip(root: Path, out_zip: Path, rel_files: list[str]) -> tuple[str, int]:
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    unique_files = sorted(set(rel_files))
    with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel in unique_files:
            src = root / rel
            if not src.is_file():
                raise FileNotFoundError(f"Missing release file: {rel}")
            info = zipfile.ZipInfo(filename=rel, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            # Preserve executable permission bit on .sh scripts
            if rel.endswith(".sh"):
                info.external_attr = 0o755 << 16
            else:
                info.external_attr = 0o644 << 16
            zf.writestr(info, src.read_bytes())
    return compute_sha256(out_zip), len(unique_files)


def build_archives(root: Path) -> dict[str, object]:
    # --- Archive A: Integration Handoff (NO witness, NO ground truth, NO evaluation_metrics) ---
    handoff_files: list[str] = [
        "pyproject.toml",
        "setup.sh",
        "README.md",
        "AGENTS.md",
        ".gitignore",
        "config/default.yaml",
        "prompts/course_extraction_v1.md",
        "docs/architecture.md",
        "docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md",
        "examples/invoke_from_campusflow.py",
        "reports/campusflow-integration-guide.md",
        "data/demo/output/campusflow_dataset_v1.zip",
    ]
    for folder in (
        "src",
        "schemas",
        "tests",
        "scripts",
        "data/demo/input",
        "data/output/runs/demo_seed42_matched_25pdf_v1",
    ):
        handoff_files.extend(_collect_tree(root, folder, allow_witness=False))

    # Verify zero forbidden paths in Archive A
    for rel in handoff_files:
        assert not _is_forbidden(rel, allow_witness=False), f"Forbidden file in handoff: {rel}"

    archive_a_path = root / "reports" / "cf-data-prep-integration-handoff.zip"
    archive_a_sha, archive_a_count = _write_deterministic_zip(root, archive_a_path, handoff_files)

    # --- Release Manifest (references Archive A, dataset ZIP, witness, and reports) ---
    dataset_zip = root / "data/demo/output/campusflow_dataset_v1.zip"
    dataset_manifest = root / "data/demo/output/dataset/catalog_manifest.json"
    witness_file = root / "reports/demo-feasibility-witness.json"

    report_files = [
        "reports/pre-integration-report.md",
        "reports/demo-feasibility-report.md",
        "reports/final-regression-report.md",
        "reports/final-integration-readiness.md",
        "reports/campusflow-integration-guide.md",
        "reports/demo-execution-report.md",
        "reports/demo-readiness.md",
        "reports/phase-1-implementation-report.md",
        "reports/stage-0-test-report.md",
        "reports/stage-1-readiness.md",
        "reports/demo-metrics.json",
    ]

    release_manifest = {
        "release_label": RELEASE_LABEL,
        "python_package_version": __version__,
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "readiness_classification": "READY_WITH_LIMITATIONS",
        "campusflow_runtime_compatibility_verified": False,
        "demo_dataset": {
            "dataset_id": "DEMO:SEED42:MATCHED",
            "format_version": "campusflowai/1.0",
            "revision": 2,
            "data_kind": "synthetic",
            "zip_path": "data/demo/output/campusflow_dataset_v1.zip",
            "zip_sha256": compute_sha256(dataset_zip),
            "manifest_sha256": compute_sha256(dataset_manifest),
            "entity_counts": {
                "days": 5,
                "periods": 6,
                "buildings": 2,
                "rooms": 13,
                "teachers": 7,
                "groups": 5,
                "students": 50,
                "agents": 5,
                "courses": 29,
                "sections": 29,
                "events": 54,
            },
            "feasibility": {
                "status": "FEASIBLE",
                "solver_backend": "builtin-mrv-csp",
                "hard_violation_count": 0,
                "witness_path": "reports/demo-feasibility-witness.json",
                "witness_sha256": compute_sha256(witness_file),
                "witness_included_in_input_zip": False,
            },
        },
        "archives": {
            "integration_handoff": {
                "path": "reports/cf-data-prep-integration-handoff.zip",
                "sha256": archive_a_sha,
                "size_bytes": archive_a_path.stat().st_size,
                "file_count": archive_a_count,
                "excluded": [
                    "credentials",
                    ".venv",
                    ".git",
                    "model_weights",
                    "ground_truth",
                    "expected.json",
                    "source_mapping.json",
                    "evaluation_metrics.json",
                    "demo-feasibility-witness.json",
                    "data/mock",
                ],
            },
            "final_evidence": {
                "path": "reports/cf-data-prep-final-evidence.zip",
                "note": "Includes this release-manifest.json, all verification reports, demo_summary.json, and evaluation-only feasibility witness.",
            },
        },
        "report_checksums": {
            rel: compute_sha256(root / rel) for rel in report_files
        },
    }

    manifest_path = root / "reports" / "release-manifest.json"
    manifest_path.write_text(
        json.dumps(release_manifest, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )

    # --- Archive B: Verification Evidence ---
    evidence_files = list(report_files) + [
        "reports/release-manifest.json",
        "reports/demo-feasibility-witness.json",
        "data/demo/output/demo_summary.json",
    ]
    for rel in evidence_files:
        assert not _is_forbidden(rel, allow_witness=True), f"Forbidden file in evidence: {rel}"

    archive_b_path = root / "reports" / "cf-data-prep-final-evidence.zip"
    archive_b_sha, archive_b_count = _write_deterministic_zip(root, archive_b_path, evidence_files)

    return {
        "archive_a": {
            "path": str(archive_a_path),
            "sha256": archive_a_sha,
            "size_bytes": archive_a_path.stat().st_size,
            "files": archive_a_count,
        },
        "archive_b": {
            "path": str(archive_b_path),
            "sha256": archive_b_sha,
            "size_bytes": archive_b_path.stat().st_size,
            "files": archive_b_count,
        },
        "release_manifest_sha256": compute_sha256(manifest_path),
    }


if __name__ == "__main__":
    summary = build_archives(Path.cwd())
    print(json.dumps(summary, indent=2))
