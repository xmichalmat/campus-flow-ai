"""Tests for deterministic PDF extraction, tables, scan detection, malformed inputs, and limits."""

from __future__ import annotations

from pathlib import Path

from campusflow_prep.config import LimitsConfig
from campusflow_prep.extractors.normalizer import DocumentNormalizer
from campusflow_prep.extractors.pdf_extractor import DocumentExtractor
from campusflow_prep.models.document import DocumentStatus


def test_extract_single_course_pdf_with_table_and_checksum(fixtures_dir: Path) -> None:
    extractor = DocumentExtractor()
    normalizer = DocumentNormalizer()
    doc = extractor.extract(fixtures_dir / "single_course_en.pdf")

    assert doc.status == DocumentStatus.OK
    assert doc.page_count == 1
    assert len(doc.sha256) == 64
    assert doc.document_id == f"doc_{doc.sha256[:12]}"
    assert "SYN-101" in doc.pages[0].text
    assert len(doc.pages[0].tables) >= 1
    assert "en" in doc.detected_languages

    norm = normalizer.normalize(doc)
    assert norm.status == DocumentStatus.OK
    assert "[[PAGE 1]]" in norm.normalized_text
    assert "[[TABLE page=1 index=0]]" in norm.normalized_text
    assert norm.likely_multi_course is False


def test_extract_multi_course_czech_pdf(fixtures_dir: Path) -> None:
    extractor = DocumentExtractor()
    normalizer = DocumentNormalizer()
    doc = extractor.extract(fixtures_dir / "multi_course_cs.pdf")

    assert doc.status == DocumentStatus.OK
    assert doc.page_count == 2
    assert "SYN-201" in doc.pages[0].text
    assert "SYN-202" in doc.pages[1].text

    norm = normalizer.normalize(doc)
    assert norm.likely_multi_course is True
    assert "[[PAGE 1]]" in norm.normalized_text
    assert "[[PAGE 2]]" in norm.normalized_text


def test_scanned_pdf_reports_needs_ocr(fixtures_dir: Path) -> None:
    extractor = DocumentExtractor()
    doc = extractor.extract(fixtures_dir / "scanned_image_only.pdf")

    assert doc.status == DocumentStatus.NEEDS_OCR
    assert doc.page_count == 1
    assert doc.total_chars == 0
    assert doc.status_reason is not None and "OCR" in doc.status_reason


def test_malformed_pdf_handled_explicitly(fixtures_dir: Path) -> None:
    extractor = DocumentExtractor()
    doc = extractor.extract(fixtures_dir / "malformed_corrupt.pdf")

    assert doc.status == DocumentStatus.MALFORMED
    assert doc.page_count == 0
    assert doc.status_reason is not None


def test_resource_limits_enforced(fixtures_dir: Path) -> None:
    # Tight page limit triggers LIMIT_EXCEEDED on 2-page PDF
    page_limited = DocumentExtractor(limits=LimitsConfig(max_pages=1))
    doc = page_limited.extract(fixtures_dir / "multi_course_cs.pdf")
    assert doc.status == DocumentStatus.LIMIT_EXCEEDED
    assert "Page count" in (doc.status_reason or "")

    # Tight size limit triggers LIMIT_EXCEEDED
    size_limited = DocumentExtractor(limits=LimitsConfig(max_file_size_bytes=1024))
    doc2 = size_limited.extract(fixtures_dir / "single_course_en.pdf")
    assert doc2.status == DocumentStatus.LIMIT_EXCEEDED
    assert "exceeds limit" in (doc2.status_reason or "")
