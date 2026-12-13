"""Private host files and atomic local operation receipts."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat
from tempfile import NamedTemporaryFile

ROLES = ("observer", "operator", "decision_maker")


def private_directory(path):
    path = Path(path)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    s = path.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
        raise PermissionError("Backend state directory must be private and user-owned")
    return path


def private_read(path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        s = os.fstat(stream.fileno())
        if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
            raise PermissionError("Expected private regular file")
        data = stream.read(1024 * 1024 + 1)
        if len(data) > 1024 * 1024:
            raise ValueError("Private configuration exceeds limit")
        return data


def write_once(path, data):
    path = Path(path)
    with NamedTemporaryFile(dir=path.parent, delete=False) as stream:
        staged = Path(stream.name)
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    try:
        try:
            os.link(staged, path)
        except FileExistsError:
            pass
        fsync_directory(path.parent)
    finally:
        staged.unlink()


def fsync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def provision(state):
    state = private_directory(state)
    for role in ROLES:
        write_once(state / f"{role}.token", (secrets.token_urlsafe(32) + "\n").encode())
    write_once(state / "checkpoint.key", secrets.token_bytes(32))
    return state


class Journal:
    def __init__(self, state):
        self.state = private_directory(state)
        lock = self.state / "service.lock"
        write_once(lock, b"")
        self.lease = os.open(lock, os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info=os.fstat(self.lease)
            if not stat.S_ISREG(info.st_mode) or info.st_mode & 0o077 or info.st_uid!=os.getuid():
                raise PermissionError("Unsafe service lease")
            fcntl.flock(self.lease, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.path = self.state / "journal.sqlite3"
            write_once(self.path, b"")
            self._check_file(self.path)
            for suffix in ("-wal","-shm"):
                side=Path(str(self.path)+suffix)
                if side.exists() or side.is_symlink():
                    self._check_file(side)
            with self.db() as db:
                db.executescript("""
                    PRAGMA journal_mode=WAL;
                    CREATE TABLE IF NOT EXISTS imports (id TEXT PRIMARY KEY, body TEXT NOT NULL);
                    CREATE TABLE IF NOT EXISTS provider_evidence (
                        provider TEXT PRIMARY KEY, envelope TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS provider_probes (
                        provider TEXT PRIMARY KEY, model TEXT NOT NULL, actor TEXT NOT NULL,
                        started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, outcome TEXT NOT NULL
                    );
                    CREATE TABLE IF NOT EXISTS simulation_receipts (
                        import_id TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, envelope TEXT NOT NULL
                    );
                    CREATE INDEX IF NOT EXISTS simulation_receipts_fingerprint
                      ON simulation_receipts(fingerprint);
                    CREATE TABLE IF NOT EXISTS runs (
                        id TEXT PRIMARY KEY, captured TEXT NOT NULL, recovery TEXT
                    );
                    CREATE TABLE IF NOT EXISTS jobs (
                        id TEXT PRIMARY KEY, actor TEXT NOT NULL, route TEXT NOT NULL, request_id TEXT NOT NULL,
                        sig TEXT NOT NULL, state TEXT NOT NULL, body TEXT NOT NULL,
                        UNIQUE(actor, route, request_id)
                    );
                """)
        except BaseException:
            self.close()
            raise

    @staticmethod
    def _check_file(path):
        s = path.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_mode & 0o077 or s.st_uid != os.getuid():
            raise PermissionError("Unsafe journal file")

    def close(self):
        os.close(self.lease)

    @contextmanager
    def db(self):
        conn = sqlite3.connect(self.path, timeout=3)
        conn.row_factory = sqlite3.Row
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def insert_run(self, run_id, captured, db=None):
        def insert(connection):
            connection.execute("INSERT OR IGNORE INTO runs VALUES (?, ?, NULL)", (run_id, json.dumps(captured)))
        if db is not None:
            insert(db)
        else:
            with self.db() as conn:
                insert(conn)

    def set_run_recovery(self, run_id, reason):
        with self.db() as db:
            db.execute("UPDATE runs SET recovery=? WHERE id=?", (reason, run_id))

    def run(self, run_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
        return dict(row) | {"captured": json.loads(row["captured"])} if row else None

    def run_ids(self,limit=200):
        query="SELECT id FROM runs ORDER BY rowid DESC"
        with self.db() as db:
            return [r["id"] for r in db.execute(query if limit is None else query+" LIMIT ?",() if limit is None else (limit,))]

    def job(self, job_id):
        with self.db() as db:
            row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
        return row

    def prior(self, actor, route, request_id):
        with self.db() as db:
            return db.execute("SELECT * FROM jobs WHERE actor=? AND route=? AND request_id=?",
                              (actor, route, request_id)).fetchone()

    def create_job(self, job_id, actor, route, request_id, sig, body):
        with self.db() as db:
            db.execute("INSERT INTO jobs VALUES (?,?,?,?,?,'ACCEPTED',?)",
                       (job_id, actor, route, request_id, sig, json.dumps(body)))

    def settle(self, job_id, state, body, *, child=None):
        with self.db() as db:
            if child:
                self.insert_run(*child, db=db)
            db.execute("UPDATE jobs SET state=?,body=? WHERE id=?", (state, json.dumps(body), job_id))

    def unfinished(self):
        with self.db() as db:
            return list(db.execute("SELECT * FROM jobs WHERE state IN ('ACCEPTED','RUNNING','PENDING')"))

    def put_import(self, import_id, body):
        with self.db() as db:
            db.execute("INSERT INTO imports VALUES (?,?)", (import_id, json.dumps(body)))

    def get_import(self, import_id):
        with self.db() as db:
            row = db.execute("SELECT body FROM imports WHERE id=?", (import_id,)).fetchone()
        return json.loads(row["body"]) if row else None

    def latest_candidate(self, dataset_id):
        with self.db() as db:
            row = db.execute("""SELECT id FROM imports
                WHERE json_extract(body, '$.candidate.dataset_id')=? ORDER BY rowid DESC LIMIT 1""",
                (dataset_id,)).fetchone()
        return row["id"] if row else None

    def simulation_receipt(self, *, fingerprint=None, import_id=None):
        with self.db() as db:
            if import_id is not None:
                row = db.execute("SELECT envelope FROM simulation_receipts WHERE import_id=?",
                                 (import_id,)).fetchone()
            else:
                row = db.execute("""SELECT envelope FROM simulation_receipts
                    WHERE fingerprint=? ORDER BY rowid DESC LIMIT 1""", (fingerprint,)).fetchone()
        return json.loads(row["envelope"]) if row else None

    def save_simulation_receipt(self, claims, envelope, *, revoke=False):
        packed = json.dumps(envelope)
        with self.db() as db:
            if revoke:
                db.execute("UPDATE simulation_receipts SET envelope=? WHERE import_id=? AND fingerprint=?",
                           (packed, claims["import_id"], claims["candidate"]["fingerprint"]))
            else:
                db.execute("INSERT INTO simulation_receipts VALUES (?,?,?)",
                           (claims["import_id"], claims["candidate"]["fingerprint"], packed))

    def provider_evidence(self, provider):
        with self.db() as db:
            row = db.execute("SELECT envelope FROM provider_evidence WHERE provider=?", (provider,)).fetchone()
        return json.loads(row["envelope"]) if row else None

    def put_provider_evidence(self, provider, value):
        with self.db() as db:
            if value is None:
                db.execute("DELETE FROM provider_evidence WHERE provider=?", (provider,))
            else:
                db.execute("INSERT OR REPLACE INTO provider_evidence VALUES (?,?)", (provider, json.dumps(value)))

    def provider_attempt(self, provider):
        with self.db() as db:
            return db.execute("SELECT 1 FROM provider_probes WHERE provider=?", (provider,)).fetchone() is not None

    def reserve_provider_attempt(self, provider, model, actor):
        with self.db() as db:
            changed = db.execute("""INSERT OR IGNORE INTO provider_probes(provider, model, actor, outcome)
                SELECT ?, ?, ?, 'RESERVED' WHERE (SELECT COUNT(*) FROM provider_probes)<4""", (provider, model, actor))
            return changed.rowcount == 1

    def finish_provider_attempt(self, provider, outcome):
        with self.db() as db:
            db.execute("UPDATE provider_probes SET outcome=? WHERE provider=?", (outcome, provider))
