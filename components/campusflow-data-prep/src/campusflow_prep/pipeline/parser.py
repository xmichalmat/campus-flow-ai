"""LLM-assisted structured CourseParser with bounded retries and independent validation."""

from __future__ import annotations

import json
import re
from typing import Any

from jsonschema import Draft202012Validator
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from campusflow_prep.config import AppConfig
from campusflow_prep.llm.base import (
    GenerationParametersRecord,
    GenerationRequest,
    LLMErrorCategory,
    LLMProvider,
    LLMProviderError,
    TokenUsage,
)
from campusflow_prep.models.course_draft import (
    COURSE_DRAFT_SCHEMA_VERSION,
    CourseDraft,
    DocumentExtractionBundle,
    ExtractionStatus,
)
from campusflow_prep.models.document import DocumentStatus, NormalizedDocument
from campusflow_prep.models.schema_export import build_bundle_json_schema
from campusflow_prep.pipeline.prompt_loader import (
    PromptLoader,
    detect_prompt_injection_patterns,
)

_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.DOTALL | re.IGNORECASE)


class ParseOutcome(BaseModel):
    """Complete result of parsing a single NormalizedDocument, including errors and telemetry."""

    model_config = ConfigDict(extra="forbid")

    document_id: str
    filename: str
    sha256: str
    bundle: DocumentExtractionBundle
    provider_name: str
    model_id: str
    prompt_version: str
    schema_version: str = COURSE_DRAFT_SCHEMA_VERSION
    attempts: int = Field(ge=0)
    retries: int = Field(ge=0)
    latency_ms: float = Field(ge=0.0)
    parameters: GenerationParametersRecord = Field(default_factory=GenerationParametersRecord)
    usage: TokenUsage = Field(default_factory=TokenUsage)
    error_category: LLMErrorCategory | None = None
    error_message: str | None = None
    injection_warnings: list[str] = Field(default_factory=list)


def _strip_code_fence(text: str) -> str:
    m = _FENCE_RE.match(text)
    return m.group(1) if m else text.strip()


def _parse_json_strict(raw_text: str) -> dict[str, Any]:
    cleaned = _strip_code_fence(raw_text)
    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMProviderError(
            f"Model output is not valid JSON: {exc}",
            category=LLMErrorCategory.MALFORMED_OUTPUT,
            retryable=True,
        ) from exc
    if not isinstance(parsed, dict):
        raise LLMProviderError(
            f"Model JSON root must be an object, got {type(parsed).__name__}.",
            category=LLMErrorCategory.MALFORMED_OUTPUT,
            retryable=True,
        )
    return parsed


def _expand_compact_field(raw: Any, doc: NormalizedDocument, *, as_list: bool = False) -> dict[str, Any]:
    """Deterministically expand a compact LLM field dict into a full FieldValue dict."""
    if not isinstance(raw, dict):
        return {
            "value": None,
            "classification": "missing",
            "unit": None,
            "evidence": [],
            "transformation_rule": None,
            "review_status": "unreviewed",
            "notes": None,
            "llm_confidence": None,
            "alternatives": [],
        }
    # Already full FieldValue format
    if "classification" in raw:
        return raw

    val = raw.get("v")
    if as_list and isinstance(val, str) and val.strip():
        val = [val.strip()]
    cls = str(raw.get("c") or ("missing" if val is None else "observed")).lower()
    if cls not in ("observed", "derived", "inferred", "missing", "ambiguous"):
        cls = "missing" if val is None else "inferred"
    if cls == "missing":
        val = None

    ev_list: list[dict[str, Any]] = []
    excerpt = raw.get("e")
    page = raw.get("p")
    if isinstance(excerpt, str) and excerpt.strip():
        p_num = int(page) if isinstance(page, int) and page >= 1 else 1
        ev_list.append(
            {
                "document_id": doc.document_id,
                "filename": doc.original_filename,
                "sha256": doc.sha256,
                "page": p_num,
                "excerpt": excerpt.strip()[:1000],
                "table_index": None,
            }
        )
    elif isinstance(raw.get("evidence"), list):
        for ev in raw["evidence"]:
            if isinstance(ev, dict) and isinstance(ev.get("excerpt"), str) and ev["excerpt"].strip():
                ev_list.append(
                    {
                        "document_id": doc.document_id,
                        "filename": doc.original_filename,
                        "sha256": doc.sha256,
                        "page": int(ev.get("page") or 1),
                        "excerpt": ev["excerpt"].strip()[:1000],
                        "table_index": ev.get("table_index"),
                    }
                )

    review_status = "needs_review" if cls in ("inferred", "ambiguous") else "unreviewed"
    return {
        "value": val,
        "classification": cls,
        "unit": raw.get("u") or raw.get("unit"),
        "evidence": ev_list,
        "transformation_rule": raw.get("rule") or raw.get("transformation_rule"),
        "review_status": review_status,
        "notes": raw.get("notes"),
        "llm_confidence": raw.get("confidence"),
        "alternatives": list(raw.get("alt") or raw.get("alternatives") or []),
    }


