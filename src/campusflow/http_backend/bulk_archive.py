"""Bounded ZIP inventory shared by local syllabus uploads and import diagnostics."""
import csv
from hashlib import sha256
import json
from pathlib import Path
import re
import stat
import unicodedata
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

MAX_ARCHIVE = 16 * 1024 * 1024
MAX_PDF = 25 * 1024 * 1024
MAX_TABLE_FILE = 8 * 1024 * 1024
MAX_EXPANDED = 160 * 1024 * 1024
MAX_DOCUMENTS = 256
TABLES = (
    "dataset_meta.json", "academic_calendar.json", "buildings.csv", "building_travel.csv", "rooms.csv",
    "teachers.csv", "groups.csv", "agents.csv", "students.csv", "study_plans.csv", "sections.csv",
    "planning_ownership.csv",
)
TABLE_SET = frozenset(TABLES)
REQUIRED_CSV_COLUMNS = {
    "buildings.csv": ("building_id", "dominant_type"),
    "building_travel.csv": ("from_building_id", "to_building_id", "travel_minutes"),
    "rooms.csv": ("room_id", "building_id", "room_type", "capacity"),
    "teachers.csv": ("teacher_id",),
    "groups.csv": ("group_id", "name"),
    "agents.csv": ("agent_id", "group_id", "home_building_id", "theme"),
    "students.csv": ("student_id", "group_id", "enrolled_section_ids"),
    "study_plans.csv": ("course_code", "activity_type", "group_id", "priority"),
    "sections.csv": ("course_code", "activity_type", "section_index", "group_ids", "allowed_room_ids"),
    "planning_ownership.csv": ("course_code", "activity_type", "owner_agent_id", "teacher_id"),
}
OPTIONAL_CSV_COLUMNS = {
    "rooms.csv": ("pc_count", "chemistry_count", "electro_count", "isolated_circuit", "board", "unavailable_slots"),
    "teachers.csv": ("unavailable_slots", "preferred_periods"),
    "students.csv": ("unavailable_slots",),
    "planning_ownership.csv": ("course_id", "explicit_blocks_per_section", "explicit_distinct_days"),
}
ROOM_TYPES = frozenset({"BASIC", "COMPUTER", "CHEMISTRY", "ELECTRO"})
BOARDS = frozenset({"NONE", "WHITEBOARD", "SMART"})
PRIORITIES = frozenset({"P", "PV", "V"})
ACTIVITIES = frozenset({"lecture", "exercise", "seminar", "laboratory", "other"})
DATA_KINDS = frozenset({"real", "hybrid", "synthetic"})


class BulkArchiveError(ValueError):
    pass


def _table_entry_name(parts, enclosing):
    if len(parts) == 1 and parts[0] in TABLE_SET:
        return None, parts[0]
    if len(parts) == 2 and parts[1] in TABLE_SET:
        if enclosing is not None and enclosing != parts[0]:
            raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
        return parts[0], parts[1]
    raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")


def inventory(z, *, tables=False):
    entries = z.infolist()
    if not entries or len(entries) > 2 * MAX_DOCUMENTS:
        raise BulkArchiveError("ARCHIVE_ENTRY_LIMIT")
    paths = {}
    files = []
    dir_prefixes = set()
    file_prefixes = set()
    seen_table_names = set()
    enclosing = None
    total = 0
    for entry in entries:
        name = entry.orig_filename.rstrip("/")
        parts = name.split("/")
        if (chr(92) in name or ":" in name or len(name.encode()) > 512
                or any(not part or part in {".", ".."} or part.endswith((".", " ")) for part in parts)
                or any(unicodedata.category(char).startswith("C") for char in name)
                or name != entry.filename.rstrip("/")):
            raise BulkArchiveError("UNSAFE_ARCHIVE_PATH")
        key = unicodedata.normalize("NFC", name).casefold()
        if key in paths:
            raise BulkArchiveError("ARCHIVE_PATH_COLLISION")
        paths[key] = entry.is_dir()
        mode = stat.S_IFMT(entry.external_attr >> 16)
        if (mode not in {0, stat.S_IFDIR if entry.is_dir() else stat.S_IFREG}
                or entry.flag_bits & 1 or entry.compress_type not in {ZIP_STORED, ZIP_DEFLATED}):
            raise BulkArchiveError("UNSUPPORTED_ARCHIVE_ENTRY")
        if entry.is_dir():
            if entry.file_size:
                raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
            if tables:
                if len(parts) != 1:
                    raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
                dir_prefixes.add(parts[0])
            continue
        if tables:
            prefix, target = _table_entry_name(parts, enclosing)
            if prefix is not None:
                enclosing = prefix
            file_prefixes.add(prefix)
            if target in seen_table_names:
                raise BulkArchiveError("ARCHIVE_PATH_COLLISION")
            seen_table_names.add(target)
        elif not name.lower().endswith(".pdf"):
            raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
        limit = MAX_TABLE_FILE if tables else MAX_PDF
        if entry.file_size > limit or entry.file_size > max(1024 * 1024, 200 * entry.compress_size):
            raise BulkArchiveError("ARCHIVE_EXPANSION_LIMIT")
        total += entry.file_size
        if total > MAX_EXPANDED or len(files) == MAX_DOCUMENTS:
            raise BulkArchiveError("ARCHIVE_EXPANSION_LIMIT")
        files.append(entry)
    for name in paths:
        segments = name.split("/")
        if any(paths.get("/".join(segments[:i])) is False for i in range(1, len(segments))):
            raise BulkArchiveError("ARCHIVE_PATH_COLLISION")
    if not files:
        raise BulkArchiveError("ARCHIVE_NO_FILES")
    if tables:
        if len(file_prefixes) != 1:
            raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
        only_prefix = next(iter(file_prefixes))
        if only_prefix is None and dir_prefixes:
            raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
        if only_prefix is not None and dir_prefixes - {only_prefix}:
            raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
    return files


