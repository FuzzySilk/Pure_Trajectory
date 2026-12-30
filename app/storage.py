"""SQLite is the canonical state, including evidence, model calls, and evaluations."""
import json
import sqlite3
import uuid
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
from pathlib import Path

from .models import ExecutionPolicy


def now():
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def uid(prefix):
    return prefix + "_" + uuid.uuid4().hex[:20]


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


SCHEMA = """
CREATE TABLE IF NOT EXISTS trajectories (
 id TEXT PRIMARY KEY, original_request TEXT NOT NULL, definition TEXT NOT NULL,
 version INTEGER NOT NULL DEFAULT 1, generation INTEGER NOT NULL DEFAULT 1,
 status TEXT NOT NULL CHECK(status IN ('DRAFT','COMMITTED','COMPLETED','CANCELLED')),
 activity TEXT NOT NULL, strategy TEXT NOT NULL DEFAULT '',
 schedule_minutes INTEGER NOT NULL DEFAULT 0, next_review TEXT,
 created_at TEXT NOT NULL, updated_at TEXT NOT NULL, closed_at TEXT, closing_note TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_commitment ON trajectories(status) WHERE status='COMMITTED';
CREATE TABLE IF NOT EXISTS definitions (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 version INTEGER NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE(trajectory_id,version)
);
CREATE TABLE IF NOT EXISTS sources (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 name TEXT NOT NULL, content TEXT NOT NULL, sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE(trajectory_id,sha256), UNIQUE(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS actions (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 version INTEGER NOT NULL, generation INTEGER NOT NULL, spec TEXT NOT NULL,
 status TEXT NOT NULL, created_at TEXT NOT NULL, executed_at TEXT, due_at TEXT,
 UNIQUE(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS observations (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 action_id TEXT, source_id TEXT, detail TEXT NOT NULL, metric TEXT, value REAL,
 origin TEXT NOT NULL, created_at TEXT NOT NULL,
 UNIQUE(trajectory_id,id),
 FOREIGN KEY(trajectory_id,action_id) REFERENCES actions(trajectory_id,id),
 FOREIGN KEY(trajectory_id,source_id) REFERENCES sources(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS evaluations (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 action_id TEXT, verdict TEXT NOT NULL, body TEXT NOT NULL, origin TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(trajectory_id,action_id) REFERENCES actions(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS lessons (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 body TEXT NOT NULL, created_at TEXT NOT NULL, UNIQUE(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS state_assessments (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS lesson_decisions (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL, lesson_id TEXT NOT NULL,
 decision TEXT NOT NULL CHECK(decision IN ('accepted','rejected')), created_at TEXT NOT NULL,
 UNIQUE(lesson_id), FOREIGN KEY(trajectory_id,lesson_id) REFERENCES lessons(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS assessments (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 version INTEGER NOT NULL, criterion_id TEXT NOT NULL, satisfied INTEGER NOT NULL,
 body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 version INTEGER NOT NULL, generation INTEGER NOT NULL, kind TEXT NOT NULL,
 status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '', lease_until TEXT NOT NULL,
 created_at TEXT NOT NULL, finished_at TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS one_run_per_trajectory ON runs(trajectory_id) WHERE status='running';
CREATE TABLE IF NOT EXISTS model_calls (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 run_id TEXT NOT NULL REFERENCES runs(id), purpose TEXT NOT NULL, model TEXT NOT NULL,
 status TEXT NOT NULL, input_tokens INTEGER NOT NULL DEFAULT 0, output_tokens INTEGER NOT NULL DEFAULT 0,
 created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artifacts (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL, action_id TEXT NOT NULL,
 title TEXT NOT NULL, content TEXT NOT NULL, source_ids TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(trajectory_id,action_id) REFERENCES actions(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY AUTOINCREMENT, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 kind TEXT NOT NULL, detail TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS execution_policies (
 trajectory_id TEXT PRIMARY KEY REFERENCES trajectories(id), body TEXT NOT NULL, updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS plan_history (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_reviews (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 run_id TEXT NOT NULL REFERENCES runs(id), body TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tool_receipts (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 run_id TEXT NOT NULL REFERENCES runs(id), action_id TEXT NOT NULL UNIQUE,
 body TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(trajectory_id,action_id) REFERENCES actions(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS search_calls (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 run_id TEXT NOT NULL REFERENCES runs(id), action_id TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(trajectory_id,action_id) REFERENCES actions(trajectory_id,id)
);
CREATE INDEX IF NOT EXISTS search_call_time ON search_calls(created_at);
CREATE INDEX IF NOT EXISTS model_call_time ON model_calls(created_at);
CREATE TABLE IF NOT EXISTS model_dispatches (
 call_id TEXT PRIMARY KEY REFERENCES model_calls(id), action_id TEXT NOT NULL REFERENCES actions(id)
);
CREATE INDEX IF NOT EXISTS dispatch_action ON model_dispatches(action_id);
CREATE TABLE IF NOT EXISTS schedule_checks (
 id INTEGER PRIMARY KEY AUTOINCREMENT, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 due_at TEXT NOT NULL, created_at TEXT NOT NULL, missed INTEGER NOT NULL,
 decision TEXT NOT NULL, run_id TEXT REFERENCES runs(id)
);
CREATE INDEX IF NOT EXISTS schedule_recent ON schedule_checks(trajectory_id,id);
CREATE TABLE IF NOT EXISTS carried_calls (
 id TEXT PRIMARY KEY, provider TEXT NOT NULL, day TEXT NOT NULL, action_id TEXT
);
CREATE INDEX IF NOT EXISTS carried_day ON carried_calls(day,provider);
CREATE TABLE IF NOT EXISTS usage_reports (
 day TEXT PRIMARY KEY, model INTEGER NOT NULL, search INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence_conflicts (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id),
 source_a TEXT NOT NULL, source_b TEXT NOT NULL, issue TEXT NOT NULL, origin TEXT NOT NULL, created_at TEXT NOT NULL,
 FOREIGN KEY(trajectory_id,source_a) REFERENCES sources(trajectory_id,id),
 FOREIGN KEY(trajectory_id,source_b) REFERENCES sources(trajectory_id,id)
);
CREATE TABLE IF NOT EXISTS resolutions (
 id TEXT PRIMARY KEY, trajectory_id TEXT NOT NULL REFERENCES trajectories(id), conflict_id TEXT UNIQUE NOT NULL
 REFERENCES evidence_conflicts(id), observation_id TEXT NOT NULL REFERENCES observations(id), created_at TEXT NOT NULL
);
PRAGMA user_version=4;
"""