def _expand_compact_payload(payload: dict[str, Any], doc: NormalizedDocument) -> dict[str, Any]:
    """Deterministically expand a compact/1.0 LLM response into a full course_draft/1.0 bundle."""
    raw_courses = payload.get("courses")
    if not isinstance(raw_courses, list):
        return payload

    expanded_courses: list[dict[str, Any]] = []
    for idx, rc in enumerate(raw_courses, start=1):
        if not isinstance(rc, dict):
            continue
        code_f = _expand_compact_field(rc.get("course_code"), doc)
        name_f = _expand_compact_field(rc.get("course_name"), doc)
        credits_f = _expand_compact_field(rc.get("credits"), doc)
        ctx_f = _expand_compact_field(rc.get("academic_context"), doc)

        comps_out: list[dict[str, Any]] = []
        for c_idx, rcomp in enumerate(rc.get("components") or [], start=1):
            if not isinstance(rcomp, dict):
                continue
            comps_out.append(
                {
                    "component_id": str(rcomp.get("component_id") or f"comp-{c_idx}"),
                    "activity_type": _expand_compact_field(rcomp.get("activity_type"), doc),
                    "teacher_refs": _expand_compact_field(
                        rcomp.get("teacher_refs"), doc, as_list=True
                    ),
                    "room_type": _expand_compact_field(rcomp.get("room_type"), doc),
                    "room_equipment_requirements": _expand_compact_field(
                        rcomp.get("room_equipment_requirements"), doc
                    ),
                    "frequency": _expand_compact_field(rcomp.get("frequency"), doc),
                    "duration": _expand_compact_field(rcomp.get("duration"), doc),
                    "section_count": _expand_compact_field(rcomp.get("section_count"), doc),
                    "student_count": _expand_compact_field(rcomp.get("student_count"), doc),
                    "distinct_days": _expand_compact_field(rcomp.get("distinct_days"), doc),
                    "weekly_contact_minutes": _expand_compact_field(
                        rcomp.get("weekly_contact_minutes"), doc
                    ),
                }
            )

        code_val = code_f.get("value")
        draft_id = f"{doc.document_id}:{code_val or f'course-{idx}'}"
        expanded_courses.append(
            {
                "schema_version": COURSE_DRAFT_SCHEMA_VERSION,
                "draft_id": draft_id,
                "source_document_id": doc.document_id,
                "source_filename": doc.original_filename,
                "source_sha256": doc.sha256,
                "course_code": code_f,
                "course_name": name_f,
                "credits": credits_f,
                "academic_context": ctx_f,
                "priorities": [],
                "components": comps_out,
                "extraction_status": ExtractionStatus.EXTRACTED.value,
                "review_status": "unreviewed",
                "validation_status": "not_validated",
                "readiness_status": "not_ready",
                "prompt_version": None,
                "model_id": None,
                "warnings": [],
                "audit_trail": [],
            }
        )

    return {
        "schema_version": COURSE_DRAFT_SCHEMA_VERSION,
        "source_document_id": doc.document_id,
        "source_filename": doc.original_filename,
        "source_sha256": doc.sha256,
        "extraction_status": (
            ExtractionStatus.EXTRACTED.value if expanded_courses else ExtractionStatus.PARTIAL.value
        ),
        "status_reason": None if expanded_courses else "No courses returned by extractor.",
        "courses": expanded_courses,
        "warnings": [],
    }


