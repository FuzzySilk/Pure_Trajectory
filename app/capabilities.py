"""Closed registry of operations. Only application code defines tools and their effects."""
import csv
import io
import math
from dataclasses import dataclass
from enum import Enum
from statistics import fmean


class Tool(str, Enum):
    HUMAN = "human_task"
    DRAFT = "draft_document"
    ANALYZE = "analyze_sources"
    CHECK = "check_text"
    TABLE = "summarize_csv"
    SEARCH = "find_passages"
    WEB = "brave_search"


@dataclass(frozen=True)
class Capability:
    name: str
    description: str
    mode: str
    fields: tuple = ()
    execute: object = None


@dataclass(frozen=True)
class Result:
    title: str
    markdown: str
    detail: str
    measurements: dict
    source_ids: list
    verdict: str = "unresolved"


def check_rules(spec, content):
    count = len(content.split())
    missing = [s for s in spec.required_phrases if s.casefold() not in content.casefold()]
    passed = (spec.max_words is None or count <= spec.max_words) and not missing
    return {"words": count, "missing": missing, "passed": passed}


def text_check(spec, item):
    facts = check_rules(spec, item["content"])
    count, missing, passed = facts["words"], facts["missing"], facts["passed"]
    checks = [f"Word count: {count}", f"Word limit: {spec.max_words or 'none'}"]
    for phrase in spec.required_phrases:
        checks.append(f"{'Missing' if phrase in missing else 'Found'}: {phrase}")
    verdict = "hit" if passed else "miss"
    detail = f"{item['name']} has {count} words. " + ("All checks passed." if passed else "Checks failed. " +
             (f"Limit {spec.max_words} exceeded. " if spec.max_words and count > spec.max_words else "") +
             ("Missing: " + ", ".join(missing) if missing else ""))
    body = "# Text check\n\n" + detail + "\n\n- " + "\n- ".join(checks)
    return Result("Text check", body, detail, facts,
                  item["source_ids"], verdict)


def csv_summary(spec, item):
    rows = csv.reader(io.StringIO(item["content"], newline=""), strict=True)
    try:
        header = next(rows, None)
        if not header or len(header) > 100 or any(not name.strip() for name in header):
            raise ValueError("Use a CSV with 1–100 named columns.")
        columns = [[] for _ in header]
        count = 0
        for row in rows:
            if not row:
                continue
            if len(row) != len(header):
                raise ValueError(f"CSV line {rows.line_num} has an unexpected number of fields.")
            count += 1
            for column, value in zip(columns, row):
                if value.strip():
                    column.append(value.strip())
    except csv.Error:
        raise ValueError("The CSV could not be read. Check quoting and field sizes.") from None
    lines = ["# CSV summary", "", f"{item['name']} · {count} data rows", "",
             "| Column | Present | Empty | Min | Mean | Max |", "| --- | ---: | ---: | ---: | ---: | ---: |"]
    numeric = []
    for index, (name, column) in enumerate(zip(header, columns), 1):
        values = "— | — | —"
        if column:
            try:
                nums = [float(v) for v in column]
                if all(math.isfinite(n) for n in nums):
                    low, mean, high = min(nums), fmean(nums), max(nums)
                    values = f"{low:.8g} | {mean:.8g} | {high:.8g}"
                    numeric.append({"column": index, "name": name[:160], "present": len(nums),
                                    "empty": count - len(nums), "min": low, "mean": mean, "max": high})
            except (ValueError, OverflowError):
                pass
        label = " ".join(name.split()).replace("|", "&#124;")[:160]
        lines.append(f"| {label} | {len(column)} | {count-len(column)} | {values} |")
    detail = f"Read {count} data rows in {len(header)} columns. Empty cells excluded from numeric summaries."
    measurements = {"rows": count, "columns": len(header), "numeric_columns": numeric}
    return Result("CSV summary", "\n".join(lines), detail, measurements, item["source_ids"])


def find_passages(spec, item):
    query = spec.query.casefold()
    excerpts = []
    matches = 0
    for number, line in enumerate(item["content"].splitlines(), 1):
        if query in line.casefold():
            matches += 1
            if len(excerpts) < 25:
                start = max(0, line.casefold().find(query) - 120)
                excerpts.append(f"- Line {number} · {line[start:start+500]}")
    detail = f"Found {matches} matching lines in {item['name']}. Showing the first {len(excerpts)}."
    body = f"# Matching passages\n\n{detail}\n\nSearch: {spec.query}\n\n" + "\n".join(excerpts)
    return Result("Matching passages", body, detail, {"matching_lines": matches}, item["source_ids"])


REGISTRY = {
    Tool.HUMAN: Capability("Human action", "You perform the action and record what happened.", "human"),
    Tool.WEB: Capability("Search the web", "Send one public query to Brave and preview up to five results for 15 minutes.", "web", ("query",)),
    Tool.DRAFT: Capability("Draft or revise", "Generate a Markdown draft from this trajectory and recent artifacts.", "model"),
    Tool.ANALYZE: Capability("Analyze sources", "Compare the supplied material and produce a Markdown analysis.", "model"),
    Tool.CHECK: Capability("Check text", "Check one source or artifact against a word limit or required phrases. Predict that all specified checks pass.", "local",
                           ("input_id", "max_words", "required_phrases"), text_check),
    Tool.TABLE: Capability("Summarize CSV", "Count rows and empty cells and compute numeric column statistics from one CSV source.", "local",
                           ("input_id",), csv_summary),
    Tool.SEARCH: Capability("Find passages", "Find lines matching one literal query in a source or artifact.", "local",
                            ("input_id", "query"), find_passages),
}


def catalog():
    return [{"id": key.value, "name": tool.name, "description": tool.description, "mode": tool.mode,
             "fields": list(tool.fields), "requires_model": tool.mode == "model"} for key, tool in REGISTRY.items()]