def read_entry(z, entry, output):
    digest = sha256()
    size = 0
    with z.open(entry) as stream:
        magic = stream.read(5)
        chunk = magic
        while chunk:
            size += len(chunk)
            if size > entry.file_size:
                raise BulkArchiveError("ARCHIVE_EXPANSION_LIMIT")
            output.write(chunk)
            digest.update(chunk)
            chunk = stream.read(64 * 1024)
    if size != entry.file_size:
        raise BulkArchiveError("INVALID_ARCHIVE")
    return magic, digest.hexdigest()


def extract_pdfs(path, root):
    known = {}
    docs = []
    try:
        with ZipFile(path) as z:
            for index, entry in enumerate(inventory(z), 1):
                name = unicodedata.normalize("NFC", Path(entry.filename).name)
                # Opaque directories and a safe display basename keep nested ZIP paths off disk.
                slug = re.sub(r"[^\w.()-]", "_", name[:-4])[:100].strip("._") or "syllabus"
                directory = root / str(index)
                directory.mkdir(mode=0o700)
                with (directory / (slug + ".pdf")).open("xb") as output:
                    magic, digest = read_entry(z, entry, output)
                duplicate = known.get(digest)
                if magic != b"%PDF-":
                    state = "INVALID_PDF"
                elif duplicate is not None:
                    state = "DUPLICATE"
                else:
                    known[digest] = index
                    state = "PENDING"
                docs.append({"number": index, "name": name, "filename": slug + ".pdf",
                             "sha256": digest, "bytes": entry.file_size, "state": state, "duplicate_of": duplicate})
    except (BadZipFile, RuntimeError, EOFError, NotImplementedError) as error:
        raise BulkArchiveError("INVALID_ARCHIVE") from error
    return docs


def extract_tables(path, root):
    try:
        with ZipFile(path) as z:
            for entry in inventory(z, tables=True):
                target_name = Path(entry.filename).name
                with (root / target_name).open("xb") as output:
                    read_entry(z, entry, output)
    except (BadZipFile, RuntimeError, EOFError, NotImplementedError) as error:
        raise BulkArchiveError("INVALID_ARCHIVE") from error
    return [name for name in TABLES if not (root / name).is_file()]


def _check_slots(raw, *, file, row, field, issues):
    for token in (item.strip() for item in raw.split(";") if item.strip()):
        if ":" not in token:
            issues.append({"code": "INVALID_SLOT", "file": file, "row": row, "field": field})
            return
        d_str, p_str = token.split(":", 1)
        try:
            day, period = int(d_str.strip()), int(p_str.strip())
            if not (0 <= day <= 6 and period >= 0):
                raise ValueError
        except ValueError:
            issues.append({"code": "INVALID_SLOT", "file": file, "row": row, "field": field})
            return


def _check_int(raw, *, file, row, field, issues, minimum=0, optional=False):
    text = raw.strip()
    if not text:
        if not optional:
            issues.append({"code": "INVALID_VALUE", "file": file, "row": row, "field": field})
        return
    try:
        val = int(text)
        if val < minimum:
            raise ValueError
    except ValueError:
        issues.append({"code": "INVALID_VALUE", "file": file, "row": row, "field": field})


def _check_bool(raw, *, file, row, field, issues, optional=False):
    text = raw.strip().lower()
    if not text:
        if not optional:
            issues.append({"code": "INVALID_VALUE", "file": file, "row": row, "field": field})
        return
    if text not in {"true", "false", "1", "0", "yes", "no"}:
        issues.append({"code": "INVALID_VALUE", "file": file, "row": row, "field": field})


