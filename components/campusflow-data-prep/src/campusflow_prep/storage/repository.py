"""Run-isolated storage repository preserving frozen raw predictions and reviewed drafts."""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from campusflow_prep.models.course_draft import CourseDraft, DocumentExtractionBundle
from campusflow_prep.models.document import ExtractedDocument, NormalizedDocument
from campusflow_prep.models.validation import ValidationReport
from campusflow_prep.security import redact_secrets

_SAFE_NAME_RE = re.compile(r"[^A-Za-z0-9._-]+")


def _safe_filename(identifier: str) -> str:
    cleaned = _SAFE_NAME_RE.sub("_", identifier).strip("._")
    return cleaned or "item"


def generate_run_id(prefix: str = "run") -> str:
    """Create a collision-resistant unique run identifier."""
    ts = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    short = uuid.uuid4().hex[:8]
    safe_prefix = _safe_filename(prefix)
    return f"{safe_prefix}_{ts}_{short}"


class CourseRepository:
    """File-backed, run-isolated persistence under data/output/runs/<run_id>/."""

    def __init__(self, runs_dir: Path, run_id: str) -> None:
        self.runs_dir = Path(runs_dir)
        self.run_id = _safe_filename(run_id)
        self.run_dir = self.runs_dir / self.run_id
        self.documents_dir = self.run_dir / "documents"
        self.predictions_dir = self.run_dir / "predictions"
        self.drafts_dir = self.run_dir / "drafts"
        self.validations_dir = self.run_dir / "validations"
        self.metadata_path = self.run_dir / "run_metadata.json"
        self.failures_path = self.run_dir / "failures.json"
        self.frozen_marker_path = self.run_dir / "frozen.marker"

    def initialize(
        self,
        *,
        metadata: dict[str, Any],
        allow_existing: bool = False,
    ) -> Path:
        """Create a fresh run directory. Refuses to overwrite prior runs by default."""
        if self.run_dir.exists() and not allow_existing:
            raise FileExistsError(
                f"Run directory already exists and will not be overwritten: {self.run_dir}"
            )
        for d in (
            self.run_dir,
            self.documents_dir,
            self.predictions_dir,
            self.drafts_dir,
            self.validations_dir,
        ):
            d.mkdir(parents=True, exist_ok=True)

        safe_meta = redact_secrets(
            {
                "run_id": self.run_id,
                "created_at_utc": datetime.now(timezone.utc).isoformat(),
                **metadata,
            }
        )
        self.metadata_path.write_text(
            json.dumps(safe_meta, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return self.run_dir

    def save_extracted_document(
        self,
        extracted: ExtractedDocument,
        normalized: NormalizedDocument,
    ) -> None:
        base = _safe_filename(extracted.document_id)
        (self.documents_dir / f"{base}.extracted.json").write_text(
            extracted.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        (self.documents_dir / f"{base}.normalized.json").write_text(
            normalized.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )

    def load_normalized_document(self, document_id: str) -> NormalizedDocument | None:
        path = self.documents_dir / f"{_safe_filename(document_id)}.normalized.json"
        if not path.exists():
            return None
        return NormalizedDocument.model_validate_json(path.read_text(encoding="utf-8"))

    def save_frozen_prediction(
        self,
        bundle: DocumentExtractionBundle,
        telemetry: dict[str, Any],
    ) -> Path:
        """Persist immutable raw extraction predictions (separate from manual review edits)."""
        if self.frozen_marker_path.exists():
            raise RuntimeError(
                f"Run '{self.run_id}' predictions are already frozen and cannot be modified."
            )
        base = _safe_filename(bundle.source_document_id)
        out_path = self.predictions_dir / f"{base}.prediction.json"
        payload = {
            "bundle": bundle.model_dump(mode="json"),
            "telemetry": redact_secrets(telemetry),
        }
        out_path.write_text(
            json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return out_path

    def freeze_predictions(self) -> Path:
        """Mark prediction outputs as finalized/frozen prior to any evaluation."""
        marker_data = {
            "run_id": self.run_id,
            "frozen_at_utc": datetime.now(timezone.utc).isoformat(),
            "prediction_files": sorted(p.name for p in self.predictions_dir.glob("*.prediction.json")),
        }
        self.frozen_marker_path.write_text(
            json.dumps(marker_data, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return self.frozen_marker_path

    @property
    def is_frozen(self) -> bool:
        return self.frozen_marker_path.exists()

    def save_draft(self, draft: CourseDraft) -> Path:
        out_path = self.drafts_dir / f"{_safe_filename(draft.draft_id)}.json"
        out_path.write_text(draft.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return out_path

    def load_draft(self, draft_id: str) -> CourseDraft:
        path = self.drafts_dir / f"{_safe_filename(draft_id)}.json"
        if not path.exists():
            raise FileNotFoundError(f"Draft '{draft_id}' not found in run '{self.run_id}'.")
        return CourseDraft.model_validate_json(path.read_text(encoding="utf-8"))

    def list_drafts(self) -> list[CourseDraft]:
        if not self.drafts_dir.exists():
            return []
        drafts: list[CourseDraft] = []
        for path in sorted(self.drafts_dir.glob("*.json")):
            drafts.append(CourseDraft.model_validate_json(path.read_text(encoding="utf-8")))
        return drafts

    def load_frozen_predictions(self) -> list[dict[str, Any]]:
        if not self.predictions_dir.exists():
            return []
        results: list[dict[str, Any]] = []
        for path in sorted(self.predictions_dir.glob("*.prediction.json")):
            results.append(json.loads(path.read_text(encoding="utf-8")))
        return results

    def save_validation(self, report: ValidationReport) -> Path:
        out_path = self.validations_dir / f"{_safe_filename(report.draft_id)}.validation.json"
        out_path.write_text(report.model_dump_json(indent=2) + "\n", encoding="utf-8")
        return out_path

    def load_validation(self, draft_id: str) -> ValidationReport | None:
        path = self.validations_dir / f"{_safe_filename(draft_id)}.validation.json"
        if not path.exists():
            return None
        return ValidationReport.model_validate_json(path.read_text(encoding="utf-8"))

    def save_failures(self, failures: list[dict[str, Any]]) -> Path:
        self.failures_path.write_text(
            json.dumps(redact_secrets(failures), indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        return self.failures_path

    def load_failures(self) -> list[dict[str, Any]]:
        if not self.failures_path.exists():
            return []
        return json.loads(self.failures_path.read_text(encoding="utf-8"))

    def load_metadata(self) -> dict[str, Any]:
        if not self.metadata_path.exists():
            return {}
        return json.loads(self.metadata_path.read_text(encoding="utf-8"))

    @classmethod
    def list_runs(cls, runs_dir: Path) -> list[str]:
        base = Path(runs_dir)
        if not base.exists():
            return []
        return sorted(p.name for p in base.iterdir() if p.is_dir())
