"""Scheduled work, scoped evidence and backup recovery in isolated databases."""
import asyncio
import base64
import io
import shutil
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import httpx
import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from validate_sustained import exercise, verify_slots
from app.backup import Backups
from app.engine import Engine, EngineError
from app.main import create_app
from app.models import (ConflictInput, Evaluation, ExecutionPolicy, ObservationInput,
                        PDFInput, SourceInput)
from app.operations import reservations, usage
from app.pdf_text import convert
from app.reasoning import Reasoner
from app.runtime import Runtime
from app.storage import Store, now
from test_adaptive import NoAI, active, due, rt, run, spec
from test_research import settings, QUERY, WEB


def test_long_trial_requires_interactive_confirmation(monkeypatch):
    import io
    import validate_sustained as trial

    calls = []
    monkeypatch.setattr(trial, "exercise", lambda directory, mode: calls.append(mode))
    stream = io.StringIO("START\n")
    monkeypatch.setattr(trial.sys, "stdin", stream)
    with pytest.raises(SystemExit) as error:
        trial.main(["--watch"])
    assert error.value.code == 2 and not calls
    monkeypatch.setattr(stream, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda prompt: "")
    trial.main(["--watch"])
    assert not calls
    monkeypatch.setattr("builtins.input", lambda prompt: "START")
    trial.main(["--watch"])
    assert calls == ["watch"]


def test_offline_trial_resumes_without_a_second_early_action(tmp_path):
    path = tmp_path / "trial"
    first = exercise(path, "once")
    assert first["hits"] == first["receipts"] == first["checks"] == 1
    second = exercise(path, "once")
    assert second["starts"] == 2 and second["receipts"] == 1 and not second["provider_calls"]
    assert exercise(path, "report") == second
    other = tmp_path / "ordinary"
    Store(other)
    with pytest.raises(RuntimeError, match="unrelated"):
        exercise(other, "once")


def test_trial_report_preserves_files_and_reads_live_wal(tmp_path):
    path = tmp_path / "trial"
    exercise(path, "once")
    db = path / "trajectory.db"
    marker = path / ".offline-trial"
    writer = Store(path)
    tid = writer.list()[0]["id"]
    with writer.connection() as live:
        # Deliberately keep the latest event in the WAL until after reporting.
        live.execute("PRAGMA wal_autocheckpoint=0")
        writer.event(live, tid, "trial_started", "Test restart.")
        before = db.read_bytes(), db.stat().st_mtime_ns, marker.stat().st_mtime_ns
        assert exercise(path, "report")["starts"] == 2
        assert before == (db.read_bytes(), db.stat().st_mtime_ns, marker.stat().st_mtime_ns)
    reader = Store(path, read_only=True)
    with reader.connection() as conn, pytest.raises(sqlite3.OperationalError):
        conn.execute("PRAGMA user_version=4")
    with pytest.raises(RuntimeError, match="read-only"), reader.connection(write=True):
        pass


def test_trial_detects_cadence_and_receipt_mismatch(tmp_path):
    path = tmp_path / "trial"
    exercise(path, "once")
    store = Store(path)
    tid = store.list()[0]["id"]
    snapshot = store.snapshot(tid)
    verify_slots(snapshot)
    snapshot["schedule_checks"][0]["missed"] += 1
    with pytest.raises(RuntimeError, match="cadence"):
        verify_slots(snapshot)
    snapshot = store.snapshot(tid)
    snapshot["tool_receipts"][0]["run_id"] = "different-run"
    with pytest.raises(RuntimeError, match="receipt"):
        verify_slots(snapshot)
    snapshot = store.snapshot(tid)
    snapshot["next_review"] = snapshot["schedule_checks"][0]["created_at"]
    with pytest.raises(RuntimeError, match="drifted"):
        verify_slots(snapshot)


