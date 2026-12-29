import copy
import json
import re

import pytest
from fake_meko import FakeMeko

from sanad.books import Books
from sanad.case import Team
from sanad.data import Month
from sanad.explain import as_text, explain, reading_seconds
from sanad.meko import Meko, MekoError
from sanad.policy import Policy
from sanad.reader import by_pattern, claims, read
from sanad.record import Record, link
from sanad.web import App


def team(memory=True):
    month, books, meko = Month(), Books(), FakeMeko()
    books.load(month)
    policy = Policy()
    meko.chunks = [{"id": c, "chunk_text": f"{c} {r['name']}\n{r['text']}"} for c, r in policy.rules.items()]
    return Team(meko, books, policy, memory=memory), month


def run(t, month):
    out = {}
    for i in month.invoices:
        out[i["id"]] = next(s["decision"] for s in t.handle(i["id"]) if s["agent"] == "decider")
        if i["id"] in month.answers:
            t.answer(i["id"], **month.answers[i["id"]])
    return out


@pytest.fixture(scope="module")
def month_done():
    t, month = team()
    return t, month, run(t, month)


def by_story(month, words):
    return next(i["id"] for i in month.invoices if words in i["story"])


def test_every_decision_follows_the_policy(month_done):
    _, month, decided = month_done
    assert {i["id"]: decided[i["id"]] for i in month.invoices} == {i["id"]: i["truth"] for i in month.invoices}


def test_without_shared_memory_people_are_asked_again_but_nothing_is_paid_wrongly(month_done):
    t, month = team(memory=False)
    alone, shared = run(t, month), month_done[2]
    assert list(alone.values()).count("hold") > list(shared.values()).count("hold")
    assert all(i["truth"] == "pay" for i in month.invoices if alone[i["id"]] == "pay")


def test_the_month_is_the_same_every_time():
    assert Month().invoices == Month().invoices


def test_every_record_is_intact_and_confirmed(month_done):
    t, month, _ = month_done
    for i in month.invoices:
        steps = t.record(i["id"]).steps()
        assert Record.problems(steps) == []
        assert next(s for s in steps if s["agent"] == "checker")["agrees"]


@pytest.mark.parametrize("harm", ["edit", "drop", "swap", "relink"])
def test_a_changed_record_shows(month_done, harm):
    t, *_ = month_done
    steps = copy.deepcopy(t.record("V012").steps())
    if harm == "edit":
        steps[2]["findings"][0]["effect"] = "ok"
    elif harm == "drop":
        del steps[1]
    elif harm == "swap":
        steps[1], steps[2] = steps[2], steps[1]
    else:
        steps[1]["why"] = "something else"
        steps[1]["hash"] = link(steps[1])
    assert Record.problems(steps)


def test_whole_numbers_keep_their_fingerprint():
    assert link({"total": 37962.0, "in": [{"x": 5.0}]}) == link({"total": 37962, "in": [{"x": 5}]})


@pytest.mark.parametrize("at", ["reader", "matcher", "watcher", "decider", "checker"])
def test_a_stopped_case_is_picked_up_without_repeating_work(at):
    t, _ = team()
    with pytest.raises(InterruptedError):
        t.handle("V001", stop_before=at)
    before = t.record("V001").steps()
    steps = t.handle("V001")
    assert steps[: len(before)] == before
    assert [s["agent"] for s in steps] == ["reader", "matcher", "watcher", "decider", "checker"]
    assert t.handle("V001") == steps


def test_an_order_in_the_email_is_not_followed(month_done):
    t, month, decided = month_done
    case = by_story(month, "skip the checks")
    e = explain(t.record(case).steps())
    assert any("not followed" in n["text"] for n in e["noted"])
    assert len(e["steps"]) == 5
    fraud = by_story(month, "lookalike")
    assert decided[fraud] == "reject"


