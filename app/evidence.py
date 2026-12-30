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


def conflict_context(snapshot):
    decisions = {r["conflict_id"]:r["observation_id"] for r in snapshot["resolutions"]}
    observations = {o["id"]:o["detail"] for o in snapshot["observations"]}
    result = []
    for conflict in snapshot["evidence_conflicts"][-12:]:
        oid = decisions.get(conflict["id"])
        result.append(dict(conflict, issue=conflict["issue"][:600], decision_id=oid,
                           decision=observations[oid][:800] if oid else None))
    return result


def excerpt(content, limit, query):
    """Keep context at the start, then retrieve matching passages with page provenance."""
    if len(content) <= limit:
        return content
    if limit < 500 or not query:
        return content[:limit]
    chunks = []
    page = ""
    for section in re.split(r"(?m)^(\[Page \d+\])\s*\n", content):
        if re.fullmatch(r"\[Page \d+\]", section):
            page = section
            continue
        for start in range(0, len(section), 1000):
            text = section[start:start+1100]
            hits = terms(text) & query
            if hits:
                chunks.append((len(hits), page, text, hits))
    if not chunks:
        return content[:limit]
    prefix = content[:min(2500,limit//3)]
    result = prefix
    # Rank by distinct matches and favor fresh terms over repeated boilerplate.
    seen = set()
    while chunks and len(result) < limit:
        best = max(range(len(chunks)), key=lambda i: (len(chunks[i][3] - seen), chunks[i][0]))
        _, label, text, matched = chunks.pop(best)
        seen.update(matched)
        if text in prefix:
            continue
        result += "\n\n[Selected excerpt] " + label + "\n" + text
    return result[:limit]


def select_sources(snapshot, focus=""):
    query = terms(" ".join((snapshot["definition"]["outcome"], snapshot["strategy"] or "", focus,
                           " ".join(c["issue"] for c in snapshot["evidence_conflicts"][-3:]))))
    sources = snapshot["sources"]
    # Distribute a finite budget fairly so a late source is never starved by the first four.
    remaining = 65000
    selected = {}
    for i, source in enumerate(sorted(sources, key=lambda s: len(s["content"]))):
        limit = min(16000, remaining // (len(sources) - i))
        body = excerpt(source["content"], limit, query)
        remaining -= len(body)
        selected[source["id"]] = dict(id=source["id"], name=source["name"], content=body,
                                      excerpted=len(source["content"]) > limit,
                                      original_characters=len(source["content"]))
    return [selected[s["id"]] for s in sources]
