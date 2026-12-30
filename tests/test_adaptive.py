"""Adaptive execution contracts, exercised without provider access."""
import asyncio
import sqlite3

import httpx
import pytest
from pydantic import ValidationError

from app.config import Settings
from app.engine import Engine, EngineError
from app.main import create_app
from app.models import (ActionSpec, ArtifactOutput, AssessmentInput, CreateTrajectory, Critique,
                        Definition, Evaluation, ExecutionPolicy, ObservationInput, Plan, SourceInput)
from app.runtime import Runtime
from app.storage import Store


class NoAI:
    available = False

    def generate(self, *args):
        raise AssertionError("No provider request expected")


@pytest.fixture
def rt(tmp_path):
    worker = Runtime(Engine(Store(tmp_path / "db")), NoAI())
    yield worker
    worker.shutdown()


def active(rt, content="Only three words", filename="sample.txt"):
    t = rt.engine.create(CreateTrajectory(request="Prepare a concise report",
                        sources=[SourceInput(name=filename, content=content)]))
    rt.engine.activate(t["id"])
    return t["id"], t["sources"][0]["id"]


def spec(tool, **kwargs):
    return ActionSpec(capability=tool, title="Prepare report", detail="Assess the source",
                      acceptance_check="Review the report", prediction="The input passes review",
                      criterion_ids=["outcome"], estimated_hours=0, observation_days=1, **kwargs)


def run(rt, tid, kind="adaptive", aid=None):
    task = rt.begin(tid, kind, aid)
    rt.perform(task, aid)
    return rt.engine.snapshot(tid)


def due(rt, tid, monkeypatch):
    with rt.store.connection(write=True) as conn:
        conn.execute("UPDATE trajectories SET next_review='2001-01-01' WHERE id=?", (tid,))
    monkeypatch.setattr(rt, "submit", lambda t, k: run(rt, t, k))
    rt.tick()
    return rt.engine.snapshot(tid)


def test_no_authority_by_default_or_inherited_after_cancel(rt):
    tid, source = active(rt)
    rt.engine.add_action(tid, spec("check_text", input_id=source, max_words=2))
    with pytest.raises(EngineError, match="Choose tools"):
        rt.begin(tid, "adaptive")
    with pytest.raises(ValidationError):
        ExecutionPolicy(tools=["human_task"])
    with pytest.raises(ValidationError):
        ExecutionPolicy(tools=["shell"])
    with pytest.raises(ValidationError):
        spec("check_text", input_id=source)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"]))
    rt.engine.cancel(tid, "Switch goals")
    second, _ = active(rt)
    assert not rt.engine.snapshot(second)["execution_policy"]["tools"]
    assert not rt.engine.snapshot(tid)["execution_policy"]["tools"]
    with pytest.raises(EngineError, match="compatible"):
        rt.engine.add_action(second, spec("find_passages", query="words", input_id=source))


def test_offline_pass_respects_permissions_budget_and_scoped_artifacts(rt):
    tid, source = active(rt)
    for step in [spec("human_task"), spec("draft_document"),
                 spec("check_text", input_id=source, max_words=3, required_phrases=["ONLY"]),
                 spec("check_text", input_id=source, max_words=4)]:
        rt.engine.add_action(tid, step)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"], max_actions=1))
    t = run(rt, tid)
    assert t["runs"][-1]["status"] == "succeeded"
    assert [a["status"] for a in t["actions"]] == ["queued", "queued", "done", "queued"]
    assert t["tool_receipts"][0]["body"]["measurements"]["words"] == 3
    assert t["evaluations"][0]["verdict"] == "hit"
    assert t["status"] == "COMMITTED" and not t["model_calls"]
    with pytest.raises(EngineError):
        rt.engine.complete(tid)
    previous = t["artifacts"][0]
    rt.engine.add_action(tid, spec("find_passages", input_id=previous["id"], query="word limit"))
    aid = rt.engine.snapshot(tid)["actions"][-1]["id"]
    t = run(rt, tid, "execute", aid)
    assert t["tool_receipts"][-1]["body"]["measurements"]["matching_lines"] == 1
    assert t["artifacts"][-1]["source_ids"] == [source]
    with pytest.raises(EngineError):
        rt.begin(tid, "execute", aid)
    with pytest.raises(sqlite3.IntegrityError), rt.store.connection(write=True) as conn:
        conn.execute("DELETE FROM tool_receipts")