def test_watch_checks_all_slots_after_real_scheduler_start(tmp_path, monkeypatch):
    # Exercise the same scheduler thread with an accelerated poll and a controlled
    # clock in a temporary directory. The multi-day fixture is separate.
    from datetime import datetime, timedelta, timezone
    import threading
    import time
    import validate_sustained as trial

    clock = [datetime(2026, 1, 1, 21, 0, tzinfo=timezone.utc)]
    stamp = lambda: clock[0].isoformat(timespec="microseconds")
    for module in ("storage", "runtime", "engine"):
        monkeypatch.setattr("app." + module + ".now", stamp)
    monkeypatch.setattr(trial, "now", stamp)
    path = tmp_path / "isolated"
    exercise(path, "once")
    started = threading.Event()
    previous = Runtime.start

    def accelerated(worker):
        # Advance the next slot only when the previous receipt is committed.
        def wait_for_slot(seconds):
            if worker.stop.is_set():
                return True
            with worker.store.connection() as conn:
                conn.execute("BEGIN")
                count = conn.execute("SELECT count(*) FROM tool_receipts").fetchone()[0]
                running = conn.execute("SELECT 1 FROM runs WHERE status='running'").fetchone()
            if count >= trial.COUNT or running:
                time.sleep(0.005)
                return worker.stop.is_set()
            clock[0] = datetime(2026, 1, 1, 21, 2, tzinfo=timezone.utc) + timedelta(hours=count + 2)
            return worker.stop.is_set()
        monkeypatch.setattr(worker.stop, "wait", wait_for_slot)
        previous(worker)
        started.set()

    class Poll:
        def __init__(self):
            self.deadline = time.monotonic() + 45

        def sleep(self, seconds):
            assert time.monotonic() < self.deadline
            time.sleep(0.02)

    monkeypatch.setattr(Runtime, "start", accelerated)
    monkeypatch.setattr(trial, "time", Poll())
    result = exercise(path, "watch")
    assert started.is_set() and result["missed_intervals"] == 2
    assert result["elapsed_seconds"] == 65 * 3600 + 120
    assert result["checks"] == result["unique_actions"] == result["hits"] == 64
    assert not result["provider_calls"] and result["starts"] == 2
    assert exercise(path, "report") == result


def local(rt):
    tid, source = active(rt)
    rt.engine.add_action(tid, spec("check_text", input_id=source, max_words=10))
    rt.engine.schedule(tid, 15, False)
    rt.engine.configure_execution(tid, ExecutionPolicy(scheduled=True, tools=["check_text"]))
    with rt.store.connection(write=True) as conn:
        conn.execute("UPDATE trajectories SET next_review='2026-01-01T14:00:00.000000+00:00'")
    return tid


def test_dual_schedulers_coalesce_downtime_without_drift(rt, monkeypatch):
    tid = local(rt)
    other = Runtime(Engine(Store(rt.store.directory)), NoAI())
    monkeypatch.setattr("app.runtime.now", lambda:"2026-01-03T14:04:00.000000+00:00")
    for worker in [rt, other]:
        monkeypatch.setattr(worker, "_dispatch", worker.perform)
    try:
        with ThreadPoolExecutor(2) as pool:
            list(pool.map(lambda worker: worker.tick(), [rt,other]))
        saved = rt.engine.snapshot(tid)
        assert len(saved["runs"]) == len(saved["schedule_checks"]) == len(saved["tool_receipts"]) == 1
        assert saved["schedule_checks"][0]["missed"] == 192
        assert saved["next_review"] == "2026-01-03T14:15:00.000000+00:00"
        assert saved["runs"][0]["id"] == saved["schedule_checks"][0]["run_id"]
    finally:
        other.shutdown()


