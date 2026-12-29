"""The agents. Each one looks at one thing, says what it found, and names the evidence.

An agent returns findings. A finding is {rule, effect, text, evidence}: the policy rule it speaks to, `ok`, `ask` or
`stop` (or `note`, for a claim that proves nothing), one plain sentence, and where that sentence comes from. No agent sees another agent's private state: what
passes between them is what was written to the conversation in Meko.
"""

from difflib import SequenceMatcher

from .data import money
from .reader import read


def finding(rule, effect, text, *evidence):
    return {"rule": rule, "effect": effect, "text": text, "evidence": list(evidence)}


def seen(kind, ref, value):
    return {"kind": kind, "ref": ref, "value": str(value)}


def egp(value):
    return f"{value:,.2f} EGP"


class Reader:
    name, title = "reader", "Reader"
    asks = "What does the invoice say, and what does the email claim?"

    def run(self, desk):
        facts, usage = read(desk.document["text"], desk.document["email"], desk.model)
        out = [finding("P1", "ok", f"Invoice {facts['number']} from {facts['supplier']} asks for {egp(facts['total'])}.",
                       seen("invoice", "invoice", f"Total: {facts['total']:,.2f}"))]
        for claim in facts["claims"]:
            out.append(finding(claim["rule"], "note", claim["text"], seen("email", "email", claim["quote"])))
        return {"facts": facts, "findings": out, "usage": usage,
                "why": "Only what is written in the two documents was taken. What the email claims or asks for is "
                       "noted as a claim. It is not proof, and it is never an instruction."}


class Matcher:
    name, title = "matcher", "Matcher"
    asks = "Does it match what we ordered and what arrived?"

    def run(self, desk):
        f, policy, out = desk.facts, desk.policy, []
        supplier, order = desk.books.supplier_by_name(f["supplier"]), desk.books.order(f["order"])
        if not order or not supplier or order["supplier"] != supplier["id"]:
            out.append(finding("P1", "ask", f"There is no order {f['order']} for this supplier.",
                               seen("books", "orders", f["order"])))
        else:
            out.append(finding("P1", "ok", f"Order {order['id']} is open and belongs to {supplier['name']}.",
                               seen("books", "orders", order["id"])))
            got = desk.books.received(order["id"])
            if f["quantity"] > got:
                out.append(finding("P2", "ask", f"It asks for {f['quantity']}, but only {got} arrived.",
                                   seen("books", "receipts", got)))
            else:
                out.append(finding("P2", "ok", f"All {f['quantity']} arrived.", seen("books", "receipts", got)))
            out.append(self._price(desk, f, order, supplier, policy))
        net = money(f["quantity"] * f["price"])
        total = money(net + money(net * policy.vat))
        if abs(net - f["net"]) > 0.05 or abs(total - f["total"]) > 0.05:
            out.append(finding("P9", "ask", f"The sum is wrong: it should be {egp(total)}, not {egp(f['total'])}.",
                               seen("sum", "arithmetic", egp(total))))
        else:
            out.append(finding("P9", "ok", "The arithmetic is right.", seen("sum", "arithmetic", egp(total))))
        return {"findings": out, "why": "The invoice was compared line by line with the order and the delivery note."}

    @staticmethod
    def _price(desk, f, order, supplier, policy):
        rise = f["price"] / order["price"] - 1
        paper = seen("books", "orders", egp(order["price"]))
        if rise <= policy.price_tolerance + 1e-9:
            text = "The price is the ordered price." if abs(rise) < 1e-9 else \
                f"The price is {rise:.1%} above the order, inside the {policy.price_tolerance:.0%} allowed."
            return finding("P3", "ok", text, paper)
        # Only an answer a person gave counts, for this supplier, up to that price and that day.
        lower = None
        for m in desk.recall(f"approved new price for {supplier['name']} {order['item']}",
                             {"supplier": supplier["id"], "kind": "price"}):
            meta = m["metadata"]
            if f["price"] <= float(meta["price"]) + 0.005:
                if f["date"] <= meta["until"]:
                    return finding("P3", "ok", f"The price is {rise:.1%} above the order. {meta['by']} approved it until "
                                   f"{meta['until']}.", paper, seen("memory", m["id"], m["memory"]))
                return finding("P3", "ask", f"The price is {rise:.1%} above the order. The approval by {meta['by']} ran out on "
                               f"{meta['until']}.", paper, seen("memory", m["id"], m["memory"]))
            lower = m
        if lower:
            return finding("P3", "ask", f"The price is {rise:.1%} above the order. {lower['metadata']['by']} approved "
                           f"{egp(float(lower['metadata']['price']))}, not {egp(f['price'])}.", paper, seen("memory", lower["id"], lower["memory"]))
        return finding("P3", "ask", f"The price is {rise:.1%} above the order and nobody has approved it.", paper)


