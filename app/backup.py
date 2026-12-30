"""Local SQLite snapshots. Restore data in one transaction, never replace the live file."""
import hashlib
import json
import re
import secrets
import sqlite3
import threading
from contextlib import closing
from functools import wraps
from datetime import datetime, timezone

from .engine import EngineError
from .storage import now

NAME = re.compile(r"(manual|rollback)-\d{8}T\d{12}Z-[0-9a-f]{64}\.db")
TABLES = ("trajectories", "definitions", "sources", "actions", "observations", "evaluations",
          "lessons", "lesson_decisions", "assessments", "state_assessments", "runs", "model_calls",
          "artifacts", "events", "execution_policies", "plan_history", "evidence_reviews", "tool_receipts",
          "search_calls", "model_dispatches", "schedule_checks", "carried_calls", "usage_reports", "evidence_conflicts", "resolutions")


def digest(path):
    checksum = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            checksum.update(chunk)
    return checksum.hexdigest()


def inspect(conn):
    if conn.execute("PRAGMA user_version").fetchone()[0] != 4:
        raise EngineError("Choose a backup created with database schema 4.")
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")}
    if tables != set(TABLES) or conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok" or conn.execute("PRAGMA foreign_key_check").fetchone():
        raise EngineError("The backup failed integrity checks.")
    if conn.execute("SELECT 1 FROM runs WHERE status='running'").fetchone():
        raise EngineError("Wait for running work to finish before using backups.")
    owner = conn.execute("SELECT id,activity,definition FROM trajectories WHERE status='COMMITTED'").fetchone()
    return {"count": conn.execute("SELECT count(*) FROM trajectories").fetchone()[0],
            "owner": owner[0] if owner else None, "activity": owner[1] if owner else None,
            "title": json.loads(owner[2])["title"] if owner else None}


def revision(conn):
    fingerprint = hashlib.sha256()
    for table in TABLES:
        for row in conn.execute(f"SELECT * FROM {table} ORDER BY rowid"):
            fingerprint.update(repr((table, tuple(row))).encode())
    return fingerprint.digest()


def safe_operation(method):
    @wraps(method)
    def guarded(*args, **kwargs):
        try:
            return method(*args, **kwargs)
        except (sqlite3.Error, OSError, ValueError, KeyError, TypeError) as exc:
            raise EngineError("Backup operation failed. Check file integrity, permissions and disk space. "
                              "The previous workspace is preserved.") from exc
    return guarded


