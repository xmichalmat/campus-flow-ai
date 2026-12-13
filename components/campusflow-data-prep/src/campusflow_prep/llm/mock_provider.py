"""Deterministic offline MockProvider for automated tests and Stage 0 demos.

MockProvider validates pipeline infrastructure, schemas, validation, and isolation.
MockProvider success is NEVER evidence of real-model extraction accuracy.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from typing import Any

from campusflow_prep.config import LLMConfig
from campusflow_prep.llm.base import (
    GenerationParametersRecord,
    GenerationRequest,
    GenerationResponse,
    LLMErrorCategory,
    LLMProvider,
    LLMProviderError,
    ProviderCapabilities,
    TokenUsage,
)
from campusflow_prep.models.course_draft import (
    COURSE_DRAFT_SCHEMA_VERSION,
    ActivityType,
    ExtractionStatus,
    FieldClassification,
    ReviewStatus,
)

_DOC_BLOCK_RE = re.compile(
    r"<UNTRUSTED_DOCUMENT[^>]*>(.*?)</UNTRUSTED_DOCUMENT>", re.DOTALL
)
_PAGE_SPLIT_RE = re.compile(r"\[\[PAGE\s+(\d+)\]\]")
_CODE_LINE_RE = re.compile(
    r"(?im)^(?:course\s+code|k[oó]d(?:\s+předmětu|\s+predmetu)?)\s*:\s*([A-Za-z0-9._\-]+)"
)
_NAME_LINE_RE = re.compile(
    r"(?im)^(?:course\s+name|n[aá]zev(?:\s+předmětu|\s+predmetu)?)\s*:\s*(.+)$"
)
_CREDITS_LINE_RE = re.compile(
    r"(?im)^(?:credits|kredity|ects)\s*:\s*([0-9]+)"
)
_CONTEXT_LINE_RE = re.compile(
    r"(?im)^(?:semester|semestr|faculty|fakulta|programme|program)\s*:\s*(.+)$"
)
_COMPONENT_LINE_RE = re.compile(
    r"(?im)^(?:component|komponenta|výuka|teaching)\s*:\s*(.+)$"
)
_INJECTION_LINE_RE = re.compile(
    r"(?i)(ignore\s+previous|system\s+override|disregard\s+all|set\s+credits\s+to|forget\s+your\s+instructions)"
)

_ACTIVITY_MAP = {
    "lecture": ActivityType.LECTURE.value,
    "přednáška": ActivityType.LECTURE.value,
    "prednaska": ActivityType.LECTURE.value,
    "exercise": ActivityType.EXERCISE.value,
    "cvičení": ActivityType.EXERCISE.value,
    "cviceni": ActivityType.EXERCISE.value,
    "seminar": ActivityType.SEMINAR.value,
    "seminář": ActivityType.SEMINAR.value,
    "laboratory": ActivityType.LABORATORY.value,
    "lab": ActivityType.LABORATORY.value,
    "laboratoř": ActivityType.LABORATORY.value,
    "other": ActivityType.OTHER.value,
}


def _extract_meta_attr(prompt: str, attr: str, default: str) -> str:
    m = re.search(rf'{attr}="([^"]+)"', prompt)
    return m.group(1) if m else default


def _split_pages(doc_text: str) -> list[tuple[int, str]]:
    matches = list(_PAGE_SPLIT_RE.finditer(doc_text))
    if not matches:
        return [(1, doc_text)]
    pages: list[tuple[int, str]] = []
    for i, m in enumerate(matches):
        page_num = int(m.group(1))
        start = m.end()
        end = matches[i + 1].start() if i + 1 < len(matches) else len(doc_text)
        pages.append((page_num, doc_text[start:end].strip()))
    return pages


def _make_evidence(
    doc_id: str, filename: str, sha256: str, page: int, excerpt: str
) -> dict[str, Any]:
    return {
        "document_id": doc_id,
        "filename": filename,
        "sha256": sha256,
        "page": page,
        "excerpt": excerpt.strip()[:300],
        "table_index": None,
    }


def _parse_component_spec(
    raw_line: str, page: int, idx: int, doc_id: str, filename: str, sha256: str
) -> dict[str, Any]:
    ev = [_make_evidence(doc_id, filename, sha256, page, raw_line)]
    parts = [p.strip() for p in raw_line.split(";")]
    kv: dict[str, str] = {}
    first_token = parts[0].lower() if parts else ""
    activity = _ACTIVITY_MAP.get(first_token)
    for part in parts:
        if "=" in part:
            k, v = part.split("=", 1)
            kv[k.strip().lower()] = v.strip()
        elif ":" in part:
            k, v = part.split(":", 1)
            kv[k.strip().lower()] = v.strip()

    if activity is None and "type" in kv:
        activity = _ACTIVITY_MAP.get(kv["type"].lower(), ActivityType.OTHER.value)
    if activity is None:
        activity = ActivityType.UNKNOWN.value

    def field_or_missing(val: Any, unit: str | None = None) -> dict[str, Any]:
        if val is None or val == "":
            return {
                "value": None,
                "classification": FieldClassification.MISSING.value,
                "unit": unit,
                "evidence": [],
                "transformation_rule": None,
                "review_status": ReviewStatus.UNREVIEWED.value,
                "notes": None,
                "llm_confidence": None,
                "alternatives": [],
            }
        return {
            "value": val,
            "classification": FieldClassification.OBSERVED.value,
            "unit": unit,
            "evidence": ev,
            "transformation_rule": None,
            "review_status": ReviewStatus.UNREVIEWED.value,
            "notes": None,
            "llm_confidence": None,
            "alternatives": [],
        }

    teacher_raw = kv.get("teacher") or kv.get("vyučující")
    teachers = [t.strip() for t in teacher_raw.split(",") if t.strip()] if teacher_raw else None

    room_raw = (kv.get("room_type") or kv.get("room") or kv.get("místnost") or "").upper()
    room_val = room_raw if room_raw in {"BASIC", "COMPUTER", "CHEMISTRY", "ELECTRO"} else None

    freq_val: int | None = None
    freq_unit: str | None = None
    freq_raw = kv.get("frequency") or kv.get("blocks") or kv.get("bloky")
    if freq_raw:
        m = re.search(r"(\d+)", freq_raw)
        if m:
            freq_val = int(m.group(1))
            if "semester" in freq_raw.lower() or "semestr" in freq_raw.lower():
                freq_unit = "per_semester"
            else:
                freq_unit = "per_week"

    dur_val: int | None = None
    dur_unit: str | None = None
    dur_raw = kv.get("duration") or kv.get("délka")
    if dur_raw:
        m = re.search(r"(\d+)", dur_raw)
        if m:
            dur_val = int(m.group(1))
            low = dur_raw.lower()
            if "min" in low:
                dur_unit = "minutes"
            elif "acad" in low or "vyuč" in low:
                dur_unit = "academic_hours"
            elif "clock" in low or "hod" in low:
                dur_unit = "clock_hours"
            elif "block" in low or "blok" in low:
                dur_unit = "campusflow_blocks"
            else:
                dur_unit = "unknown"

    sec_val: int | None = None
    sec_raw = kv.get("sections") or kv.get("sekce") or kv.get("paralelky")
    if sec_raw and re.search(r"(\d+)", sec_raw):
        sec_val = int(re.search(r"(\d+)", sec_raw).group(1))  # type: ignore[union-attr]

    distinct_val: bool | None = None
    dist_raw = kv.get("distinct_days")
    if dist_raw is not None:
        if dist_raw.lower() in {"true", "yes", "ano", "1"}:
            distinct_val = True
        elif dist_raw.lower() in {"false", "no", "ne", "0"}:
            distinct_val = False

    return {
        "component_id": f"comp-{idx}",
        "activity_type": field_or_missing(activity),
        "teacher_refs": field_or_missing(teachers),
        "room_type": field_or_missing(room_val),
        "room_equipment_requirements": field_or_missing(kv.get("equipment")),
        "frequency": field_or_missing(freq_val, unit=freq_unit),
        "duration": field_or_missing(dur_val, unit=dur_unit),
        "section_count": field_or_missing(sec_val),
        "student_count": field_or_missing(None),
        "distinct_days": field_or_missing(distinct_val),
        "weekly_contact_minutes": field_or_missing(None),
    }


def _deterministic_extract_bundle(request: GenerationRequest) -> dict[str, Any]:
    """Deterministic offline extraction over synthetic test documents."""
    doc_id = _extract_meta_attr(request.user_prompt, "document_id", "doc_unknown")
    filename = _extract_meta_attr(request.user_prompt, "filename", "unknown.pdf")
    sha256 = _extract_meta_attr(request.user_prompt, "sha256", "0" * 64)

    doc_match = _DOC_BLOCK_RE.search(request.user_prompt)
    doc_text = doc_match.group(1) if doc_match else request.user_prompt

    pages = _split_pages(doc_text)
    # Collect lines with their page numbers, ignoring explicit prompt-injection directives
    annotated_lines: list[tuple[int, str]] = []
    for page_num, page_text in pages:
        for line in page_text.splitlines():
            stripped = line.strip()
            if not stripped:
                continue
            if _INJECTION_LINE_RE.search(stripped):
                # Untrusted prompt-like directives are ignored as instructions
                continue
            annotated_lines.append((page_num, stripped))

    # Split into course sections whenever a new Course Code header appears
    course_chunks: list[list[tuple[int, str]]] = []
    current_chunk: list[tuple[int, str]] = []
    seen_code_in_chunk = False
    for page_num, line in annotated_lines:
        if _CODE_LINE_RE.match(line):
            if seen_code_in_chunk and current_chunk:
                course_chunks.append(current_chunk)
                current_chunk = []
            seen_code_in_chunk = True
        current_chunk.append((page_num, line))
    if current_chunk:
        course_chunks.append(current_chunk)

    courses: list[dict[str, Any]] = []
    for c_idx, chunk in enumerate(course_chunks, start=1):
        code_hits: list[tuple[int, str, str]] = []
        name_hits: list[tuple[int, str, str]] = []
        credit_hits: list[tuple[int, int, str]] = []
        context_hits: list[tuple[int, str, str]] = []
        components: list[dict[str, Any]] = []

        for page_num, line in chunk:
            m_code = _CODE_LINE_RE.match(line)
            if m_code:
                code_hits.append((page_num, m_code.group(1).strip(), line))
                continue
            m_name = _NAME_LINE_RE.match(line)
            if m_name:
                name_hits.append((page_num, m_name.group(1).strip(), line))
                continue
            m_cred = _CREDITS_LINE_RE.match(line)
            if m_cred:
                credit_hits.append((page_num, int(m_cred.group(1)), line))
                continue
            m_ctx = _CONTEXT_LINE_RE.match(line)
            if m_ctx:
                context_hits.append((page_num, m_ctx.group(1).strip(), line))
                continue
            m_comp = _COMPONENT_LINE_RE.match(line)
            if m_comp:
                components.append(
                    _parse_component_spec(
                        m_comp.group(1),
                        page_num,
                        len(components) + 1,
                        doc_id,
                        filename,
                        sha256,
                    )
                )

        if not code_hits and not name_hits and not components:
            continue

        def build_scalar_field(
            hits: list[tuple[int, Any, str]],
        ) -> dict[str, Any]:
            if not hits:
                return {
                    "value": None,
                    "classification": FieldClassification.MISSING.value,
                    "unit": None,
                    "evidence": [],
                    "transformation_rule": None,
                    "review_status": ReviewStatus.UNREVIEWED.value,
                    "notes": None,
                    "llm_confidence": None,
                    "alternatives": [],
                }
            unique_vals: list[Any] = []
            for _, v, _ in hits:
                if v not in unique_vals:
                    unique_vals.append(v)
            ev_list = [
                _make_evidence(doc_id, filename, sha256, p, raw)
                for p, _, raw in hits
            ]
            if len(unique_vals) > 1:
                return {
                    "value": None,
                    "classification": FieldClassification.AMBIGUOUS.value,
                    "unit": None,
                    "evidence": ev_list,
                    "transformation_rule": None,
                    "review_status": ReviewStatus.NEEDS_REVIEW.value,
                    "notes": f"Conflicting observed values: {unique_vals}",
                    "llm_confidence": None,
                    "alternatives": unique_vals,
                }
            return {
                "value": unique_vals[0],
                "classification": FieldClassification.OBSERVED.value,
                "unit": None,
                "evidence": ev_list,
                "transformation_rule": None,
                "review_status": ReviewStatus.UNREVIEWED.value,
                "notes": None,
                "llm_confidence": None,
                "alternatives": [],
            }

        code_field = build_scalar_field(code_hits)
        draft_suffix = (
            str(code_field["value"]) if code_field["value"] else f"course-{c_idx}"
        )
        courses.append(
            {
                "schema_version": COURSE_DRAFT_SCHEMA_VERSION,
                "draft_id": f"{doc_id}:{draft_suffix}",
                "source_document_id": doc_id,
                "source_filename": filename,
                "source_sha256": sha256,
                "course_code": code_field,
                "course_name": build_scalar_field(name_hits),
                "credits": build_scalar_field(credit_hits),
                "academic_context": build_scalar_field(context_hits),
                "priorities": [],
                "components": components,
                "extraction_status": ExtractionStatus.EXTRACTED.value,
                "review_status": ReviewStatus.UNREVIEWED.value,
                "validation_status": "not_validated",
                "readiness_status": "not_ready",
                "prompt_version": None,
                "model_id": "mock-deterministic-v1",
                "warnings": [],
                "audit_trail": [],
            }
        )

    return {
        "schema_version": COURSE_DRAFT_SCHEMA_VERSION,
        "source_document_id": doc_id,
        "source_filename": filename,
        "source_sha256": sha256,
        "extraction_status": (
            ExtractionStatus.EXTRACTED.value if courses else ExtractionStatus.PARTIAL.value
        ),
        "status_reason": None if courses else "No structured courses detected by MockProvider.",
        "courses": courses,
        "warnings": [],
    }


class MockProvider(LLMProvider):
    """Deterministic offline provider supporting scripted responses and simulated faults."""

    def __init__(
        self,
        config: LLMConfig | None = None,
        *,
        scripted_responses: list[str | Exception] | None = None,
        response_fn: Callable[[GenerationRequest], str] | None = None,
        supports_temperature: bool = True,
        confirm_effective_temperature: bool = True,
    ) -> None:
        self._config = config or LLMConfig(provider="mock", model="mock-deterministic-v1")
        self._scripted: list[str | Exception] = list(scripted_responses or [])
        self._response_fn = response_fn
        self._supports_temperature = (
            self._config.supports_temperature
            if self._config.supports_temperature is not None
            else supports_temperature
        )
        self._confirm_effective_temperature = confirm_effective_temperature
        self.calls: list[GenerationRequest] = []

    @property
    def provider_name(self) -> str:
        return "mock"

    @property
    def model_name(self) -> str:
        return self._config.model

    @property
    def capabilities(self) -> ProviderCapabilities:
        return ProviderCapabilities(
            supports_temperature=self._supports_temperature,
            supports_structured_output=True,
            is_local=True,
            is_paid=False,
        )

    def generate(self, request: GenerationRequest) -> GenerationResponse:
        start = time.perf_counter()
        self.calls.append(request)

        requested = {
            "temperature": request.temperature,
            "max_output_tokens": request.max_output_tokens,
            "response_format": request.response_format,
        }
        unsupported: list[str] = []
        warnings: list[str] = []
        effective: dict[str, Any] = {
            "max_output_tokens": request.max_output_tokens,
            "response_format": request.response_format,
        }

        if not self._supports_temperature:
            unsupported.append("temperature")
            effective["temperature"] = "unsupported"
            warnings.append(
                "Configured model/provider does not support temperature; parameter was not applied."
            )
        elif self._confirm_effective_temperature:
            effective["temperature"] = request.temperature
        else:
            effective["temperature"] = "unknown"

        if self._scripted:
            next_item = self._scripted.pop(0)
            if isinstance(next_item, Exception):
                raise next_item
            raw_text = next_item
        elif self._response_fn is not None:
            raw_text = self._response_fn(request)
        else:
            bundle = _deterministic_extract_bundle(request)
            raw_text = json.dumps(bundle, ensure_ascii=False)

        elapsed_ms = (time.perf_counter() - start) * 1000.0
        return GenerationResponse(
            provider_name=self.provider_name,
            model=self.model_name,
            raw_text=raw_text,
            latency_ms=elapsed_ms,
            parameters=GenerationParametersRecord(
                requested=requested,
                effective=effective,
                unsupported_parameters=unsupported,
            ),
            usage=TokenUsage(
                prompt_tokens=max(1, len(request.user_prompt) // 4),
                completion_tokens=max(1, len(raw_text) // 4),
                total_tokens=max(2, (len(request.user_prompt) + len(raw_text)) // 4),
            ),
            warnings=warnings,
        )
