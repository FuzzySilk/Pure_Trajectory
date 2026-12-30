"""Research, extraction, review coverage, and recovery using isolated workspaces."""
import asyncio
import base64
import io
import json
import sqlite3
from contextlib import closing

import httpx
import pytest
from pydantic import ValidationError
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.config import Settings
from app.engine import Engine, EngineError
from app.main import create_app
from app.models import (ArtifactOutput, Critique, Evaluation, ExecutionPolicy, ObservationInput,
                        PDFInput, Plan, SettingsInput)
from app.pdf_text import convert
from app.reasoning import Reasoner
from app.research import public_url
from app.runtime import Runtime
from app.storage import Store
from test_adaptive import NoAI, active, due, rt, run, spec
from validate_research import verify_report, verify_review


QUERY = "Python CSV library"
WEB = "brave_search"


def settings(tmp_path):
    config = Settings(root=tmp_path, data_dir=tmp_path / "db")
    config.brave_key = "dummy-for-testing"
    config.search_limit = 1
    return config


def test_settings_preserve_other_keys_and_disclose_no_values(tmp_path, monkeypatch):
    monkeypatch.delenv("BRAVE_SEARCH_API_KEY", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "environment-only")
    env = tmp_path / ".env"
    env.write_text("# Configuration\nBRAVE_SEARCH_API_KEY=dummy-brave\nOTHER_KEY=dummy-other\n")
    cfg = Settings(root=tmp_path)
    cfg.save(SettingsInput(model="model-1", daily_call_limit=10))
    assert "environment-only" not in env.read_text()
    assert "OTHER_KEY=dummy-other" in env.read_text()
    assert Settings(root=tmp_path).brave_key == "dummy-brave"
    assert "dummy" not in json.dumps(cfg.public())


def test_search_preview_export_and_user_findings(tmp_path, monkeypatch):
    def search(url, **kwargs):
        assert url == "https://api.search.brave.com/res/v1/web/search"
        assert kwargs["headers"]["X-Subscription-Token"] == "dummy-for-testing"
        assert kwargs["params"]["q"] == QUERY and kwargs["follow_redirects"] is False
        assert "Only three words" not in str(kwargs)
        row = {"url": "https://docs.example.org/csv", "title": "Ephemeral &amp; temporary",
               "description": "untrusted preview"}
        return httpx.Response(200, json={"web":{"results":[row, row, {"url":"javascript:alert(1)"}]}})

    monkeypatch.setattr(httpx, "get", search)

    async def check():
        app = create_app(settings(tmp_path), NoAI(), start_scheduler=False)
        worker = app.state.runtime
        try:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver/api/") as c:
                boot = await c.get("bootstrap")
                assert boot.json()["settings"]["search_connected"] and "dummy-for-testing" not in boot.text
                c.headers["X-Trajectory-Client"] = boot.json()["token"]
                tid, _ = active(worker)
                root = "trajectories/" + tid + "/"
                result = await c.post(root + "actions", json=spec(WEB, query=QUERY).dict())
                aid = result.json()["actions"][0]["id"]
                path = root + "actions/" + aid + "/"
                note = {"url":"https://docs.example.org/csv", "note":"I confirmed the delimiter."}
                assert (await c.post(path + "notes", json=note)).is_error
                (await c.post(path + "execute")).raise_for_status()
                worker.pool.shutdown(wait=True)
                results = (await c.get(path + "results")).json()["results"]
                assert len(results) == 1 and results[0]["title"] == "Ephemeral & temporary"
                assert "docs.example.org" not in (await c.get(root + "export")).text
                assert (await c.post(path + "notes", json=dict(note, url="file:///not-a-web-url"))).status_code == 422
                (await c.post(path + "notes", json=note)).raise_for_status()
                export = await c.get(root + "export")
                assert all(secret not in export.text for secret in ("Ephemeral", "untrusted preview", "dummy-for-testing"))
                saved = export.json()
                assert len(saved["search_calls"]) == 1 and not saved["artifacts"]
                assert saved["tool_receipts"][0]["body"]["measurements"]["results"] == 1
                assert saved["actions"][0]["status"] == "awaiting_evidence"
                assert note["url"] in saved["observations"][-1]["detail"]
                assert saved["observations"][-1]["origin"] == "human"
                assert "untrusted preview" not in str(worker.context(tid))
                (await c.post(root + "cancel", json={"reason":"Finished testing"})).raise_for_status()
                with pytest.raises(EngineError):
                    worker.research.get(tid, aid)
        finally:
            worker.shutdown()

    asyncio.run(check())