class Backups:
    def __init__(self, store):
        self.store = store
        self.folder = store.directory / "backups"
        self.lock = threading.Lock()
        self.pending = None

    @safe_operation
    def list(self):
        if not self.folder.exists():
            return []
        return sorted([{"name":p.name, "bytes":p.stat().st_size, "kind":p.name.split("-")[0],
                        "date":datetime.strptime(p.name.split("-")[1], "%Y%m%dT%H%M%S%fZ").replace(
                            tzinfo=timezone.utc).isoformat()}
                       for p in self.folder.glob("*.db") if NAME.fullmatch(p.name) and not p.is_symlink()],
                      key=lambda b:b["date"], reverse=True)

    def _copy(self, kind):
        self.folder.mkdir(exist_ok=True)
        tag = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        temp = self.folder / (secrets.token_hex(16) + ".tmp")
        try:
            with self.store.connection() as source, closing(sqlite3.connect(temp)) as target:
                source.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
                inspect(target)
            name = f"{kind}-{tag}-{digest(temp)}.db"
            temp.rename(self.folder / name)
            return name
        finally:
            temp.unlink(missing_ok=True)

    @safe_operation
    def create(self):
        with self.lock:
            return self._copy("manual")

    def _open(self, name):
        if not NAME.fullmatch(name):
            raise EngineError("Select a backup from this workspace.", 422)
        path = self.folder / name
        if not path.is_file() or path.is_symlink() or path.resolve().parent != self.folder.resolve():
            raise EngineError("Backup unavailable.", 404)
        if digest(path) != name[-67:-3]:
            raise EngineError("Backup checksum mismatch. No changes were made.")
        conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro&immutable=1", uri=True)
        conn.execute("PRAGMA trusted_schema=OFF")
        return closing(conn)

    @safe_operation
    def preview(self, name):
        with self.lock, self._open(name) as source, self.store.connection() as live:
            live.execute("BEGIN")
            incoming, current = inspect(source), inspect(live)
            token = secrets.token_hex(20)
            self.pending = (token, name, revision(live))
            return {"preview":token, "incoming":incoming, "current":current}

    @safe_operation
    def restore(self, token):
        with self.lock:
            pending, self.pending = self.pending, None
            if not pending or not secrets.compare_digest(token, pending[0]):
                raise EngineError("Preview the backup again before restoring.")
            with self._open(pending[1]) as source, self.store.connection(write=True) as live:
                incoming, current = inspect(source), inspect(live)
                if pending[2] != revision(live):
                    raise EngineError("The workspace changed since preview. Check the backup again.")
                if current["owner"] and (current["activity"] != "paused" or current["owner"] != incoming["owner"]):
                    raise EngineError("Pause the same commitment first. Complete or cancel a different commitment before replacing it.")
                rollback = self._copy("rollback")
                self._replace(live, source)
                restored = inspect(live)
                if restored["owner"] != incoming["owner"] or restored["count"] != incoming["count"]:
                    raise EngineError("Restored workspace failed verification.")
            return {"rollback":rollback, "restored":restored}

    def _replace(self, live, source):
        # Hold a write reservation throughout. Preserve local request identities
        # across restores so reverting a workspace cannot reset a daily cap.
        live.execute("CREATE TEMP TABLE prior AS SELECT * FROM carried_calls")
        live.execute("""INSERT INTO prior SELECT id,'search',substr(created_at,1,10),action_id
                        FROM search_calls""")
        live.execute("""INSERT INTO prior SELECT m.id,'model',substr(m.created_at,1,10),d.action_id
                        FROM model_calls m LEFT JOIN model_dispatches d ON m.id=d.call_id""")
        live.execute("PRAGMA defer_foreign_keys=ON")
        triggers = live.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger'").fetchall()
        for name, _ in triggers:
            live.execute('DROP TRIGGER "' + name.replace('"','""') + '"')
        for table in reversed(TABLES):
            live.execute(f"DELETE FROM {table}")
        for table in TABLES:
            cols = [r[1] for r in live.execute(f"PRAGMA table_info({table})")]
            if cols != [r[1] for r in source.execute(f"PRAGMA table_info({table})")]:
                raise EngineError("The backup schema differs from this installation.")
            marks = ",".join("?" for _ in cols)
            live.executemany(f"INSERT INTO {table} VALUES({marks})", source.execute(f"SELECT * FROM {table} ORDER BY rowid"))
        live.execute("INSERT OR IGNORE INTO carried_calls SELECT * FROM prior")
        for _, sql in triggers:
            live.execute(sql)
        live.execute("""UPDATE trajectories SET activity='paused',generation=generation+1,updated_at=?
                        WHERE status='COMMITTED'""", (now(),))
        for row in live.execute("SELECT id FROM trajectories WHERE status='COMMITTED'"):
            # A snapshot can predate a paid dispatch. Keep it out of the automatic
            # queue even after restoring the same snapshot multiple times.
            held = live.execute("""UPDATE actions SET status='failed'
                                   WHERE trajectory_id=? AND status='queued'
                                   AND id IN (SELECT action_id FROM carried_calls WHERE action_id IS NOT NULL)""",
                                (row[0],)).rowcount
            message = "Backup restored. Review permissions and queued work before resuming."
            if held:
                message += f" Previously requested actions held for manual review: {held}."
            self.store.event(live, row[0], "restored", message)