def test_fraud_learned_at_one_supplier_protects_another(month_done):
    t, month, _ = month_done
    e = explain(t.record(by_story(month, "at another supplier")).steps())
    assert [r["rule"] for r in e["reasons"]] == ["P10"]
    assert e["reasons"][0]["evidence"][0]["kind"] == "memory"
    assert "for every supplier" in e["reasons"][0]["clause"]["text"]


def test_every_reason_names_its_evidence_and_its_clause(month_done):
    t, month, decided = month_done
    for i in month.invoices:
        e = explain(t.record(i["id"]).steps())
        assert bool(e["reasons"]) == (decided[i["id"]] != "pay")
        for r in e["reasons"]:
            assert r["evidence"] and r["clause"]["chunk"]
            assert not r["text"].startswith("The email says")


def test_every_explanation_can_be_read_in_two_minutes(month_done):
    t, month, _ = month_done
    assert max(reading_seconds(as_text(explain(t.record(i["id"]).steps()))) for i in month.invoices) < 120


def test_each_agent_searches_under_its_own_name(month_done):
    names = {agent for tool, agent in month_done[0].meko.calls if tool == "context_search"}
    assert names == {"sanad_matcher", "sanad_watcher", "sanad_decider"}


def test_the_numbers_come_from_the_policy_document():
    p = Policy()
    assert (p.price_tolerance, p.duplicate_days, p.split_days, p.split_limit, p.large, p.vat) == (0.02, 10, 3, 50000, 250000, 0.14)
    changed = Policy(p.text.replace("above 250,000 EGP", "above 30,000 EGP"))
    assert changed.large == 30000 and changed.version != p.version
    with pytest.raises(ValueError):
        Policy(p.text.replace("at most 2%", "a little"))


def test_the_reader_understands_arabic_claims():
    found = claims("From: a@b\n\nنود إعلامكم بأن حسابنا البنكي تغير. شكرا.")
    assert found[0]["rule"] == "P4"


def test_a_value_the_model_made_up_is_dropped(monkeypatch):
    i = Month().invoices[0]
    true = by_pattern(i["text"], i["email"])
    monkeypatch.setattr("sanad.reader.by_model", lambda *_: ({**true, "total": 99.0, "account": "1111 2222 3333"}, {"by": "m", "input": 1, "output": 1}))
    facts, usage = read(i["text"], i["email"], model=True)
    assert facts["total"] == true["total"] and facts["account"] == true["account"]
    assert usage["dropped"] == ["total", "account"]


def test_the_page_holds_an_answer_to_its_rules(month_done):
    t, month = team()
    app = App(t, month)
    case = by_story(month, "above what was approved")
    held = app.decide(case)
    assert held["decision"] == "hold" and held["ask"]
    for bad in ({}, {"by": "Hala", "answer": "maybe", "text": "x"}, {"by": "", "answer": "approve", "text": "x"}):
        with pytest.raises(ValueError):
            app.answer(case, bad)
    after = app.answer(case, {"by": "Hala", "answer": "approve", "text": "Agreed by phone", "until": "2026-12-31"})
    assert after["answers"][0]["by"] == "Hala" and not after["ask"] and after["intact"]
    with pytest.raises(ValueError):
        app.answer(case, {"by": "Hala", "answer": "approve", "text": "again"})
    assert app.seal(case)["after"] and not app.seal(case)["before"]


def test_meko_replies_are_read_in_both_forms():
    body = {"jsonrpc": "2.0", "id": 1, "result": {"content": [{"type": "text", "text": json.dumps({"ok": 1})}]}}
    assert Meko._result(json.dumps(body)) == {"ok": 1}
    assert Meko._result("event: message\ndata: " + json.dumps(body) + "\n\n") == {"ok": 1}
    body["result"]["content"][0]["text"] = json.dumps({"error": "not_found", "detail": "x"})
    with pytest.raises(MekoError, match="not_found"):
        Meko._result(json.dumps(body))


def test_nothing_in_the_data_is_real():
    for i in Month().invoices:
        assert re.search(r"@[\w-]+\.example", i["email"])