def test_csv_summary_and_malformed_file_block_without_false_success(rt):
    tid, source = active(rt, 'name,score\n"A, B",2\nC,4\nD,', "scores.csv")
    rt.engine.add_action(tid, spec("summarize_csv", input_id=source))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["summarize_csv"]))
    t = run(rt, tid)
    assert "| score | 2 | 1 | 2 | 3 | 4 |" in t["artifacts"][0]["content"]
    assert t["actions"][0]["status"] == "awaiting_evidence"
    rt.engine.add_source(tid, SourceInput(name="bad.csv", content="a,b\n1,2,3"))
    rt.engine.add_action(tid, spec("summarize_csv", input_id=rt.engine.snapshot(tid)["sources"][-1]["id"]))
    failed = run(rt, tid)
    assert failed["activity"] == "blocked" and failed["status"] == "COMMITTED"
    assert "fields" in failed["runs"][-1]["detail"]
    assert len(failed["artifacts"]) == 1
    assert failed["actions"][-1]["status"] == "failed"


def test_schedule_opt_in_and_no_automatic_replanning_after_local_pass(rt, monkeypatch):
    tid, source = active(rt)
    rt.engine.schedule(tid, 15)
    rt.engine.add_action(tid, spec("check_text", input_id=source, max_words=5))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"]))
    assert not due(rt, tid, monkeypatch)["runs"]
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"], scheduled=True))
    rt.engine.pause(tid)
    assert not due(rt, tid, monkeypatch)["runs"]
    rt.engine.resume(tid)
    assert due(rt, tid, monkeypatch)["actions"][0]["status"] == "done"
    assert len(due(rt, tid, monkeypatch)["runs"]) == 1
    rt.engine.schedule(tid, 0)
    assert not rt.engine.snapshot(tid)["execution_policy"]["scheduled"]
    rt.reasoner.available = True
    rt.engine.schedule(tid, 15)
    assert len(due(rt, tid, monkeypatch)["runs"]) == 1


def test_standalone_evidence_review_is_durable_and_scheduled_only_once(rt, monkeypatch):
    tid, _ = active(rt)
    rt.engine.add_action(tid, spec("human_task"))
    rt.engine.schedule(tid, 15)
    oid = rt.engine.add_observation(tid, ObservationInput(detail="Publisher reduced the length limit."))
    calls = []

    def generate(contract, purpose, context, task):
        calls.append(purpose)
        return Evaluation(summary="Length limit changed.", state_assessment={
            "current_state": "Shorter length required.", "gaps": ["Edit the draft."], "evidence_ids": [oid]})

    rt.reasoner.available = True
    rt.reasoner.generate = generate
    t = due(rt, tid, monkeypatch)
    assert t["state_assessments"][-1]["body"]["evidence_ids"] == [oid] and not t["evaluations"]
    assert not rt._unevaluated(Engine(Store(rt.store.directory)).snapshot(tid))
    due(rt, tid, monkeypatch)
    assert calls == ["evaluate"]


def test_live_style_feedback_changes_plan_and_checks_revised_output(rt):
    tid, source = active(rt)
    rt.engine.add_action(tid, spec("check_text", input_id=source, max_words=2))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text", "draft_document"],
                                  max_words=2, required_phrases=["short"], review_with_ai=True))
    calls = []

    def generate(contract, purpose, context, task):
        calls.append(purpose)
        if purpose == "evaluate":
            oid = context["observations"][-1]["id"]
            return Evaluation(summary="Measured length", lessons=[{
                "text":"Use a shorter lead.", "evidence_ids":[oid], "applicability":"Short notices", "confidence":"low"
            }] if len(context["artifacts"]) == 1 else [])
        if purpose == "plan":
            assert context["artifacts"][0]["content"].startswith("# Text check")
            return Plan(strategy="Shorten the lead", actions=[spec("draft_document", lessons_applied=[{
                "lesson_id":context["accepted_lessons"][0]["id"], "changed_decision":"Cut the long opening."}])])
        if purpose == "critic":
            return Critique(verdict="sound")
        if "failed_checks" in context:
            assert context["failed_checks"]["words"] == 4
            return ArtifactOutput(title="Short draft", markdown="Short notice", review_notes="Check names.")
        return ArtifactOutput(title="Long draft", markdown="Here are four words")

    rt.reasoner.available = True
    rt.reasoner.generate = generate
    t = run(rt, tid)
    assert t["activity"] == "waiting_for_user" and t["evaluations"][0]["verdict"] == "miss"
    assert not run(rt, tid)["model_calls"] and calls == ["evaluate"]
    rt.engine.lesson_decision(tid, t["lessons"][0]["id"], "accepted")
    t = run(rt, tid)
    assert t["strategy"] == "Shorten the lead" and t["status"] == "COMMITTED"
    assert t["plan_history"][-1]["body"]["previous_strategy"] == "User-defined next steps."
    assert t["actions"][-1]["spec"]["lessons_applied"][0]["lesson_id"] == t["lessons"][0]["id"]
    assert t["artifacts"][-1]["content"] == "Short notice"
    receipt = t["tool_receipts"][-1]["body"]
    assert [r["passed"] for r in receipt["draft_checks"]] == [False, True]
    assert receipt["review_notes"] == "Check names."
    assert t["actions"][-1]["status"] == "awaiting_evidence"
    assert calls == ["evaluate","plan","critic","artifact","artifact","evaluate"]


