"""Bounded bundle inventory and explicit MENDELU v0.3 migration."""
from collections import Counter, defaultdict
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from time import monotonic
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile

from campusflow.phase6_4.domain import FORMAT
from campusflow.phase6_4.importer import REQUIRED, decode, read_bounded, validate
from campusflow.phase6_4.solver import Domains

MANIFEST = "catalog_manifest.json"
CORE = set(REQUIRED) - {MANIFEST, "groups.json"}
LEGACY = CORE | {"provenance.json", "reference_schedule.json"}
PATH = re.compile(r"[A-Za-z0-9._-]+(?:/[A-Za-z0-9._-]+)*")
LAYOUT = re.compile(r"(?:[A-Za-z0-9._-]+/)?scenarios/[A-Za-z0-9._-]+/[A-Za-z0-9._-]+/campusflow/")
WITNESS = {"reference_schedule.json", "reference_solution.json"}
CAPS = {"zip_bytes": 64_000_000, "expanded_bytes": 96_000_000, "entry_bytes": 16_000_000,
        "entries": 500, "compression_ratio": 200, "seconds": 20}


def digest(raw):
    return sha256(raw).hexdigest()


def encode(value):
    return (json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


class IntakeError(ValueError):
    def __init__(self, code, file=None, pointer=""):
        self.code, self.file, self.pointer = code, file, pointer
        super().__init__(code)


class Bundle:
    def __init__(self, path):
        self.deadline = monotonic() + CAPS["seconds"]
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > CAPS["zip_bytes"]:
                raise IntakeError("ARCHIVE_SIZE_OR_TYPE")
            raw = read_bounded(stream, CAPS["zip_bytes"], self.deadline)
            after = os.fstat(stream.fileno())
            if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (after.st_size, after.st_mtime_ns, after.st_ctime_ns):
                raise IntakeError("SOURCE_CHANGED")
        self.raw = raw
        self.sha256 = digest(raw)
        self.archive = ZipFile(BytesIO(raw))
        entries = self.archive.infolist()
        if not 0 < len(entries) <= CAPS["entries"] or sum(e.file_size for e in entries) > CAPS["expanded_bytes"]:
            raise IntakeError("EXPANDED_BUDGET")
        self.entries = {}
        seen = set()
        for entry in entries:
            name = entry.filename.rstrip("/") if entry.is_dir() else entry.filename
            parts = name.split("/")
            mode = stat.S_IFMT(entry.external_attr >> 16)
            if (not PATH.fullmatch(name) or set(parts) & {".", ".."} or entry.orig_filename != entry.filename
                    or name.lower() in seen or entry.flag_bits & 1
                    or (entry.is_dir() and entry.filename != name + "/")
                    or mode not in (0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG)
                    or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                    or entry.file_size > CAPS["entry_bytes"]
                    or entry.file_size > CAPS["compression_ratio"] * max(1, entry.compress_size)
                    or Path(name).suffix.lower() in {".zip", ".tar", ".gz", ".7z", ".rar"}):
                raise IntakeError("UNSAFE_ARCHIVE_MEMBER")
            seen.add(name.lower())
            if not entry.is_dir():
                self.entries[name] = entry
        for name in self.entries:
            if any(parent.as_posix() in self.entries for parent in Path(name).parents):
                raise IntakeError("AMBIGUOUS_FILE_PARENT")
        self.inventory = [{"path_sha256": digest(name.encode()), "role": Path(name).name if Path(name).name in
                           LEGACY | WITNESS | {MANIFEST, "canonical_crosswalk.json", "generation_manifest.json", "assumptions.json",
                                               "existing_schedule.json", "groups.json"} else "auxiliary",
                           "bytes": e.file_size, "compressed_bytes": e.compress_size}
                          for name, e in sorted(self.entries.items())]

    def read(self, name):
        if name not in self.entries:
            raise IntakeError("MISSING_SOURCE_FILE", Path(name).name)
        entry = self.entries[name]
        with self.archive.open(entry) as stream:
            raw = read_bounded(stream, entry.file_size, self.deadline)
        if len(raw) != entry.file_size:
            raise IntakeError("SIZE_MISMATCH", Path(name).name)
        return raw

    def roots(self):
        roots = [n.removesuffix(MANIFEST) for n in self.entries if Path(n).name == MANIFEST]
        if roots == [""]:
            return [""]
        if not roots or any(not LAYOUT.fullmatch(r) for r in roots):
            raise IntakeError("AMBIGUOUS_CATALOG_LAYOUT")
        if len({r.split("scenarios/", 1)[0] for r in roots}) != 1:
            raise IntakeError("AMBIGUOUS_BUNDLE_ROOT")
        return sorted(roots)


def target_files(core, crosswalk, dataset_id, academic_period):
    """Pure versioned migration. All input lines except explicit additions retain their values."""
    source = {k: decode(k, v) for k, v in core.items()}
    buildings = {r["building_id"] for r in source["buildings.json"]}
    sections = {r["section_id"] for r in source["sections.json"]}
    cities = {}
    for key, expected in (("building_cities", buildings), ("section_cities", sections)):
        mapping = crosswalk.get(key)
        if (not isinstance(mapping, dict) or set(mapping) != expected
                or any(not isinstance(value, str) or not value.strip() for value in mapping.values())):
            raise IntakeError("MISSING_OR_AMBIGUOUS_CITY", "canonical_crosswalk.json", "/" + key)
        cities[key] = mapping
    group_rows = {}
    for agent in source["agents.json"]:
        group = agent["group_id"]
        if group in group_rows:
            raise IntakeError("AMBIGUOUS_GROUP_OWNER", "agents.json", "/group_id")
        group_rows[group] = {"group_id": group, "name": agent["theme"]}
    components = {}
    for parent, metadata in crosswalk.get("courses", {}).items():
        for component in metadata["components"]:
            cid = component["id"]
            if cid in components:
                raise IntakeError("AMBIGUOUS_COMPONENT", "canonical_crosswalk.json", "/courses")
            components[cid] = (parent, component["activity"])
    courses = []
    for row in source["courses.json"]:
        extra = {}
        if row["course_id"] in components:
            parent, activity = components[row["course_id"]]
            extra = {"parent_course_id": parent, "activity_type": activity}
        courses.append(row | extra)
    by_course = {r["course_id"]: r for r in courses}
    room_pool = defaultdict(list)
    for r in source["rooms.json"]:
        city = cities["building_cities"][r["building_id"]]
        room_pool[city, r["room_type"]].append(r["room_id"])
    migrated_sections = []
    for row in source["sections.json"]:
        city = cities["section_cities"][row["section_id"]]
        kind = by_course[row["course_id"]]["room_type"]
        migrated_sections.append(row | {"allowed_room_ids": sorted(room_pool[city, kind])})
    files = core | {"courses.json": encode(courses), "sections.json": encode(migrated_sections),
                    "groups.json": encode([group_rows[k] for k in sorted(group_rows)])}
    files[MANIFEST] = encode({"format_version": FORMAT, "dataset_id": dataset_id, "revision": 1,
        "data_kind": "hybrid", "name": "MENDELU v0.3 migrated catalog", "academic_period": academic_period,
        "files": [{"file": name, "sha256": digest(payload)} for name, payload in sorted(files.items())]})
    return files, source


def migration(bundle, root):
    attached = {n.removeprefix(root) for n in bundle.entries if n.startswith(root)}
    if attached != LEGACY | {MANIFEST}:
        raise IntakeError("LEGACY_FILE_INVENTORY", MANIFEST)
    raw = bundle.read(root + MANIFEST)
    legacy_manifest = decode(MANIFEST, raw)
    if set(legacy_manifest) != {"version", "files"} or legacy_manifest["version"] != "campus-v2.0":
        raise IntakeError("LEGACY_VERSION", MANIFEST)
    rows = legacy_manifest["files"]
    if (not isinstance(rows, list) or len(rows) != len(LEGACY)
            or any(not isinstance(row, dict) or set(row) != {"file", "sha256"} for row in rows)
            or {row["file"] for row in rows} != LEGACY):
        raise IntakeError("LEGACY_MANIFEST_INVENTORY", MANIFEST)
    files = {}
    for item in rows:
        name = item["file"]
        payload = bundle.read(root + name)
        if digest(payload) != item["sha256"]:
            raise IntakeError("LEGACY_HASH_MISMATCH", name)
        if name in CORE:
            files[name] = payload
    prefix = root.removesuffix("campusflow/")
    gen = decode("generation_manifest.json", bundle.read(prefix + "generation_manifest.json"))
    if gen.get("version") != "0.3-hybrid" or gen.get("campusflow_contract") != "campus-v2.0" or gen.get("rule_version") != "1.0":
        raise IntakeError("UNSUPPORTED_GENERATOR_SEMANTICS", "generation_manifest.json")
    year, season = gen.get("academic_year_label"), gen.get("season")
    if not isinstance(year, str) or not isinstance(season, str) or not year or not season:
        raise IntakeError("UNDECLARED_ACADEMIC_PERIOD", "generation_manifest.json")
    raw_crosswalk = bundle.read(prefix + "canonical_crosswalk.json")
    crosswalk = decode("canonical_crosswalk.json", raw_crosswalk)
    target, source = target_files(files, crosswalk, "MENDELU-v03:" + digest(raw)[:24], year + " " + season)
    proof = {"legacy_manifest_sha256": digest(raw), "crosswalk_sha256": digest(raw_crosswalk),
             "generation_manifest_sha256": digest(bundle.read(prefix + "generation_manifest.json")),
             "retained_raw_sha256": {name: digest(raw) for name, raw in files.items() if target[name] == raw},
             "normalized_manifest_sha256": digest(target[MANIFEST]), "witness_in_target": False}
    return target, source, crosswalk, proof, gen


def parity(problem, source, crosswalk):
    """Generate source admissible placements from roster and city facts independently."""
    section = {r["section_id"]: r for r in source["sections.json"]}
    course = {r["course_id"]: r for r in source["courses.json"]}
    teachers = {r["teacher_id"]: r for r in source["teachers.json"]}
    roster = defaultdict(list)
    for student in source["students.json"]:
        for sid in student["enrolled_section_ids"]:
            roster[sid].append(student)
    slots = {(d, p["period"]) for d in source["calendar.json"]["days"] for p in source["calendar.json"]["periods"]}
    domains = Domains(problem)
    ref = {}
    rooms = source["rooms.json"]
    def blocked(rows):
        return {(s["day"], s["period"]) for r in rows for s in r["unavailable_slots"]}
    for event in source["events.json"]:
        e, s = event["event_id"], event["section_id"]
        c = course[section[s]["course_id"]]
        n = len(roster[s])
        unavailable = blocked([teachers[c["teacher_id"]], *roster[s]])
        expected = set()
        for room in rooms:
            if room["room_type"] != c["room_type"] or room["capacity"] < n:
                continue
            if crosswalk["building_cities"][room["building_id"]] != crosswalk["section_cities"][s]:
                continue
            eq = room["equipment"]
            k = c["room_type"]
            if ((k == "COMPUTER" and eq["pc_count"] < n) or (k == "CHEMISTRY" and eq["chemistry_count"] < n)
                    or (k == "ELECTRO" and (eq["electro_count"] < n or not eq["isolated_circuit"]))):
                continue
            expected.update((room["room_id"], d, p) for d, p in slots - unavailable - blocked([room]))
        actual = {(a.room_id, a.day, a.period) for a in domains.get(e)}
        if actual != expected:
            raise IntakeError("DOMAIN_PARITY_MISMATCH", "events.json", "/event_id")
        ref[e] = sorted(expected)
    # Symmetric metric matrices make pairwise travel implied by consecutive travel via the triangle inequality.
    travel = problem.travel
    metric = all(travel[a][c] <= travel[a][b] + travel[b][c] for a in travel for b in travel for c in travel)
    if not metric:
        raise IntakeError("LEGACY_PAIRWISE_TRAVEL_NOT_EQUIVALENT", "buildings.json", "/travel_minutes")
    return {"events_compared": len(ref), "all_domains_equal": True, "domain_sha256": digest(encode(ref)),
            "legacy_pairwise_equivalent_to_public_consecutive": metric}
