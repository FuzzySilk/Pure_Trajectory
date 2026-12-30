"""Bounded background work with durable ownership and cancellation fencing."""
import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

from .capabilities import REGISTRY, Result, Tool, catalog, check_rules
from .engine import EngineError
from .research import Research, brave_search, DailySearchLimit
from .reasoning import ModelError, DailyModelLimit
from .operations import advance, midnight
from .evidence import pending_ids, select_evidence, select_sources, conflict_context
from .models import Definition, Plan, Critique, Evaluation, ArtifactOutput, ActionSpec, ExecutionPolicy
from .storage import encode, now, uid


log = logging.getLogger(__name__)
OPEN = {"queued", "running", "awaiting_evidence", "failed"}


class Runtime:
    def __init__(self, engine, reasoner, settings=None):
        self.research = Research(settings or getattr(reasoner, "settings", None))
        self.engine, self.store, self.reasoner = engine, engine.store, reasoner
        self.pool = ThreadPoolExecutor(max_workers=3, thread_name_prefix="trajectory")
        self.stop = threading.Event()
        self.scheduler = None
        self.last_tick = self.last_error = None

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
                conn.execute("UPDATE runs SET status='interrupted',detail='Worker lease expired. Review interrupted requests before resuming.',finished_at=? WHERE id=?", (now(), run["id"]))
                self.engine.recover_actions(conn, run["trajectory_id"], run["id"])
                conn.execute("UPDATE trajectories SET activity='blocked' WHERE id=? AND status='COMMITTED' AND activity!='paused'", (run["trajectory_id"],))
                conn.execute("UPDATE trajectories SET activity='preparing' WHERE id=? AND status='DRAFT'", (run["trajectory_id"],))
                self.store.event(conn, run["trajectory_id"], "recovered", "A worker was interrupted. Resume local work and review any interrupted provider requests before retrying.")

    def begin(self, tid, kind, action_id=None):
        self.recover_expired()
        if kind in ("prepare", "cycle", "evaluate") and not self.reasoner.available:
            raise EngineError("Connect AI in Settings first. You can still add actions and record evidence manually.", 422)
        with self.store.connection(write=True) as conn:
            row = self.engine.require(conn, tid, ("DRAFT",) if kind == "prepare" else ("COMMITTED",))
            if kind == "execute" and action_id:
                action = self.engine.action(conn, tid, action_id)
                spec = ActionSpec.parse_raw(action["spec"])
                if spec.capability == Tool.HUMAN or action["status"] not in ("queued", "failed"):
                    raise EngineError("This program action is not ready.")
                self.engine.check_dependencies(conn, tid, spec)
                if spec.capability == Tool.WEB and not self.research.available:
                    raise EngineError("Configure BRAVE_SEARCH_API_KEY in .env and restart the application.", 422)
                if REGISTRY[spec.capability].mode == "model" and not self.reasoner.available:
                    raise EngineError("Connect AI to run this action.", 422)
            if kind in ("adaptive", "scheduled"):
                policy = self._policy(conn, tid)
                if kind == "scheduled" and not row["schedule_minutes"]:
                    raise EngineError("Scheduled reviews have been disabled.")
                if kind == "adaptive" and not policy.tools:
                    raise EngineError("Choose tools under Adaptive execution first.", 422)
                if row["activity"] == "blocked":
                    raise EngineError("Resume work before running another automatic pass.")
            if row["activity"] == "paused":
                raise EngineError("Resume the trajectory before running work.")
            if conn.execute("SELECT 1 FROM runs WHERE trajectory_id=? AND status='running'", (tid,)).fetchone():
                raise EngineError("A run is already in progress for this trajectory.")
            return self._create_run(conn, row, kind)

    def _create_run(self, conn, row, kind):
        tid = row["id"]
        run = {"id": uid("run"), "trajectory_id": tid, "version": row["version"], "generation": row["generation"], "kind": kind, "created_at": now()}
        expires = (datetime.fromisoformat(run["created_at"]) + timedelta(minutes=15)).isoformat()
        conn.execute("INSERT INTO runs(id,trajectory_id,version,generation,kind,status,lease_until,created_at) VALUES(?,?,?,?,?,'running',?,?)", (run["id"], tid, row["version"], row["generation"], kind, expires, now()))
        conn.execute("UPDATE trajectories SET activity='running',updated_at=? WHERE id=?", (now(), tid))
        self.store.event(conn, tid, "run_started", "Started " + kind.replace("_", " ") + ".")
        return run

    def submit(self, tid, kind, action_id=None):
        run = self.begin(tid, kind, action_id)
        self._dispatch(run, action_id)
        return run

    def _dispatch(self, run, aid=None):
        try:
            self.pool.submit(self.perform, run, aid)
        except RuntimeError:
            with self.store.connection(write=True) as conn:
                self.guard(conn, run)
                self._finish(conn, run, "Worker unavailable. Resume to retry.", "blocked")
                conn.execute("UPDATE runs SET status='interrupted' WHERE id=?", (run["id"],))
            raise EngineError("Could not start the worker. The commitment is preserved.")

    def guard(self, conn, run):
        row = self.engine.require(conn, run["trajectory_id"])
        task = conn.execute("SELECT * FROM runs WHERE id=?", (run["id"],)).fetchone()
        expected = "DRAFT" if run["kind"] == "prepare" else "COMMITTED"
        if (not task or task["status"] != "running" or task["lease_until"] < now()
                or row["status"] != expected or row["activity"] == "paused"
                or row["generation"] != run["generation"] or row["version"] != run["version"]):
            raise EngineError("This result belongs to a stopped or outdated run and will not be applied.")
        return row

    @staticmethod
    def _policy(conn, tid):
        saved = conn.execute("SELECT body FROM execution_policies WHERE trajectory_id=?", (tid,)).fetchone()
        return ExecutionPolicy.parse_raw(saved[0]) if saved else ExecutionPolicy()

    @staticmethod
    def _recent_result(receipt):
        body = receipt["body"]
        measures = body.get("measurements", {})
        columns = measures.get("numeric_columns", [])
        if len(columns) <= 5:
            return body
        # Bound the extra model context for wide CSVs. The stored receipt stays complete.
        return dict(body, measurements=dict(measures, numeric_columns=columns[:5],
                                            omitted_numeric_columns=len(columns) - 5))

    def context(self, tid, focus=""):
        snapshot = self.engine.snapshot(tid)
        # Explicit bounded excerpts. Original sources remain intact in storage and export.
        observations, pending = select_evidence(snapshot)
        pending_set = set(pending)
        seen_actions = {o["action_id"] for o in observations}
        actions = snapshot["actions"]
        if len(actions) > 40:
            linked = [a for a in actions[:-20] if a["id"] in seen_actions]
            actions = linked[-20:] + actions[-20:]
        sources = select_sources(snapshot, focus)
        return {
            "trajectory_id": tid, "original_request": snapshot["original_request"],
            "source_conflicts": conflict_context(snapshot),
            "conflict_version": len(snapshot["evidence_conflicts"]) + len(snapshot["resolutions"]),
            "tools": [tool for tool in catalog() if tool["mode"] != "web" or self.research.available], "execution_policy": snapshot["execution_policy"],
            "artifacts": [dict(a, content=a["content"][:6000], excerpted=len(a["content"]) > 6000)
                          for a in snapshot["artifacts"][-4:]],
            "recent_results": [self._recent_result(r) for r in snapshot["tool_receipts"][-8:]],
            "new_observation_ids": [o["id"] for o in observations if o["id"] in pending_set],
            "unreviewed_count": len(pending),
            "eligible_verdict_ids": [a["id"] for a in actions
                                     if a["status"] == "awaiting_evidence" and any(
                                         o["action_id"] == a["id"] and o["origin"] == "human"
                                         for o in observations)],
            "last_review": snapshot["evidence_reviews"][-1]["body"]["summary"] if snapshot["evidence_reviews"] else None,
            "decision_count": len(snapshot["lesson_decisions"]),
            "definition": snapshot["definition"], "strategy": snapshot["strategy"],
            "working_state": snapshot["state_assessments"][-1]["body"] if snapshot["state_assessments"] else None,
            "sources": sources, "actions": actions,
            "observations": observations,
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
                if self._evaluate(run):
                    self.finish(run, "Evidence evaluated. Review any source conflicts and proposed lessons.")
                else:
                    self.finish(run, "Record observations or measurements to evaluate this trajectory.")
            elif run["kind"] == "execute":
                result = self._execute(run, action_id)
                self.finish(run, "Tool result recorded. Review the output and any remaining checks.",
                            "waiting_for_evidence" if result.verdict == "unresolved" else "ready")
            elif run["kind"] in ("adaptive", "scheduled"):
                self._adaptive(run)
            else:
                raise EngineError("Unknown run type.", 422)
        except Exception as exc:
            # Known errors have safe user-facing text. Unexpected errors never include source/key data.
            message = str(exc) if isinstance(exc, (EngineError, ModelError)) else "The run stopped unexpectedly (%s). No completion was declared." % type(exc).__name__
            with self.store.connection(write=True) as conn:
                try:
                    row = self.guard(conn, run)
                    if run["kind"] == "scheduled" and isinstance(exc, (DailyModelLimit, DailySearchLimit)):
                        self._defer_budget(conn, row, run, message)
                        return
                    conn.execute("UPDATE runs SET status='failed',detail=?,finished_at=? WHERE id=?", (message, now(), run["id"]))
                    conn.execute("UPDATE trajectories SET activity='blocked',updated_at=? WHERE id=?", (now(), run["trajectory_id"]))
                    conn.execute("UPDATE actions SET status='failed' WHERE trajectory_id=? AND status='running'", (run["trajectory_id"],))
                    self.store.event(conn, run["trajectory_id"], "run_failed", message)
                except EngineError:
                    # Leave expired leases for recovery so a running action is re-queued.
                    conn.execute("UPDATE runs SET status='stale',detail=?,finished_at=? WHERE id=? AND status='running' AND lease_until>=?",
                                 ("Result discarded because ownership or definition changed.", now(), run["id"], now()))
            self.recover_expired()

    def _defer_budget(self, conn, row, run, message):
        stamp = now()
        due = max(row["next_review"], midnight(stamp))
        detail = message + " Scheduled work will be checked again at " + due + "."
        conn.execute("UPDATE runs SET status='deferred',detail=?,finished_at=? WHERE id=?",
                     (detail, stamp, run["id"]))
        conn.execute("UPDATE trajectories SET activity='waiting_for_budget',next_review=?,updated_at=? WHERE id=?",
                     (due, stamp, row["id"]))
        self.engine.recover_actions(conn, row["id"], run["id"])
        self.store.event(conn, row["id"], "budget_deferred", detail)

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
        snapshot = self.engine.snapshot(tid)
        if self._unevaluated(snapshot):
            return self.finish(run, "More evidence remains for the next review.", "waiting_for_evidence")
        if self._pending_conflict(snapshot):
            return self.finish(run, "Resolve conflicting sources before replanning.", "waiting_for_user")
        if any(item["status"] in OPEN for item in snapshot["actions"]):
            self.finish(run, "Current work is still open. Continue its actions or record results before planning another cycle.", "waiting_for_evidence")
            return
        self._plan(run)
        self.finish(run, "Next plan recorded with predictions. Actions are ready to execute.")

    def _plan(self, run):
        tid = run["trajectory_id"]
        context = self.context(tid)
        # Planning happens before any dispatch in this run. Tell the critic what
        # the runtime actually enforces, independent of past review summaries.
        policy = context["execution_policy"]
        context["current_pass"] = {
            "actions_used": 0, "action_slots_remaining": policy["max_actions"],
            "budget_scope": "Per automatic pass. Earlier actions do not count. Extra steps remain queued.",
            "input_step": "Sufficient by itself. Wait for prior artifact. Do not add a depends_on ID.",
        }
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
            if conn.execute("SELECT 1 FROM actions WHERE trajectory_id=? AND status IN ('queued','running','awaiting_evidence','failed')", (tid,)).fetchone():
                raise EngineError("New work was added while planning. The AI plan was not applied.")
            self.engine.check_conflicts(conn, tid)
            self.engine.store_plan(conn, row, plan)
            self.store.event(conn, tid, "critique", "Plan reviewed: " + ("; ".join(critique.concerns) or "No material concerns remain."))
            conn.execute("UPDATE trajectories SET activity='running' WHERE id=?", (tid,))

    @staticmethod
    def _unevaluated(snapshot):
        # Receipt-only drafts wait for human feedback. General observations and
        # deterministic measurements both count, including already judged misses.
        if pending_ids(snapshot):
            return True
        # Two documents can disagree before any human observation is made.
        if len(snapshot["sources"]) < 2:
            return False
        last = snapshot["evidence_reviews"][-1] if snapshot["evidence_reviews"] else None
        return not last or {s["id"] for s in snapshot["sources"]} != set(last["body"].get("source_ids", []))

    @staticmethod
    def _context_is_current(conn, tid, context):
        count = sum(conn.execute(f"SELECT count(*) FROM {table} WHERE trajectory_id=?", (tid,)).fetchone()[0]
                    for table in ("evidence_conflicts", "resolutions"))
        if count != context["conflict_version"]:
            raise EngineError("A source decision changed. Review the latest evidence and retry.")
        decisions = conn.execute("SELECT COUNT(*) FROM lesson_decisions WHERE trajectory_id=?", (tid,)).fetchone()[0]
        if decisions != context["decision_count"]:
            raise EngineError("Lesson decisions changed during the run. Retry with the latest decisions.")
        source_ids = {row[0] for row in conn.execute("SELECT id FROM sources WHERE trajectory_id=?", (tid,))}
        latest_observation = conn.execute("SELECT id FROM observations WHERE trajectory_id=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (tid,)).fetchone()
        context_latest = context["observations"][-1]["id"] if context["observations"] else None
        if source_ids != {item["id"] for item in context["sources"]} or (latest_observation[0] if latest_observation else None) != context_latest:
            raise EngineError("New material arrived while AI was reasoning. Retry so the proposal includes the latest evidence.")

    def _evaluate(self, run):
        tid = run["trajectory_id"]
        context = self.context(tid)
        if len(context["sources"]) < 2 and not any(item["origin"] in ("human", "measurement") for item in context["observations"]):
            return
        result = self.reasoner.generate(Evaluation, "evaluate", context, run)
        evidence = {item["id"]: item for item in context["observations"]}
        actions = {item["id"]: item for item in context["actions"]}
        seen = set()
        for verdict in result.verdicts:
            action = actions.get(verdict.action_id)
            if not action or verdict.action_id not in context["eligible_verdict_ids"] or verdict.action_id in seen:
                raise EngineError("The evaluator referenced an invalid action.", 422)
            seen.add(verdict.action_id)
            if not verdict.evidence_ids or not set(verdict.evidence_ids) <= set(evidence):
                raise EngineError("An evaluation must cite recorded evidence.", 422)
            if not any(evidence[oid]["action_id"] == verdict.action_id and evidence[oid]["origin"] == "human" for oid in verdict.evidence_ids):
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
            visible = {s["id"] for s in context["sources"] if s["content"]}
            for conflict in result.conflicts:
                if not {conflict.source_a, conflict.source_b} <= visible:
                    raise EngineError("A conflict must cite two supplied sources.", 422)
                self.engine.flag_conflict(conn, tid, conflict, "model")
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
            conn.execute("INSERT INTO evidence_reviews VALUES(?,?,?,?,?)", (
                uid("review"), tid, run["id"], encode({"observation_ids": list(evidence), "source_ids": sorted(visible), "summary": result.summary}), now()))
            self.store.event(conn, tid, "evaluated", result.summary)
        return True

    def _execute(self, run, aid, automatic=False):
        tid = run["trajectory_id"]
        with self.store.connection(write=True) as conn:
            self.guard(conn, run)
            action = self.engine.action(conn, tid, aid)
            spec = ActionSpec.parse_raw(action["spec"])
            tool = REGISTRY[spec.capability]
            if tool.mode == "human" or action["status"] not in (("queued",) if automatic else ("queued", "failed")):
                raise EngineError("This program action is not ready.")
            if automatic:
                self.engine.check_conflicts(conn, tid)
                if conn.execute("""SELECT 1 FROM lessons l LEFT JOIN lesson_decisions d ON d.lesson_id=l.id
                                   WHERE l.trajectory_id=? AND d.id IS NULL""", (tid,)).fetchone():
                    raise EngineError("Review the newly proposed lesson before continuing.")
                policy = self._policy(conn, tid)
                used = conn.execute("SELECT count(*) FROM tool_receipts WHERE run_id=?", (run["id"],)).fetchone()[0]
                if spec.capability == Tool.WEB and spec.query not in policy.search_queries:
                    raise EngineError("Review the exact web query before automatic dispatch.")
                if (spec.capability not in policy.tools or used >= policy.max_actions or
                        (run["kind"] == "scheduled" and not policy.scheduled)):
                    raise EngineError("Automatic execution is no longer authorized.")
            self.engine.check_dependencies(conn, tid, spec)
            item = self.engine.tool_input(conn, tid, spec)
            conn.execute("UPDATE actions SET status='running' WHERE id=?", (aid,))
            if tool.mode == "web":
                self.research.reserve(conn, run, aid)
            self.store.event(conn, tid, "tool_started", tool.name + " - " + spec.title)
        if tool.mode == "web":
            return self._web_search(run, aid, spec, automatic)
        context, notes, attempts = None, None, []
        if tool.mode == "model":
            context = self.context(tid, spec.title + " " + spec.detail)
            policy = ExecutionPolicy.parse_obj(context["execution_policy"])
            run = dict(run, action_id=aid)
            inputs = dict(context, selected_action=spec.dict())
            checks = spec.capability == Tool.DRAFT and (policy.max_words or policy.required_phrases)
            output = self.reasoner.generate(ArtifactOutput, "artifact", inputs, run)
            if checks:
                attempts.append(check_rules(policy, output.markdown))
                if not attempts[0]["passed"]:
                    with self.store.connection(write=True) as conn:
                        self.guard(conn, run)
                        self._context_is_current(conn, tid, context)
                        self.store.event(conn, tid, "draft_retry", "Draft failed the saved checks. Retrying once.")
                    output = self.reasoner.generate(ArtifactOutput, "artifact", dict(
                        inputs, previous_attempt=output.markdown, failed_checks=attempts[0]), run)
                    attempts.append(check_rules(policy, output.markdown))
            notes = output.review_notes
            if not set(output.source_ids) <= {source["id"] for source in context["sources"]}:
                raise EngineError("The artifact cites a source outside this trajectory.", 422)
            detail = "Created " + output.title + ". Quality and predicted effect still need review."
            if attempts:
                outcome = "passed" if attempts[-1]["passed"] else "failed after one revision"
                detail += f" Draft checks {outcome} ({attempts[-1]['words']} words)."
                if attempts[-1]["missing"]:
                    detail += " Missing: " + ", ".join(attempts[-1]["missing"])
            result = Result(output.title, output.markdown, detail, attempts[-1] if attempts else {}, output.source_ids)
        else:
            try:
                result = tool.execute(spec, item)
            except ValueError as exc:
                raise EngineError(str(exc), 422) from None
        with self.store.connection(write=True) as conn:
            self.guard(conn, run)
            if context:
                self._context_is_current(conn, tid, context)
            if automatic:
                self.engine.check_conflicts(conn, tid)
            self.engine.check_dependencies(conn, tid, spec)
            artifact_id, oid, stamp = uid("artifact"), uid("obs"), now()
            conn.execute("INSERT INTO artifacts VALUES(?,?,?,?,?,?,?)",
                         (artifact_id, tid, aid, result.title, result.markdown, encode(result.source_ids), stamp))
            due = (datetime.now(timezone.utc) + timedelta(days=spec.observation_days)).isoformat()
            conn.execute("UPDATE actions SET status='awaiting_evidence',executed_at=?,due_at=? WHERE id=?", (stamp, due, aid))
            origin = "measurement" if result.measurements else "executor"
            source_id = spec.input_id if spec.input_id in result.source_ids else None
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                         (oid, tid, aid, source_id, result.detail, None, None, origin, stamp))
            if result.verdict != "unresolved":
                self.engine._verdict(conn, tid, {"action_id": aid, "verdict": result.verdict,
                                                 "explanation": result.detail, "evidence_ids": [oid]}, origin)
            receipt = {"tool": spec.capability, "input_id": item["id"] if item else None, "artifact_id": artifact_id,
                       "observation_id": oid, "measurements": result.measurements, "verdict": result.verdict,
                       "automatic": automatic, "detail": result.detail, "review_notes": notes,
                       "draft_checks": attempts}
            conn.execute("INSERT INTO tool_receipts VALUES(?,?,?,?,?,?)",
                         (uid("receipt"), tid, run["id"], aid, encode(receipt), stamp))
            self.store.event(conn, tid, "tool_result", tool.name + " - " + result.detail)
        return result

    def _web_search(self, run, aid, spec, automatic):
        tid = run["trajectory_id"]
        results = brave_search(self.research.settings.brave_key, spec.query)
        count = len(results)
        detail = f"Brave returned {count} result{'s' if count != 1 else ''}. Review the original pages before recording findings."
        if not results:
            detail = "No usable results for this query. Refine the search or try another source."
        with self.store.connection(write=True) as conn:
            self.guard(conn, run)
            self.engine.check_dependencies(conn, tid, spec)
            stamp, oid = now(), uid("obs")
            due = (datetime.now(timezone.utc) + timedelta(days=spec.observation_days)).isoformat()
            conn.execute("UPDATE actions SET status='awaiting_evidence',executed_at=?,due_at=? WHERE id=?", (stamp, due, aid))
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                         (oid, tid, aid, None, detail, None, None, "executor", stamp))
            receipt = {"tool": spec.capability, "query": spec.query, "observation_id": oid, "automatic": automatic,
                       "verdict": "unresolved", "detail": detail, "measurements": {"results": len(results)}}
            conn.execute("INSERT INTO tool_receipts VALUES(?,?,?,?,?,?)",
                         (uid("receipt"), tid, run["id"], aid, encode(receipt), stamp))
            self.store.event(conn, tid, "tool_result", detail)
            self.research.remember(tid, aid, results)
        return Result("Web search", "", detail, {}, [])

    @staticmethod
    def _ready_for_completion(snapshot):
        latest = {a["criterion_id"]: a for a in snapshot["assessments"] if a["version"] == snapshot["version"]}
        newest = snapshot["observations"][-1]["created_at"] if snapshot["observations"] else ""
        return all(c["id"] in latest and latest[c["id"]]["satisfied"] and latest[c["id"]]["created_at"] >= newest
                   for c in snapshot["definition"]["criteria"])

    def _eligible(self, snapshot, policy):
        actions = {a["id"]: a for a in snapshot["actions"]}
        ready = []
        for action in actions.values():
            spec = action["spec"]
            tool = spec["capability"]
            if action["status"] != "queued" or tool not in policy.tools:
                continue
            if REGISTRY[tool].mode == "model" and not self.reasoner.available:
                continue
            if tool == Tool.WEB and (not self.research.available or spec["query"] not in policy.search_queries):
                continue
            if any(actions[aid]["status"] != "done" for aid in spec["depends_on"]):
                continue
            if spec.get("output_of") and actions[spec["output_of"]]["status"] not in ("awaiting_evidence", "done"):
                continue
            ready.append(action)
        return ready

    @staticmethod
    def _pending_lesson(snapshot):
        return any(lesson["status"] == "proposed" for lesson in snapshot["lessons"])

    @staticmethod
    def _pending_conflict(snapshot):
        return len(snapshot["evidence_conflicts"]) > len(snapshot["resolutions"])

    def _adaptive(self, run):
        tid = run["trajectory_id"]
        snapshot = self.engine.snapshot(tid)
        policy = ExecutionPolicy.parse_obj(snapshot["execution_policy"])
        dispatch = run["kind"] == "adaptive" or policy.scheduled
        review = self.reasoner.available and policy.review_with_ai
        if self._pending_conflict(snapshot):
            return self.finish(run, "Resolve conflicting sources before continuing.", "waiting_for_user")
        if self._ready_for_completion(snapshot):
            return self.finish(run, "All conditions have evidence. Verify completion to release the engine.")
        if self._pending_lesson(snapshot):
            return self.finish(run, "Review proposed lessons before continuing.", "waiting_for_user")
        if review and self._unevaluated(snapshot):
            self._evaluate(run)
            snapshot = self.engine.snapshot(tid)
        if self._pending_conflict(snapshot):
            return self.finish(run, "Resolve conflicting sources before continuing.", "waiting_for_user")
        if self._pending_lesson(snapshot):
            return self.finish(run, "Review proposed lessons before continuing.", "waiting_for_user")
        if review and self._unevaluated(snapshot):
            return self.finish(run, "More evidence remains for the next review.", "waiting_for_evidence")
        if not any(a["status"] in OPEN for a in snapshot["actions"]) and review:
            self._plan(run)
            snapshot = self.engine.snapshot(tid)
        if not dispatch:
            return self.finish(run, "Scheduled review complete. Actions await your direction.")
        count = 0
        while count < policy.max_actions:
            eligible = self._eligible(snapshot, policy)
            if not eligible:
                break
            result = self._execute(run, eligible[0]["id"], automatic=True)
            count += 1
            snapshot = self.engine.snapshot(tid)
            if result.verdict == "miss" or result.measurements.get("passed") is False:
                break
        snapshot = self.engine.snapshot(tid)
        if review and self._unevaluated(snapshot):
            with self.store.connection() as conn:
                calls = conn.execute("SELECT count(*) FROM model_calls WHERE run_id=?", (run["id"],)).fetchone()[0]
            if calls < 8:
                self._evaluate(run)
                snapshot = self.engine.snapshot(tid)
        if self._pending_conflict(snapshot):
            return self.finish(run, "Resolve conflicting sources before continuing.", "waiting_for_user")
        if self._pending_lesson(snapshot):
            message = "Review proposed lessons before continuing."
        elif not count and not review and not any(a["status"] in OPEN for a in snapshot["actions"]):
            message = "Add a program action, or enable AI review with a configured connection to plan work."
        elif self._eligible(snapshot, policy):
            message = "Additional permitted steps remain for the next pass."
        elif any(a["status"] in OPEN for a in snapshot["actions"]):
            message = "Review outputs or attend to remaining actions."
        else:
            message = "Review completion evidence or plan the next cycle."
        self.finish(run, f"Ran {count} permitted action" + ("." if count == 1 else "s.") + " " + message,
                    "waiting_for_user" if self._pending_lesson(snapshot) else "ready")

    def _review_decision(self, snapshot):
        policy = ExecutionPolicy.parse_obj(snapshot["execution_policy"])
        if self._pending_conflict(snapshot):
            return "Resolve conflicting sources"
        if self._ready_for_completion(snapshot):
            return "Waiting for completion review"
        if self._pending_lesson(snapshot):
            return "Waiting for lesson review"
        open_work = any(item["status"] in OPEN for item in snapshot["actions"])
        # An all-local plan can finish entirely in one pass. Require new human input
        # before scheduling another plan, or the model could keep checking the same file.
        prior = [r for r in snapshot["runs"] if r["kind"] in ("scheduled", "adaptive") and r["status"] == "succeeded"]
        last = prior[-1]["created_at"] if prior else ""
        changed = not last or any(e["created_at"] > last and e["kind"] in (
            "source_added", "observation", "lesson_accepted", "lesson_rejected", "action_skipped",
            "execution_policy", "action_executed") for e in snapshot["events"])
        review = self.reasoner.available and policy.review_with_ai
        ready = policy.scheduled and self._eligible(snapshot, policy)
        if ready or (review and (self._unevaluated(snapshot) or (not open_work and changed))):
            return "Run scheduled pass"
        if policy.review_with_ai and not self.reasoner.available:
            return "AI connection unavailable"
        if any(a["status"] == "failed" for a in snapshot["actions"]):
            return "Failed action needs a manual retry"
        if open_work:
            return "No eligible step. Check permissions, dependencies or outcomes."
        return "No new work"

    def tick(self):
        self.research.prune()
        self.recover_expired()
        stamp = now()
        self.last_tick = stamp
        self.last_error = None
        with self.store.connection(write=True) as conn:
            row = conn.execute("""SELECT * FROM trajectories WHERE status='COMMITTED' AND schedule_minutes>0
                               AND next_review<=? AND activity NOT IN ('paused','blocked','running')
                               AND NOT EXISTS (SELECT 1 FROM runs WHERE trajectory_id=trajectories.id
                                               AND status='running')""", (stamp,)).fetchone()
            if row is None:
                return
            tid = row["id"]
            due, missed = advance(row["next_review"], row["schedule_minutes"], stamp)
            snapshot = self.store.snapshot(tid, transaction=conn)
            decision = self._review_decision(snapshot)
            run = self._create_run(conn, row, "scheduled") if decision == "Run scheduled pass" else None
            conn.execute("""UPDATE trajectories SET next_review=?,updated_at=?,
                         activity=CASE WHEN activity='waiting_for_budget' THEN 'ready' ELSE activity END
                         WHERE id=?""", (due, stamp, tid))
            conn.execute("""INSERT INTO schedule_checks(trajectory_id,due_at,created_at,missed,decision,run_id)
                         VALUES(?,?,?,?,?,?)""", (tid,row["next_review"],stamp,missed,decision,run["id"] if run else None))
        if run:
            self._dispatch(run)

    def _scheduler(self):
        while not self.stop.wait(15):
            try:
                self.tick()
            except Exception as exc:
                # Avoid logging provider bodies, source contents or secrets.
                self.last_error = type(exc).__name__
                log.error("Scheduled review failed (%s). The commitment is preserved.", type(exc).__name__)