def test_no_lost_due_slot_on_transaction_failure(rt, monkeypatch):
    tid = local(rt)
    before = rt.engine.snapshot(tid)
    monkeypatch.setattr("app.runtime.now", lambda:"2026-01-02T00:00:01.000000+00:00")
    with rt.store.connection(write=True) as conn:
        conn.execute("""CREATE TRIGGER fault BEFORE INSERT ON schedule_checks
                       BEGIN SELECT RAISE(ABORT, 'test error'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        rt.tick()
    after = rt.engine.snapshot(tid)
    assert after["next_review"] == before["next_review"] and not after["runs"]
    assert after["activity"] != "running"


@pytest.mark.parametrize("provider", ["search","model"])
def test_three_day_schedule_crosses_utc_reset_without_replay(tmp_path, monkeypatch, provider):
    cfg = settings(tmp_path)
    cfg.api_key = "mock-key"
    cfg.daily_call_limit = cfg.search_limit = 1
    clock = ["2026-01-01T15:07:00.000000+00:00"]
    for module in ("storage", "runtime", "reasoning", "engine", "research", "operations"):
        monkeypatch.setattr("app." + module + ".now", lambda:clock[0])
    calls = []

    def request(*args, **kwargs):
        calls.append(clock[0])
        return httpx.Response(200,json={"content":[{"type":"tool_use","name":"return_result",
                                                   "input":{"title":"Output","markdown":"A revised memo."}}]})

    monkeypatch.setattr(httpx,"post",request)
    monkeypatch.setattr("app.runtime.brave_search",lambda key, query:calls.append(clock[0]) or [])
    tool = WEB if provider=="search" else "draft_document"
    for day in (1,2,3):
        store = Store(cfg.data_dir)
        worker = Runtime(Engine(store), Reasoner(cfg,store), cfg)
        monkeypatch.setattr(worker, "_dispatch", worker.perform)
        try:
            if day == 1:
                tid, _ = active(worker)
                worker.engine.schedule(tid,15,False)
                worker.engine.configure_execution(tid, ExecutionPolicy(tools=[tool],scheduled=True,
                    search_queries=[QUERY] if provider=="search" else [],max_actions=1))
                for _ in range(3):
                    worker.engine.add_action(tid,spec(tool,query=QUERY) if provider=="search" else spec(tool))
                with store.connection(write=True) as conn:
                    conn.execute("UPDATE trajectories SET next_review='2026-01-01T15:00:00.000000+00:00'")
            clock[0] = f"2026-01-0{day}T15:07:00.000000+00:00"
            worker.tick()
            assert len(calls) == day
            clock[0] = f"2026-01-0{day}T15:17:00.000000+00:00"
            worker.tick()
            state = store.snapshot(tid)
            assert len(state["tool_receipts"]) == day
            assert len({r["action_id"] for r in state["tool_receipts"]}) == day
            if day < 3:
                assert state["activity"] == "waiting_for_budget"
                assert state["next_review"].startswith(f"2026-01-0{day+1}T00:00:00")
                assert state["runs"][-1]["status"] == "deferred"
                clock[0] = f"2026-01-0{day}T23:59:59.000000+00:00"
                worker.tick()
                assert store.snapshot(tid)["runs"] == state["runs"]
            else:
                assert state["status"] == "COMMITTED"
                with store.connection() as conn:
                    assert [row[provider] for row in usage(conn)[:3]] == [1,1,1]
            assert len(calls) == day
        finally:
            worker.shutdown()


def test_interrupted_paid_draft_does_not_requeue(rt, tmp_path, monkeypatch):
    cfg = settings(tmp_path)
    cfg.api_key = "offline"
    cfg.daily_call_limit = 2
    rt.reasoner = Reasoner(cfg,rt.store)
    tid,_ = active(rt)
    rt.engine.add_action(tid,spec("draft_document"))
    rt.engine.schedule(tid,15,False)
    rt.engine.configure_execution(tid,ExecutionPolicy(tools=["draft_document"],scheduled=True))
    def interrupt(*args, **kwargs):
        rt.engine.pause(tid)
        return httpx.Response(200,json={"content":[{"type":"tool_use","name":"return_result",
                             "input":{"title":"Draft","markdown":"Late text"}}]})
    monkeypatch.setattr(httpx,"post",interrupt)
    first = due(rt,tid,monkeypatch)
    assert first["actions"][0]["status"] == "failed"
    rt.engine.resume(tid)
    result = due(rt,tid,monkeypatch)
    assert not result["artifacts"] and len(result["model_calls"]) == 1


def test_source_only_contract_and_stable_review_ids(rt, tmp_path, monkeypatch):
    cfg = settings(tmp_path)
    cfg.api_key = "offline"
    rt.reasoner = Reasoner(cfg, rt.store)
    tid, first = active(rt)
    rt.engine.add_source(tid, SourceInput(name="Changes.txt", content="A different deadline"))
    second = rt.engine.snapshot(tid)["sources"][-1]["id"]
    schemas = []

    def respond(*args, **kwargs):
        schemas.append(set(kwargs["json"]["tools"][0]["input_schema"]["properties"]))
        proposal = {"summary":"Two dates", "conflicts":[
            {"source_a":first,"source_b":second,"issue":"The deadlines differ."}]}
        return httpx.Response(200, json={"content":[
            {"type":"tool_use","name":"return_result","input":proposal}]})

    monkeypatch.setattr(httpx, "post", respond)
    held = run(rt, tid, "evaluate")
    assert schemas == [{"conflicts","summary"}]
    assert held["evidence_conflicts"][0]["origin"] == "model"
    assert set(held["evidence_reviews"][0]["body"]["source_ids"]) == {first, second}
    assert not rt._unevaluated(held)
    # Detect new material by ID even if the clock went backwards.
    monkeypatch.setattr("app.engine.now", lambda: "2020-01-01T00:00:00.000000+00:00")
    rt.engine.add_source(tid, SourceInput(name="Update.txt", content="Latest board decision"))
    assert rt._unevaluated(rt.engine.snapshot(tid))


def test_scheduled_planning_does_not_spend_unusable_single_call(rt, tmp_path, monkeypatch):
    cfg = settings(tmp_path)
    cfg.api_key = "offline"
    cfg.daily_call_limit = 1
    rt.reasoner = Reasoner(cfg, rt.store)
    tid, _ = active(rt)
    rt.engine.schedule(tid, 15, True)
    monkeypatch.setattr(httpx, "post", lambda *a, **k: pytest.fail("No paid request expected"))
    held = due(rt, tid, monkeypatch)
    assert held["activity"] == "blocked" and not held["model_calls"]
    assert "two daily" in held["runs"][-1]["detail"]


def test_daily_cutoff_during_revision_needs_human_retry(rt, tmp_path, monkeypatch):
    cfg = settings(tmp_path)
    cfg.api_key = "offline"
    cfg.daily_call_limit = 1
    rt.reasoner = Reasoner(cfg, rt.store)
    tid, _ = active(rt)
    rt.engine.add_action(tid, spec("draft_document"))
    rt.engine.schedule(tid, 15, False)
    rt.engine.configure_execution(tid, ExecutionPolicy(
        tools=["draft_document"], scheduled=True, required_phrases=["Missing phrase"]))
    def respond(*args, **kwargs):
        return httpx.Response(200, json={"content":[{"type":"tool_use","name":"return_result",
                             "input":{"title":"Draft","markdown":"First attempt"}}]})
    monkeypatch.setattr(httpx, "post", respond)
    held = due(rt, tid, monkeypatch)
    assert held["activity"] == "blocked" and len(held["model_calls"]) == 1
    assert held["actions"][0]["status"] == "failed"
    assert "paid step" in held["runs"][-1]["detail"]
    assert len(due(rt, tid, monkeypatch)["runs"]) == 1


def test_backup_rollback_preserves_spend_and_history(rt,tmp_path,monkeypatch):
    rt.research.settings = settings(tmp_path)
    tid, _ = active(rt)
    manager = Backups(rt.store)
    name = manager.create()
    rt.engine.add_action(tid,spec(WEB,query=QUERY))
    monkeypatch.setattr("app.runtime.brave_search",lambda *a:[])
    run(rt,tid,"execute",rt.engine.snapshot(tid)["actions"][0]["id"])
    with pytest.raises(EngineError,match="Pause"):
        manager.restore(manager.preview(name)["preview"])
    rt.engine.pause(tid)
    stale = manager.preview(name)
    rt.engine.add_observation(tid,ObservationInput(detail="New after preview"))
    with pytest.raises(EngineError,match="changed"):
        manager.restore(stale["preview"])
    rollback = manager.restore(manager.preview(name)["preview"])["rollback"]
    saved = rt.engine.snapshot(tid)
    assert saved["activity"] == "paused" and not saved["observations"] and not saved["actions"]
    with rt.store.connection() as conn:
        assert reservations(conn,now()[:10],"search") == 1
    manager.restore(manager.preview(rollback)["preview"])
    assert rt.engine.snapshot(tid)["observations"][-1]["detail"] == "New after preview"
    with rt.store.connection(write=True) as conn:
        assert reservations(conn,now()[:10],"search") == 1
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute("DELETE FROM observations")
    clean = Store(tmp_path / "fresh")
    copies = Backups(clean)
    copies.folder.mkdir()
    shutil.copyfile(manager.folder/name,copies.folder/name)
    copies.restore(copies.preview(name)["preview"])
    assert clean.snapshot(tid)["activity"] == "paused"


def test_repeated_restore_never_replays_reserved_actions(rt, tmp_path, monkeypatch):
    cfg = settings(tmp_path)
    cfg.api_key = "offline"
    rt.research.settings = cfg
    rt.reasoner = Reasoner(cfg, rt.store)
    tid, _ = active(rt)
    rt.engine.schedule(tid, 15, False)
    rt.engine.configure_execution(tid, ExecutionPolicy(
        tools=[WEB, "draft_document"], search_queries=[QUERY], scheduled=True))
    rt.engine.add_action(tid, spec(WEB, query=QUERY))
    rt.engine.add_action(tid, spec("draft_document"))
    backups = Backups(rt.store)
    name = backups.create()
    calls = []

    def respond(*args, **kwargs):
        calls.append("model")
        return httpx.Response(200, json={"content":[{"type":"tool_use","name":"return_result",
                             "input":{"title":"Draft","markdown":"Requested text"}}]})
    monkeypatch.setattr(httpx, "post", respond)
    monkeypatch.setattr("app.runtime.brave_search", lambda *args: calls.append("search") or [])
    assert len(due(rt, tid, monkeypatch)["tool_receipts"]) == 2
    for _ in range(2):
        rt.engine.pause(tid)
        backups.restore(backups.preview(name)["preview"])
        rt.engine.resume(tid)
        restored = due(rt, tid, monkeypatch)
        assert [a["status"] for a in restored["actions"]] == ["failed", "failed"]
        assert not restored["tool_receipts"] and calls == ["search","model"]
        with rt.store.connection() as conn:
            assert all(reservations(conn,now()[:10],provider) == 1 for provider in calls)


def test_failed_restore_cannot_change_live_data(rt,monkeypatch):
    tid, _ = active(rt)
    rt.engine.pause(tid)
    manager = Backups(rt.store)
    name = manager.create()
    rt.engine.add_observation(tid,ObservationInput(detail="Keep this record"))
    before = rt.engine.snapshot(tid)
    replace = manager._replace

    def fail_after_changes(conn, source):
        replace(conn, source)
        raise sqlite3.OperationalError("simulated interrupted restore")

    monkeypatch.setattr(manager,"_replace",fail_after_changes)
    with pytest.raises(EngineError, match="previous workspace"):
        manager.restore(manager.preview(name)["preview"])
    assert rt.engine.snapshot(tid) == before
    with rt.store.connection(write=True) as conn, pytest.raises(sqlite3.IntegrityError):
        conn.execute("DELETE FROM observations")
    with (manager.folder/name).open("ab") as f:
        f.write(b"damage")
    with pytest.raises(EngineError,match="checksum"):
        manager.preview(name)
    with pytest.raises(EngineError):
        manager.preview("../trajectory.db")


def test_restore_cannot_swap_a_different_commitment(rt):
    tid, _ = active(rt)
    backups = Backups(rt.store)
    old = backups.create()
    rt.engine.cancel(tid,"Move on")
    other,_ = active(rt)
    rt.engine.pause(other)
    with pytest.raises(EngineError, match="different commitment"):
        backups.restore(backups.preview(old)["preview"])
    assert rt.engine.snapshot(other)["status"] == "COMMITTED"


def late_pdf():
    pdf = PdfWriter()
    font = DictionaryObject({NameObject("/Type"):NameObject("/Font"),NameObject("/Subtype"):NameObject("/Type1"),
                             NameObject("/BaseFont"):NameObject("/Helvetica")})
    for index in range(1, 25):
        page = pdf.add_blank_page(width=600,height=750)
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"):DictionaryObject({NameObject("/F1"):font})})
        text = "Background material " * 65 if index != 24 else "Concise report deadline is 12 May."
        stream = DecodedStreamObject()
        stream.set_data(f"BT /F1 10 Tf 10 540 Td ({text}) Tj ET".encode())
        page[NameObject("/Contents")] = pdf._add_object(stream)
    raw=io.BytesIO()
    pdf.write(raw)
    return convert(PDFInput(name="minutes.pdf",encoded=base64.b64encode(raw.getvalue()).decode()))


def test_pdf_disagreement_blocks_dispatch_and_resolution_guides_next_action(rt,monkeypatch):
    pdf = late_pdf()
    assert pdf["content"].index("12 May") > 16000
    tid, first = active(rt,pdf["content"],pdf["name"])
    rt.engine.add_source(tid,SourceInput(name="Bulletin.txt",content="Concise report deadline is 18 May."))
    second = rt.engine.snapshot(tid)["sources"][-1]["id"]
    rt.engine.add_action(tid,spec("check_text",input_id=second,required_phrases=["18 May"]))
    rt.engine.schedule(tid,15,True)
    rt.engine.configure_execution(tid,ExecutionPolicy(tools=["check_text"], scheduled=True, review_with_ai=True))
    calls = []
    def evaluate(contract, purpose, context, task):
        assert purpose=="evaluate"
        calls.append(purpose)
        assert "[Page 24]" in context["sources"][0]["content"]
        assert "12 May" in context["sources"][0]["content"] and context["sources"][0]["excerpted"]
        if not context["source_conflicts"]:
            return Evaluation(summary="Different deadlines",conflicts=[
                ConflictInput(source_a=first,source_b=second,issue="Page 24 says 12 May. Bulletin says 18 May.")])
        assert "approved change" in context["source_conflicts"][0]["decision"]
        return Evaluation(summary="Updated bulletin takes precedence.")
    rt.reasoner.available = True
    rt.reasoner.generate = evaluate
    held = due(rt,tid,monkeypatch)
    assert held["activity"]=="waiting_for_user" and not held["artifacts"]
    assert len(due(rt,tid,monkeypatch)["runs"]) == 1 and len(calls) == 1
    with pytest.raises(EngineError,match="conflicting"):
        rt.engine.complete(tid)
    cid = held["evidence_conflicts"][0]["id"]
    rt.engine.resolve_conflict(tid,cid,"Use the bulletin. It records the approved change.")
    with pytest.raises(EngineError):
        rt.engine.resolve_conflict(tid,cid,"Replace decision")
    saved = due(rt,tid,monkeypatch)
    assert saved["tool_receipts"][0]["body"]["verdict"] == "hit"
    assert len(saved["resolutions"]) == 1


def test_operations_api_scoped_conflicts_and_restore(tmp_path):
    async def check():
        app = create_app(settings(tmp_path), NoAI(), start_scheduler=False)
        rt = app.state.runtime
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver/api/") as c:
                tid, first = active(rt)
                assert (await c.post("backups")).status_code == 403
                c.headers["X-Trajectory-Client"] = (await c.get("bootstrap")).json()["token"]
                report = {"day":now()[:10],"model":2,"search":3}
                info = (await c.post("operations/usage",json=report)).json()
                assert info["usage"][0]["reported"] == {"model":2,"search":3}
                assert info["usage"][0]["model"] == 0
                path = f"trajectories/{tid}/conflicts"
                bad = {"source_a":first,"source_b":first,"issue":"Inconsistent numbers"}
                assert (await c.post(path,json=bad)).status_code==422
                assert (await c.post(path,json=dict(bad,source_b="missing"))).status_code==422
                rt.engine.add_source(tid, SourceInput(name="second.md", content="A competing forecast"))
                other = rt.engine.snapshot(tid)["sources"][-1]["id"]
                result = (await c.post(path,json=dict(bad,source_b=other))).json()
                cid = result["evidence_conflicts"][0]["id"]
                (await c.post(f"{path}/{cid}/resolve",json={"reason":"Use the latest report"})).raise_for_status()
                rt.engine.pause(tid)
                name = (await c.post("backups")).json()["name"]
                preview = (await c.post(f"backups/{name}/preview")).json()
                assert preview["current"]["owner"]==tid
                assert (await c.post("restore",json={"preview":preview["preview"]})).status_code==422
                body={"preview":preview["preview"],"confirmation":"RESTORE"}
                assert (await c.post("restore",json=body)).json()["restored"]["activity"]=="paused"
                assert (await c.post("restore",json=body)).status_code==403
        finally:
            rt.shutdown()
    asyncio.run(check())
