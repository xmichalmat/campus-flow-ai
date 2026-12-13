"""Post-freeze deterministic benchmark evaluator.

Ground truth is accessed ONLY here, strictly AFTER extraction predictions are frozen.
Mock-corpus semantics (75-minute blocks, weekly_contact_minutes = blocks * duration,
distinct_days=false meaning no separate-day requirement) are scoped exclusively here.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from campusflow_prep.models.course_draft import (
    CourseDraft,
    DocumentExtractionBundle,
    DurationUnit,
    FieldClassification,
    TeachingComponentDraft,
)
from campusflow_prep.pipeline.validator import DraftValidator
from campusflow_prep.storage.repository import CourseRepository

MOCK_BLOCK_MINUTES = 75


def _norm_str(value: Any) -> str | None:
    if value is None:
        return None
    s = re.sub(r"\s+", " ", str(value)).strip().lower()
    return s or None


def _extract_predicted_components(
    bundle: DocumentExtractionBundle,
) -> list[tuple[CourseDraft, TeachingComponentDraft]]:
    pairs: list[tuple[CourseDraft, TeachingComponentDraft]] = []
    for course in bundle.courses:
        for comp in course.components:
            pairs.append((course, comp))
    return pairs


def _map_draft_component_to_mock_fields(
    course: CourseDraft,
    comp: TeachingComponentDraft,
    *,
    block_minutes: int = MOCK_BLOCK_MINUTES,
) -> dict[str, Any]:
    """Explicit deterministic field mapping from CourseDraft to mock ground-truth schema."""
    teachers = comp.teacher_refs.value
    teacher_code: str | None = None
    if isinstance(teachers, list) and teachers:
        teacher_code = str(teachers[0])
    elif isinstance(teachers, str):
        teacher_code = teachers

    blocks_per_section: int | None = None
    if comp.frequency.unit == "per_week" and isinstance(comp.frequency.value, int):
        blocks_per_section = comp.frequency.value

    duration_minutes: int | None = None
    if comp.duration.unit == DurationUnit.MINUTES.value and isinstance(
        comp.duration.value, (int, float)
    ):
        duration_minutes = int(comp.duration.value)
    elif comp.duration.unit == DurationUnit.CAMPUSFLOW_BLOCKS.value and isinstance(
        comp.duration.value, (int, float)
    ):
        duration_minutes = int(comp.duration.value * block_minutes)

    weekly_contact_minutes: int | None = None
    if isinstance(comp.weekly_contact_minutes.value, (int, float)):
        weekly_contact_minutes = int(comp.weekly_contact_minutes.value)
    elif blocks_per_section is not None and duration_minutes is not None:
        weekly_contact_minutes = blocks_per_section * duration_minutes

    return {
        "course_code": course.course_code.value,
        "course_name": course.course_name.value,
        "credits": course.credits.value,
        "activity_type": comp.activity_type.value,
        "teacher_code": teacher_code,
        "room_type": comp.room_type.value,
        "blocks_per_section": blocks_per_section,
        "duration_minutes": duration_minutes,
        "section_count": comp.section_count.value,
        "distinct_days": comp.distinct_days.value,
        "weekly_contact_minutes": weekly_contact_minutes,
    }


def _normalize_expected_records(raw_expected: Any) -> list[dict[str, Any]]:
    """Normalize expected.json structures into a uniform list of expected component records."""
    records: list[dict[str, Any]] = []
    if isinstance(raw_expected, list):
        items = raw_expected
    elif isinstance(raw_expected, dict):
        if isinstance(raw_expected.get("documents"), list):
            items = raw_expected["documents"]
        elif isinstance(raw_expected.get("courses"), list):
            items = raw_expected["courses"]
        elif isinstance(raw_expected.get("records"), list):
            items = raw_expected["records"]
        else:
            items = [
                {"filename": k, **v} if isinstance(v, dict) else {"filename": k, "value": v}
                for k, v in raw_expected.items()
            ]
    else:
        return []

    for item in items:
        if not isinstance(item, dict):
            continue
        raw_fname = item.get("filename") or item.get("file") or item.get("pdf")
        item_filename = Path(str(raw_fname)).name if raw_fname else None
        # Support nested expected_courses format used in mock ground_truth/expected.json
        nested_courses = item.get("expected_courses")
        if isinstance(nested_courses, list):
            for course_obj in nested_courses:
                if not isinstance(course_obj, dict):
                    continue
                comps = course_obj.get("components")
                if isinstance(comps, list) and comps:
                    for c in comps:
                        if not isinstance(c, dict):
                            continue
                        records.append(
                            {
                                "filename": item_filename,
                                "course_code": c.get("course_code") or course_obj.get("course_code") or course_obj.get("code"),
                                "course_name": c.get("course_name") or course_obj.get("course_name") or course_obj.get("name"),
                                "credits": c.get("credits") if "credits" in c else course_obj.get("credits", course_obj.get("ects")),
                                "activity_type": c.get("activity_type") or c.get("type"),
                                "teacher_code": c.get("teacher_code") or c.get("teacher_id") or c.get("instructor"),
                                "room_type": c.get("room_type"),
                                "blocks_per_section": c.get("blocks_per_section") if "blocks_per_section" in c else c.get("frequency"),
                                "duration_minutes": c.get("duration_minutes") if "duration_minutes" in c else c.get("duration"),
                                "section_count": c.get("section_count") if "section_count" in c else c.get("sections"),
                                "distinct_days": c.get("distinct_days"),
                                "weekly_contact_minutes": c.get("weekly_contact_minutes"),
                            }
                        )
            continue

        comps = item.get("components")
        if isinstance(comps, list) and comps:
            for c in comps:
                if not isinstance(c, dict):
                    continue
                merged = {
                    "filename": item_filename,
                    "course_code": c.get("course_code") or item.get("course_code") or item.get("code"),
                    "course_name": c.get("course_name") or item.get("course_name") or item.get("name"),
                    "credits": c.get("credits") if "credits" in c else item.get("credits", item.get("ects")),
                    "activity_type": c.get("activity_type") or c.get("type"),
                    "teacher_code": c.get("teacher_code") or c.get("teacher_id") or c.get("instructor"),
                    "room_type": c.get("room_type"),
                    "blocks_per_section": c.get("blocks_per_section") or c.get("frequency"),
                    "duration_minutes": c.get("duration_minutes") or c.get("duration"),
                    "section_count": c.get("section_count") or c.get("sections"),
                    "distinct_days": c.get("distinct_days"),
                    "weekly_contact_minutes": c.get("weekly_contact_minutes"),
                }
                records.append(merged)
        else:
            records.append(
                {
                    "filename": item_filename,
                    "course_code": item.get("course_code") or item.get("code"),
                    "course_name": item.get("course_name") or item.get("name"),
                    "credits": item.get("credits", item.get("ects")),
                    "activity_type": item.get("activity_type") or item.get("type"),
                    "teacher_code": item.get("teacher_code") or item.get("teacher_id"),
                    "room_type": item.get("room_type"),
                    "blocks_per_section": item.get("blocks_per_section"),
                    "duration_minutes": item.get("duration_minutes") or item.get("duration"),
                    "section_count": item.get("section_count") or item.get("sections"),
                    "distinct_days": item.get("distinct_days"),
                    "weekly_contact_minutes": item.get("weekly_contact_minutes"),
                }
            )
    return records


class EvaluationReport(BaseModel):
    """Machine-readable post-freeze benchmark evaluation metrics."""

    model_config = ConfigDict(extra="forbid")

    run_id: str
    ground_truth_file: str
    evaluated_prediction_source: str = "frozen_raw_predictions"
    mock_block_minutes_assumption: int = MOCK_BLOCK_MINUTES
    documents_evaluated: int = 0
    failed_documents: int = 0
    expected_components: int = 0
    predicted_components: int = 0
    matched_components: int = 0
    missing_components: int = 0
    unmatched_predictions: int = 0
    ambiguous_matches: int = 0
    duplicate_predictions: int = 0
    component_precision: float = 0.0
    component_recall: float = 0.0
    field_exact_match: dict[str, dict[str, Any]] = Field(default_factory=dict)
    missing_field_detection_rate: float | None = None
    unsupported_value_count: int = 0
    invented_critical_facts_count: int = 0
    evidence_grounded_draft_rate: float = 0.0
    schema_valid_draft_rate: float = 0.0
    review_required_rate: float = 0.0
    total_latency_ms: float = 0.0
    total_retries: int = 0
    token_usage_totals: dict[str, Any] = Field(default_factory=dict)
    promotion_gate_blocked: bool = False
    promotion_gate_reasons: list[str] = Field(default_factory=list)


CRITICAL_SCHEDULING_FIELDS = (
    "teacher_code",
    "room_type",
    "blocks_per_section",
    "duration_minutes",
    "section_count",
)
EVALUATED_FIELDS = (
    "course_code",
    "course_name",
    "credits",
    "teacher_code",
    "room_type",
    "blocks_per_section",
    "duration_minutes",
    "section_count",
    "distinct_days",
    "weekly_contact_minutes",
)


class BenchmarkEvaluator:
    """Evaluates frozen raw predictions against expected.json deterministically."""

    def __init__(self, block_minutes: int = MOCK_BLOCK_MINUTES) -> None:
        self.block_minutes = block_minutes
        self.validator = DraftValidator()

    def evaluate_run(
        self,
        repository: CourseRepository,
        expected_json_path: Path,
    ) -> EvaluationReport:
        """Score a frozen extraction run against ground truth expected.json."""
        if not repository.is_frozen:
            raise RuntimeError(
                f"Cannot evaluate run '{repository.run_id}': predictions are not frozen yet."
            )
        if not expected_json_path.exists():
            raise FileNotFoundError(f"Ground truth file not found: {expected_json_path}")

        raw_expected = json.loads(expected_json_path.read_text(encoding="utf-8"))
        expected_records = _normalize_expected_records(raw_expected)

        frozen_entries = repository.load_frozen_predictions()
        failures = repository.load_failures()

        # Restrict expected records to documents actually included in this run if subset
        run_filenames = {
            entry["bundle"]["source_filename"]
            for entry in frozen_entries
            if isinstance(entry.get("bundle"), dict)
        }
        if any(rec.get("filename") for rec in expected_records):
            scoped_expected = [
                rec
                for rec in expected_records
                if rec.get("filename") is None or rec.get("filename") in run_filenames
            ]
        else:
            scoped_expected = expected_records

        pred_by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        all_pred_count = 0
        total_drafts = 0
        schema_valid_drafts = 0
        grounded_drafts = 0
        review_drafts = 0
        unsupported_count = 0
        total_latency_ms = 0.0
        total_retries = 0
        prompt_tok_sum = 0
        comp_tok_sum = 0
        usage_known = False

        for entry in frozen_entries:
            bundle = DocumentExtractionBundle.model_validate(entry["bundle"])
            telemetry = entry.get("telemetry") or {}
            total_latency_ms += float(telemetry.get("latency_ms") or 0.0)
            total_retries += int(telemetry.get("retries") or 0)
            usage = telemetry.get("usage") or {}
            if isinstance(usage.get("prompt_tokens"), int):
                prompt_tok_sum += usage["prompt_tokens"]
                usage_known = True
            if isinstance(usage.get("completion_tokens"), int):
                comp_tok_sum += usage["completion_tokens"]
                usage_known = True

            norm_doc = repository.load_normalized_document(bundle.source_document_id)
            for draft in bundle.courses:
                total_drafts += 1
                vrep = self.validator.validate(draft, source_doc=norm_doc)
                if vrep.schema_valid:
                    schema_valid_drafts += 1
                if vrep.evidence_grounded:
                    grounded_drafts += 1
                if vrep.requires_manual_review:
                    review_drafts += 1
                unsupported_count += sum(
                    1
                    for iss in vrep.issues
                    if iss.code in ("UNSUPPORTED_OBSERVED_VALUE", "UNSUPPORTED_VALUE_NOT_IN_SOURCE")
                )

            for course, comp in _extract_predicted_components(bundle):
                mapped = _map_draft_component_to_mock_fields(
                    course, comp, block_minutes=self.block_minutes
                )
                code_k = _norm_str(mapped["course_code"]) or "__missing__"
                act_k = _norm_str(mapped["activity_type"]) or "__missing__"
                pred_by_key[(code_k, act_k)].append(mapped)
                all_pred_count += 1

        exp_by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
        for rec in scoped_expected:
            code_k = _norm_str(rec.get("course_code")) or "__missing__"
            act_k = _norm_str(rec.get("activity_type")) or "__missing__"
            exp_by_key[(code_k, act_k)].append(rec)

        matched = 0
        missing_comp = 0
        ambiguous = 0
        duplicates = sum(max(0, len(v) - 1) for v in pred_by_key.values())
        matched_pred_keys: set[tuple[str, str]] = set()

        field_correct: dict[str, int] = {f: 0 for f in EVALUATED_FIELDS}
        field_denom: dict[str, int] = {f: 0 for f in EVALUATED_FIELDS}
        missing_expected_total = 0
        missing_detected_total = 0
        invented_critical = 0

        for key, exp_list in exp_by_key.items():
            pred_list = pred_by_key.get(key, [])
            if not pred_list:
                missing_comp += len(exp_list)
                continue
            if len(exp_list) > 1 or len(pred_list) > 1:
                ambiguous += 1
            matched_pred_keys.add(key)

            pair_count = min(len(exp_list), len(pred_list))
            matched += pair_count
            if len(exp_list) > pair_count:
                missing_comp += len(exp_list) - pair_count

            for i in range(pair_count):
                exp_rec = exp_list[i]
                pred_rec = pred_list[i]
                for fname in EVALUATED_FIELDS:
                    e_val = exp_rec.get(fname)
                    p_val = pred_rec.get(fname)
                    if e_val is None:
                        missing_expected_total += 1
                        if p_val is None:
                            missing_detected_total += 1
                        elif fname in CRITICAL_SCHEDULING_FIELDS:
                            invented_critical += 1
                        continue
                    field_denom[fname] += 1
                    if isinstance(e_val, str) and isinstance(p_val, str):
                        if _norm_str(e_val) == _norm_str(p_val):
                            field_correct[fname] += 1
                    elif e_val == p_val:
                        field_correct[fname] += 1

        unmatched_preds = sum(
            len(v) for k, v in pred_by_key.items() if k not in matched_pred_keys
        )

        precision = matched / all_pred_count if all_pred_count else 0.0
        recall = matched / len(scoped_expected) if scoped_expected else 0.0

        field_metrics = {
            fname: {
                "matched": field_correct[fname],
                "denominator": field_denom[fname],
                "accuracy": (
                    round(field_correct[fname] / field_denom[fname], 4)
                    if field_denom[fname] > 0
                    else None
                ),
            }
            for fname in EVALUATED_FIELDS
        }

        gate_reasons: list[str] = []
        if invented_critical > 0:
            gate_reasons.append(
                f"Invented scheduling-critical facts detected ({invented_critical})."
            )
        if unsupported_count > 0:
            gate_reasons.append(
                f"Unsupported observed values detected ({unsupported_count})."
            )

        return EvaluationReport(
            run_id=repository.run_id,
            ground_truth_file=expected_json_path.name,
            documents_evaluated=len(frozen_entries),
            failed_documents=len(failures),
            expected_components=len(scoped_expected),
            predicted_components=all_pred_count,
            matched_components=matched,
            missing_components=missing_comp,
            unmatched_predictions=unmatched_preds,
            ambiguous_matches=ambiguous,
            duplicate_predictions=duplicates,
            component_precision=round(precision, 4),
            component_recall=round(recall, 4),
            field_exact_match=field_metrics,
            missing_field_detection_rate=(
                round(missing_detected_total / missing_expected_total, 4)
                if missing_expected_total > 0
                else None
            ),
            unsupported_value_count=unsupported_count,
            invented_critical_facts_count=invented_critical,
            evidence_grounded_draft_rate=(
                round(grounded_drafts / total_drafts, 4) if total_drafts else 0.0
            ),
            schema_valid_draft_rate=(
                round(schema_valid_drafts / total_drafts, 4) if total_drafts else 0.0
            ),
            review_required_rate=(
                round(review_drafts / total_drafts, 4) if total_drafts else 0.0
            ),
            total_latency_ms=round(total_latency_ms, 2),
            total_retries=total_retries,
            token_usage_totals=(
                {
                    "prompt_tokens": prompt_tok_sum,
                    "completion_tokens": comp_tok_sum,
                    "total_tokens": prompt_tok_sum + comp_tok_sum,
                }
                if usage_known
                else {"prompt_tokens": "unknown", "completion_tokens": "unknown", "total_tokens": "unknown"}
            ),
            promotion_gate_blocked=len(gate_reasons) > 0,
            promotion_gate_reasons=gate_reasons,
        )
