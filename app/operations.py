"""Review timing, provider reservations and workspace-level operating history."""
from datetime import datetime, timedelta, timezone

from .storage import now


def advance(due, minutes, stamp):
    """Coalesce missed slots, retaining the original cadence across sleep."""
    anchor = datetime.fromisoformat(due)
    if not anchor.tzinfo:
        anchor = anchor.replace(tzinfo=timezone.utc)
    step = timedelta(minutes=minutes)
    missed = max(0, (datetime.fromisoformat(stamp) - anchor) // step)
    return (anchor + (missed + 1) * step).isoformat(timespec="microseconds"), missed


def midnight(stamp):
    return (datetime.fromisoformat(stamp) + timedelta(days=1)).replace(
        hour=0, minute=0, second=0, microsecond=0).isoformat(timespec="microseconds")


def reservations(conn, day, provider):
    table = {"model": "model_calls", "search": "search_calls"}[provider]
    return conn.execute(f"""SELECT count(*) FROM (
        SELECT id FROM {table} WHERE created_at>=? AND created_at<?
        UNION SELECT id FROM carried_calls WHERE day=? AND provider=?)""",
        (day, day+"Z", day, provider)).fetchone()[0]


def usage(conn, stamp=None):
    today = datetime.fromisoformat(stamp or now()).date()
    history = []
    for offset in range(7):
        day = (today - timedelta(days=offset)).isoformat()
        actual = conn.execute("SELECT model,search FROM usage_reports WHERE day=?", (day,)).fetchone()
        history.append({"day": day, "model": reservations(conn, day, "model"),
                        "search": reservations(conn, day, "search"),
                        "reported": dict(actual) if actual else None})
    return history


def current_status(store, runtime):
    stamp = now()
    with store.connection() as conn:
        conn.execute("BEGIN")
        owner = conn.execute("SELECT id,activity,next_review,schedule_minutes FROM trajectories WHERE status='COMMITTED'").fetchone()
        rows = []
        if owner:
            rows = conn.execute("""SELECT s.*,r.status,r.detail FROM schedule_checks s
                LEFT JOIN runs r ON r.id=s.run_id WHERE s.trajectory_id=? ORDER BY s.id DESC LIMIT 12""",
                (owner["id"],)).fetchall()
        return {"checked_at": stamp, "reset_at": midnight(stamp), "usage": usage(conn, stamp),
                "scheduler": bool(runtime.scheduler and runtime.scheduler.is_alive()),
                "last_tick": runtime.last_tick, "last_error": runtime.last_error,
                "owner": dict(owner) if owner else None, "checks": [dict(row) for row in rows]}
