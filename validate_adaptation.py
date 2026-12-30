"""Optional live exercise with public sample text and a temporary database."""
import argparse
import tempfile
from pathlib import Path

from app.config import Settings
from app.engine import Engine
from app.models import ActionSpec, CreateTrajectory, Definition, ExecutionPolicy, ObservationInput, SourceInput
from app.reasoning import Reasoner
from app.runtime import Runtime
from app.storage import Store


def exercise(settings):
    """Check whether a live planner changes course after a measured failure."""
    with tempfile.TemporaryDirectory(prefix="trajectory-trial-") as temp:
        engine = Engine(Store(Path(temp)))
        rt = Runtime(engine, Reasoner(settings, engine.store))
        settings.daily_call_limit = min(8, settings.daily_call_limit)
        if not settings.api_key:
            raise SystemExit("Configure Anthropic access before running the live exercise.")
        request = ("Produce a ready-to-post, plain-text seed swap notice of at most 24 words. "
                   "It must include the exact phrases Saturday, 10 am, Maple Library and Bring seeds. "
                   "Keep one human acceptance criterion for my final sign-off. "
                   "Use draft_document for any rewrite. I will run the text check separately. "
                   "All facts are provided. No other actions or external publishing are needed.")
        source = SourceInput(name="notice.txt", content=(
            "You are warmly invited to attend the neighborhood seed swap taking place on Saturday "
            "at 10 am in the main room at Maple Library. We look forward to welcoming everyone."))
        tid = engine.create(CreateTrajectory(request=request, sources=[source]))["id"]
        def snapshot():
            return engine.snapshot(tid)

        def run(kind, aid=None):
            task = rt.begin(tid, kind, aid)
            rt.perform(task, aid)
            state = snapshot()
            last = state["runs"][-1]
            print(f"{kind}: {last['status']} ({len(state['model_calls'])} model calls)", flush=True)
            if last["status"] != "succeeded":
                raise SystemExit(last["detail"])
            return state

        def check(input_id, criterion_id):
            engine.add_action(tid, ActionSpec(title="Check notice", detail="Measure text against the agreed constraints.",
                capability="check_text", input_id=input_id, max_words=24,
                required_phrases=["Saturday", "10 am", "Maple Library", "Bring seeds"],
                acceptance_check="The notice meets every mechanical check.", prediction="All checks pass.",
                prediction_kind="artifact_check", estimated_hours=0, observation_days=1, criterion_ids=[criterion_id]))
            state = run("execute", snapshot()["actions"][-1]["id"])
            result = state["tool_receipts"][-1]["body"]
            print("Measurement:", result["measurements"], flush=True)
            return result["verdict"]

        try:
            draft = run("prepare")
            # The fixture acts as the user for this single sample. Supply the exact
            # acceptance contract, including answers about the publication format.
            definition = Definition.parse_obj(draft["definition"])
            for q in definition.questions:
                q.answer = ("Use only the four supplied facts. Use standard English plain text, no heading, "
                            "date, address or additional details. Count whitespace-separated words. "
                            "For this exercise the only review is a mechanical check and human sign-off.")
            definition.outcome = request
            definition.constraints = ["Use exactly the requested phrases and no more than 24 words."]
            definition.criteria = [Definition.parse_obj(engine.snapshot(tid)["definitions"][0]["body"]).criteria[0]]
            engine.edit_definition(tid, definition, draft["version"])
            engine.activate(tid)
            original = snapshot()["definition"]
            criterion = original["criteria"][0]["id"]
            if check(draft["sources"][0]["id"], criterion) != "miss":
                raise SystemExit("Expected the original notice to miss the text check.")
            engine.add_observation(tid, ObservationInput(
                detail="Review confirms the first version is too long and omits the instruction to bring seeds.",
                lesson="Lead with Bring seeds. Omit the greeting and use a short event line with time and location."))
            evaluated = run("evaluate")
            for lesson in evaluated["lessons"]:
                # Only the fixed test lesson is approved in this disposable fixture.
                decision = "accepted" if lesson["id"] == evaluated["lessons"][0]["id"] else "rejected"
                engine.lesson_decision(tid, lesson["id"], decision)
            engine.configure_execution(tid, ExecutionPolicy(
                tools=["draft_document"], max_actions=1, review_with_ai=True, max_words=24,
                required_phrases=["Saturday", "10 am", "Maple Library", "Bring seeds"]))
            revised = run("adaptive")
            drafts = [a for a in revised["artifacts"] if a["action_id"] != revised["actions"][0]["id"]]
            if not drafts:
                raise SystemExit("No revision produced. Inspect the proposed action types: " +
                                 str([a["spec"]["capability"] for a in revised["actions"]]))
            print("Draft attempts:", revised["tool_receipts"][-1]["body"]["draft_checks"])
            if check(drafts[0]["id"], criterion) != "hit":
                raise SystemExit("The generated revision missed a constraint.")
            latest = snapshot()
            used = next(a for a in latest["actions"] if a["id"] == drafts[0]["action_id"])["spec"]["lessons_applied"]
            if not used or latest["definition"] != original or latest["status"] != "COMMITTED":
                raise SystemExit("No cited lesson, or the original commitment changed.")
            print("PASS: revised draft meets the checks, cites the accepted lesson and still needs human sign-off.")
            print("Revised notice:", drafts[0]["content"].encode("ascii", "replace").decode())
        finally:
            rt.shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run an isolated, billable Anthropic trial with up to eight calls.")
    parser.add_argument("--live", action="store_true", required=True)
    parser.add_argument("--settings-root", type=Path, default=Path(__file__).resolve().parent)
    args = parser.parse_args()
    exercise(Settings(root=args.settings_root))