def test_public_urls_only():
    assert public_url("https://docs.example.org/")
    for url in ("file:///tmp/data", "https://user:pass@example.org", "//example.org",
                "https://localhost", "http://example.com:8000/", "https://exa\nmple.org"):
        assert not public_url(url)


def test_exact_query_approval_and_missing_key(rt, tmp_path, monkeypatch):
    tid, _ = active(rt)
    rt.engine.add_action(tid, spec(WEB, query=QUERY))
    aid = rt.engine.snapshot(tid)["actions"][0]["id"]
    with pytest.raises(EngineError, match="BRAVE_SEARCH_API_KEY"):
        rt.begin(tid, "execute", aid)
    assert WEB not in [t["id"] for t in rt.context(tid)["tools"]]
    with pytest.raises(ValidationError):
        ExecutionPolicy(tools=[WEB])
    with pytest.raises(ValidationError):
        spec(WEB, query="a " * 76)
    rt.research.settings = settings(tmp_path)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=[WEB], search_queries=[QUERY.lower()]))
    calls = []
    monkeypatch.setattr("app.runtime.brave_search", lambda key, q: calls.append(q) or [])
    assert run(rt, tid)["actions"][0]["status"] == "queued" and not calls
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=[WEB], search_queries=[QUERY]))
    assert run(rt, tid)["tool_receipts"][0]["body"]["automatic"]
    assert calls == [QUERY]
    with pytest.raises(EngineError):
        rt.research.get("different", aid)
    monkeypatch.setattr("app.research.time.monotonic", lambda: 10**14)
    with pytest.raises(EngineError, match="expired"):
        rt.research.get(tid, aid)


def test_schedule_restart_limit_and_restore(tmp_path, rt, monkeypatch):
    config = settings(tmp_path)
    rt.research.settings = config
    tid, _ = active(rt)
    rt.engine.schedule(tid, 15, False)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=[WEB], scheduled=True, search_queries=[QUERY]))
    calls = []
    monkeypatch.setattr("app.runtime.brave_search", lambda key, q: calls.append(q) or [])
    rt.engine.add_action(tid, spec(WEB, query=QUERY))
    first = due(rt, tid, monkeypatch)
    assert len(first["tool_receipts"]) == 1
    rt.engine.add_action(tid, spec(WEB, query=QUERY))
    rt.shutdown()
    second = Runtime(Engine(Store(config.data_dir)), NoAI(), config)
    try:
        exhausted = due(second, tid, monkeypatch)
        assert exhausted["activity"] == "waiting_for_budget" and "limit" in exhausted["runs"][-1]["detail"]
        second.tick()
        assert len(second.engine.snapshot(tid)["runs"]) == 2 and calls == [QUERY]
        directory = tmp_path / "restored"
        directory.mkdir()
        with second.store.connection() as src, closing(sqlite3.connect(directory / "trajectory.db")) as dest:
            src.backup(dest)
            assert dest.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    finally:
        second.shutdown()
    restored = Runtime(Engine(Store(directory)), NoAI(), config)
    try:
        assert restored.engine.snapshot(tid)["status"] == "COMMITTED"
        assert restored.engine.snapshot(tid)["activity"] == "waiting_for_budget"
        config.search_limit = 2
        done = due(restored, tid, monkeypatch)
        assert len(done["search_calls"]) == len(done["tool_receipts"]) == 2
        assert len(due(restored, tid, monkeypatch)["runs"]) == 3 and calls == [QUERY, QUERY]
    finally:
        restored.shutdown()


