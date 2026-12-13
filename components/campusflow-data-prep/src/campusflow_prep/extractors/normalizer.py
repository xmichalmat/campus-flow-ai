"""Deterministic document normalization preserving original terminology and page markers."""

from __future__ import annotations

import re

from campusflow_prep.config import LimitsConfig
from campusflow_prep.models.document import (
    DocumentStatus,
    ExtractedDocument,
    NormalizedDocument,
    NormalizedSegment,
)

# Patterns indicating course headers across Czech, Slovak, and English documents
_COURSE_CODE_HEADER_RE = re.compile(
    r"(?im)^(?:k[oó]d(?:\s+předmětu|\s+predmetu)?|course\s+code|předmět|predmet|course)\s*[:\-]\s*([A-Z0-9][A-Z0-9._\-]{2,31})\b"
)
_EXPLICIT_COURSE_BLOCK_RE = re.compile(
    r"(?im)^(?:===+\s*COURSE|---+\s*COURSE|PŘEDMĚT\s+\d+|COURSE\s+\d+)"
)


def _normalize_whitespace(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    # Collapse >2 consecutive blank lines
    out: list[str] = []
    blank_run = 0
    for line in lines:
        if not line:
            blank_run += 1
            if blank_run <= 1:
                out.append("")
        else:
            blank_run = 0
            out.append(line)
    return "\n".join(out).strip()


class DocumentNormalizer:
    """Normalizes extracted PDF pages into page-annotated text without translating content."""

    def __init__(self, limits: LimitsConfig | None = None) -> None:
        self.limits = limits or LimitsConfig()

    def normalize(self, doc: ExtractedDocument) -> NormalizedDocument:
        """Produce a NormalizedDocument preserving page boundaries and table provenance."""
        if doc.status != DocumentStatus.OK:
            return NormalizedDocument(
                document_id=doc.document_id,
                original_filename=doc.original_filename,
                sha256=doc.sha256,
                page_count=doc.page_count,
                status=doc.status,
                status_reason=doc.status_reason,
                pages=doc.pages,
            )

        page_blocks: list[str] = []
        table_summaries: list[str] = []

        for page in doc.pages:
            cleaned = _normalize_whitespace(page.text)
            block_parts = [f"[[PAGE {page.page}]]", cleaned]
            for table in page.tables:
                rows_fmt = "\n".join(" | ".join(r) for r in table.rows)
                summary = f"[[TABLE page={table.page} index={table.table_index}]]\n{rows_fmt}"
                table_summaries.append(summary)
                block_parts.append(summary)
            page_blocks.append("\n".join(part for part in block_parts if part))

        full_text = "\n\n".join(page_blocks)
        if len(full_text) > self.limits.max_output_chars:
            full_text = full_text[: self.limits.max_output_chars]

        distinct_codes = {m.group(1).upper() for m in _COURSE_CODE_HEADER_RE.finditer(full_text)}
        explicit_blocks = len(_EXPLICIT_COURSE_BLOCK_RE.findall(full_text))
        likely_multi_course = len(distinct_codes) > 1 or explicit_blocks > 1

        segments = [
            NormalizedSegment(
                segment_index=0,
                start_page=1,
                end_page=max(doc.page_count, 1),
                text=full_text,
                table_summaries=table_summaries,
            )
        ]

        return NormalizedDocument(
            document_id=doc.document_id,
            original_filename=doc.original_filename,
            sha256=doc.sha256,
            page_count=doc.page_count,
            status=DocumentStatus.OK,
            normalized_text=full_text,
            segments=segments,
            likely_multi_course=likely_multi_course,
            pages=doc.pages,
        )
