"""Deterministic PDF document extraction with provenance, table support,
scan/needs_ocr detection, malformed document handling, and resource bounds."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pdfplumber
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from campusflow_prep.config import LimitsConfig
from campusflow_prep.models.document import (
    DocumentStatus,
    ExtractedDocument,
    ExtractedPage,
    ExtractedTable,
)
from campusflow_prep.security import (
    ResourceLimitError,
    check_file_size,
    compute_sha256,
    validate_safe_input_path,
)

# Suppress noisy pdfminer warnings on malformed/synthetic PDFs
logging.getLogger("pdfminer").setLevel(logging.ERROR)

_CZECH_SLOVAK_MARKERS = re.compile(
    r"\b(předmět|kredity|vyučující|přednáška|cvičení|seminář|laboratoř|týdně|místnost|skupiny|predmet|vyučujúci)\b",
    re.IGNORECASE,
)
_ENGLISH_MARKERS = re.compile(
    r"\b(course|credits|instructor|teacher|lecture|exercise|seminar|laboratory|weekly|room|sections)\b",
    re.IGNORECASE,
)


def _detect_languages(text: str) -> list[str]:
    langs: list[str] = []
    if _CZECH_SLOVAK_MARKERS.search(text):
        langs.append("cs/sk")
    if _ENGLISH_MARKERS.search(text):
        langs.append("en")
    return langs


def _clean_cell(cell: str | None) -> str:
    if cell is None:
        return ""
    return " ".join(str(cell).split())


class DocumentExtractor:
    """Extracts text and tables from PDF documents deterministically.

    All document bytes and extracted text are treated strictly as untrusted data.
    """

    def __init__(self, limits: LimitsConfig | None = None) -> None:
        self.limits = limits or LimitsConfig()

    def extract(
        self,
        pdf_path: Path,
        *,
        allowed_root: Path | None = None,
    ) -> ExtractedDocument:
        """Extract page-level text, tables, checksums, and scan/malformed status."""
        resolved = validate_safe_input_path(
            pdf_path,
            allowed_root=allowed_root,
            reject_symlinks=True,
            must_exist=True,
            allowed_suffixes=(".pdf",),
        )

        sha256 = compute_sha256(resolved)
        doc_id = f"doc_{sha256[:12]}"
        file_size = resolved.stat().st_size

        try:
            check_file_size(resolved, self.limits.max_file_size_bytes)
        except ResourceLimitError as exc:
            return ExtractedDocument(
                document_id=doc_id,
                original_filename=resolved.name,
                source_path=str(resolved),
                sha256=sha256,
                file_size_bytes=file_size,
                page_count=0,
                status=DocumentStatus.LIMIT_EXCEEDED,
                status_reason=str(exc),
            )

        # Quick magic-byte check to reject obviously non-PDF files cleanly
        with resolved.open("rb") as fh:
            header = fh.read(8)
        if not header.startswith(b"%PDF-"):
            return ExtractedDocument(
                document_id=doc_id,
                original_filename=resolved.name,
                source_path=str(resolved),
                sha256=sha256,
                file_size_bytes=file_size,
                page_count=0,
                status=DocumentStatus.MALFORMED,
                status_reason="Missing %PDF- header; file is not a valid PDF document.",
            )

        # Structural check and page count via pypdf first
        try:
            reader = PdfReader(str(resolved), strict=False)
            page_count = len(reader.pages)
        except (PdfReadError, Exception) as exc:
            return ExtractedDocument(
                document_id=doc_id,
                original_filename=resolved.name,
                source_path=str(resolved),
                sha256=sha256,
                file_size_bytes=file_size,
                page_count=0,
                status=DocumentStatus.MALFORMED,
                status_reason=f"Malformed PDF structure: {exc}",
            )

        if page_count == 0:
            return ExtractedDocument(
                document_id=doc_id,
                original_filename=resolved.name,
                source_path=str(resolved),
                sha256=sha256,
                file_size_bytes=file_size,
                page_count=0,
                status=DocumentStatus.MALFORMED,
                status_reason="PDF contains zero pages.",
            )

        if page_count > self.limits.max_pages:
            return ExtractedDocument(
                document_id=doc_id,
                original_filename=resolved.name,
                source_path=str(resolved),
                sha256=sha256,
                file_size_bytes=file_size,
                page_count=page_count,
                status=DocumentStatus.LIMIT_EXCEEDED,
                status_reason=(
                    f"Page count ({page_count}) exceeds limit ({self.limits.max_pages})."
                ),
            )

        pages: list[ExtractedPage] = []
        low_text_pages: list[int] = []
        total_chars = 0

        try:
            with pdfplumber.open(str(resolved)) as plumber_pdf:
                for idx, p_page in enumerate(plumber_pdf.pages, start=1):
                    raw_text = p_page.extract_text(x_tolerance=2, y_tolerance=3) or ""
                    if not raw_text.strip():
                        # Secondary fallback to pypdf text extraction for edge encodings
                        try:
                            raw_text = reader.pages[idx - 1].extract_text() or ""
                        except Exception:
                            raw_text = ""

                    # Extract tables where present
                    extracted_tables: list[ExtractedTable] = []
                    try:
                        raw_tables = p_page.extract_tables() or []
                    except Exception:
                        raw_tables = []

                    for t_idx, raw_table in enumerate(raw_tables):
                        cleaned_rows = [
                            [_clean_cell(c) for c in row]
                            for row in raw_table
                            if row and any(_clean_cell(c) for c in row)
                        ]
                        if cleaned_rows:
                            extracted_tables.append(
                                ExtractedTable(
                                    page=idx,
                                    table_index=t_idx,
                                    rows=cleaned_rows,
                                )
                            )

                    non_ws_chars = len("".join(raw_text.split()))
                    has_images = bool(getattr(p_page, "images", None))
                    is_low_text = non_ws_chars < self.limits.min_chars_per_page_for_text
                    if is_low_text:
                        low_text_pages.append(idx)

                    total_chars += non_ws_chars
                    pages.append(
                        ExtractedPage(
                            page=idx,
                            text=raw_text,
                            char_count=non_ws_chars,
                            tables=extracted_tables,
                            has_images=has_images,
                            is_low_text=is_low_text,
                        )
                    )
        except Exception as exc:
            return ExtractedDocument(
                document_id=doc_id,
                original_filename=resolved.name,
                source_path=str(resolved),
                sha256=sha256,
                file_size_bytes=file_size,
                page_count=page_count,
                status=DocumentStatus.MALFORMED,
                status_reason=f"Failed reading PDF pages: {exc}",
            )

        # Detect scanned / insufficient text layer
        avg_chars = total_chars / max(page_count, 1)
        if total_chars == 0 or (
            len(low_text_pages) == page_count
            and avg_chars < self.limits.min_chars_per_page_for_text
        ):
            reason = (
                "Insufficient extractable text layer detected (likely raster/scanned PDF); "
                "OCR is not enabled in Phase 1."
            )
            return ExtractedDocument(
                document_id=doc_id,
                original_filename=resolved.name,
                source_path=str(resolved),
                sha256=sha256,
                file_size_bytes=file_size,
                page_count=page_count,
                status=DocumentStatus.NEEDS_OCR,
                status_reason=reason,
                pages=pages,
                total_chars=total_chars,
                low_text_pages=low_text_pages,
            )

        combined_text = "\n".join(p.text for p in pages)
        return ExtractedDocument(
            document_id=doc_id,
            original_filename=resolved.name,
            source_path=str(resolved),
            sha256=sha256,
            file_size_bytes=file_size,
            page_count=page_count,
            status=DocumentStatus.OK,
            pages=pages,
            total_chars=total_chars,
            low_text_pages=low_text_pages,
            detected_languages=_detect_languages(combined_text),
        )
