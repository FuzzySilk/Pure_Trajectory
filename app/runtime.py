"""Bounded background work with durable ownership and cancellation fencing."""
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .engine import EngineError
from .models import Definition, Plan, Critique, Evaluation, ArtifactOutput, ActionSpec
from .storage import encode, now, uid


class Runtime:
    def __init__(self, engine, reasoner):
        self.engine, self.store, self.reasoner = engine, engine.store, reasoner
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="trajectory")
        self.stop = threading.Event()
        self.scheduler = None

    def start(self):
        self.recover_expired()
        self.scheduler = threading.Thread(target=self._scheduler, daemon=True, name="trajectory-review")
        self.scheduler.start()

    def shutdown(self):
        self.stop.set()
        if self.scheduler:
            self.scheduler.join(timeout=2)
        self.pool.shutdown(wait=False, cancel_futures=True)

    def recover_expired(self):
        with self.store.connection(write=True) as conn:
            rows = conn.execute("SELECT * FROM runs WHERE status='running' AND lease_until<?", (now(),)).fetchall()
            for run in rows:
                conn.execute("UPDATE runs SET status='interrupted',detail='Worker lease expired; safe to retry local work.',finished_at=? WHERE id=?", (now(), run["id"]))
                conn.execute("UPDATE actions SET status='queued' WHERE trajectory_id=? AND status='running'", (run["trajectory_id"],))
                conn.execute("UPDATE trajectories SET activity='blocked' WHERE id=? AND status='COMMITTED' AND activity!='paused'", (run["trajectory_id"],))
                self.store.event(conn, run["trajectory_id"], "recovered", "A worker was interrupted. Local work can be resumed without releasing the commitment.")

    def begin(self, tid, kind):
        self.recover_expired()
        if not self.reasoner.available:
            raise EngineError("Connect AI in Settings first. You can still add actions and record evidence manually.", 422)
        with self.store.connection(write=True) as conn:
            row = self.engine.require(conn, tid, ("DRAFT",) if kind == "prepare" else ("COMMITTED",))
            if row["activity"] == "paused":
                raise EngineError("Resume the trajectory before running work.")
            if conn.execute("SELECT 1 FROM runs WHERE trajectory_id=? AND status='running'", (tid,)).fetchone():
                raise EngineError("A run is already in progress for this trajectory.")
            run = {"id": uid("run"), "trajectory_id": tid, "version": row["version"], "generation": row["generation"], "kind": kind, "created_at": now()}
            expires = (datetime.now(timezone.utc) + timedelta(minutes=15)).isoformat()
            conn.execute("INSERT INTO runs(id,trajectory_id,version,generation,kind,status,lease_until,created_at) VALUES(?,?,?,?,?,'running',?,?)", (run["id"], tid, row["version"], row["generation"], kind, expires, now()))
            conn.execute("UPDATE trajectories SET activity='running',updated_at=? WHERE id=?", (now(), tid))
            self.store.event(conn, tid, "run_started", "Started " + kind.replace("_", " ") + ".")
            return run

    def submit(self, tid, kind, action_id=None):
        run = self.begin(tid, kind)
        self.pool.submit(self.perform, run, action_id)
        return run

    def guard(self, conn, run):
        row = self.engine.require(conn, run["trajectory_id"])
        task = conn.execute("SELECT * FROM runs WHERE id=?", (run["id"],)).fetchone()
        expected = "DRAFT" if run["kind"] == "prepare" else "COMMITTED"
        if (not task or task["status"] != "running" or task["lease_until"] < now()
                or row["status"] != expected or row["activity"] == "paused"
                or row["generation"] != run["generation"] or row["version"] != run["version"]):
            raise EngineError("This result belongs to a stopped or outdated run and will not be applied.")
        return row

    def context(self, tid):
        snapshot = self.engine.snapshot(tid)
        # Explicit bounded excerpts. Original sources remain intact in storage and export.
        allowance = 80000
        sources = []
        for source in snapshot["sources"]:
            excerpt = source["content"][:min(16000, allowance)]
            allowance -= len(excerpt)
            sources.append({"id": source["id"], "name": source["name"], "content": excerpt,
                            "excerpted": len(excerpt) < len(source["content"]), "original_characters": len(source["content"])})
        return {
            "trajectory_id": tid, "original_request": snapshot["original_request"],
            "definition": snapshot["definition"], "strategy": snapshot["strategy"],
            "working_state": snapshot["state_assessments"][-1]["body"] if snapshot["state_assessments"] else None,
            "sources": sources, "actions": snapshot["actions"][-40:],
            "observations": snapshot["observations"][-60:],
            "evaluations": snapshot["evaluations"][-30:],
            "accepted_lessons": [x for x in snapshot["lessons"] if x["status"] == "accepted"][-30:],
            "context_limits": "Sources use explicit excerpts; recent actions/evidence/evaluations and up to 30 accepted lessons are included. Do not claim to have read omitted material.",
        }

    def perform(self, run, action_id=None):
        try:
            if run["kind"] == "prepare":
                self._prepare(run)
            elif run["kind"] == "cycle":
                self._cycle(run)
            elif run["kind"] == "evaluate":
                self._evaluate(run)
                self.finish(run, "Evidence evaluated. Review proposed lessons before applying them.")
            elif run["kind"] == "execute":
                self._artifact(run, action_id)
            else:
                raise EngineError("Unknown run type.", 422)
        except Exception as exc:
            # Known errors have safe user-facing text. Unexpected errors never include source/key data.
            message = str(exc) if isinstance(exc, EngineError) or type(exc).__name__ == "ModelError" else "The run stopped unexpectedly (%s). No completion was declared." % type(exc).__name__
            with self.store.connection(write=True) as conn:
                try:
                    self.guard(conn, run)
                    conn.execute("UPDATE runs SET status='failed',detail=?,finished_at=? WHERE id=?", (message, now(), run["id"]))
                    conn.execute("UPDATE trajectories SET activity='blocked',updated_at=? WHERE id=?", (now(), run["trajectory_id"]))
                    if action_id:
                        conn.execute("UPDATE actions SET status='failed' WHERE id=? AND trajectory_id=? AND status='running'", (action_id, run["trajectory_id"]))
                    self.store.event(conn, run["trajectory_id"], "run_failed", message)
                except EngineError:
                    conn.execute("UPDATE runs SET status='stale',detail=?,finished_at=? WHERE id=? AND status='running'", ("Result discarded because ownership or definition changed.", now(), run["id"]))

    def finish(self, run, detail, activity="ready"):
        with self.store.connection(write=True) as conn:
            self.guard(conn, run)
            self._finish(conn, run, detail, activity)

    def _finish(self, conn, run, detail, activity="ready"):
        conn.execute("UPDATE runs SET status='succeeded',detail=?,finished_at=? WHERE id=?", (detail, now(), run["id"]))
        conn.execute("UPDATE trajectories SET activity=?,updated_at=? WHERE id=?", (activity, now(), run["trajectory_id"]))
        self.store.event(conn, run["trajectory_id"], "run_finished", detail)

    def _prepare(self, run):
        context = self.context(run["trajectory_id"])
        definition = self.reasoner.generate(Definition, "prepare", context, run)
        with self.store.connection(write=True) as conn:
            row = self.guard(conn, run)
            self._context_is_current(conn, run["trajectory_id"], context)
            self.engine._save_definition(conn, row, definition)
            self._finish(conn, run, "Working definition prepared. Review the outcome, criteria, and open questions before starting.", "preparing")

    def _cycle(self, run):
        tid = run["trajectory_id"]
        snapshot = self.engine.snapshot(tid)
        if self._unevaluated(snapshot):
            self._evaluate(run)
        context = self.context(tid)
        if any(item["status"] in ("queued", "running", "awaiting_evidence") for item in context["actions"]):
            self.finish(run, "Current work is still open. Continue its actions or record results before planning another cycle.", "waiting_for_evidence")
            return
        plan = self.reasoner.generate(Plan, "plan", context, run)
        review = dict(context, proposed_plan=plan.dict())
        critique = self.reasoner.generate(Critique, "critic", review, run)
        if critique.verdict == "needs_revision":
            plan = self.reasoner.generate(Plan, "plan", dict(review, critique=critique.dict()), run)
            critique = self.reasoner.generate(Critique, "critic", dict(context, proposed_plan=plan.dict()), run)
            if critique.verdict != "sound":
                raise EngineError("The revised plan still has material concerns: " + "; ".join(critique.concerns))
        with self.store.connection(write=True) as conn:
            row = self.guard(conn, run)
            self._context_is_current(conn, tid, context)
            # A human may add a plan while reasoning happens. Never duplicate it.
            if conn.execute("SELECT 1 FROM actions WHERE trajectory_id=? AND status IN ('queued','running','awaiting_evidence')", (tid,)).fetchone():
                raise EngineError("New work was added while planning. The AI plan was not applied.")
            self.engine.store_plan(conn, row, plan)
            self.store.event(conn, tid, "critique", "Plan reviewed: " + ("; ".join(critique.concerns) or "No material concerns remain."))
            self._finish(conn, run, "Next plan recorded with predictions. Actions are ready to execute.")

    @staticmethod
    def _unevaluated(snapshot):
        latest = {}
        for evaluation in snapshot["evaluations"]:
            if evaluation["action_id"] and (evaluation["origin"] == "model" or evaluation["verdict"] != "unresolved"):
                latest[evaluation["action_id"]] = evaluation["created_at"]
        return any(obs["action_id"] and obs["created_at"] > latest.get(obs["action_id"], "") for obs in snapshot["observations"])

    @staticmethod
    def _context_is_current(conn, tid, context):
        source_ids = {row[0] for row in conn.execute("SELECT id FROM sources WHERE trajectory_id=?", (tid,))}
        latest_observation = conn.execute("SELECT id FROM observations WHERE trajectory_id=? ORDER BY created_at DESC,id DESC LIMIT 1", (tid,)).fetchone()
        context_latest = context["observations"][-1]["id"] if context["observations"] else None
        if source_ids != {item["id"] for item in context["sources"]} or (latest_observation[0] if latest_observation else None) != context_latest:
            raise EngineError("New material arrived while AI was reasoning. Retry so the proposal includes the latest evidence.")

    def _evaluate(self, run):
        tid = run["trajectory_id"]
        context = self.context(tid)
        if not any(item["action_id"] for item in context["observations"]):
            return
        result = self.reasoner.generate(Evaluation, "evaluate", context, run)
        evidence = {item["id"]: item for item in context["observations"]}
        actions = {item["id"]: item for item in context["actions"]}
        seen = set()
        for verdict in result.verdicts:
            action = actions.get(verdict.action_id)
            if not action or not action["executed_at"] or action["status"] in ("skipped", "cancelled") or verdict.action_id in seen:
                raise EngineError("The evaluator referenced an invalid action.", 422)
            seen.add(verdict.action_id)
            if not verdict.evidence_ids or not set(verdict.evidence_ids) <= set(evidence):
                raise EngineError("An evaluation must cite recorded evidence.", 422)
            if not any(evidence[oid]["action_id"] == verdict.action_id for oid in verdict.evidence_ids):
                raise EngineError("An evaluation must cite evidence for its action.", 422)
        for lesson in result.lessons:
            if not set(lesson.evidence_ids) <= set(evidence):
                raise EngineError("A lesson cites nonexistent evidence.", 422)
            if len(set(lesson.evidence_ids)) == 1 and lesson.confidence != "low":
                raise EngineError("A lesson based on one observation must have low confidence.", 422)
        if result.state_assessment and not set(result.state_assessment.evidence_ids) <= set(evidence):
            raise EngineError("A state assessment must cite recorded evidence.", 422)
        with self.store.connection(write=True) as conn:
            self.guard(conn, run)
            self._context_is_current(conn, tid, context)
            for verdict in result.verdicts:
                if conn.execute("SELECT 1 FROM evaluations WHERE trajectory_id=? AND action_id=? AND created_at>?", (tid, verdict.action_id, run["created_at"])).fetchone():
                    raise EngineError("An action was evaluated while AI was reasoning. Its newer evaluation was preserved.")
                self.engine._verdict(conn, tid, verdict.dict(), "model")
            for lesson in result.lessons:
                # Repeated evaluation must not fill memory with identical proposals.
                if not conn.execute("SELECT 1 FROM lessons WHERE trajectory_id=? AND body=?", (tid, lesson.json())).fetchone():
                    conn.execute("INSERT INTO lessons VALUES(?,?,?,?)", (uid("lesson"), tid, lesson.json(), now()))
            if result.state_assessment:
                conn.execute("INSERT INTO state_assessments VALUES(?,?,?,?)", (uid("state"), tid, result.state_assessment.json(), now()))
            self.store.event(conn, tid, "evaluated", result.summary)

    def _artifact(self, run, aid):
        tid = run["trajectory_id"]
        with self.store.connection(write=True) as conn:
            self.guard(conn, run)
            action = self.engine.action(conn, tid, aid)
            spec = ActionSpec.parse_raw(action["spec"])
            if spec.capability == "human_task" or action["status"] not in ("queued", "failed"):
                raise EngineError("This local action is not ready to execute.")
            self.engine.check_dependencies(conn, tid, spec)
            conn.execute("UPDATE actions SET status='running' WHERE id=?", (aid,))
        context = self.context(tid)
        artifact = self.reasoner.generate(ArtifactOutput, "artifact", dict(context, selected_action=spec.dict()), run)
        if not set(artifact.source_ids) <= {source["id"] for source in context["sources"]}:
            raise EngineError("The artifact cites a source outside this trajectory.", 422)
        with self.store.connection(write=True) as conn:
            self.guard(conn, run)
            artifact_id = uid("artifact")
            conn.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?)", (artifact_id, tid, aid, artifact.title, artifact.markdown, encode(artifact.source_ids), now()))
            due = (datetime.now(timezone.utc) + timedelta(days=spec.observation_days)).isoformat()
            conn.execute("UPDATE actions SET status='awaiting_evidence',executed_at=?,due_at=? WHERE id=?", (now(), due, aid))
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)", (uid("obs"), tid, aid, None, "Local artifact created: %s (%s). Its quality and predicted effect have not yet been accepted." % (artifact.title, artifact_id), None, None, "executor", now()))
            self.store.event(conn, tid, "artifact_created", "Created " + artifact.title + ". Review the artifact and record its result.")
            self._finish(conn, run, "Local artifact created. Awaiting review and outcome evidence.", "waiting_for_evidence")

    def tick(self):
        self.recover_expired()
        with self.store.connection(write=True) as conn:
            row = conn.execute("SELECT * FROM trajectories WHERE status='COMMITTED' AND schedule_minutes>0 AND next_review<=? AND activity NOT IN ('paused','blocked','running')", (now(),)).fetchone()
            if row is None:
                return
            tid = row["id"]
            due = (datetime.now(timezone.utc) + timedelta(minutes=row["schedule_minutes"])).isoformat()
            conn.execute("UPDATE trajectories SET next_review=? WHERE id=?", (due, tid))
        snapshot = self.engine.snapshot(tid)
        open_work = any(item["status"] in ("queued", "running", "awaiting_evidence") for item in snapshot["actions"])
        if self.reasoner.available and (not open_work or self._unevaluated(snapshot)):
            try:
                self.submit(tid, "cycle")
            except EngineError:
                pass

    def _scheduler(self):
        while not self.stop.wait(15):
            try:
                self.tick()
            except Exception:
                # A scheduler failure must not free or replace a trajectory.
                continue