def test_interrupted_search_needs_explicit_retry(rt, tmp_path, monkeypatch):
    config = settings(tmp_path)
    rt.research.settings = config
    tid, _ = active(rt)
    rt.engine.schedule(tid, 15, False)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=[WEB], scheduled=True, search_queries=[QUERY]))
    rt.engine.add_action(tid, spec(WEB, query=QUERY))
    calls = []

    def interrupted(key, q):
        calls.append(q)
        with rt.store.connection(write=True) as conn:
            conn.execute("UPDATE runs SET lease_until='2000-01-01'")
        return [{"title":"late result"}]

    monkeypatch.setattr("app.runtime.brave_search", interrupted)
    snapshot = due(rt, tid, monkeypatch)
    assert snapshot["runs"][0]["status"] == "interrupted" and not snapshot["tool_receipts"]
    assert snapshot["actions"][0]["status"] == "failed"
    rt.shutdown()
    restart = Runtime(Engine(Store(config.data_dir)), NoAI(), config)
    try:
        config.search_limit = 2
        restart.engine.resume(tid)
        assert len(due(restart, tid, monkeypatch)["search_calls"]) == 1 and calls == [QUERY]
    finally:
        restart.shutdown()


def test_provider_errors_do_not_expose_response(rt, tmp_path, monkeypatch):
    rt.research.settings = settings(tmp_path)
    tid, _ = active(rt)
    rt.engine.add_action(tid, spec(WEB, query=QUERY))
    aid = rt.engine.snapshot(tid)["actions"][0]["id"]
    monkeypatch.setattr(httpx, "get", lambda *a, **kw: httpx.Response(429, text="private provider message"))
    saved = run(rt, tid, "execute", aid)
    assert "429" in saved["runs"][0]["detail"] and "private provider" not in str(saved)
    assert len(saved["search_calls"]) == 1 and not saved["tool_receipts"]


