"""Transactional lifecycle and evidence rules; independent of model behavior."""
import hashlib
import json
import sqlite3
from datetime import datetime, timedelta, timezone

from .models import Definition, Plan, ActionSpec, LessonProposal, ExecutionPolicy
from .storage import encode, now, uid
from .capabilities import Tool, catalog

CAPABILITIES = catalog()


class EngineError(Exception):
    def __init__(self, message, status=409):
        self.message, self.status = message, status
        super().__init__(message)


class Engine:
    def __init__(self, store):
        self.store = store

    def require(self, conn, tid, statuses=None):
        row = conn.execute("SELECT * FROM trajectories WHERE id=?", (tid,)).fetchone()
        if row is None:
            raise EngineError("Trajectory not found.", 404)
        if statuses and row["status"] not in statuses:
            raise EngineError("This action is not available for a %s trajectory." % row["status"].lower())
        return row

    def snapshot(self, tid):
        result = self.store.snapshot(tid)
        if result is None:
            raise EngineError("Trajectory not found.", 404)
        return result

    def create(self, request):
        tid, stamp = uid("tr"), now()
        definition = Definition(
            title=request.request[:120], outcome=request.request,
            current_state="Starting state has not yet been assessed. Review the supplied material.",
            desired_state=request.request,
            criteria=[{"id": "outcome", "description": request.request,
                       "evidence_required": "A concrete result and your acceptance against this outcome."}],
        )
        with self.store.connection(write=True) as conn:
            conn.execute("INSERT INTO trajectories(id,original_request,definition,status,activity,created_at,updated_at) VALUES(?,?,?,'DRAFT','preparing',?,?)",
                         (tid, request.request, definition.json(), stamp, stamp))
            conn.execute("INSERT INTO definitions VALUES(?,?,?,?,?)", (uid("def"), tid, 1, definition.json(), stamp))
            for source in request.sources:
                self._source(conn, tid, source)
            self.store.event(conn, tid, "created", "Trajectory saved as a draft. Review its definition before starting.")
        return self.snapshot(tid)

    def _source(self, conn, tid, source):
        if not source.name.lower().endswith((".txt", ".md", ".markdown", ".csv", ".json")):
            raise EngineError("Supported source formats are text, Markdown, CSV, and JSON.", 422)
        if "\x00" in source.content:
            raise EngineError("Binary files cannot be read as text sources.", 422)
        digest = hashlib.sha256(source.content.encode("utf-8")).hexdigest()
        conn.execute("INSERT OR IGNORE INTO sources VALUES(?,?,?,?,?,?)", (uid("src"), tid, source.name, source.content, digest, now()))

    def add_source(self, tid, source):
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("DRAFT", "COMMITTED"))
            self._source(conn, tid, source)
            self.store.event(conn, tid, "source_added", "Source added: " + source.name)

    def edit_definition(self, tid, definition, expected_version):
        with self.store.connection(write=True) as conn:
            row = self.require(conn, tid, ("DRAFT",))
            if conn.execute("SELECT 1 FROM runs WHERE trajectory_id=? AND status='running'", (tid,)).fetchone():
                raise EngineError("Wait for preparation to finish before editing the definition.")
            if row["version"] != expected_version:
                raise EngineError("The definition changed. Reload it before saving.")
            self._save_definition(conn, row, definition)
            self.store.event(conn, tid, "definition_updated", "Working definition revised by the user.")

    def _save_definition(self, conn, row, definition):
        version = row["version"] + 1
        conn.execute("UPDATE trajectories SET definition=?,version=?,generation=generation+1,updated_at=? WHERE id=?",
                     (definition.json(), version, now(), row["id"]))
        conn.execute("INSERT INTO definitions VALUES(?,?,?,?,?)", (uid("def"), row["id"], version, definition.json(), now()))

    def activate(self, tid):
        try:
            with self.store.connection(write=True) as conn:
                row = self.require(conn, tid, ("DRAFT",))
                if conn.execute("SELECT 1 FROM runs WHERE trajectory_id=? AND status='running'", (tid,)).fetchone():
                    raise EngineError("Wait for preparation to finish before starting.")
                definition = Definition.parse_raw(row["definition"])
                if any(not question.answer.strip() for question in definition.questions):
                    raise EngineError("Answer the definition's open questions before starting.", 422)
                conn.execute("UPDATE trajectories SET status='COMMITTED',activity='ready',generation=generation+1,updated_at=? WHERE id=?", (now(), tid))
                self.store.event(conn, tid, "activated", "This trajectory now owns the engine until completion or cancellation.")
        except sqlite3.IntegrityError as exc:
            if "trajectories.status" in str(exc):
                raise EngineError("Another trajectory already owns the engine. Complete or cancel it first.") from None
            raise

    def pause(self, tid):
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("COMMITTED",))
            conn.execute("UPDATE trajectories SET activity='paused',generation=generation+1,updated_at=? WHERE id=?", (now(), tid))
            self._stop_runs(conn, tid)
            self.store.event(conn, tid, "paused", "Work paused. The trajectory retains its commitment.")

    def resume(self, tid):
        with self.store.connection(write=True) as conn:
            row = self.require(conn, tid, ("COMMITTED",))
            if row["activity"] not in ("paused", "blocked"):
                raise EngineError("Only a paused or blocked trajectory can be resumed.")
            conn.execute("UPDATE trajectories SET activity='ready',updated_at=? WHERE id=?", (now(), tid))
            self.store.event(conn, tid, "resumed", "Trajectory resumed.")

    def _stop_runs(self, conn, tid):
        active = conn.execute("SELECT id FROM runs WHERE trajectory_id=? AND status='running'", (tid,)).fetchone()
        conn.execute("UPDATE runs SET status='cancelled',finished_at=? WHERE trajectory_id=? AND status='running'", (now(), tid))
        self.recover_actions(conn, tid, active["id"] if active else None)

    @staticmethod
    def recover_actions(conn, tid, run_id):
        # Match the exact paid step even if consecutive actions share a timestamp.
        # Schema 3 had no action link for model calls. Recover those conservatively.
        conn.execute("""UPDATE actions SET status=CASE WHEN EXISTS (
                        SELECT 1 FROM search_calls s WHERE s.action_id=actions.id) OR EXISTS (
                        SELECT 1 FROM model_calls m LEFT JOIN model_dispatches d ON d.call_id=m.id
                        WHERE m.run_id=? AND m.purpose='artifact'
                        AND (d.action_id=actions.id OR d.call_id IS NULL))
                        THEN 'failed' ELSE 'queued' END
                        WHERE trajectory_id=? AND status='running'""", (run_id, tid))

    def cancel(self, tid, reason):
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("DRAFT", "COMMITTED"))
            self._stop_runs(conn, tid)
            conn.execute("DELETE FROM execution_policies WHERE trajectory_id=?", (tid,))
            conn.execute("UPDATE actions SET status='cancelled' WHERE trajectory_id=? AND status IN ('queued','running','awaiting_evidence','failed')", (tid,))
            conn.execute("UPDATE trajectories SET status='CANCELLED',activity='closed',generation=generation+1,schedule_minutes=0,next_review=NULL,closed_at=?,closing_note=?,updated_at=? WHERE id=?", (now(), reason, now(), tid))
            self.store.event(conn, tid, "cancelled", reason)

    def configure_execution(self, tid, policy):
        with self.store.connection(write=True) as conn:
            row = self.require(conn, tid, ("COMMITTED",))
            if policy.scheduled and not row["schedule_minutes"]:
                raise EngineError("Save a review schedule first.", 422)
            if conn.execute("SELECT 1 FROM runs WHERE trajectory_id=? AND status='running'", (tid,)).fetchone():
                raise EngineError("Pause work before changing permissions during a run.")
            conn.execute("INSERT OR REPLACE INTO execution_policies VALUES(?,?,?)", (tid, policy.json(), now()))
            self.store.event(conn, tid, "execution_policy", policy.json())

    @staticmethod
    def tool_input(conn, tid, spec):
        if spec.output_of:
            artifact = conn.execute("SELECT * FROM artifacts WHERE trajectory_id=? AND action_id=?", (tid, spec.output_of)).fetchone()
            if not artifact:
                raise EngineError("The preceding step has no output yet.")
            return dict(artifact, name=artifact["title"], source_ids=json.loads(artifact["source_ids"]))
        if not spec.input_id:
            return None
        source = conn.execute("SELECT * FROM sources WHERE trajectory_id=? AND id=?", (tid, spec.input_id)).fetchone()
        if source and (spec.capability != Tool.TABLE or source["name"].lower().endswith(".csv")):
            return dict(source, source_ids=[source["id"]])
        artifact = conn.execute("SELECT * FROM artifacts WHERE trajectory_id=? AND id=?", (tid, spec.input_id)).fetchone()
        if artifact and spec.capability != Tool.TABLE:
            return dict(artifact, name=artifact["title"], source_ids=json.loads(artifact["source_ids"]))
        raise EngineError("Select a compatible input from this trajectory.", 422)

    def validate_plan(self, conn, row, plan):
        definition = Definition.parse_raw(row["definition"])
        criteria = {item.id for item in definition.criteria}
        lessons = {r[0] for r in conn.execute("SELECT lesson_id FROM lesson_decisions WHERE trajectory_id=? AND decision='accepted'", (row["id"],))}
        completed = {r[0] for r in conn.execute("SELECT id FROM actions WHERE trajectory_id=? AND status='done'", (row["id"],))}
        existing = conn.execute("SELECT spec FROM actions WHERE trajectory_id=? AND status IN ('queued','running','awaiting_evidence','failed')", (row["id"],)).fetchall()
        capacity_used = sum(json.loads(item[0])["estimated_hours"] for item in existing)
        for index, action in enumerate(plan.actions):
            if action.input_step:
                if action.input_step > index:
                    raise EngineError("A plan input must reference an earlier step.", 422)
                upstream = plan.actions[action.input_step - 1].capability
            elif action.output_of:
                previous = self.action(conn, row["id"], action.output_of)
                if previous["status"] in ("skipped", "cancelled"):
                    raise EngineError("The selected step was skipped or cancelled.", 422)
                upstream = ActionSpec.parse_raw(previous["spec"]).capability
            else:
                upstream = None
                self.tool_input(conn, row["id"], action)
            if upstream and (upstream in (Tool.HUMAN, Tool.WEB) or action.capability == Tool.TABLE):
                raise EngineError("The requested step does not provide a compatible artifact.", 422)
            if not set(action.criterion_ids) <= criteria:
                raise EngineError("A plan references an unknown completion criterion.", 422)
            if not set(action.depends_on) <= completed:
                raise EngineError("A plan dependency is missing or not completed.", 422)
            if not {item.lesson_id for item in action.lessons_applied} <= lessons:
                raise EngineError("A plan references a lesson that is not accepted in this trajectory.", 422)
            capacity_used += action.estimated_hours
        if definition.human_capacity_hours is not None and capacity_used > definition.human_capacity_hours + 0.000001:
            raise EngineError("The plan exceeds the trajectory's available capacity, including open work.", 422)

    def store_plan(self, conn, row, plan):
        self.validate_plan(conn, row, plan)
        action_ids = []
        for action in plan.actions:
            if action.input_step:
                action = action.copy(update={"output_of": action_ids[action.input_step - 1], "input_step": None})
            action_ids.append(uid("act"))
            conn.execute("INSERT INTO actions(id,trajectory_id,version,generation,spec,status,created_at) VALUES(?,?,?,?,?,'queued',?)", (action_ids[-1], row["id"], row["version"], row["generation"], action.json(), now()))
        conn.execute("UPDATE trajectories SET strategy=?,activity='ready',updated_at=? WHERE id=?", (plan.strategy, now(), row["id"]))
        conn.execute("INSERT INTO plan_history VALUES(?,?,?,?)",
                     (uid("plan"), row["id"], encode({"strategy": plan.strategy, "previous_strategy": row["strategy"],
                                                     "action_ids": action_ids}), now()))
        self.store.event(conn, row["id"], "planned", plan.strategy)

    def add_action(self, tid, spec):
        with self.store.connection(write=True) as conn:
            row = self.require(conn, tid, ("COMMITTED",))
            if row["activity"] == "paused":
                raise EngineError("Resume this trajectory before adding work.")
            self.store_plan(conn, row, Plan(strategy=row["strategy"] or "User-defined next steps.", actions=[spec]))

    def action(self, conn, tid, aid):
        row = conn.execute("SELECT * FROM actions WHERE trajectory_id=? AND id=?", (tid, aid)).fetchone()
        if row is None:
            raise EngineError("Action not found in this trajectory.", 404)
        return row

    def start_human_action(self, tid, aid):
        with self.store.connection(write=True) as conn:
            row = self.require(conn, tid, ("COMMITTED",))
            if row["activity"] == "paused":
                raise EngineError("Resume this trajectory before recording execution.")
            action = self.action(conn, tid, aid)
            spec = ActionSpec.parse_raw(action["spec"])
            if spec.capability != "human_task" or action["status"] != "queued":
                raise EngineError("This human action is not awaiting execution.")
            self.check_dependencies(conn, tid, spec)
            due = (datetime.now(timezone.utc) + timedelta(days=spec.observation_days)).isoformat()
            conn.execute("UPDATE actions SET status='awaiting_evidence',executed_at=?,due_at=? WHERE id=?", (now(), due, aid))
            self.store.event(conn, tid, "action_executed", "User recorded execution: " + spec.title)

    def check_dependencies(self, conn, tid, spec):
        if spec.output_of:
            upstream = self.action(conn, tid, spec.output_of)
            if upstream["status"] not in ("awaiting_evidence", "done"):
                raise EngineError("Wait for the preceding output or skip this dependent action.")
        for dependency in spec.depends_on:
            if self.action(conn, tid, dependency)["status"] != "done":
                raise EngineError("An action prerequisite is no longer complete. Resolve it before executing this step.")

    def skip_action(self, tid, aid, reason):
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("COMMITTED",))
            action = self.action(conn, tid, aid)
            if action["status"] not in ("queued", "awaiting_evidence", "failed"):
                raise EngineError("This action cannot be skipped.")
            conn.execute("UPDATE actions SET status='skipped' WHERE id=?", (aid,))
            self.store.event(conn, tid, "action_skipped", reason)

    def add_observation(self, tid, request, origin="human"):
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("COMMITTED", "CANCELLED", "COMPLETED"))
            if request.action_id:
                action = self.action(conn, tid, request.action_id)
                if not action["executed_at"]:
                    raise EngineError("Record execution before recording this action's outcome.")
            if request.source_id and not conn.execute("SELECT 1 FROM sources WHERE id=? AND trajectory_id=?", (request.source_id, tid)).fetchone():
                raise EngineError("Source not found in this trajectory.", 422)
            oid = uid("obs")
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)", (oid, tid, request.action_id, request.source_id, request.detail, request.metric, request.value, origin, now()))
            if request.action_id:
                verdict = {"action_id": request.action_id, "verdict": request.verdict, "explanation": request.detail, "evidence_ids": [oid]}
                self._verdict(conn, tid, verdict, origin)
            if request.lesson:
                lesson = LessonProposal(text=request.lesson, evidence_ids=[oid], confidence="low", applicability="Proposed from one observation; review before applying.")
                conn.execute("INSERT INTO lessons VALUES(?,?,?,?)", (uid("lesson"), tid, lesson.json(), now()))
            self.store.event(conn, tid, "observation", request.detail)
            return oid

    def _verdict(self, conn, tid, verdict, origin):
        action = self.action(conn, tid, verdict["action_id"])
        conn.execute("INSERT INTO evaluations VALUES(?,?,?,?,?,?,?)", (uid("eval"), tid, action["id"], verdict["verdict"], encode(verdict), origin, now()))
        committed = self.require(conn, tid)["status"] == "COMMITTED"
        if committed and action["status"] not in ("cancelled", "skipped"):
            status = "awaiting_evidence" if verdict["verdict"] == "unresolved" else "done"
            conn.execute("UPDATE actions SET status=? WHERE id=?", (status, action["id"]))

    def research_note(self, tid, aid, request):
        from .research import public_url
        if not public_url(request.url):
            raise EngineError("Enter a valid HTTP or HTTPS source URL.", 422)
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("COMMITTED",))
            action = self.action(conn, tid, aid)
            if ActionSpec.parse_raw(action["spec"]).capability != Tool.WEB or not action["executed_at"]:
                raise EngineError("A source note must reference an executed search.")
            oid = uid("obs")
            text = "Reviewed source: " + request.url + "\n" + request.note
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                         (oid, tid, aid, None, text, None, None, "human", now()))
            self.store.event(conn, tid, "observation", text)
            return oid

    def lesson_decision(self, tid, lid, decision):
        if decision not in ("accepted", "rejected"):
            raise EngineError("Invalid lesson decision.", 422)
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("COMMITTED",))
            if not conn.execute("SELECT 1 FROM lessons WHERE id=? AND trajectory_id=?", (lid, tid)).fetchone():
                raise EngineError("Lesson not found.", 404)
            if conn.execute("SELECT 1 FROM lesson_decisions WHERE lesson_id=?", (lid,)).fetchone():
                raise EngineError("This lesson has already been reviewed.")
            conn.execute("INSERT INTO lesson_decisions VALUES(?,?,?,?,?)", (uid("decision"), tid, lid, decision, now()))
            conn.execute("UPDATE trajectories SET activity='ready' WHERE id=? AND activity='waiting_for_user' AND NOT EXISTS "
                         "(SELECT 1 FROM lessons l LEFT JOIN lesson_decisions d ON d.lesson_id=l.id WHERE l.trajectory_id=? AND d.id IS NULL)",
                         (tid, tid))
            self.store.event(conn, tid, "lesson_" + decision, "Lesson " + lid + " " + decision + ".")

    @staticmethod
    def check_conflicts(conn, tid):
        if conn.execute("""SELECT 1 FROM evidence_conflicts c LEFT JOIN resolutions r ON r.conflict_id=c.id
                           WHERE c.trajectory_id=? AND r.id IS NULL""", (tid,)).fetchone():
            raise EngineError("Resolve conflicting sources in Evidence & lessons first.")

    def flag_conflict(self, conn, tid, request, origin):
        self.require(conn, tid, ("COMMITTED",))
        a, b = sorted((request.source_a, request.source_b))
        if conn.execute("SELECT count(*) FROM sources WHERE trajectory_id=? AND id IN (?,?)",
                        (tid, a, b)).fetchone()[0] != 2:
            raise EngineError("Select two different sources from this trajectory.", 422)
        if conn.execute("""SELECT 1 FROM evidence_conflicts WHERE trajectory_id=? AND source_a=?
                        AND source_b=? AND issue=?""", (tid, a, b, request.issue)).fetchone():
            return
        conn.execute("INSERT INTO evidence_conflicts VALUES(?,?,?,?,?,?,?)",
                     (uid("conflict"), tid, a, b, request.issue, origin, now()))
        self.store.event(conn, tid, "source_conflict", request.issue)

    def resolve_conflict(self, tid, cid, reason):
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("COMMITTED",))
            record = conn.execute("""SELECT c.* FROM evidence_conflicts c LEFT JOIN resolutions r ON r.conflict_id=c.id
                                    WHERE c.id=? AND c.trajectory_id=? AND r.id IS NULL""", (cid, tid)).fetchone()
            if not record:
                raise EngineError("This conflict is unavailable or already resolved.")
            oid, stamp = uid("obs"), now()
            detail = "Source decision: " + reason
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                         (oid,tid,None,None,detail,None,None,"human",stamp))
            conn.execute("INSERT INTO resolutions VALUES(?,?,?,?,?)", (uid("decision"),tid,cid,oid,stamp))
            self.store.event(conn, tid, "observation", detail)

    def assess(self, tid, request):
        with self.store.connection(write=True) as conn:
            row = self.require(conn, tid, ("COMMITTED",))
            definition = Definition.parse_raw(row["definition"])
            self.check_conflicts(conn, tid)
            criterion = next((item for item in definition.criteria if item.id == request.criterion_id), None)
            if criterion is None:
                raise EngineError("Completion criterion not found.", 422)
            evidence = [conn.execute("SELECT * FROM observations WHERE id=? AND trajectory_id=?", (oid, tid)).fetchone() for oid in request.evidence_ids]
            if not evidence or any(item is None for item in evidence):
                raise EngineError("Completion requires evidence from this trajectory.", 422)
            satisfied = request.satisfied
            if criterion.verifier == "metric_threshold":
                measures = [item for item in evidence if item["metric"] == criterion.metric and item["value"] is not None]
                if not measures:
                    raise EngineError("No matching metric measurement was supplied.", 422)
                latest = conn.execute("SELECT * FROM observations WHERE trajectory_id=? AND metric=? AND value IS NOT NULL ORDER BY created_at DESC,rowid DESC LIMIT 1", (tid, criterion.metric)).fetchone()
                if latest["id"] not in request.evidence_ids:
                    raise EngineError("Include the latest measurement for this metric so earlier results cannot hide newer evidence.", 422)
                value = latest["value"]
                satisfied = {"gte": value >= criterion.threshold, "lte": value <= criterion.threshold, "eq": value == criterion.threshold}[criterion.comparison]
            body = request.dict()
            body["satisfied"] = satisfied
            conn.execute("INSERT INTO assessments VALUES(?,?,?,?,?,?,?)", (uid("assess"), tid, row["version"], criterion.id, int(satisfied), encode(body), now()))
            self.store.event(conn, tid, "criterion_assessed", ("Satisfied: " if satisfied else "Not yet satisfied: ") + criterion.description)

    def complete(self, tid):
        with self.store.connection(write=True) as conn:
            row = self.require(conn, tid, ("COMMITTED",))
            definition = Definition.parse_raw(row["definition"])
            self.check_conflicts(conn, tid)
            for criterion in definition.criteria:
                assessment = conn.execute("SELECT * FROM assessments WHERE trajectory_id=? AND criterion_id=? AND version=? ORDER BY created_at DESC,rowid DESC LIMIT 1", (tid, criterion.id, row["version"])).fetchone()
                if not assessment or not assessment["satisfied"]:
                    raise EngineError("Completion is not established: " + criterion.description)
                # New evidence since assessment requires reconsideration, rather than hiding contradictions.
                if conn.execute("SELECT 1 FROM observations WHERE trajectory_id=? AND created_at>?", (tid, assessment["created_at"])).fetchone():
                    raise EngineError("New evidence arrived after a completion assessment. Review the criteria again.")
            if conn.execute("SELECT 1 FROM actions WHERE trajectory_id=? AND status='running'", (tid,)).fetchone():
                raise EngineError("Wait for local execution to finish before completing.")
            self._stop_runs(conn, tid)
            conn.execute("DELETE FROM execution_policies WHERE trajectory_id=?", (tid,))
            conn.execute("UPDATE actions SET status='cancelled' WHERE trajectory_id=? AND status IN ('queued','awaiting_evidence','failed')", (tid,))
            conn.execute("UPDATE trajectories SET status='COMPLETED',activity='closed',generation=generation+1,schedule_minutes=0,next_review=NULL,closed_at=?,closing_note=?,updated_at=? WHERE id=?", (now(), "All agreed criteria were satisfied with recorded evidence.", now(), tid))
            self.store.event(conn, tid, "completed", "All agreed criteria satisfied. Trajectory archived and engine released.")

    def schedule(self, tid, minutes, review_with_ai=None):
        if minutes and minutes < 15:
            raise EngineError("Scheduled reviews must be at least 15 minutes apart.", 422)
        with self.store.connection(write=True) as conn:
            self.require(conn, tid, ("COMMITTED",))
            due = (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat() if minutes else None
            if conn.execute("SELECT 1 FROM runs WHERE trajectory_id=? AND status='running'", (tid,)).fetchone():
                raise EngineError("Pause work before changing a schedule during a run.")
            conn.execute("""UPDATE trajectories SET schedule_minutes=?,next_review=?,
                         activity=CASE WHEN activity='waiting_for_budget' THEN 'ready' ELSE activity END
                         WHERE id=?""", (minutes, due, tid))
            saved = conn.execute("SELECT body FROM execution_policies WHERE trajectory_id=?", (tid,)).fetchone()
            # Preserve v1 API behavior for callers that only submit a cadence, but
            # never override an explicit local-only choice.
            policy = ExecutionPolicy.parse_raw(saved[0]) if saved else ExecutionPolicy(review_with_ai=bool(minutes))
            if review_with_ai is not None:
                policy.review_with_ai = review_with_ai
            if not minutes:
                policy.scheduled = False
            conn.execute("INSERT OR REPLACE INTO execution_policies VALUES(?,?,?)", (tid, policy.json(), now()))
            self.store.event(conn, tid, "execution_policy", policy.json())
            self.store.event(conn, tid, "schedule", "Scheduled review every %d minutes." % minutes if minutes else "Scheduled review disabled.")
