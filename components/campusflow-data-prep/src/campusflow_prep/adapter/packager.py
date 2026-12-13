"""Deterministic CampusFlow v1.0 ZIP packager and independent contract validator."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from campusflow_prep.models.campusflow import (
    CAMPUSFLOW_FORMAT_VERSION,
    CFAgent,
    CFBuilding,
    CFCalendar,
    CFCatalogManifest,
    CFCourse,
    CFEvent,
    CFGroup,
    CFProvenance,
    CFRoom,
    CFSection,
    CFStudent,
    CFTeacher,
    ExportIssue,
)
from campusflow_prep.security import compute_bytes_sha256

REQUIRED_CONTRACT_FILES = frozenset(
    {
        "catalog_manifest.json",
        "calendar.json",
        "buildings.json",
        "rooms.json",
        "teachers.json",
        "groups.json",
        "students.json",
        "agents.json",
        "courses.json",
        "sections.json",
        "events.json",
    }
)
OPTIONAL_CONTRACT_FILES = frozenset({"existing_schedule.json", "provenance.json"})
ALL_ALLOWED_CONTRACT_FILES = REQUIRED_CONTRACT_FILES | OPTIONAL_CONTRACT_FILES


class PackageValidationReport(BaseModel):
    """Independent G0/G1/G2/G3 validation report for a CampusFlow v1.0 directory or ZIP."""

    model_config = ConfigDict(extra="forbid")

    status: str  # "ACCEPTED" | "REJECTED"
    target: str
    format_version: str | None = None
    dataset_id: str | None = None
    manifest_sha256: str | None = None
    files_verified: list[str] = Field(default_factory=list)
    entity_counts: dict[str, int] = Field(default_factory=dict)
    issues: list[ExportIssue] = Field(default_factory=list)


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj: dict[str, Any] = {}
    for k, v in pairs:
        if k in obj:
            raise ValueError(f"Duplicate JSON key detected: '{k}'")
        obj[k] = v
    return obj


def _parse_strict_json(raw_bytes: bytes, filename: str) -> Any:
    if raw_bytes.startswith(b"\xef\xbb\xbf"):
        raise ValueError(f"{filename} contains disallowed UTF-8 BOM.")
    text = raw_bytes.decode("utf-8")
    return json.loads(
        text,
        object_pairs_hook=_reject_duplicate_keys,
        parse_constant=lambda c: (_ for _ in ()).throw(
            ValueError(f"{filename} contains disallowed JSON constant: {c}")
        ),
    )


def package_dataset_zip(dataset_dir: Path, zip_path: Path) -> tuple[Path, str]:
    """Package a validated CampusFlow v1.0 directory into a flat, deterministic ZIP archive."""
    src = Path(dataset_dir)
    if not (src / "catalog_manifest.json").exists():
        raise FileNotFoundError(f"catalog_manifest.json not found in {src}")

    # Validate before packaging (fail-closed)
    report = validate_campusflow_package(src)
    if report.status != "ACCEPTED":
        raise ValueError(
            f"Refusing to package invalid CampusFlow dataset: {[i.code for i in report.issues]}"
        )

    out_zip = Path(zip_path)
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out_zip, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(src.iterdir()):
            if not file_path.is_file():
                continue
            if file_path.name not in ALL_ALLOWED_CONTRACT_FILES:
                continue
            info = zipfile.ZipInfo(filename=file_path.name, date_time=(2026, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            zf.writestr(info, file_path.read_bytes())

    zip_sha = compute_bytes_sha256(out_zip.read_bytes())
    return out_zip, zip_sha


def validate_campusflow_package(target: Path) -> PackageValidationReport:
    """Independently validate a CampusFlow v1.0 dataset directory or ZIP archive (G0-G3)."""
    p = Path(target)
    issues: list[ExportIssue] = []
    file_bytes: dict[str, bytes] = {}

    if p.is_file() and p.suffix.lower() == ".zip":
        try:
            with zipfile.ZipFile(p, "r") as zf:
                seen_names: set[str] = set()
                for info in zf.infolist():
                    name = info.filename
                    if (
                        name.startswith("/")
                        or ".." in Path(name).parts
                        or "/" in name
                        or "\\" in name
                        or name.lower().endswith(".zip")
                    ):
                        issues.append(
                            ExportIssue(
                                severity="ERROR",
                                code="UNSAFE_ARCHIVE",
                                file=name,
                                pointer="/",
                                message=f"Unsafe or nested archive entry '{name}'.",
                            )
                        )
                        continue
                    if name in seen_names:
                        issues.append(
                            ExportIssue(
                                severity="ERROR",
                                code="UNSAFE_ARCHIVE",
                                file=name,
                                pointer="/",
                                message=f"Duplicate ZIP entry '{name}'.",
                            )
                        )
                        continue
                    seen_names.add(name)
                    if name not in ALL_ALLOWED_CONTRACT_FILES:
                        issues.append(
                            ExportIssue(
                                severity="ERROR",
                                code="UNKNOWN_FILE",
                                file=name,
                                pointer="/",
                                message=f"Unknown file '{name}' is disallowed in campusflowai/1.0.",
                            )
                        )
                        continue
                    file_bytes[name] = zf.read(info)
        except zipfile.BadZipFile as exc:
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="UNSAFE_ARCHIVE",
                    file=p.name,
                    pointer="/",
                    message=f"Corrupt ZIP archive: {exc}",
                )
            )
            return PackageValidationReport(status="REJECTED", target=str(p), issues=issues)
    elif p.is_dir():
        for child in sorted(p.iterdir()):
            if child.is_dir():
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNKNOWN_FILE",
                        file=child.name,
                        pointer="/",
                        message=f"Unexpected subdirectory '{child.name}' in dataset root.",
                    )
                )
                continue
            if child.name not in ALL_ALLOWED_CONTRACT_FILES:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="UNKNOWN_FILE",
                        file=child.name,
                        pointer="/",
                        message=f"Unknown file '{child.name}' is disallowed in campusflowai/1.0.",
                    )
                )
                continue
            file_bytes[child.name] = child.read_bytes()
    else:
        issues.append(
            ExportIssue(
                severity="ERROR",
                code="MISSING_TARGET",
                file=p.name,
                pointer="/",
                message=f"Target '{p}' does not exist.",
            )
        )
        return PackageValidationReport(status="REJECTED", target=str(p), issues=issues)

    # Check all required files present
    for req in sorted(REQUIRED_CONTRACT_FILES):
        if req not in file_bytes:
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="MISSING_REQUIRED_FILE",
                    file=req,
                    pointer="/",
                    message=f"Required file '{req}' is missing.",
                )
            )

    if issues:
        return PackageValidationReport(status="REJECTED", target=str(p), issues=issues)

    # G1: Integrity & strict JSON parsing
    manifest_bytes = file_bytes["catalog_manifest.json"]
    manifest_sha = compute_bytes_sha256(manifest_bytes)
    try:
        manifest_raw = _parse_strict_json(manifest_bytes, "catalog_manifest.json")
        if manifest_raw.get("format_version") != CAMPUSFLOW_FORMAT_VERSION:
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="UNSUPPORTED_VERSION",
                    file="catalog_manifest.json",
                    pointer="/format_version",
                    message=f"Unsupported format_version '{manifest_raw.get('format_version')}'.",
                )
            )
            return PackageValidationReport(status="REJECTED", target=str(p), issues=issues)
        manifest = CFCatalogManifest.model_validate(manifest_raw)
    except Exception as exc:
        issues.append(
            ExportIssue(
                severity="ERROR",
                code="SCHEMA_ERROR",
                file="catalog_manifest.json",
                pointer="/",
                message=str(exc),
            )
        )
        return PackageValidationReport(status="REJECTED", target=str(p), issues=issues)

    # Verify exact file listing and SHA-256 checksums
    expected_non_manifest = {k for k in file_bytes if k != "catalog_manifest.json"}
    listed = {e.file: e.sha256 for e in manifest.files}
    if set(listed.keys()) != expected_non_manifest:
        issues.append(
            ExportIssue(
                severity="ERROR",
                code="MANIFEST_FILE_MISMATCH",
                file="catalog_manifest.json",
                pointer="/files",
                message=(
                    f"Manifest files {sorted(listed.keys())} do not match package files "
                    f"{sorted(expected_non_manifest)}."
                ),
            )
        )

    for fname, expected_hash in listed.items():
        if fname in file_bytes:
            actual_hash = compute_bytes_sha256(file_bytes[fname])
            if actual_hash != expected_hash:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="HASH_MISMATCH",
                        file=fname,
                        pointer="/",
                        message=f"SHA-256 mismatch for {fname}: expected {expected_hash}, got {actual_hash}.",
                    )
                )

    # G2: Strict model parsing for every contract file
    parsed: dict[str, Any] = {}
    for fname, raw_b in file_bytes.items():
        if fname == "catalog_manifest.json":
            continue
        try:
            parsed[fname] = _parse_strict_json(raw_b, fname)
        except Exception as exc:
            issues.append(
                ExportIssue(
                    severity="ERROR",
                    code="SCHEMA_ERROR",
                    file=fname,
                    pointer="/",
                    message=str(exc),
                )
            )

    if issues:
        return PackageValidationReport(
            status="REJECTED",
            target=str(p),
            format_version=manifest.format_version,
            dataset_id=manifest.dataset_id,
            manifest_sha256=manifest_sha,
            issues=issues,
        )

    entity_counts: dict[str, int] = {}
    try:
        cal = CFCalendar.model_validate(parsed["calendar.json"])
        buildings = [CFBuilding.model_validate(x) for x in parsed["buildings.json"]]
        rooms = [CFRoom.model_validate(x) for x in parsed["rooms.json"]]
        teachers = [CFTeacher.model_validate(x) for x in parsed["teachers.json"]]
        groups = [CFGroup.model_validate(x) for x in parsed["groups.json"]]
        students = [CFStudent.model_validate(x) for x in parsed["students.json"]]
        agents = [CFAgent.model_validate(x) for x in parsed["agents.json"]]
        courses = [CFCourse.model_validate(x) for x in parsed["courses.json"]]
        sections = [CFSection.model_validate(x) for x in parsed["sections.json"]]
        events = [CFEvent.model_validate(x) for x in parsed["events.json"]]
        if "provenance.json" in parsed:
            CFProvenance.model_validate(parsed["provenance.json"])

        entity_counts = {
            "days": len(cal.days),
            "periods": len(cal.periods),
            "buildings": len(buildings),
            "rooms": len(rooms),
            "teachers": len(teachers),
            "groups": len(groups),
            "students": len(students),
            "agents": len(agents),
            "courses": len(courses),
            "sections": len(sections),
            "events": len(events),
        }

        # G3: Cross-file referential & teacher-inverse checks
        from campusflow_prep.adapter.campusflow_v1 import CampusFlowAdapter

        adapter = CampusFlowAdapter()
        adapter._validate_cross_file_invariants(
            calendar=cal,
            buildings=buildings,
            rooms=rooms,
            teachers=teachers,
            groups=groups,
            students=students,
            agents=agents,
            courses=courses,
            sections=sections,
            events=events,
            issues=issues,
        )
        # Verify exact inverse teacher.course_ids
        expected_tc: dict[str, set[str]] = {t.teacher_id: set() for t in teachers}
        for c in courses:
            if c.teacher_id in expected_tc:
                expected_tc[c.teacher_id].add(c.course_id)
        for t in teachers:
            if set(t.course_ids) != expected_tc[t.teacher_id]:
                issues.append(
                    ExportIssue(
                        severity="ERROR",
                        code="INCONSISTENT_TEACHER_INVERSE",
                        file="teachers.json",
                        pointer="/",
                        entity_id=t.teacher_id,
                        message=(
                            f"Teacher '{t.teacher_id}' course_ids {sorted(t.course_ids)} does not "
                            f"match inverse courses.teacher_id {sorted(expected_tc[t.teacher_id])}."
                        ),
                    )
                )
    except Exception as exc:
        issues.append(
            ExportIssue(
                severity="ERROR",
                code="SCHEMA_ERROR",
                file="package",
                pointer="/",
                message=str(exc),
            )
        )

    return PackageValidationReport(
        status="ACCEPTED" if not issues else "REJECTED",
        target=str(p),
        format_version=manifest.format_version,
        dataset_id=manifest.dataset_id,
        manifest_sha256=manifest_sha,
        files_verified=sorted(file_bytes.keys()),
        entity_counts=entity_counts,
        issues=issues,
    )
