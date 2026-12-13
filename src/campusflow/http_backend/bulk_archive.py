"""Bounded ZIP inventory shared by local syllabus uploads and import diagnostics."""
from hashlib import sha256
from pathlib import Path
import re
import stat
import unicodedata
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile

MAX_ARCHIVE = 16 * 1024 * 1024
MAX_PDF = 25 * 1024 * 1024
MAX_EXPANDED = 160 * 1024 * 1024
MAX_DOCUMENTS = 256
TABLES = (
    "dataset_meta.json", "academic_calendar.json", "buildings.csv", "building_travel.csv", "rooms.csv",
    "teachers.csv", "groups.csv", "agents.csv", "students.csv", "study_plans.csv", "sections.csv",
    "planning_ownership.csv",
)


class BulkArchiveError(ValueError):
    pass


def inventory(z, *, tables=False):
    entries = z.infolist()
    if not entries or len(entries) > 2 * MAX_DOCUMENTS:
        raise BulkArchiveError("ARCHIVE_ENTRY_LIMIT")
    paths = {}
    files = []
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
            if tables or entry.file_size:
                raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
            continue
        if tables and name not in TABLES or not tables and not name.lower().endswith(".pdf"):
            raise BulkArchiveError("UNEXPECTED_ARCHIVE_ENTRY")
        limit = 8 * 1024 * 1024 if tables else MAX_PDF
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
                with (root / entry.filename).open("xb") as output:
                    read_entry(z, entry, output)
    except (BadZipFile, RuntimeError, EOFError, NotImplementedError) as error:
        raise BulkArchiveError("INVALID_ARCHIVE") from error
    return [name for name in TABLES if not (root / name).is_file()]


def pdf_only_zip(path):
    try:
        with ZipFile(path) as z:
            return bool(inventory(z))
    except (BulkArchiveError, BadZipFile, OSError):
        return False