def test_pause_mid_pass_discards_late_model_output(rt):
    tid, _ = active(rt)
    rt.engine.add_action(tid, spec("draft_document"))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["draft_document"]))
    rt.reasoner.available = True

    def generate(*args):
        with pytest.raises(EngineError):
            rt.engine.configure_execution(tid, ExecutionPolicy())
        rt.engine.pause(tid)
        rt.engine.configure_execution(tid, ExecutionPolicy())
        return ArtifactOutput(title="Late", markdown="Do not apply.")

    rt.reasoner.generate = generate
    t = run(rt,tid)
    assert t["activity"] == "paused" and t["actions"][0]["status"] == "queued"
    assert not t["tool_receipts"] and not t["artifacts"]
    rt.engine.resume(tid)
    with pytest.raises(EngineError):
        rt.begin(tid, "adaptive")


def test_review_schedule_does_not_loop_through_identical_checks(rt, monkeypatch):
    tid, source = active(rt)
    rt.engine.schedule(tid, 15)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"], scheduled=True, review_with_ai=True))
    rt.reasoner.available = True
    calls = []

    def generate(contract, purpose, context, task):
        calls.append(purpose)
        if purpose == "plan":
            return Plan(strategy="Measure the document", actions=[spec("check_text", input_id=source, max_words=3)])
        if purpose == "critic":
            return Critique(verdict="sound")
        return Evaluation(summary="All checks pass")

    rt.reasoner.generate = generate
    t = due(rt, tid, monkeypatch)
    assert t["actions"][0]["status"] == "done"
    assert len(due(rt, tid, monkeypatch)["runs"]) == 1
    assert calls == ["plan", "critic", "evaluate"]
    rt.engine.assess(tid, AssessmentInput(criterion_id="outcome", evidence_ids=[t["observations"][0]["id"]],
                                         rationale="Output is ready.", satisfied=True))
    assert len(due(rt, tid, monkeypatch)["runs"]) == 1
    assert run(rt, tid)["status"] == "COMMITTED" and calls == ["plan", "critic", "evaluate"]


def test_export_contains_revisions_review_decisions_and_measured_results(tmp_path):
    async def verify():
        app = create_app(Settings(root=tmp_path, data_dir=tmp_path / "data"), NoAI(), start_scheduler=False)
        worker = app.state.runtime
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver/api/") as c:
                boot = (await c.get("bootstrap")).json()
                c.headers["X-Trajectory-Client"] = boot["token"]
                draft = (await c.post("trajectories", json={"request":"Make a small chart",
                    "sources":[{"name":"notes.md","content":"Inspect this sample"}]})).json()
                root = "trajectories/" + draft["id"] + "/"
                definition = draft["definition"]
                definition["title"] = "A chart of measurements"
                (await c.put(root+"definition", json={"definition":definition, "expected_version":1})).raise_for_status()
                (await c.post(root+"activate")).raise_for_status()
                assert (await c.post(root+"adaptive")).status_code == 422
                assert (await c.put(root+"execution", json={"tools":["human_task"]})).status_code == 422
                (await c.put(root+"execution", json={"tools":["check_text"]})).raise_for_status()
                step = spec("check_text", input_id=draft["sources"][0]["id"], max_words=10)
                (await c.post(root+"actions", json=step.dict())).raise_for_status()
                assert (await c.post(root+"adaptive")).status_code == 202
                worker.pool.shutdown(wait=True)
                t = (await c.post(root+"observations", json={"detail":"The chart is incomplete.", "lesson":"Collect all values."})).json()
                (await c.post(root+"lessons/"+t["lessons"][0]["id"]+"/accepted")).raise_for_status()
                t = (await c.get(root+"export")).json()
                assert [d["version"] for d in t["definitions"]] == [1,2]
                assert t["lesson_decisions"][0]["decision"] == "accepted"
                assert t["tool_receipts"][0]["body"]["measurements"]["passed"]
                assert t["plan_history"][0]["body"]["action_ids"] == [t["actions"][0]["id"]]
                assert "api_key" not in t
        finally:
            worker.shutdown()
    asyncio.run(verify())


