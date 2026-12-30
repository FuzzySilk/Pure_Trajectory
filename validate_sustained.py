"""Resumable, offline exercise for sleep, process restarts and UTC day changes."""
import argparse
import json
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

from app.engine import Engine
from app.models import ActionSpec, CreateTrajectory, ExecutionPolicy, Plan, SourceInput
from app.runtime import Runtime
from app.storage import Store, now

DIRECTORY = Path(__file__).resolve().parent / "data" / "sustained-trial"
GOAL = "Verify the hourly offline scheduler with 64 synthetic checks."
COUNT = 64


class LocalOnly:
    available = False

    def generate(self, *args):
        raise RuntimeError("Provider access is disabled for this trial.")


def prepare(directory, *, read_only=False):
    if (directory / "trajectory.db").exists() and not (directory / ".offline-trial").is_file():
        raise RuntimeError("This directory already contains an unrelated database.")
    if not read_only:
        directory.mkdir(parents=True, exist_ok=True)
        (directory / ".offline-trial").touch()
    store = Store(directory, read_only=read_only)
    engine = Engine(store)
    rows = store.list()
    if not rows and not read_only:
        draft = engine.create(CreateTrajectory(request=GOAL, sources=[
            SourceInput(name="fixture.txt", content="Check this unchanged text.")]))
        tid = draft["id"]
        engine.activate(tid)
        engine.schedule(tid, 60, False)
        engine.configure_execution(tid, ExecutionPolicy(tools=["check_text"], scheduled=True, max_actions=1))
        steps = [ActionSpec(capability="check_text", input_id=draft["sources"][0]["id"],
                            title=f"Check {i+1}", detail="Count the fixture words.", max_words=4,
                            acceptance_check="At most four words", prediction="Four words",
                            observation_days=1, estimated_hours=0, criterion_ids=["outcome"])
                 for i in range(COUNT)]
        with store.connection(write=True) as conn:
            row = engine.require(conn, tid, ("COMMITTED",))
            for i in range(0, COUNT, 8):
                engine.store_plan(conn, row, Plan(strategy="One local check per hour.", actions=steps[i:i+8]))
            conn.execute("UPDATE trajectories SET next_review=? WHERE id=?", (now(), tid))
    elif len(rows) == 1 and rows[0]["original_request"] == GOAL:
        tid = rows[0]["id"]
    else:
        raise RuntimeError("Unexpected workspace in the trial directory.")
    if len(store.snapshot(tid)["actions"]) != COUNT:
        raise RuntimeError("Incomplete trial fixture. Preserve it for inspection.")
    return Runtime(engine, LocalOnly()), tid


def verify_slots(state):
    """Check each recorded slot against the original hourly cadence and its own receipt."""
    checks = state["schedule_checks"]
    if not checks:
        return
    due = datetime.fromisoformat(checks[0]["due_at"])
    hour = timedelta(hours=1)
    runs = {r["id"]: r for r in state["runs"]}
    receipts = {r["run_id"]: r for r in state["tool_receipts"]}
    if len(checks) != len(runs) or len({c["run_id"] for c in checks}) != len(checks):
        raise RuntimeError("A scheduled check is missing its unique run.")
    for index, check in enumerate(checks):
        stamp = datetime.fromisoformat(check["created_at"])
        skipped = (stamp - due) // hour
        if skipped < 0 or skipped != check["missed"] or due != datetime.fromisoformat(check["due_at"]):
            raise RuntimeError("Unexpected hourly cadence or missed interval count.")
        due += (skipped + 1) * hour
        run = runs.get(check["run_id"])
        if not run or run["kind"] != "scheduled":
            raise RuntimeError("A check does not link to a scheduled run.")
        if run["status"] == "running" and index == len(checks) - 1 and state["activity"] == "running":
            continue
        receipt = receipts.get(run["id"])
        if run["status"] != "succeeded" or not receipt or receipt["body"]["tool"] != "check_text":
            raise RuntimeError("A scheduled run failed or lacks its own local receipt.")
    if due != datetime.fromisoformat(state["next_review"]):
        raise RuntimeError("Next check drifted from the original hourly schedule.")


def report(state):
    checks = state["schedule_checks"]
    stamps = [datetime.fromisoformat(c["created_at"]) for c in checks]
    receipts = state["tool_receipts"]
    return {
        "starts": sum(e["kind"] == "trial_started" for e in state["events"]),
        "first_check": checks[0]["created_at"] if checks else None,
        "last_check": checks[-1]["created_at"] if checks else None,
        "utc_days": len({t.date() for t in stamps}),
        "elapsed_seconds": int((stamps[-1] - stamps[0]).total_seconds()) if stamps else 0,
        "longest_gap_minutes": round(max(((b-a).total_seconds()/60 for a,b in zip(stamps, stamps[1:])), default=0), 1),
        "missed_intervals": sum(c["missed"] for c in checks),
        "checks": len(checks), "receipts": len(receipts),
        "unique_actions": len({r["action_id"] for r in receipts}),
        "hits": sum(r["body"]["verdict"] == "hit" for r in receipts),
        "provider_calls": len(state["model_calls"]) + len(state["search_calls"]),
        "activity": state["activity"], "next_due": state["next_review"] if len(receipts) < COUNT else None,
    }


def exercise(directory, mode):
    if mode == "report" and not (directory / "trajectory.db").is_file():
        raise RuntimeError("Start the offline trial with --once or --watch first.")
    worker, tid = prepare(directory, read_only=mode == "report")
    try:
        if len(worker.store.snapshot(tid)["tool_receipts"]) == COUNT:
            mode = "report"
        if mode != "report":
            with worker.store.connection(write=True) as conn:
                worker.store.event(conn, tid, "trial_started", "Offline trial process started.")
        if mode == "watch":
            worker.start()
        elif mode == "once":
            worker.tick()
        previous = None
        while True:
            state = worker.store.snapshot(tid)
            if mode == "watch" and (not worker.scheduler.is_alive() or worker.last_error):
                raise RuntimeError("The scheduler stopped or reported a failed poll.")
            if state["activity"] == "running" and mode != "report":
                time.sleep(0.2)
                if mode == "once":
                    worker.recover_expired()
                continue
            summary = report(state)
            if summary != previous:
                print(json.dumps(summary, indent=2), flush=True)
                previous = summary
            verify_slots(state)
            if summary["provider_calls"] or not summary["hits"] == summary["unique_actions"] == summary["receipts"] or (
                    state["activity"] != "running" and summary["checks"] != summary["receipts"]):
                raise RuntimeError("Trial discrepancy. Inspect the isolated database before continuing.")
            if mode != "watch" or summary["receipts"] >= COUNT or state["activity"] in ("paused", "blocked"):
                return summary
            time.sleep(15)
    finally:
        worker.shutdown()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    for option in ("once", "watch", "report"):
        mode.add_argument("--" + option, dest="mode", action="store_const", const=option)
    selected = parser.parse_args(argv).mode
    try:
        if selected == "watch":
            if not sys.stdin or not sys.stdin.isatty():
                parser.error("The multi-day trial requires confirmation in an interactive terminal.")
            answer = input("64 hourly checks take about 63 hours or longer. Type START to run or resume: ")
            if answer.strip() != "START":
                print("Trial cancelled.")
                return
        exercise(DIRECTORY, selected)
    except (KeyboardInterrupt, EOFError):
        print("Trial stopped.")


if __name__ == "__main__":
    main()
