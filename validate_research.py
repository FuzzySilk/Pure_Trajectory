"""Optional live CSV adaptation trial. Uses a disposable store and synthetic data."""
import argparse
import re
import tempfile
from pathlib import Path

from app.config import Settings
from app.engine import Engine
from app.models import ActionSpec, CreateTrajectory, ExecutionPolicy, ObservationInput, SourceInput
from app.reasoning import Reasoner
from app.runtime import Runtime
from app.storage import Store


def verify_report(text):
    """Check the sample's measured facts and the known overclaim from the live trial."""
    words = " ".join(text.casefold().replace("*", "").split())
    if len(text.split()) > 60 or not all(term in words for term in ("2 of 3", "c missing", "mean 3")):
        raise SystemExit("The report missed the required coverage, mean or length.")
    if not re.search(r"\bmean 3(?:\.0+)?\b(?!\.\d)", words):
        raise SystemExit("The reported mean disagrees with the measured mean.")
    if re.search(r"\bno (?:further|other|additional) statistics (?:can|may|are)\b", words):
        raise SystemExit("Review the claim about unavailable statistics for the valid subset.")


def verify_review(result):
    """Require a saved review of this run's check, with both original verdicts intact."""
    run_id = result["runs"][-1]["id"]
    receipts = [r for r in result["tool_receipts"] if r["run_id"] == run_id]
    if [r["body"]["tool"] for r in receipts] != ["analyze_sources", "check_text"]:
        raise SystemExit("The adaptive pass did not preserve both execution receipts.")
    check = receipts[1]
    reviewed = any(review["run_id"] == run_id and
                   check["body"]["observation_id"] in review["body"]["observation_ids"]
                   for review in result["evidence_reviews"])
    if not reviewed:
        raise SystemExit("The final review did not include the measured text check.")
    expected = [(result["actions"][0]["id"], "miss"), (check["action_id"], "hit")]
    if [(e["action_id"], e["verdict"]) for e in result["evaluations"]] != expected:
        raise SystemExit("The original miss or measured verdict was lost or superseded.")
    if result["actions"][1]["status"] != "awaiting_evidence" or result["assessments"]:
        raise SystemExit("The analysis must still await the user's assessment.")


def exercise(settings):
    if not settings.api_key:
        raise SystemExit("Configure Anthropic access before running the live exercise.")
    settings.daily_call_limit = min(settings.daily_call_limit, 7)
    settings.brave_key = ""
    with tempfile.TemporaryDirectory(prefix="trajectory-readings-") as folder:
        engine = Engine(Store(folder))
        rt = Runtime(engine, Reasoner(settings, engine.store))
        request = ("Prepare a short, accurate data-quality note about the supplied sensor readings. "
                   "Do not assume blank values are zero. After measuring the data I want an analyze_sources "
                   "report of at most 60 words, then a check_text step on that new report in the same plan. "
                   "Use the exact phrases '2 of 3', 'C missing', and 'mean 3' if supported by the evidence. "
                   "These mechanical checks are prerequisites. I will judge accuracy and sign off separately.")
        draft = engine.create(CreateTrajectory(request=request, sources=[
            SourceInput(name="readings.csv", content="sensor,reading\nA,2\nB,4\nC,")]))
        tid = draft["id"]

        def run(kind, aid=None):
            rt.perform(rt.begin(tid, kind, aid), aid)
            saved = engine.snapshot(tid)
            last = saved["runs"][-1]
            print(kind, last["status"], "model requests", len(saved["model_calls"]), flush=True)
            if kind == "adaptive":
                for event in saved["events"]:
                    if event["kind"] == "schema_retry":
                        print(event["detail"])
                print("Model stages", [(m["purpose"], m["status"]) for m in saved["model_calls"]])
            if last["status"] != "succeeded":
                if kind == "adaptive":
                    print("Committed tools and verdicts",
                          [(r["body"]["tool"], r["body"]["verdict"]) for r in saved["tool_receipts"]])
                raise SystemExit(last["detail"])
            return saved

        try:
            engine.activate(tid)
            engine.add_action(tid, ActionSpec(
                title="Measure sensor coverage", detail="Count blank and valid readings.",
                capability="summarize_csv", input_id=draft["sources"][0]["id"],
                acceptance_check="Measure coverage and mean from the CSV.", prediction="All three sensors reported.",
                estimated_hours=0, observation_days=1, criterion_ids=["outcome"]))
            aid = engine.snapshot(tid)["actions"][0]["id"]
            first = run("execute", aid)
            if "| reading | 2 | 1 | 2 | 3 | 4 |" not in first["artifacts"][0]["content"]:
                raise SystemExit("Unexpected baseline measurement.")
            engine.add_observation(tid, ObservationInput(
                action_id=aid, detail="Sensor C has a blank reading. Only two sensors reported.",
                metric="valid_readings", value=2, verdict="miss",
                lesson="Lead with coverage and the missing sensor. Give the mean of observed values only."))
            reviewed = run("evaluate")
            accepted = reviewed["lessons"][0]["id"]
            for lesson in reviewed["lessons"]:
                engine.lesson_decision(tid, lesson["id"], "accepted" if lesson["id"] == accepted else "rejected")
            engine.configure_execution(tid, ExecutionPolicy(
                tools=["analyze_sources", "check_text"], max_actions=2, review_with_ai=True))
            run("adaptive")
            result = Store(folder).snapshot(tid)
            tools = [a["spec"]["capability"] for a in result["actions"][1:]]
            if tools != ["analyze_sources", "check_text"] or len(result["artifacts"]) != 3:
                raise SystemExit("The two requested steps were not performed in order. Tools proposed " + str(tools))
            report = result["artifacts"][1]
            text = report["content"].casefold()
            print("Revised report", text.encode("ascii", "replace").decode(), flush=True)
            check = result["tool_receipts"][-1]["body"]
            if check["input_id"] != report["id"] or check["verdict"] != "hit":
                raise SystemExit("Output or input link failed verification.")
            verify_report(text)
            uses = result["actions"][1]["spec"]["lessons_applied"]
            if (accepted not in [u["lesson_id"] for u in uses] or result["status"] != "COMMITTED"
                    or result["definition"] != draft["definition"]):
                raise SystemExit("Missing lesson attribution or changed commitment.")
            verify_review(result)
            print("PASS. The linked check and final review persisted. The lesson was applied. Human review remains open.")
        finally:
            rt.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Isolated Anthropic trial with up to seven billable requests.")
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--settings-root", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    exercise(Settings(root=args.settings_root))
