"""CampusFlow v1.0 dataset adapter and fail-closed contract validator.

Implements docs/reference/CampusFlowAI_DATASET_FORMAT_v1.0.md (campusflowai/1.0).
Never invents missing teachers, rooms, students, groups, agents, or constraints.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from campusflow_prep.models.campusflow import (
    CAMPUSFLOW_FORMAT_VERSION,
    CFActivityType,
    CFAgent,
    CFAgentMembership,
    CFBuilding,
    CFCalendar,
    CFCatalogManifest,
    CFCourse,
    CFEvent,
    CFGroup,
    CFManifestFileEntry,
    CFProvenance,
    CFProvenanceAssumption,
    CFProvenanceSource,
    CFRoom,
    CFRoomType,
    CFSection,
    CFStudent,
    CFTeacher,
    ComponentSchedulingBinding,
    ExportIssue,
    ExportReport,
    ExternalSchedulingContext,
)
from campusflow_prep.models.course_draft import (
    CourseDraft,
    DurationUnit,
    FieldClassification,
    ReviewStatus,
    TeachingComponentDraft,
    ValidationStatus,
)
from campusflow_prep.security import compute_bytes_sha256

_ID_SANITIZE_RE = re.compile(r"[^A-Za-z0-9._:-]+")


def _make_cf_id(raw: str) -> str:
    cleaned = _ID_SANITIZE_RE.sub("_", raw).strip("._:-")
    if not cleaned or not cleaned[0].isalnum():
        cleaned = f"ID_{cleaned}"
    return cleaned[:128]


def _compact_json_bytes(obj: Any) -> bytes:
    """Compact UTF-8 JSON without BOM and with trailing LF (per v1.0 §3.1 & §12)."""
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    return text.encode("utf-8")


def _resolve_blocks_per_section(
    comp: TeachingComponentDraft,
    binding: ComponentSchedulingBinding,
    context: ExternalSchedulingContext,
) -> tuple[int | None, str | None]:
    """Deterministically resolve blocks_per_section without undocumented unit conversion."""
    if binding.explicit_blocks_per_section is not None:
        return binding.explicit_blocks_per_section, "explicit_binding"

    freq = comp.frequency
    dur = comp.duration
    if freq.classification in (FieldClassification.MISSING, FieldClassification.AMBIGUOUS):
        return None, None
    if freq.value is None or freq.unit != "per_week":
        return None, None
    if not isinstance(freq.value, int) or isinstance(freq.value, bool) or freq.value < 1:
        return None, None

    cal_block_min = context.calendar.block_duration_minutes

    if dur.classification in (FieldClassification.MISSING, FieldClassification.AMBIGUOUS):
        return None, None
    if dur.unit == DurationUnit.CAMPUSFLOW_BLOCKS.value and dur.value == 1:
        return freq.value, "direct_campusflow_blocks"
    if dur.unit == DurationUnit.MINUTES.value and dur.value == cal_block_min:
        return freq.value, f"exact_calendar_block_match_{cal_block_min}m"
    if (
        dur.unit == DurationUnit.ACADEMIC_HOURS.value
        and context.allow_academic_hour_conversion_minutes is not None
        and isinstance(dur.value, (int, float))
    ):
        total_min = dur.value * context.allow_academic_hour_conversion_minutes
        if total_min == cal_block_min:
            return freq.value, (
                f"documented_academic_hour_conversion_{context.allow_academic_hour_conversion_minutes}m"
            )
    return None, None


class CampusFlowAdapter:
    """Exports validated CourseDrafts + ExternalSchedulingContext to campusflowai/1.0.

    Strictly fail-closed: rejects incomplete drafts, missing context, or invariant violations
    without writing a partial or misleading export directory.
    """

    def export(
        self,
        drafts: list[CourseDraft],
        context: ExternalSchedulingContext | None,
        output_dir: Path,
        *,
        dry_run: bool = False,
    ) -> ExportReport:
        """Assemble, validate, and (unless dry_run or rejected) write a campusflowai/1.0 package."""
        issues: list[ExportIssue] = []

        if context is None:
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="MISSING_EXTERNAL_CONTEXT",
                    file="external_context",
                    pointer="/",
                    message=(
                        "ExternalSchedulingContext is required for campusflowai/1.0 export. "
                        "Teachers, rooms, calendar, groups, students, and agents are never invented."
                    ),
                )
            )
            return ExportReport(status="REJECTED", issues=issues)

        if not drafts:
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="NO_DRAFTS",
                    file="courses.json",
                    pointer="/",
                    message="At least one validated CourseDraft is required for export.",
                )
            )
            return ExportReport(status="REJECTED", issues=issues)

        # Index approved/valid drafts by (course_code, activity_type)
        comp_index: dict[tuple[str, str], tuple[CourseDraft, TeachingComponentDraft]] = {}
        for d in drafts:
            if d.review_status == ReviewStatus.REJECTED:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="REJECTED_DRAFT",
                        file="courses.json",
                        pointer="/",
                        entity_id=d.draft_id,
                        message=f"Draft '{d.draft_id}' has review_status=rejected.",
                    )
                )
                continue
            if d.validation_status == ValidationStatus.INVALID:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="INVALID_DRAFT",
                        file="courses.json",
                        pointer="/",
                        entity_id=d.draft_id,
                        message=f"Draft '{d.draft_id}' failed deterministic validation.",
                    )
                )
                continue
            code = d.course_code.value
            if not isinstance(code, str) or not code.strip():
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="MISSING_COURSE_CODE",
                        file="courses.json",
                        pointer="/course_code",
                        entity_id=d.draft_id,
                        message=f"Draft '{d.draft_id}' is missing course_code.",
                    )
                )
                continue
            for comp in d.components:
                act = comp.activity_type.value
                if not isinstance(act, str) or act == "unknown":
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="MISSING_ACTIVITY_TYPE",
                            file="courses.json",
                            pointer="/activity_type",
                            entity_id=d.draft_id,
                            message=f"Component '{comp.component_id}' in '{d.draft_id}' has unresolved activity_type.",
                        )
                    )
                    continue
                key = (code.strip(), act)
                if key in comp_index:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="DUPLICATE_COMPONENT_KEY",
                            file="courses.json",
                            pointer="/",
                            entity_id=f"{code}:{act}",
                            message=f"Duplicate course component '{code}:{act}' across drafts.",
                        )
                    )
                else:
                    comp_index[key] = (d, comp)

        # Validate static context referential integrity
        buildings_by_id = {b.building_id: b for b in context.buildings}
        rooms_by_id = {r.room_id: r for r in context.rooms}
        groups_by_id = {g.group_id: g for g in context.groups}
        teachers_by_id = {t.teacher_id: t for t in context.teachers}
        agents_by_id = {a.agent_id: a for a in context.agents}

        self._validate_context_basics(
            context,
            buildings_by_id=buildings_by_id,
            rooms_by_id=rooms_by_id,
            groups_by_id=groups_by_id,
            agents_by_id=agents_by_id,
            issues=issues,
        )

        # Build courses, sections, events deterministically from drafts + explicit bindings
        cf_courses: list[CFCourse] = []
        cf_sections: list[CFSection] = []
        cf_events: list[CFEvent] = []
        provenance_sources: list[CFProvenanceSource] = []
        provenance_assumptions: list[CFProvenanceAssumption] = []
        seen_source_ids: set[str] = set()

        # Track memberships & teacher inverse map
        teacher_course_map: dict[str, list[str]] = {t.teacher_id: [] for t in context.teachers}
        agent_by_group: dict[str, CFAgent] = {a.group_id: a for a in context.agents}
        agent_memberships_map: dict[str, dict[str, Any]] = {
            a.agent_id: {m.course_id: m.priority for m in a.memberships} for a in context.agents
        }

        for b_idx, binding in enumerate(context.component_bindings):
            key = (binding.course_code.strip(), binding.activity_type.value)
            if key not in comp_index:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNMATCHED_BINDING",
                        file="courses.json",
                        pointer=f"/{b_idx}",
                        entity_id=f"{binding.course_code}:{binding.activity_type.value}",
                        message=(
                            f"External binding '{binding.course_code}:{binding.activity_type.value}' "
                            "does not match any valid CourseDraft component."
                        ),
                    )
                )
                continue

            draft, comp = comp_index[key]
            src_id = _make_cf_id(f"SRC:{draft.source_document_id}")
            if src_id not in seen_source_ids:
                seen_source_ids.add(src_id)
                provenance_sources.append(
                    CFProvenanceSource(
                        source_id=src_id,
                        description=f"Extracted from {draft.source_filename} (sha256:{draft.source_sha256[:12]})",
                        kind=context.data_kind,
                    )
                )

            course_id = binding.course_id or _make_cf_id(
                f"C:{binding.course_code}:{binding.activity_type.value.upper()}"
            )
            parent_id = _make_cf_id(f"P:{binding.course_code}")

            if not isinstance(draft.course_name.value, str) or not draft.course_name.value.strip():
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="MISSING_COURSE_NAME",
                        file="courses.json",
                        pointer=f"/{b_idx}/name",
                        entity_id=course_id,
                        message=f"Course '{binding.course_code}' is missing course_name.",
                    )
                )
                continue

            raw_room_type = comp.room_type.value
            if raw_room_type not in {e.value for e in CFRoomType}:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNRESOLVED_ROOM_TYPE",
                        file="courses.json",
                        pointer=f"/{b_idx}/room_type",
                        entity_id=course_id,
                        message=f"Component '{course_id}' has unresolved room_type='{raw_room_type}'.",
                    )
                )
                continue
            cf_room_type = CFRoomType(raw_room_type)

            blocks, blocks_method = _resolve_blocks_per_section(comp, binding, context)
            if blocks is None:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNRESOLVED_BLOCKS_PER_SECTION",
                        file="courses.json",
                        pointer=f"/{b_idx}/blocks_per_section",
                        entity_id=course_id,
                        message=(
                            f"Cannot determine blocks_per_section for '{course_id}' without undocumented "
                            "unit conversion or explicit_blocks_per_section binding."
                        ),
                    )
                )
                continue

            if binding.explicit_distinct_days is not None:
                distinct_days = binding.explicit_distinct_days
            elif isinstance(comp.distinct_days.value, bool):
                distinct_days = comp.distinct_days.value
            else:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNRESOLVED_DISTINCT_DAYS",
                        file="courses.json",
                        pointer=f"/{b_idx}/distinct_days",
                        entity_id=course_id,
                        message=(
                            f"Component '{course_id}' has missing/ambiguous distinct_days and no "
                            "explicit_distinct_days in scheduling context."
                        ),
                    )
                )
                continue

            if binding.owner_agent_id not in agents_by_id:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNKNOWN_REFERENCE",
                        file="courses.json",
                        pointer=f"/{b_idx}/owner_agent_id",
                        entity_id=course_id,
                        message=f"Unknown owner_agent_id '{binding.owner_agent_id}'.",
                    )
                )
                continue

            if binding.teacher_id not in teachers_by_id:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNKNOWN_REFERENCE",
                        file="courses.json",
                        pointer=f"/{b_idx}/teacher_id",
                        entity_id=course_id,
                        message=f"Unknown teacher_id '{binding.teacher_id}'.",
                    )
                )
                continue

            # Validate allowed_room_ids exist and match exact room_type
            for r_idx, rid in enumerate(binding.allowed_room_ids):
                room = rooms_by_id.get(rid)
                if room is None:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="UNKNOWN_ROOM_ID",
                            file="sections.json",
                            pointer=f"/{b_idx}/allowed_room_ids/{r_idx}",
                            entity_id=course_id,
                            message=f"Room ID '{rid}' does not exist in rooms.json.",
                        )
                    )
                elif room.room_type != cf_room_type:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="ROOM_TYPE_MISMATCH",
                            file="sections.json",
                            pointer=f"/{b_idx}/allowed_room_ids/{r_idx}",
                            entity_id=course_id,
                            message=(
                                f"Allowed room '{rid}' has room_type={room.room_type.value}, "
                                f"expected {cf_room_type.value}."
                            ),
                        )
                    )

            cf_course = CFCourse(
                course_id=course_id,
                name=f"{draft.course_name.value.strip()} ({binding.activity_type.value})",
                owner_agent_id=binding.owner_agent_id,
                teacher_id=binding.teacher_id,
                room_type=cf_room_type,
                blocks_per_section=blocks,
                distinct_days=distinct_days,
                parent_course_id=parent_id,
                activity_type=CFActivityType(binding.activity_type.value),
            )
            cf_courses.append(cf_course)
            teacher_course_map[binding.teacher_id].append(course_id)

            provenance_assumptions.append(
                CFProvenanceAssumption(
                    file="courses.json",
                    pointer=f"/{len(cf_courses) - 1}/blocks_per_section",
                    classification="observed" if blocks_method == "direct_campusflow_blocks" else "derived",
                    method=blocks_method or "derived",
                    source_ids=[src_id],
                )
            )

            # Register explicit group priorities into corresponding agent memberships
            for gid, prio in binding.group_priorities.items():
                if gid not in agent_by_group:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="UNKNOWN_REFERENCE",
                            file="agents.json",
                            pointer="/",
                            entity_id=gid,
                            message=f"Group '{gid}' in group_priorities has no representing agent.",
                        )
                    )
                    continue
                ag = agent_by_group[gid]
                agent_memberships_map[ag.agent_id][course_id] = prio

            if binding.section_room_ids is not None and (len(binding.section_room_ids) != len(binding.section_groups)
                    or any(not ids or not set(ids).issubset(binding.allowed_room_ids) for ids in binding.section_room_ids)):
                issues.append(ExportIssue(severity="ERROR", code="INVALID_SECTION_ROOMS", file="sections.json",
                                          pointer=f"/{b_idx}/allowed_room_ids", message="Invalid per-section room domain"))
                continue
            # Create concrete sections and exact events 1..blocks_per_section
            for s_idx, grp_ids in enumerate(binding.section_groups, start=1):
                section_id = _make_cf_id(f"S:{binding.course_code}:{binding.activity_type.value.upper()}:{s_idx}")
                cf_sections.append(
                    CFSection(
                        section_id=section_id,
                        course_id=course_id,
                        group_ids=list(grp_ids),
                        allowed_room_ids=list(binding.section_room_ids[s_idx - 1] if binding.section_room_ids is not None
                                              else binding.allowed_room_ids),
                    )
                )
                for ordinal in range(1, blocks + 1):
                    event_id = _make_cf_id(f"E:{section_id}:{ordinal}")
                    cf_events.append(
                        CFEvent(
                            event_id=event_id,
                            section_id=section_id,
                            ordinal=ordinal,
                        )
                    )

        # Build updated teachers (exact inverse course_ids) and agents (memberships)
        cf_teachers = [
            CFTeacher(
                teacher_id=t.teacher_id,
                course_ids=sorted(set(teacher_course_map[t.teacher_id])),
                unavailable_slots=t.unavailable_slots,
                preferred_periods=t.preferred_periods,
            )
            for t in context.teachers
        ]
        cf_agents = [
            CFAgent(
                agent_id=a.agent_id,
                group_id=a.group_id,
                home_building_id=a.home_building_id,
                theme=a.theme,
                memberships=[
                    CFAgentMembership(course_id=cid, priority=prio)
                    for cid, prio in sorted(agent_memberships_map[a.agent_id].items())
                ],
            )
            for a in context.agents
        ]

        # Run full cross-file G3/G4 invariant checks
        self._validate_cross_file_invariants(
            calendar=context.calendar,
            buildings=context.buildings,
            rooms=context.rooms,
            teachers=cf_teachers,
            groups=context.groups,
            students=context.students,
            agents=cf_agents,
            courses=cf_courses,
            sections=cf_sections,
            events=cf_events,
            issues=issues,
        )

        if any(i.severity == "ERROR" for i in issues):
            return ExportReport(status="REJECTED", issues=issues)

        # Serialize all contract files as compact UTF-8 JSON + LF and compute exact SHA-256 hashes
        file_payloads: dict[str, bytes] = {
            "calendar.json": _compact_json_bytes(context.calendar.model_dump(mode="json")),
            "buildings.json": _compact_json_bytes(
                [b.model_dump(mode="json") for b in context.buildings]
            ),
            "rooms.json": _compact_json_bytes(
                [r.model_dump(mode="json") for r in context.rooms]
            ),
            "teachers.json": _compact_json_bytes(
                [t.model_dump(mode="json") for t in cf_teachers]
            ),
            "groups.json": _compact_json_bytes(
                [g.model_dump(mode="json") for g in context.groups]
            ),
            "students.json": _compact_json_bytes(
                [s.model_dump(mode="json") for s in context.students]
            ),
            "agents.json": _compact_json_bytes(
                [a.model_dump(mode="json") for a in cf_agents]
            ),
            "courses.json": _compact_json_bytes([c.to_contract_dict() for c in cf_courses]),
            "sections.json": _compact_json_bytes(
                [s.model_dump(mode="json") for s in cf_sections]
            ),
            "events.json": _compact_json_bytes(
                [e.model_dump(mode="json") for e in cf_events]
            ),
        }

        if context.include_provenance:
            prov = CFProvenance(
                sources=provenance_sources,
                assumptions=provenance_assumptions,
            )
            file_payloads["provenance.json"] = _compact_json_bytes(prov.model_dump(mode="json"))

        manifest_entries = [
            CFManifestFileEntry(file=fname, sha256=compute_bytes_sha256(file_payloads[fname]))
            for fname in sorted(file_payloads)
        ]
        manifest = CFCatalogManifest(
            format_version=CAMPUSFLOW_FORMAT_VERSION,
            dataset_id=context.dataset_id,
            revision=context.revision,
            name=context.name,
            academic_period=context.academic_period,
            data_kind=context.data_kind,
            files=manifest_entries,
        )
        manifest_bytes = _compact_json_bytes(manifest.model_dump(mode="json"))
        manifest_sha = compute_bytes_sha256(manifest_bytes)

        written_names = sorted(list(file_payloads.keys()) + ["catalog_manifest.json"])

        if not dry_run:
            output_dir.mkdir(parents=True, exist_ok=True)
            for fname, raw_bytes in file_payloads.items():
                (output_dir / fname).write_bytes(raw_bytes)
            (output_dir / "catalog_manifest.json").write_bytes(manifest_bytes)

        return ExportReport(
            status="ACCEPTED",
            output_dir=None if dry_run else str(output_dir),
            manifest_sha256=manifest_sha,
            files_written=[] if dry_run else written_names,
            issues=issues,
        )

    def _validate_context_basics(
        self,
        context: ExternalSchedulingContext,
        *,
        buildings_by_id: dict[str, CFBuilding],
        rooms_by_id: dict[str, CFRoom],
        groups_by_id: dict[str, CFGroup],
        agents_by_id: dict[str, CFAgent],
        issues: list[ExportIssue],
    ) -> None:
        all_b_ids = set(buildings_by_id.keys())
        if len(all_b_ids) != len(context.buildings):
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="buildings.json",
                    pointer="/",
                    message="Duplicate building_id detected.",
                )
            )
        for idx, b in enumerate(context.buildings):
            if set(b.travel_minutes.keys()) != all_b_ids:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="INVALID_TRAVEL_MATRIX",
                        file="buildings.json",
                        pointer=f"/{idx}/travel_minutes",
                        entity_id=b.building_id,
                        message="travel_minutes must contain exactly every building_id in buildings.json.",
                    )
                )
            elif b.travel_minutes.get(b.building_id) != 0:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="INVALID_TRAVEL_MATRIX",
                        file="buildings.json",
                        pointer=f"/{idx}/travel_minutes/{b.building_id}",
                        entity_id=b.building_id,
                        message="Self travel_minutes diagonal must be 0.",
                    )
                )

        if len(rooms_by_id) != len(context.rooms):
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="rooms.json",
                    pointer="/",
                    message="Duplicate room_id detected.",
                )
            )
        for idx, r in enumerate(context.rooms):
            if r.building_id not in buildings_by_id:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNKNOWN_REFERENCE",
                        file="rooms.json",
                        pointer=f"/{idx}/building_id",
                        entity_id=r.room_id,
                        message=f"Room '{r.room_id}' references unknown building '{r.building_id}'.",
                    )
                )

        if len(groups_by_id) != len(context.groups):
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="groups.json",
                    pointer="/",
                    message="Duplicate group_id detected.",
                )
            )
        if len(agents_by_id) != len(context.agents):
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="DUPLICATE_ID",
                    file="agents.json",
                    pointer="/",
                    message="Duplicate agent_id detected.",
                )
            )

        represented_groups = [a.group_id for a in context.agents]
        if len(set(represented_groups)) != len(represented_groups) or set(represented_groups) != set(
            groups_by_id.keys()
        ):
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="INCONSISTENT_GROUP_AGENT_MAP",
                    file="agents.json",
                    pointer="/",
                    message="CampusFlow v1.0 requires a strict 1:1 mapping between groups and agents.",
                )
            )

    def _validate_cross_file_invariants(
        self,
        *,
        calendar: CFCalendar,
        buildings: list[CFBuilding],
        rooms: list[CFRoom],
        teachers: list[CFTeacher],
        groups: list[CFGroup],
        students: list[CFStudent],
        agents: list[CFAgent],
        courses: list[CFCourse],
        sections: list[CFSection],
        events: list[CFEvent],
        issues: list[ExportIssue],
    ) -> None:
        valid_days = set(calendar.days)
        valid_periods = {p.period for p in calendar.periods}
        building_ids = {b.building_id for b in buildings}
        group_ids = {g.group_id for g in groups}
        course_by_id = {c.course_id: c for c in courses}
        section_by_id = {s.section_id: s for s in sections}
        agent_by_id = {a.agent_id: a for a in agents}
        agent_by_group = {a.group_id: a for a in agents}

        if not courses or not sections or not events:
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="EMPTY_CORE_COLLECTION",
                    file="courses.json",
                    pointer="/",
                    message="courses, sections, and events must all be non-empty.",
                )
            )
            return

        # Validate slot references across rooms, teachers, students
        def check_slots(file: str, entity_id: str, slots: list[Any], idx: int) -> None:
            for s_i, sl in enumerate(slots):
                if sl.day not in valid_days or sl.period not in valid_periods:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="INVALID_SLOT",
                            file=file,
                            pointer=f"/{idx}/unavailable_slots/{s_i}",
                            entity_id=entity_id,
                            message=f"Slot ({sl.day}, {sl.period}) is not in calendar.",
                        )
                    )

        for idx, r in enumerate(rooms):
            check_slots("rooms.json", r.room_id, r.unavailable_slots, idx)
        for idx, t in enumerate(teachers):
            check_slots("teachers.json", t.teacher_id, t.unavailable_slots, idx)
            for p_i, p in enumerate(t.preferred_periods):
                if p not in valid_periods:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="INVALID_SLOT",
                            file="teachers.json",
                            pointer=f"/{idx}/preferred_periods/{p_i}",
                            entity_id=t.teacher_id,
                            message=f"Preferred period {p} is not in calendar.",
                        )
                    )

        for idx, a in enumerate(agents):
            if a.home_building_id not in building_ids:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNKNOWN_REFERENCE",
                        file="agents.json",
                        pointer=f"/{idx}/home_building_id",
                        entity_id=a.agent_id,
                        message=f"Unknown home_building_id '{a.home_building_id}'.",
                    )
                )

        # Owner agent must have owned course in memberships
        for idx, c in enumerate(courses):
            owner = agent_by_id.get(c.owner_agent_id)
            if owner is None or not any(m.course_id == c.course_id for m in owner.memberships):
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="OWNER_MISSING_MEMBERSHIP",
                        file="courses.json",
                        pointer=f"/{idx}/owner_agent_id",
                        entity_id=c.course_id,
                        message=f"Owner agent '{c.owner_agent_id}' must include '{c.course_id}' in memberships.",
                    )
                )

        # Students: valid group, valid sections, at most 1 section per course component
        students_per_group: dict[str, int] = {gid: 0 for gid in group_ids}
        section_attendee_groups: dict[str, set[str]] = {s.section_id: set() for s in sections}
        section_attendee_counts: dict[str, int] = {s.section_id: 0 for s in sections}

        for idx, st in enumerate(students):
            check_slots("students.json", st.student_id, st.unavailable_slots, idx)
            if st.group_id not in group_ids:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNKNOWN_REFERENCE",
                        file="students.json",
                        pointer=f"/{idx}/group_id",
                        entity_id=st.student_id,
                        message=f"Student '{st.student_id}' references unknown group '{st.group_id}'.",
                    )
                )
                continue
            students_per_group[st.group_id] += 1

            seen_courses: set[str] = set()
            for e_i, sid in enumerate(st.enrolled_section_ids):
                sec = section_by_id.get(sid)
                if sec is None:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="UNKNOWN_REFERENCE",
                            file="students.json",
                            pointer=f"/{idx}/enrolled_section_ids/{e_i}",
                            entity_id=st.student_id,
                            message=f"Student '{st.student_id}' enrolled in unknown section '{sid}'.",
                        )
                    )
                    continue
                if sec.course_id in seen_courses:
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="INCONSISTENT_ENROLMENT",
                            file="students.json",
                            pointer=f"/{idx}/enrolled_section_ids/{e_i}",
                            entity_id=st.student_id,
                            message=f"Student '{st.student_id}' enrolled in multiple sections of course '{sec.course_id}'.",
                        )
                    )
                seen_courses.add(sec.course_id)
                section_attendee_groups[sid].add(st.group_id)
                section_attendee_counts[sid] += 1

        for gid, cnt in students_per_group.items():
            if cnt < 1:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="EMPTY_GROUP",
                        file="groups.json",
                        pointer="/",
                        entity_id=gid,
                        message=f"Group '{gid}' has zero students (v1.0 requires >= 1 student per group).",
                    )
                )

        # Sections: >=1 student, group_ids == attendee groups, all groups have agent membership
        for idx, sec in enumerate(sections):
            if section_attendee_counts[sec.section_id] < 1:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="INCONSISTENT_ENROLMENT",
                        file="sections.json",
                        pointer=f"/{idx}",
                        entity_id=sec.section_id,
                        message=f"Section '{sec.section_id}' has zero enrolled students.",
                    )
                )
            elif set(sec.group_ids) != section_attendee_groups[sec.section_id]:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="INCONSISTENT_ENROLMENT",
                        file="sections.json",
                        pointer=f"/{idx}/group_ids",
                        entity_id=sec.section_id,
                        message=(
                            f"Section '{sec.section_id}' group_ids {sorted(sec.group_ids)} does not match "
                            f"enrolled student groups {sorted(section_attendee_groups[sec.section_id])}."
                        ),
                    )
                )
            for gid in sec.group_ids:
                ag = agent_by_group.get(gid)
                if ag is None or not any(m.course_id == sec.course_id for m in ag.memberships):
                    issues.append(
                        ExportIssue(
                            severity="ERROR",
                            code="MISSING_GROUP_MEMBERSHIP",
                            file="sections.json",
                            pointer=f"/{idx}/group_ids",
                            entity_id=sec.section_id,
                            message=f"Group '{gid}' represented in section '{sec.section_id}' lacks agent membership for '{sec.course_id}'.",
                        )
                    )

        # Events: exact ordinals 1..blocks_per_section per section
        events_by_sec: dict[str, list[int]] = {s.section_id: [] for s in sections}
        for ev in events:
            if ev.section_id in events_by_sec:
                events_by_sec[ev.section_id].append(ev.ordinal)
        for sec in sections:
            course = course_by_id.get(sec.course_id)
            if course is None:
                continue
            expected = list(range(1, course.blocks_per_section + 1))
            if sorted(events_by_sec[sec.section_id]) != expected:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="INVALID_EVENT_COUNT",
                        file="events.json",
                        pointer="/",
                        entity_id=sec.section_id,
                        message=f"Section '{sec.section_id}' expected event ordinals {expected}, got {sorted(events_by_sec[sec.section_id])}.",
                    )
                )