def _prestamp_raw_provenance(payload: dict[str, Any], doc: NormalizedDocument) -> dict[str, Any]:
    """Deterministically fill authoritative document identity fields on raw LLM JSON
    before JSON Schema validation so the model never needs to echo 64-char SHA-256 hashes."""
    if not isinstance(payload, dict):
        return payload

    if payload.get("extraction_format") == "compact/1.0":
        return _expand_compact_payload(payload, doc)

    # Only enrich if payload actually looks like a DocumentExtractionBundle (has 'courses')
    if "courses" not in payload or not isinstance(payload.get("courses"), list):
        return payload

    payload.setdefault("schema_version", COURSE_DRAFT_SCHEMA_VERSION)
    payload["source_document_id"] = doc.document_id
    payload["source_filename"] = doc.original_filename
    payload["source_sha256"] = doc.sha256
    payload.setdefault("extraction_status", ExtractionStatus.EXTRACTED.value)

    def fill_ev(ev_list: Any) -> None:
        if not isinstance(ev_list, list):
            return
        for ev in ev_list:
            if isinstance(ev, dict):
                ev["document_id"] = doc.document_id
                ev["filename"] = doc.original_filename
                ev["sha256"] = doc.sha256

    for idx, course in enumerate(payload["courses"], start=1):
        if not isinstance(course, dict):
            continue
        course.setdefault("schema_version", COURSE_DRAFT_SCHEMA_VERSION)
        course["source_document_id"] = doc.document_id
        course["source_filename"] = doc.original_filename
        course["source_sha256"] = doc.sha256
        if not course.get("draft_id"):
            code_obj = course.get("course_code")
            code_val = code_obj.get("value") if isinstance(code_obj, dict) else None
            course["draft_id"] = f"{doc.document_id}:{code_val or f'course-{idx}'}"

        for fname in ("course_code", "course_name", "credits", "academic_context"):
            fobj = course.get(fname)
            if isinstance(fobj, dict):
                fill_ev(fobj.get("evidence"))
        if isinstance(course.get("priorities"), list):
            for prio in course["priorities"]:
                if isinstance(prio, dict):
                    fill_ev(prio.get("evidence"))
        if isinstance(course.get("components"), list):
            for c_idx, comp in enumerate(course["components"], start=1):
                if not isinstance(comp, dict):
                    continue
                comp.setdefault("component_id", f"comp-{c_idx}")
                for cfield in (
                    "activity_type",
                    "teacher_refs",
                    "room_type",
                    "room_equipment_requirements",
                    "frequency",
                    "duration",
                    "section_count",
                    "student_count",
                    "distinct_days",
                    "weekly_contact_minutes",
                ):
                    cfobj = comp.get(cfield)
                    if isinstance(cfobj, dict):
                        fill_ev(cfobj.get("evidence"))

    return payload


def _stamp_authoritative_provenance(
    bundle: DocumentExtractionBundle,
    doc: NormalizedDocument,
    *,
    prompt_version: str,
    model_id: str,
    injection_hits: list[str],
) -> DocumentExtractionBundle:
    """Stamp deterministic document metadata so LLM cannot spoof source identity or hashes."""
    bundle.source_document_id = doc.document_id
    bundle.source_filename = doc.original_filename
    bundle.source_sha256 = doc.sha256

    if injection_hits:
        bundle.warnings.append(
            f"Prompt-injection-like pattern detected in untrusted document ({len(injection_hits)} hit(s))."
        )

    def fix_evidence(ev_list: list[Any]) -> None:
        for ev in ev_list:
            ev.document_id = doc.document_id
            ev.filename = doc.original_filename
            ev.sha256 = doc.sha256

    for idx, course in enumerate(bundle.courses, start=1):
        course.source_document_id = doc.document_id
        course.source_filename = doc.original_filename
        course.source_sha256 = doc.sha256
        course.prompt_version = prompt_version
        course.model_id = model_id
        if not course.draft_id:
            course.draft_id = f"{doc.document_id}:course-{idx}"

        for field_name in ("course_code", "course_name", "credits", "academic_context"):
            fix_evidence(getattr(course, field_name).evidence)
        for prio in course.priorities:
            fix_evidence(prio.evidence)
        for comp in course.components:
            for cfield in (
                "activity_type",
                "teacher_refs",
                "room_type",
                "room_equipment_requirements",
                "frequency",
                "duration",
                "section_count",
                "student_count",
                "distinct_days",
                "weekly_contact_minutes",
            ):
                fix_evidence(getattr(comp, cfield).evidence)
        if injection_hits:
            course.warnings.append(
                "Untrusted document contained prompt-injection-like text; verify extracted values."
            )

    return bundle


