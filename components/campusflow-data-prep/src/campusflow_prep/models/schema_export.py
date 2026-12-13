"""Deterministic JSON Schema (2020-12) generation for versioned CourseDraft models."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from campusflow_prep.models.course_draft import (
    COURSE_DRAFT_SCHEMA_VERSION,
    CourseDraft,
    DocumentExtractionBundle,
)

JSON_SCHEMA_DRAFT_2020_12 = "https://json-schema.org/draft/2020-12/schema"


def build_course_draft_json_schema() -> dict[str, Any]:
    """Generate the formal JSON Schema 2020-12 document for CourseDraft v1.0."""
    schema = CourseDraft.model_json_schema()
    schema["$schema"] = JSON_SCHEMA_DRAFT_2020_12
    schema["$id"] = "https://campusflow-data-prep.local/schemas/course_draft_v1.schema.json"
    schema["x-schema-version"] = COURSE_DRAFT_SCHEMA_VERSION
    return schema


def build_bundle_json_schema() -> dict[str, Any]:
    """Generate the formal JSON Schema 2020-12 document for DocumentExtractionBundle v1.0."""
    schema = DocumentExtractionBundle.model_json_schema()
    schema["$schema"] = JSON_SCHEMA_DRAFT_2020_12
    schema["$id"] = (
        "https://campusflow-data-prep.local/schemas/document_extraction_bundle_v1.schema.json"
    )
    schema["x-schema-version"] = COURSE_DRAFT_SCHEMA_VERSION
    return schema


def write_schemas(schemas_dir: Path) -> list[Path]:
    """Write canonical JSON Schema files into schemas_dir."""
    schemas_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    targets = [
        (schemas_dir / "course_draft_v1.schema.json", build_course_draft_json_schema()),
        (
            schemas_dir / "document_extraction_bundle_v1.schema.json",
            build_bundle_json_schema(),
        ),
    ]
    for path, content in targets:
        path.write_text(
            json.dumps(content, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        written.append(path)
    return written