def pdf_sample(text=True, password=None):
    doc = PdfWriter()
    page = doc.add_blank_page(width=300, height=200)
    if text:
        font = DictionaryObject({NameObject("/Type"):NameObject("/Font"), NameObject("/Subtype"):NameObject("/Type1"),
                                 NameObject("/BaseFont"):NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"):font})})
        stream = DecodedStreamObject()
        stream.set_data(b"BT /F1 12 Tf 10 90 Td (A small sample) Tj ET")
        page[NameObject("/Contents")] = doc._add_object(stream)
    doc.add_blank_page(width=300, height=200)
    if password:
        doc.encrypt(password)
    raw = io.BytesIO()
    doc.write(raw)
    return PDFInput(name="sample.PDF", encoded=base64.b64encode(raw.getvalue()).decode())


def test_pdf_page_provenance_and_rejections():
    result = convert(pdf_sample())
    assert result["name"] == "sample.PDF.txt" and result["skipped"] == [2]
    assert result["content"].startswith("[Page 1]\nA small sample\n\n[Page 2]") and "encoded" not in result
    with pytest.raises(ValueError, match="selectable"):
        convert(pdf_sample(text=False))
    with pytest.raises(ValueError, match="unlocked"):
        convert(pdf_sample(password="test"))
    with pytest.raises(ValueError, match="valid PDF"):
        convert(PDFInput(name="bad.pdf", encoded="QUJD"))


def test_sample_validation_rejects_known_overclaim_and_inexact_mean():
    report = "2 of 3 reported. C missing. Mean 3."
    verify_report(report)
    with pytest.raises(SystemExit, match="unavailable statistics"):
        verify_report(report + " No further statistics can be derived until sensor C reports.")
    for incorrect in ("30", "3.5"):
        with pytest.raises(SystemExit, match="measured mean"):
            verify_report(report.replace("Mean 3", "Mean " + incorrect))


def test_csv_numeric_facts_are_scoped_and_bounded_for_model_context(rt):
    csv = "id,a,b,c,d,e,f,g,h\nX,2,1,2,3,4,5,6,\nY,4,0,0,0,0,0,0,\nZ,,1,1,1,1,1,1,"
    tid, source = active(rt, csv, "measurements.csv")
    rt.engine.add_action(tid, spec("summarize_csv", input_id=source))
    aid = rt.engine.snapshot(tid)["actions"][0]["id"]
    saved = run(rt, tid, "execute", aid)
    columns = saved["tool_receipts"][0]["body"]["measurements"]["numeric_columns"]
    assert [c["name"] for c in columns] == list("abcdefg")
    assert columns[0] == {"column": 2, "name":"a", "present":2, "empty":1, "min":2, "mean":3, "max":4}
    context = rt.context(tid)["recent_results"][0]
    assert context["input_id"] == source
    assert context["measurements"]["numeric_columns"] == columns[:5]
    assert context["measurements"]["omitted_numeric_columns"] == 2
    old = {"body": {"measurements": {"rows": 2}}}
    assert rt._recent_result(old) == old["body"]


def test_csv_discrepancy_changes_followup_analysis_and_checks_same_plan_output(rt):
    tid, source = active(rt, "sensor,reading\nA,2\nB,4\nC,", "readings.csv")
    first = spec("summarize_csv", input_id=source).copy(update={"prediction":"All three sensors reported."})
    rt.engine.add_action(tid, first)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["summarize_csv", "analyze_sources", "check_text"]))
    initial = run(rt, tid)
    assert "| reading | 2 | 1 | 2 | 3 | 4 |" in initial["artifacts"][0]["content"]
    discrepancy = rt.engine.add_observation(tid, ObservationInput(
        action_id=initial["actions"][0]["id"], metric="valid_readings", value=2, verdict="miss",
        detail="C is blank. Only two sensors reported.", lesson="Report coverage separately from the mean."))
    pending = run(rt, tid)
    assert pending["activity"] == "waiting_for_user" and pending["evaluations"][0]["verdict"] == "miss"
    lesson = pending["lessons"][0]
    assert lesson["body"]["evidence_ids"] == [discrepancy]
    rt.engine.lesson_decision(tid, lesson["id"], "accepted")

    def generate(contract, purpose, context, task):
        if purpose == "evaluate":
            return Evaluation(summary="Checked against the raw measurements.")
        if purpose in ("plan", "critic"):
            assert context["current_pass"]["actions_used"] == 0
            assert context["current_pass"]["action_slots_remaining"] == 2
        if purpose == "plan":
            assert context["accepted_lessons"][0]["id"] == lesson["id"]
            assert discrepancy in [o["id"] for o in context["observations"]]
            return Plan(strategy="Show denominator and report missing readings.", actions=[
                spec("analyze_sources", lessons_applied=[{"lesson_id":lesson["id"],
                     "changed_decision":"State coverage before giving the numeric mean."}]),
                spec("check_text", input_step=1, required_phrases=["2 of 3", "mean 3", "C missing"])])
        if purpose == "critic":
            return Critique(verdict="sound")
        assert purpose == "artifact" and context["selected_action"]["lessons_applied"]
        facts = context["recent_results"][0]["measurements"]["numeric_columns"][0]
        assert facts["present"] == 2 and facts["mean"] == 3 and facts["empty"] == 1
        return ArtifactOutput(title="Coverage report", markdown="2 of 3 reported. C missing. Mean 3.",
                              source_ids=[source])

    rt.reasoner.available = True
    rt.reasoner.generate = generate
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["analyze_sources","check_text"], review_with_ai=True))
    final = run(rt, tid)
    assert final["status"] == "COMMITTED" and final["strategy"].startswith("Show denominator")
    assert final["actions"][-1]["spec"]["output_of"] == final["actions"][-2]["id"]
    assert final["tool_receipts"][-1]["body"]["input_id"] == final["artifacts"][-2]["id"]
    assert final["tool_receipts"][-1]["body"]["verdict"] == "hit"
    assert final["actions"][-2]["status"] == "awaiting_evidence"
    verify_review(final)
    with pytest.raises(SystemExit, match="final review"):
        verify_review(dict(final, evidence_reviews=final["evidence_reviews"][:-1]))
    with pytest.raises(SystemExit, match="measured verdict"):
        verify_review(dict(final, evaluations=final["evaluations"][:-1]))