class CourseParser:
    """Runs semantic extraction through LLMProvider with bounded retries and schema validation."""

    def __init__(
        self,
        provider: LLMProvider,
        config: AppConfig,
        *,
        prompt_loader: PromptLoader | None = None,
    ) -> None:
        self.provider = provider
        self.config = config
        self.prompt_loader = prompt_loader or PromptLoader(config.prompt)
        self._schema = build_bundle_json_schema()
        self._json_validator = Draft202012Validator(self._schema)

    def parse(self, doc: NormalizedDocument) -> ParseOutcome:
        """Parse a NormalizedDocument into a validated DocumentExtractionBundle."""
        prompt_ver = self.config.prompt.version

        # Non-OK documents bypass LLM extraction cleanly with explicit status
        if doc.status != DocumentStatus.OK:
            status_map = {
                DocumentStatus.NEEDS_OCR: ExtractionStatus.NEEDS_OCR,
                DocumentStatus.MALFORMED: ExtractionStatus.MALFORMED,
                DocumentStatus.LIMIT_EXCEEDED: ExtractionStatus.FAILED,
                DocumentStatus.ERROR: ExtractionStatus.FAILED,
            }
            ext_status = status_map.get(doc.status, ExtractionStatus.FAILED)
            bundle = DocumentExtractionBundle(
                source_document_id=doc.document_id,
                source_filename=doc.original_filename,
                source_sha256=doc.sha256,
                extraction_status=ext_status,
                status_reason=doc.status_reason,
                courses=[],
                warnings=[doc.status_reason] if doc.status_reason else [],
            )
            return ParseOutcome(
                document_id=doc.document_id,
                filename=doc.original_filename,
                sha256=doc.sha256,
                bundle=bundle,
                provider_name=self.provider.provider_name,
                model_id=self.provider.model_name,
                prompt_version=prompt_ver,
                attempts=0,
                retries=0,
                latency_ms=0.0,
            )

        injection_hits = detect_prompt_injection_patterns(doc.normalized_text)
        system_prompt = self.prompt_loader.load_system_prompt()
        user_prompt = self.prompt_loader.build_user_prompt(doc)

        request = GenerationRequest(
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=self.config.llm.temperature,
            max_output_tokens=self.config.llm.max_output_tokens,
            response_format="json",
            json_schema=self._schema,
        )

        max_attempts = 1 + self.config.llm.max_retries
        total_latency_ms = 0.0
        last_error: LLMProviderError | None = None
        last_params = GenerationParametersRecord(
            requested={
                "temperature": request.temperature,
                "max_output_tokens": request.max_output_tokens,
                "response_format": request.response_format,
            },
            effective={"temperature": "unknown"},
        )
        last_usage = TokenUsage()

        for attempt in range(1, max_attempts + 1):
            try:
                response = self.provider.generate(request)
                total_latency_ms += response.latency_ms
                last_params = response.parameters
                last_usage = response.usage

                payload = _prestamp_raw_provenance(_parse_json_strict(response.raw_text), doc)

                # Independent JSON Schema 2020-12 check
                schema_errors = sorted(
                    self._json_validator.iter_errors(payload),
                    key=lambda e: list(e.path),
                )
                if schema_errors:
                    first_err = schema_errors[0]
                    raise LLMProviderError(
                        f"JSON Schema violation at '{list(first_err.path)}': {first_err.message}",
                        category=LLMErrorCategory.MALFORMED_OUTPUT,
                        retryable=True,
                    )

                try:
                    bundle = DocumentExtractionBundle.model_validate(payload)
                except ValidationError as exc:
                    raise LLMProviderError(
                        f"Pydantic CourseDraft validation failed: {exc}",
                        category=LLMErrorCategory.MALFORMED_OUTPUT,
                        retryable=True,
                    ) from exc

                bundle = _stamp_authoritative_provenance(
                    bundle,
                    doc,
                    prompt_version=prompt_ver,
                    model_id=response.model,
                    injection_hits=injection_hits,
                )
                if response.warnings:
                    bundle.warnings.extend(response.warnings)

                return ParseOutcome(
                    document_id=doc.document_id,
                    filename=doc.original_filename,
                    sha256=doc.sha256,
                    bundle=bundle,
                    provider_name=response.provider_name,
                    model_id=response.model,
                    prompt_version=prompt_ver,
                    attempts=attempt,
                    retries=attempt - 1,
                    latency_ms=total_latency_ms,
                    parameters=last_params,
                    usage=last_usage,
                    injection_warnings=injection_hits,
                )

            except LLMProviderError as exc:
                last_error = exc
                if not exc.retryable or attempt >= max_attempts:
                    break

        assert last_error is not None
        failed_bundle = DocumentExtractionBundle(
            source_document_id=doc.document_id,
            source_filename=doc.original_filename,
            source_sha256=doc.sha256,
            extraction_status=ExtractionStatus.FAILED,
            status_reason=f"[{last_error.category.value}] {last_error.message}",
            courses=[],
            warnings=[f"Extraction failed ({last_error.category.value}): {last_error.message}"],
        )
        return ParseOutcome(
            document_id=doc.document_id,
            filename=doc.original_filename,
            sha256=doc.sha256,
            bundle=failed_bundle,
            provider_name=self.provider.provider_name,
            model_id=self.provider.model_name,
            prompt_version=prompt_ver,
            attempts=attempt,
            retries=max(0, attempt - 1),
            latency_ms=total_latency_ms,
            parameters=last_params,
            usage=last_usage,
            error_category=last_error.category,
            error_message=last_error.message,
            injection_warnings=injection_hits,
        )