def test_v1_database_preserves_existing_commitment_on_upgrade(tmp_path):
    directory = tmp_path / "legacy"
    directory.mkdir()
    with sqlite3.connect(directory / "trajectory.db") as conn:
        conn.executescript("""
            CREATE TABLE trajectories (
                id TEXT PRIMARY KEY, original_request TEXT NOT NULL, definition TEXT NOT NULL,
                version INTEGER NOT NULL, generation INTEGER NOT NULL, status TEXT NOT NULL, activity TEXT NOT NULL,
                strategy TEXT, schedule_minutes INTEGER, next_review TEXT, created_at TEXT, updated_at TEXT,
                closed_at TEXT, closing_note TEXT);
            INSERT INTO trajectories VALUES ('old', 'A goal', '{"title":"Keep this"}', 1, 4, 'COMMITTED',
                'paused', '', 0, NULL, '2026-01-01', '2026-01-01', NULL, NULL);
            PRAGMA user_version=1;
        """)
    saved = Store(directory).snapshot("old")
    assert saved["activity"] == "paused" and saved["generation"] == 4
    assert not saved["execution_policy"]["tools"] and not saved["tool_receipts"]
    with Store(directory).connection() as conn:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 2
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("INSERT INTO trajectories SELECT 'other',original_request,definition,version,generation,status,"
                         "activity,strategy,schedule_minutes,next_review,created_at,updated_at,closed_at,closing_note FROM trajectories")


def test_retry_is_bounded_and_unsatisfied_draft_stops_the_pass(rt):
    tid, source = active(rt)
    rt.engine.add_action(tid, spec("draft_document"))
    rt.engine.add_action(tid, spec("check_text", input_id=source, max_words=3))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["draft_document","check_text"], max_words=2))
    rt.reasoner.available = True
    calls = []

    def generate(contract, purpose, context, task):
        calls.append(purpose)
        return ArtifactOutput(title="Draft", markdown="Still too long.")

    rt.reasoner.generate = generate
    t = run(rt,tid)
    assert calls == ["artifact","artifact"]
    assert not t["tool_receipts"][0]["body"]["measurements"]["passed"]
    assert [a["status"] for a in t["actions"]] == ["awaiting_evidence","queued"]
    assert t["status"] == "COMMITTED"


def test_expired_worker_during_dispatch_does_not_strand_running_action(rt):
    tid, _ = active(rt)
    rt.engine.add_action(tid, spec("draft_document"))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["draft_document"]))
    rt.reasoner.available = True

    def generate(contract, purpose, context, task):
        with rt.store.connection(write=True) as conn:
            conn.execute("UPDATE runs SET lease_until='2000-01-01' WHERE id=?", (task["id"],))
        return ArtifactOutput(title="Late draft", markdown="This should be discarded.")

    rt.reasoner.generate = generate
    t = run(rt,tid)
    assert t["runs"][0]["status"] == "interrupted" and not t["artifacts"]
    assert t["actions"][0]["status"] == "queued" and t["activity"] == "blocked"

def test_saving_local_only_schedule_does_not_enable_model_calls(rt, monkeypatch):
    tid, _ = active(rt)
    rt.reasoner.available = True
    rt.engine.schedule(tid, 15, review_with_ai=False)
    rt.engine.add_observation(tid, ObservationInput(detail="New information."))
    assert not due(rt, tid, monkeypatch)["runs"]
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["find_passages"], scheduled=True))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["find_passages"], scheduled=False))
    assert not due(rt, tid, monkeypatch)["runs"]
    with pytest.raises(ValidationError):
        ExecutionPolicy(tools=["find_passages"], scheduled="yes")
    with pytest.raises(ValidationError):
        ExecutionPolicy(tools=["find_passages"], max_actions=1.5)