def test_unusable_future_and_out_of_scope_inputs_rejected(rt):
    tid, source = active(rt)
    check = spec("check_text", input_step=1, max_words=12)
    with pytest.raises(EngineError, match="earlier step"):
        rt.engine.add_action(tid, check)
    with pytest.raises(ValidationError):
        spec("check_text", input_step=1, input_id=source, max_words=12)
    with rt.store.connection(write=True) as conn:
        row = rt.engine.require(conn, tid)
        with pytest.raises(EngineError, match="compatible artifact"):
            rt.engine.store_plan(conn, row, Plan(strategy="Bad dependency", actions=[spec(WEB, query=QUERY), check]))
    rt.engine.add_action(tid, spec("draft_document"))
    aid = rt.engine.snapshot(tid)["actions"][0]["id"]
    rt.engine.add_action(tid, spec("check_text", output_of=aid, max_words=12))
    dependent = rt.engine.snapshot(tid)["actions"][-1]["id"]
    with pytest.raises(EngineError, match="preceding output"):
        rt.begin(tid, "execute", dependent)
    rt.engine.cancel(tid, "New goal")
    other, _ = active(rt)
    with pytest.raises(EngineError):
        rt.engine.add_action(other, spec("find_passages", output_of=aid, query="words"))


def test_tied_timestamps_preserve_plan_order(rt, monkeypatch):
    tid, _ = active(rt)
    monkeypatch.setattr("app.engine.now", lambda: "2026-01-01T00:00:00.000000+00:00")
    ids = iter(["act_z", "act_a", "plan_test"])
    monkeypatch.setattr("app.engine.uid", lambda prefix: next(ids))
    with rt.store.connection(write=True) as conn:
        rt.engine.store_plan(conn, rt.engine.require(conn, tid), Plan(strategy="Draft and verify.", actions=[
            spec("draft_document"), spec("check_text", input_step=1, max_words=10)]))
    assert [a["id"] for a in rt.engine.snapshot(tid)["actions"]] == ["act_z", "act_a"]


def test_measurement_review_cannot_supersede_a_deterministic_check(rt, tmp_path, monkeypatch):
    tid, source = active(rt)
    cfg = settings(tmp_path)
    cfg.api_key = "dummy-model"
    cfg.daily_call_limit = 2
    rt.reasoner = Reasoner(cfg, rt.store)
    rt.engine.add_action(tid, spec("check_text", input_id=source, max_words=4))
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"], review_with_ai=True))
    payloads = []

    def respond(url, **kwargs):
        request = kwargs["json"]
        payloads.append(request)
        context = json.loads(request["messages"][0]["content"])
        assert context["eligible_verdict_ids"] == []
        assert "verdicts" not in request["tools"][0]["input_schema"]["properties"]
        fields = {"summary":"The measured length passed."}
        if len(payloads) == 1:
            fields["verdicts"] = [{"action_id":context["actions"][0]["id"], "verdict":"miss"}]
        return httpx.Response(200, json={"content":[{"type":"tool_use","name":"return_result","input":fields}]})

    monkeypatch.setattr(httpx, "post", respond)
    final = run(rt, tid)
    assert final["runs"][0]["status"] == "succeeded" and len(payloads) == 2
    assert len(final["evidence_reviews"]) == 1
    assert [e["verdict"] for e in final["evaluations"]] == ["hit"]
    assert len(final["artifacts"]) == 1