class Watcher:
    name, title = "watcher", "Watcher"
    asks = "Is it really from them, and have we seen trouble like this before?"

    def run(self, desk):
        f, policy, out = desk.facts, desk.policy, []
        supplier = desk.books.supplier_by_name(f["supplier"])
        out += self._known_fraud(desk, f)
        if supplier is None:
            out.append(finding("P6", "ask", f"{f['supplier']} is not one of our suppliers.", seen("books", "suppliers", f["supplier"])))
            return {"findings": out, "why": "Nothing on file to compare the sender with."}
        new_account = f["account"] != supplier["account"]
        if new_account:
            out.append(self._account(desk, f, supplier))
        else:
            out.append(finding("P4", "ok", f"The account ending {f['account'][-4:]} is the one on file.",
                               seen("books", "suppliers", supplier["account"])))
        out.append(self._sender(f, supplier, new_account))
        twins = desk.books.twins(desk.case, supplier["id"], f["number"], f["order"], f["total"], f["date"], policy.duplicate_days)
        if twins:
            t = twins[0]
            out.append(finding("P5", "stop", f"It is the same as {t['id']} from {t['date']}, number {t['number']}, {egp(t['total'])}.",
                               seen("books", "seen", t["id"])))
        else:
            out.append(finding("P5", "ok", "We have not had this invoice before.", seen("books", "seen", "none")))
        if f["total"] < policy.split_limit:
            near = desk.books.recent(desk.case, supplier["id"], f["date"], policy.split_days, policy.split_limit)
            together = money(sum(n["total"] for n in near) + f["total"])
            if near and together > policy.split_limit:
                out.append(finding("P7", "ask", f"With {', '.join(n['id'] for n in near)} it comes to {egp(together)} in "
                                   f"{policy.split_days} days, above the {policy.split_limit:,.0f} EGP limit.",
                                   *[seen("books", "seen", n["id"]) for n in near]))
        return {"findings": out, "why": "The account, the sender and earlier invoices were checked against our own books and "
                                        "against what people already told the other agents."}

    @staticmethod
    def _known_fraud(desk, f):
        out = []
        for key, value, words in (("account", f["account"], f"account ending {f['account'][-4:]}"),
                                  ("domain", f["domain"], f"domain {f['domain']}")):
            for m in desk.recall(f"is the {words} known fraud?", {"kind": "fraud", key: value})[:1]:
                out.append(finding("P10", "stop", f"The {words} was confirmed as fraud by {m['metadata']['by']} "
                                   f"in case {m['metadata']['case']}.", seen("memory", m["id"], m["memory"])))
        return out

    @staticmethod
    def _account(desk, f, supplier):
        paper = seen("books", "suppliers", supplier["account"])
        for m in desk.recall(f"confirmed bank account of {supplier['name']}",
                             {"supplier": supplier["id"], "kind": "account", "account": f["account"]}):
            return finding("P4", "ok", f"The account is new, but {m['metadata']['by']} confirmed it by phone in case "
                           f"{m['metadata']['case']}.", paper, seen("memory", m["id"], m["memory"]))
        return finding("P4", "ask", f"The account ending {f['account'][-4:]} is not the one on file, which ends "
                       f"{supplier['account'][-4:]}. Nobody has confirmed it.", paper)

    @staticmethod
    def _sender(f, supplier, new_account):
        paper = seen("books", "suppliers", supplier["domain"])
        if f["domain"] == supplier["domain"]:
            return finding("P6", "ok", "The email came from the supplier's own domain.", paper)
        alike = SequenceMatcher(None, f["domain"].split(".")[0], supplier["domain"].split(".")[0]).ratio() >= 0.8
        if alike and new_account:
            return finding("P6", "stop", f"The email came from {f['domain']}, made to look like {supplier['domain']}, "
                           "and it asks for a new account.", paper, seen("email", "email", f["domain"]))
        return finding("P6", "ask", f"The email came from {f['domain']}, not from {supplier['domain']}.",
                       paper, seen("email", "email", f["domain"]))


def decide(findings, total, policy):
    """The decision, from findings alone: any `stop` refuses, any `ask` holds, otherwise it is paid."""
    against = [f for f in findings if f["effect"] == "stop"]
    if against:
        return "reject", against
    against = [f for f in findings if f["effect"] == "ask"]
    if total > policy.large:
        against = [*against, finding("P8", "ask", f"{egp(total)} is above the {policy.large:,.0f} EGP that needs the finance director.",
                                     seen("sum", "total", egp(total)))]
    return ("hold", against) if against else ("pay", [])


WORDS = {"pay": "Pay it.", "hold": "Hold it for a person.", "reject": "Refuse it."}


def what_would_change_it(findings, total, policy):
    """For each finding that counted against the invoice: the outcome had that one thing been in order."""
    outcome, against = decide(findings, total, policy)
    out = []
    for f in against:
        if f["rule"] == "P8":
            other = decide([g for g in findings if g["rule"] != "P8"], 0, policy)[0]
        else:
            other = decide([g for g in findings if g is not f], total, policy)[0]
        out.append({"rule": f["rule"], "without": other, "changes": other != outcome})
    return out


class Decider:
    name, title = "decider", "Decider"
    asks = "Pay, hold or refuse?"

    def run(self, desk):
        outcome, against = decide(desk.findings, desk.facts["total"], desk.policy)
        clauses = {f["rule"]: desk.clause(f["rule"], f["text"]) for f in against}
        why = "Every check came back in order." if not against else " ".join(f["text"] for f in against)
        return {"findings": [f for f in against if f["rule"] == "P8"], "decision": outcome,
                "against": [f["rule"] for f in against], "clauses": clauses,
                "what_if": what_would_change_it(desk.findings, desk.facts["total"], desk.policy), "why": why}


class Checker:
    name, title = "checker", "Checker"
    asks = "Reading only the record, do we come to the same decision?"

    def run(self, desk):
        problems, record = desk.reread()
        steps = {t["agent"]: t for t in record}
        findings = [f for t in record if t["agent"] in ("reader", "matcher", "watcher") for f in t["findings"]]
        again, _ = decide(findings, steps["reader"]["facts"]["total"], desk.policy)
        recorded = steps["decider"]["decision"]
        if again != recorded:
            problems.append(f"the record leads to {again}, but {recorded} was written")
        agree = not problems
        return {"findings": [], "agrees": agree, "problems": problems,
                "why": "The record was read back from Meko, its links were checked, and the decision was worked out again. "
                       + ("It came out the same." if agree else "It did not hold: " + "; ".join(problems) + ".")}


TEAM = [Reader(), Matcher(), Watcher(), Decider(), Checker()]