def inspect_table_file(name, path):
    """Validate one allowlisted supplementary file and return (metadata, issues)."""
    raw = path.read_bytes()
    digest = sha256(raw).hexdigest()
    meta = {"name": name, "bytes": len(raw), "sha256": digest, "rows": None, "columns": [], "optional_missing": []}
    issues = []
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return meta, [{"code": "INVALID_ENCODING", "file": name}]
    if name.endswith(".json"):
        try:
            data = json.loads(text)
        except ValueError:
            return meta, [{"code": "INVALID_JSON", "file": name}]
        if not isinstance(data, dict):
            return meta, [{"code": "INVALID_JSON", "file": name}]
        if name == "dataset_meta.json":
            for key in ("dataset_id", "name", "academic_period"):
                if not isinstance(data.get(key), str) or not data[key].strip():
                    issues.append({"code": "MISSING_REQUIRED_FIELD", "file": name, "field": key})
            kind = data.get("data_kind", "synthetic")
            if kind not in DATA_KINDS:
                issues.append({"code": "INVALID_ENUM", "file": name, "field": "data_kind"})
            if "revision" in data and (type(data["revision"]) is not int or data["revision"] < 1):
                issues.append({"code": "INVALID_VALUE", "file": name, "field": "revision"})
            meta["rows"] = 1
            meta["columns"] = sorted(data.keys())
        elif name == "academic_calendar.json":
            days = data.get("days")
            periods = data.get("periods")
            if not isinstance(days, list) or not days or any(type(d) is not int or not 0 <= d <= 6 for d in days):
                issues.append({"code": "INVALID_CALENDAR", "file": name, "field": "days"})
            if not isinstance(periods, list) or not periods:
                issues.append({"code": "INVALID_CALENDAR", "file": name, "field": "periods"})
            else:
                for idx, item in enumerate(periods, start=1):
                    if (not isinstance(item, dict)
                            or type(item.get("period")) is not int or item["period"] < 0
                            or type(item.get("start_minute")) is not int
                            or type(item.get("end_minute")) is not int
                            or item["end_minute"] <= item["start_minute"]):
                        issues.append({"code": "INVALID_CALENDAR", "file": name, "row": idx, "field": "periods"})
                        break
            meta["rows"] = len(periods) if isinstance(periods, list) else 0
            meta["columns"] = ["days", "periods"]
        return meta, issues

    try:
        rows_iter = csv.reader(text.splitlines())
        header = next(rows_iter, None)
    except csv.Error:
        return meta, [{"code": "INVALID_CSV", "file": name}]
    if not header:
        return meta, [{"code": "EMPTY_CSV", "file": name}]
    columns = [col.strip() for col in header]
    meta["columns"] = columns
    col_set = set(columns)
    for req in REQUIRED_CSV_COLUMNS[name]:
        if req not in col_set:
            issues.append({"code": "MISSING_REQUIRED_COLUMN", "file": name, "row": 1, "field": req})
    meta["optional_missing"] = [col for col in OPTIONAL_CSV_COLUMNS.get(name, ()) if col not in col_set]
    if issues:
        return meta, issues

    row_count = 0
    for row_num, raw_row in enumerate(rows_iter, start=2):
        if not any(cell.strip() for cell in raw_row):
            continue
        row_count += 1
        if len(raw_row) < len(columns):
            raw_row = [*raw_row, *([""] * (len(columns) - len(raw_row)))]
        row = {columns[i]: raw_row[i].strip() for i in range(len(columns))}
        if name == "buildings.csv":
            if not row.get("building_id"):
                issues.append({"code": "MISSING_ID", "file": name, "row": row_num, "field": "building_id"})
            if row.get("dominant_type") not in ROOM_TYPES:
                issues.append({"code": "INVALID_ENUM", "file": name, "row": row_num, "field": "dominant_type"})
        elif name == "building_travel.csv":
            for field in ("from_building_id", "to_building_id"):
                if not row.get(field):
                    issues.append({"code": "MISSING_ID", "file": name, "row": row_num, "field": field})
            _check_int(row.get("travel_minutes", ""), file=name, row=row_num, field="travel_minutes", issues=issues, minimum=0)
        elif name == "rooms.csv":
            for field in ("room_id", "building_id"):
                if not row.get(field):
                    issues.append({"code": "MISSING_ID", "file": name, "row": row_num, "field": field})
            if row.get("room_type") not in ROOM_TYPES:
                issues.append({"code": "INVALID_ENUM", "file": name, "row": row_num, "field": "room_type"})
            _check_int(row.get("capacity", ""), file=name, row=row_num, field="capacity", issues=issues, minimum=1)
            for eq in ("pc_count", "chemistry_count", "electro_count"):
                if eq in row:
                    _check_int(row[eq], file=name, row=row_num, field=eq, issues=issues, minimum=0, optional=True)
            if "isolated_circuit" in row:
                _check_bool(row["isolated_circuit"], file=name, row=row_num, field="isolated_circuit", issues=issues, optional=True)
            if row.get("board") and row["board"] not in BOARDS:
                issues.append({"code": "INVALID_ENUM", "file": name, "row": row_num, "field": "board"})
            if row.get("unavailable_slots"):
                _check_slots(row["unavailable_slots"], file=name, row=row_num, field="unavailable_slots", issues=issues)
        elif name == "teachers.csv":
            if not row.get("teacher_id"):
                issues.append({"code": "MISSING_ID", "file": name, "row": row_num, "field": "teacher_id"})
            if row.get("unavailable_slots"):
                _check_slots(row["unavailable_slots"], file=name, row=row_num, field="unavailable_slots", issues=issues)
            if row.get("preferred_periods"):
                for tok in (item.strip() for item in row["preferred_periods"].split(";") if item.strip()):
                    _check_int(tok, file=name, row=row_num, field="preferred_periods", issues=issues, minimum=0)
        elif name == "groups.csv":
            if not row.get("group_id"):
                issues.append({"code": "MISSING_ID", "file": name, "row": row_num, "field": "group_id"})
            if not row.get("name"):
                issues.append({"code": "MISSING_REQUIRED_FIELD", "file": name, "row": row_num, "field": "name"})
        elif name == "agents.csv":
            for field in ("agent_id", "group_id", "home_building_id", "theme"):
                if not row.get(field):
                    issues.append({"code": "MISSING_REQUIRED_FIELD", "file": name, "row": row_num, "field": field})
        elif name == "students.csv":
            for field in ("student_id", "group_id", "enrolled_section_ids"):
                if not row.get(field):
                    issues.append({"code": "MISSING_REQUIRED_FIELD", "file": name, "row": row_num, "field": field})
            if row.get("unavailable_slots"):
                _check_slots(row["unavailable_slots"], file=name, row=row_num, field="unavailable_slots", issues=issues)
        elif name == "study_plans.csv":
            for field in ("course_code", "group_id"):
                if not row.get(field):
                    issues.append({"code": "MISSING_REQUIRED_FIELD", "file": name, "row": row_num, "field": field})
            if row.get("activity_type") not in ACTIVITIES:
                issues.append({"code": "INVALID_ENUM", "file": name, "row": row_num, "field": "activity_type"})
            if row.get("priority") not in PRIORITIES:
                issues.append({"code": "INVALID_ENUM", "file": name, "row": row_num, "field": "priority"})
        elif name == "sections.csv":
            for field in ("course_code", "group_ids", "allowed_room_ids"):
                if not row.get(field):
                    issues.append({"code": "MISSING_REQUIRED_FIELD", "file": name, "row": row_num, "field": field})
            if row.get("activity_type") not in ACTIVITIES:
                issues.append({"code": "INVALID_ENUM", "file": name, "row": row_num, "field": "activity_type"})
            _check_int(row.get("section_index", ""), file=name, row=row_num, field="section_index", issues=issues, minimum=1)
        elif name == "planning_ownership.csv":
            for field in ("course_code", "owner_agent_id", "teacher_id"):
                if not row.get(field):
                    issues.append({"code": "MISSING_REQUIRED_FIELD", "file": name, "row": row_num, "field": field})
            if row.get("activity_type") not in ACTIVITIES:
                issues.append({"code": "INVALID_ENUM", "file": name, "row": row_num, "field": "activity_type"})
            if "explicit_blocks_per_section" in row:
                _check_int(row["explicit_blocks_per_section"], file=name, row=row_num, field="explicit_blocks_per_section",
                           issues=issues, minimum=1, optional=True)
            if "explicit_distinct_days" in row:
                _check_bool(row["explicit_distinct_days"], file=name, row=row_num, field="explicit_distinct_days",
                            issues=issues, optional=True)
        if len(issues) >= 50:
            break
    meta["rows"] = row_count
    return meta, issues[:50]


def inspect_table_directory(directory):
    """Inspect all allowlisted tables present in directory, returning (entries, issues)."""
    entries = []
    issues = []
    for name in TABLES:
        path = directory / name
        if path.is_file() and not path.is_symlink():
            meta, file_issues = inspect_table_file(name, path)
            entries.append(meta)
            issues.extend(file_issues)
    return entries, issues[:50]


def pdf_only_zip(path):
    try:
        with ZipFile(path) as z:
            return bool(inventory(z))
    except (BulkArchiveError, BadZipFile, OSError):
        return False


def supplementary_only_zip(path):
    try:
        with ZipFile(path) as z:
            return bool(inventory(z, tables=True))
    except (BulkArchiveError, BadZipFile, OSError):
        return False