def test_review_backlog_and_retrieval_beyond_recent_window(rt):
    tid, _ = active(rt)
    old = rt.engine.add_observation(tid, ObservationInput(detail="A qualifying exception.", lesson="Keep exceptions."))
    lid = rt.engine.snapshot(tid)["lessons"][0]["id"]
    rt.engine.lesson_decision(tid, lid, "accepted")
    relevant = rt.engine.add_observation(tid, ObservationInput(detail="Prepare a concise report with exceptions."))
    with rt.store.connection(write=True) as conn:
        for i in range(120):
            conn.execute("INSERT INTO observations VALUES(?,?,?,?,?,?,?,?,?)",
                         (f"obs_{i:03}", tid, None, None, "Other data " * 120, None, None, "human", f"9999-{i:03}"))
    reviewed = []

    def generate(contract, purpose, context, task):
        assert purpose == "evaluate"
        assert len(context["observations"]) <= 60
        assert sum(len(o["detail"]) for o in context["observations"]) <= 45000
        reviewed.extend(context["new_observation_ids"])
        return Evaluation(summary="Review complete")

    rt.reasoner.available = True
    rt.reasoner.generate = generate
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"], review_with_ai=True))
    first = run(rt, tid)
    assert len(first["evidence_reviews"]) == 1 and not first["plan_history"]
    for _ in range(6):
        if not rt._unevaluated(rt.engine.snapshot(tid)):
            break
        run(rt, tid, "evaluate")
    context = rt.context(tid)
    assert len(reviewed) == len(set(reviewed)) == 122 and context["unreviewed_count"] == 0
    assert {old, relevant} <= {o["id"] for o in context["observations"]}
    assert any(o["excerpted"] for o in context["observations"])


def test_v2_policy_and_commitment_upgrade(rt):
    tid, _ = active(rt)
    rt.engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"]))
    with rt.store.connection(write=True) as conn:
        conn.execute("DROP TABLE search_calls")
        conn.execute("PRAGMA user_version=2")
        conn.execute("UPDATE execution_policies SET body=?", (json.dumps({"tools":["check_text"]}),))
    current = Store(rt.store.directory).snapshot(tid)
    assert current["status"] == "COMMITTED" and current["search_calls"] == []
    assert current["execution_policy"]["tools"] == ["check_text"]
    assert current["execution_policy"]["search_queries"] == []


@pytest.mark.parametrize("limit,valid_retry,expected", [(1, True, "failed"), (5, True, "succeeded"), (5, False, "failed")])
def test_schema_retry_is_sanitized_bounded_and_budgeted(tmp_path, rt, monkeypatch, limit, valid_retry, expected):
    tid, _ = active(rt)
    cfg = settings(tmp_path)
    cfg.api_key = "dummy-model"
    cfg.daily_call_limit = limit
    rt.reasoner = Reasoner(cfg, rt.store)
    rt.engine.add_action(tid, spec("analyze_sources"))
    calls = []

    def respond(url, **kwargs):
        context = json.loads(kwargs["json"]["messages"][0]["content"])
        calls.append(context)
        result = {"title":"Report", "markdown":"OK", "sensitive-key":"private text"}
        if len(calls) > 1:
            assert "unknown_field" in context["schema_correction"]
            assert "sensitive-key" not in str(context) and "private text" not in str(context)
            if valid_retry:
                del result["sensitive-key"]
        return httpx.Response(200, json={"content":[{"type":"tool_use","name":"return_result","input":result}]})

    monkeypatch.setattr(httpx, "post", respond)
    done = run(rt, tid, "execute", rt.engine.snapshot(tid)["actions"][0]["id"])
    assert len(calls) == len(done["model_calls"]) == min(limit, 2)
    assert done["runs"][-1]["status"] == expected
    assert len(done["artifacts"]) == int(expected == "succeeded")
    assert "sensitive-key" not in str(done) and "private text" not in str(done)
