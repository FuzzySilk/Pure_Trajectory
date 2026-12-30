"""Bounded selection of recent, relevant, and still unreviewed evidence."""
import re


def pending_ids(snapshot):
    seen = {oid for review in snapshot["evidence_reviews"] for oid in review["body"]["observation_ids"]}
    return [o["id"] for o in snapshot["observations"]
            if o["origin"] in ("human", "measurement") and o["id"] not in seen]


def terms(text):
    return {word for word in re.findall(r"[\w-]{4,}", text.casefold())
            if word not in {"this", "that", "from", "with", "have", "will", "what", "when", "into", "your"}}


def select_evidence(snapshot):
    rows = snapshot["observations"]
    pending = pending_ids(snapshot)
    if len(rows) <= 60 and sum(len(o["detail"]) for o in rows) <= 45000:
        return rows, pending
    query = terms(snapshot["definition"]["outcome"] + " " + snapshot["strategy"])
    pinned = {oid for lesson in snapshot["lessons"] if lesson["status"] == "accepted"
              for oid in lesson["body"]["evidence_ids"]}
    priority = [o["id"] for o in rows[-12:][::-1]]
    priority += pending[:24]
    priority += [o["id"] for o in rows[::-1] if o["id"] in pinned]
    ranked = sorted(rows[::-1], key=lambda o: len(terms(o["detail"]) & query), reverse=True)
    priority += [o["id"] for o in ranked]
    chosen = {}
    by_id = {o["id"]:o for o in rows}
    remaining = 45000
    for oid in priority:
        if oid in chosen:
            continue
        if len(chosen) == 60 or remaining < 300:
            break
        item = by_id[oid]
        excerpt = item["detail"][:min(remaining, 1200)]
        chosen[oid] = dict(item, detail=excerpt, excerpted=len(excerpt) < len(item["detail"]))
        remaining -= len(excerpt)
    return [chosen[o["id"]] for o in rows if o["id"] in chosen], pending
