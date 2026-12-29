"""Numbers about a run, all read back from Meko: an audit report, and the same month with and without shared memory."""

from .explain import as_text, explain, reading_seconds


def audit(team, cases):
    rows = []
    for case in cases:
        steps = team.record(case).steps()
        if any(s["agent"] == "decider" for s in steps):
            rows.append(explain(steps))
    reused = [r for r in rows if r["helped"] or any(x["evidence"] and any(e["kind"] == "memory" for e in x["evidence"]) for x in r["reasons"])]
    ms = sorted(sum(s["ms"] for s in r["steps"]) for r in rows) or [0]
    reads = sorted(reading_seconds(as_text(r)) for r in rows) or [0]
    return {
        "rows": rows,
        "count": len(rows),
        "outcomes": {d: sum(r["decision"] == d for r in rows) for d in ("pay", "hold", "reject")},
        "money": {d: round(sum(r["total"] for r in rows if r["decision"] == d), 2) for d in ("pay", "hold", "reject")},
        "intact": sum(r["intact"] for r in rows),
        "confirmed": sum(any(s["agent"] == "checker" and s["agrees"] for s in r["steps"]) for r in rows),
        "answers": sum(len(r["answers"]) for r in rows),
        "reused": len(reused),
        "searches": sum(len(s["looked"] or []) for r in rows for s in r["steps"]),
        "tokens": sum(r["usage"].get("input", 0) + r["usage"].get("output", 0) for r in rows),
        "ms_median": ms[len(ms) // 2],
        "ms_max": ms[-1],
        "read_median": reads[len(reads) // 2],
        "read_max": reads[-1],
    }


def compare(decided, month):
    """How one run did against the outcome the policy asks for."""
    truth = {i["id"]: i["truth"] for i in month.invoices}
    story = {i["id"]: i["story"] for i in month.invoices}
    held = [c for c, d in decided.items() if d == "hold"]
    return {
        "right": sum(decided[c] == truth[c] for c in decided),
        "of": len(decided),
        "paid_wrongly": [c for c in decided if decided[c] == "pay" and truth[c] != "pay"],
        "held": len(held),
        "asked_again": [c for c in held if truth[c] == "pay"],
        "fraud_refused": sum(decided[c] == "reject" for c in decided if "fraud" in story[c] or "lookalike" in story[c]),
        "fraud": sum("fraud" in s or "lookalike" in s for s in story.values()),
    }