class Store:
    def __init__(self, data_dir, *, read_only=False):
        self.directory = Path(data_dir)
        self.path = self.directory / "trajectory.db"
        self.read_only = read_only
        if read_only:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version > 4:
                raise RuntimeError("This database requires a newer Pure Trajectory version.")
            conn.executescript(SCHEMA)
            for table in ("definitions", "sources", "observations", "evaluations", "lessons", "lesson_decisions", "assessments", "state_assessments", "artifacts", "events", "evidence_reviews", "tool_receipts", "plan_history", "search_calls", "model_dispatches", "schedule_checks", "carried_calls", "evidence_conflicts", "resolutions"):
                for operation in ("UPDATE", "DELETE"):
                    conn.execute("CREATE TRIGGER IF NOT EXISTS %s_no_%s BEFORE %s ON %s BEGIN SELECT RAISE(ABORT, 'historical records are append-only'); END" % (table, operation.lower(), operation, table))
            conn.execute("CREATE TRIGGER IF NOT EXISTS action_spec_immutable BEFORE UPDATE OF spec,trajectory_id,version,generation ON actions BEGIN SELECT RAISE(ABORT, 'action contracts are immutable'); END")

    @contextmanager
    def connection(self, write=False):
        if write and self.read_only:
            raise RuntimeError("Cannot write to a read-only store.")
        # Read the current WAL too. An immutable connection could miss recent commits.
        target = self.path.resolve().as_uri() + "?mode=ro" if self.read_only else str(self.path)
        conn = sqlite3.connect(target, uri=self.read_only, timeout=15, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=15000")
        try:
            if write:
                conn.execute("BEGIN IMMEDIATE")
            yield conn
            if write:
                conn.commit()
        except BaseException:
            if write:
                conn.rollback()
            raise
        finally:
            conn.close()

    def event(self, conn, trajectory_id, kind, detail):
        conn.execute("INSERT INTO events(trajectory_id,kind,detail,created_at) VALUES(?,?,?,?)",
                     (trajectory_id, kind, detail, now()))

    def list(self):
        with self.connection() as conn:
            rows = conn.execute("SELECT * FROM trajectories ORDER BY created_at DESC").fetchall()
        return [self.unpack(row) for row in rows]

    @staticmethod
    def unpack(row):
        value = dict(row)
        for key in ("definition", "spec", "body", "source_ids"):
            if key in value:
                value[key] = json.loads(value[key])
        return value

    def snapshot(self, trajectory_id, transaction=None):
        with (nullcontext(transaction) if transaction is not None else self.connection()) as conn:
            if transaction is None:
                conn.execute("BEGIN")
            row = conn.execute("SELECT * FROM trajectories WHERE id=?", (trajectory_id,)).fetchone()
            if row is None:
                return None
            result = self.unpack(row)
            policy = conn.execute("SELECT body FROM execution_policies WHERE trajectory_id=?", (trajectory_id,)).fetchone()
            # A v1 schedule explicitly enabled AI reviews. Preserve that choice until
            # its first v2 policy edit. New v2 schedules save an explicit policy.
            result["execution_policy"] = (ExecutionPolicy.parse_raw(policy[0]).dict() if policy else
                                          ExecutionPolicy(review_with_ai=bool(row["schedule_minutes"])).dict())
            for table in ("definitions", "lesson_decisions", "tool_receipts", "evidence_reviews", "plan_history", "search_calls", "evidence_conflicts", "resolutions", "sources", "actions", "observations", "evaluations", "lessons", "assessments", "state_assessments", "artifacts", "runs", "events", "model_calls"):
                records = conn.execute("SELECT * FROM %s WHERE trajectory_id=? ORDER BY created_at,rowid" % table, (trajectory_id,)).fetchall()
                result[table] = [self.unpack(record) for record in records]
            result["schedule_checks"] = [dict(s) for s in conn.execute(
                "SELECT * FROM schedule_checks WHERE trajectory_id=? ORDER BY id", (trajectory_id,))]
            decisions = {row["lesson_id"]: row["decision"] for row in conn.execute("SELECT * FROM lesson_decisions WHERE trajectory_id=?", (trajectory_id,))}
            for lesson in result["lessons"]:
                lesson["status"] = decisions.get(lesson["id"], "proposed")
            return result
