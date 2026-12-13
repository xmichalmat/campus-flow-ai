"""Document extraction and normalization models."""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field


class DocumentStatus(StrEnum):
    """Outcome status of deterministic PDF extraction."""

    OK = "ok"
    NEEDS_OCR = "needs_ocr"
    MALFORMED = "malformed"
    LIMIT_EXCEEDED = "limit_exceeded"
    ERROR = "error"


class ExtractedTable(BaseModel):
    """A table extracted from a specific page with provenance."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1)
    table_index: int = Field(ge=0)
    rows: list[list[str]] = Field(default_factory=list)


class ExtractedPage(BaseModel):
    """Page-level extracted text and table provenance."""

    model_config = ConfigDict(extra="forbid")

    page: int = Field(ge=1)
    text: str = ""
    char_count: int = Field(ge=0)
    tables: list[ExtractedTable] = Field(default_factory=list)
    has_images: bool = False
    is_low_text: bool = False


class ExtractedDocument(BaseModel):
    """Raw deterministic PDF extraction result with full provenance."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    original_filename: str
    source_path: str
    sha256: str
    file_size_bytes: int = Field(ge=0)
    page_count: int = Field(ge=0)
    status: DocumentStatus
    status_reason: str | None = None
    pages: list[ExtractedPage] = Field(default_factory=list)
    total_chars: int = Field(ge=0, default=0)
    low_text_pages: list[int] = Field(default_factory=list)
    detected_languages: list[str] = Field(default_factory=list)


class NormalizedSegment(BaseModel):
    """A candidate course segment or full-document slice with page bounds."""

    model_config = ConfigDict(extra="forbid")

    segment_index: int = Field(ge=0)
    start_page: int = Field(ge=1)
    end_page: int = Field(ge=1)
    text: str
    table_summaries: list[str] = Field(default_factory=list)


class NormalizedDocument(BaseModel):
    """Normalized document ready for untrusted LLM course parsing."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    original_filename: str
    sha256: str
    page_count: int = Field(ge=0)
    status: DocumentStatus
    status_reason: str | None = None
    normalized_text: str = ""
    segments: list[NormalizedSegment] = Field(default_factory=list)
    likely_multi_course: bool = False
    pages: list[ExtractedPage] = Field(default_factory=list)
