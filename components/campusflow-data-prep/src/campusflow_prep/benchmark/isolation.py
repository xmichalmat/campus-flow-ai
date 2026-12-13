"""Programmatic benchmark isolation and ground-truth leakage prevention."""

from __future__ import annotations

from pathlib import Path

from campusflow_prep.security import (
    GroundTruthLeakageError,
    PathTraversalError,
    SecurityError,
    assert_not_ground_truth_path,
    validate_safe_input_path,
)


class ScenarioIsolationError(SecurityError):
    """Raised when inputs attempt to mix multiple independent benchmark scenarios."""


def extract_scenario_signature(path: Path) -> str | None:
    """Identify the scenario namespace of a path under .../scenarios/<size>/<scenario>/..."""
    parts = path.parts
    for idx, part in enumerate(parts):
        if part == "scenarios" and idx + 2 < len(parts):
            return f"{parts[idx + 1]}/{parts[idx + 2]}"
        if part == "edge_cases":
            return "edge_cases"
    return None


class BenchmarkIsolationGuard:
    """Enforces hard code-level isolation between extraction inputs and benchmark ground truth."""

    def __init__(self, allowed_root: Path | None = None) -> None:
        self.allowed_root = allowed_root.resolve(strict=True) if allowed_root else None

    def validate_input_file(self, file_path: Path) -> Path:
        """Canonicalize and validate a single input PDF, rejecting ground truth and symlinks."""
        return validate_safe_input_path(
            file_path,
            allowed_root=self.allowed_root,
            reject_symlinks=True,
            must_exist=True,
            allowed_suffixes=(".pdf",),
        )

    def collect_authorized_pdfs(
        self,
        inputs: list[Path],
        *,
        allow_mixed_scenarios: bool = False,
    ) -> list[Path]:
        """Collect and validate authorized PDF paths while enforcing scenario isolation.

        - Directories are scanned non-recursively for *.pdf ONLY (never descending into ground_truth).
        - Every path is canonicalized and checked against traversal, symlinks, and ground_truth.
        - Mixing distinct benchmark scenarios is rejected unless explicitly overridden.
        """
        validated: list[Path] = []
        seen_resolved: set[Path] = set()
        seen_scenarios: set[str] = set()

        for raw_item in inputs:
            item = Path(raw_item)
            if ".." in item.parts:
                raise PathTraversalError(f"Path traversal '..' rejected: {item}")
            assert_not_ground_truth_path(item)
            if item.is_symlink():
                raise PathTraversalError(f"Symlink input rejected: {item}")

            if item.is_dir():
                resolved_dir = validate_safe_input_path(
                    item,
                    allowed_root=self.allowed_root,
                    reject_symlinks=True,
                    must_exist=True,
                )
                candidates = sorted(resolved_dir.iterdir())
                for child in candidates:
                    if child.is_dir():
                        # Explicitly refuse to descend into ground_truth or sibling folders
                        continue
                    if child.suffix.lower() != ".pdf":
                        continue
                    safe_pdf = validate_safe_input_path(
                        child,
                        allowed_root=self.allowed_root or resolved_dir,
                        reject_symlinks=True,
                        must_exist=True,
                        allowed_suffixes=(".pdf",),
                    )
                    if safe_pdf not in seen_resolved:
                        seen_resolved.add(safe_pdf)
                        validated.append(safe_pdf)
            else:
                safe_pdf = self.validate_input_file(item)
                if safe_pdf not in seen_resolved:
                    seen_resolved.add(safe_pdf)
                    validated.append(safe_pdf)

        for pdf in validated:
            sig = extract_scenario_signature(pdf)
            if sig is not None:
                seen_scenarios.add(sig)

        if not allow_mixed_scenarios and len(seen_scenarios) > 1:
            raise ScenarioIsolationError(
                f"Mixing independent benchmark scenarios is forbidden: {sorted(seen_scenarios)}"
            )

        return sorted(validated)

    @staticmethod
    def assert_no_ground_truth_in_text(text: str) -> None:
        """Guardrail check verifying ground-truth file markers never appear in extraction prompts."""
        lowered = text.lower()
        for forbidden in ("source_mapping.json", "expected.json", "ground_truth/"):
            if forbidden in lowered:
                raise GroundTruthLeakageError(
                    f"Forbidden ground-truth reference '{forbidden}' detected in extraction context."
                )
