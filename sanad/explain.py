"""Explains a decision to someone who has never seen the system, using only its record in Meko."""

from .record import Record

VERB = {"pay": "was paid", "hold": "was held for a person", "reject": "was refused"}
THEN = {"pay": "it would have been paid", "hold": "it would have been held for a person", "reject": "it would still have been refused"}
THING = {"P1": "the order", "P2": "the delivery", "P3": "the price", "P4": "the bank account", "P5": "the duplicate",
         "P6": "the sender", "P7": "the split", "P8": "the size of the amount", "P9": "the arithmetic", "P10": "the known fraud"}


def explain(steps):
    """A decision as data for a page: the answer first, then the reasons, then how each agent got there."""
    by = {s["agent"]: s for s in steps}
    facts, decision = by["reader"]["facts"], by["decider"]
    findings = [f for s in steps for f in s["findings"]]
    against = [f for f in findings if f["effect"] in ("ask", "stop") and f["rule"] in decision["against"]]
    helped = [f for f in findings if f["effect"] == "ok" and any(e["kind"] == "memory" for e in f["evidence"])]
    noted = [f for f in by["reader"]["findings"][1:]]
    reasons = [{"rule": f["rule"], "text": f["text"], "evidence": f["evidence"], "clause": decision["clauses"].get(f["rule"])}
               for f in against]
    what_if = []
    for w in decision["what_if"]:
        if w["changes"]:
            what_if.append(f"Without {THING[w['rule']]} problem, {THEN[w['without']]}." if w["rule"] not in ("P5", "P8", "P10")
                           else f"Without {THING[w['rule']]}, {THEN[w['without']]}.")
    if decision["against"] and not what_if:
        what_if.append("No single fix would have changed this. More than one check went against it.")
    problems = Record.problems(steps)
    return {
        "case": decision["case"], "decision": decision["decision"], "supplier": facts["supplier"], "number": facts["number"],
        "date": facts["date"], "total": facts["total"], "facts": facts,
        "headline": f"Invoice {facts['number']} from {facts['supplier']}, {facts['total']:,.2f} EGP, {VERB[decision['decision']]}.",
        "reasons": reasons, "helped": [{"text": f["text"], "evidence": f["evidence"]} for f in helped],
        "noted": [{"text": f["text"], "quote": f["evidence"][0]["value"]} for f in noted], "what_if": what_if,
        "steps": [{k: s.get(k) for k in ("n", "agent", "findings", "why", "looked", "ms", "hash", "resumed", "by", "answer", "decision", "agrees")}
                  for s in steps],
        "intact": not problems, "problems": problems, "policy": decision["policy"],
        "usage": by["reader"].get("usage", {}), "answers": [{"by": s["by"], "answer": s["answer"], "text": s["why"], "saved": s["saved"]}
                                                           for s in steps if s["agent"] == "person"],
    }


def as_text(e):
    """The same explanation as a short page of plain text."""
    out = [e["headline"], ""]
    if e["reasons"]:
        out.append("Why")
        for r in e["reasons"]:
            out.append(f"- {r['text']}")
            if r["clause"]:
                out.append(f"  The policy ({r['rule']}): {r['clause']['text']}")
    else:
        out += ["Why", "- Every check came back in order."]
    if e["helped"]:
        out += ["", "What the agents already knew"] + [f"- {h['text']}" for h in e["helped"]]
    if e["noted"]:
        out += ["", "What the email claimed"] + [f"- {n['text']} It said: \"{n['quote']}\"" for n in e["noted"]]
    if e["what_if"]:
        out += ["", "What would have changed it"] + [f"- {w}" for w in e["what_if"]]
    if e["answers"]:
        out += ["", "What a person said afterwards"] + [f"- {a['by']}: {a['text']}" for a in e["answers"]]
    seal = "The record is intact." if e["intact"] else "The record has a problem: " + "; ".join(e["problems"]) + "."
    out += ["", f"{seal} {len(e['steps'])} steps, policy version {e['policy']}."]
    return "\n".join(out)


def reading_seconds(text, words_a_minute=200):
    return round(len(text.split()) / words_a_minute * 60)
