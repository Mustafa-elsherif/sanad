"""Runs one invoice past the agents and writes every step to Meko.

The record is the only thing the agents share. Each step is one turn of the case's conversation, and carries the
hash of the step before it, so a step that is changed, dropped or reordered later shows. A case that stops half way
is picked up from its record.
"""

import base64
import hashlib
import json
import time

from .agents import TEAM, WORDS, seen
from .explain import as_text, explain
from .meko import MekoError
from .record import Record, link


class Desk:
    """What an agent may touch: the document, the books, the policy, and Meko under the agent's own name."""

    def __init__(self, team, case, record, steps):
        self.books, self.policy, self.meko, self.model = team.books, team.policy, team.meko, team.model
        self.memory, self.case, self.record, self.steps = team.memory, case, record, steps
        self.document = team.books.invoice(case)
        self.agent, self.looked = "", []

    @property
    def facts(self):
        return next(s["facts"] for s in self.steps if s["agent"] == "reader")

    @property
    def findings(self):
        return [f for s in self.steps for f in s["findings"]]

    def _search(self, query, filters=None, source="memory", limit=5):
        """Meko's search as this agent. What was asked and what came back go into the step."""
        got = self.meko.call("context_search", agent_id=f"sanad_{self.agent}", conversation_id=self.record.id,
                             query=query, force_source=source, limit=limit, **({"filters": filters} if filters else {}))
        hits = got["results"].get(source) or []
        self.looked.append({"query": query, "source": source, "found": [h["id"] for h in hits]})
        return hits

    def recall(self, query, filters):
        """Answers people gave earlier, to any agent, in any case."""
        return self._search(query, filters) if self.memory else []

    def clause(self, rule, about):
        """The policy's own words for a rule, as Meko returns them, so the reader sees the source."""
        name = self.policy.rules[rule]["name"]
        for hit in self._search(f"{rule} {name}: {about}", source="knowledge_base", limit=4):
            if f"{rule} {name}" in hit["chunk_text"] or self.policy.rules[rule]["text"][:60] in hit["chunk_text"]:
                return {"text": self.policy.rules[rule]["text"], "chunk": hit["id"]}
        return {"text": self.policy.rules[rule]["text"], "chunk": None}

    def reread(self):
        steps = self.record.steps()
        return Record.problems(steps), steps


class Team:
    def __init__(self, meko, books, policy, memory=True, model=False, run="1"):
        self.meko, self.books, self.policy = meko, books, policy
        self.memory, self.model, self.run = memory, model, run

    def record(self, case):
        i = self.books.invoice(case)
        return Record(self.meko, case, f"{case} · {i['text'].splitlines()[1][6:]} · {i['date']}", self.run)

    def handle(self, case, stop_before=None):
        """Takes a case from wherever its record ends to its decision. Finished steps are never run again."""
        record = self.record(case)
        steps = record.steps()
        done = {s["agent"] for s in steps}
        desk = Desk(self, case, record, steps)
        for agent in TEAM:
            if agent.name in done:
                continue
            if agent.name == stop_before:
                raise InterruptedError(f"{case} stopped before the {agent.title}")
            desk.agent, desk.looked = agent.name, []
            began = time.perf_counter()
            result = agent.run(desk)
            step = {"n": len(steps) + 1, "agent": agent.name, "case": case, **result, "looked": desk.looked,
                    "policy": self.policy.version, "ms": round((time.perf_counter() - began) * 1000),
                    "resumed": bool(done), "prev": steps[-1]["hash"] if steps else ""}
            step["hash"] = link(step)
            record.add(step, agent.asks, self._said(agent, step), self._plan(agent, step))
            steps.append(step)
            if agent.name == "decider":
                self.books.record(case, desk.facts, desk.document["supplier"], step["decision"])
            if agent.name == "checker":
                self._keep_voucher(record, steps)
        return steps

    def _keep_voucher(self, record, steps):
        """The explanation as one file in Meko, so it can be handed to someone who has no access to the records."""
        text = as_text(explain(steps)).encode()
        self.meko.call("artifact_put", agent_id="sanad_checker", conversation_id=record.id, filename=f"{record.case}.txt",
                       content_type="text/plain", content_base64=base64.b64encode(text).decode())

    @staticmethod
    def _said(agent, step):
        if agent.name == "decider":
            return WORDS[step["decision"]]
        if agent.name == "checker":
            return "Yes, the record leads to the same decision." if step["agrees"] else "No. " + "; ".join(step["problems"])
        return " ".join(f["text"] for f in step["findings"])

    @staticmethod
    def _plan(agent, step):
        plan = [f"Looked at: {e['ref']}" for e in {e["ref"]: e for f in step["findings"] for e in f["evidence"]}.values()]
        return (plan + [f"Searched Meko: {q['query']}" for q in step["looked"]])[:6] or [agent.asks]

    def answer(self, case, answer, by, kind, text, **detail):
        """A person's answer to a held or refused case. It becomes shared memory only because a person gave it."""
        record = self.record(case)
        steps = record.steps()
        supplier = self.books.invoice(case)["supplier"]
        memory = None
        if self.memory:
            tags = {"kind": kind, "case": case, "by": by, "supplier": supplier, **detail}
            memory = self.meko.call("memory_add", agent_id="sanad_person", conversation_id=record.id, text=text,
                                    metadata=tags)["results"][0]["id"]
        step = {"n": len(steps) + 1, "agent": "person", "case": case, "by": by, "answer": answer, "kind": kind,
                "findings": [], "why": text, "saved": memory, "looked": [], "policy": self.policy.version, "ms": 0,
                "resumed": False, "evidence": [seen("memory", memory, text)] if memory else [],
                "prev": steps[-1]["hash"] if steps else ""}
        step["hash"] = link(step)
        record.add(step, "What does the person in charge say?", text, [f"{by} answered: {answer}"])
        facts = next(s["facts"] for s in steps if s["agent"] == "reader")
        self.books.record(case, facts, supplier, "reject" if answer == "refuse" else "approved")
        return step

    def file_policy(self, wait=20):
        """Puts the policy in the datapack's knowledge base, through Meko's own upload."""
        raw = self.policy.text.encode()
        name = f"payment-policy-{self.policy.version}.md"
        setup = self.meko.call("conversation_create", agent_id=Record.owner, session_id="sanad:policy", title="Payment policy")["id"]
        got = self.meko.call("knowledgebase_upload_document", agent_id=Record.owner, conversation_id=setup, filename=name, size=len(raw),
                             content_hash=hashlib.sha256(raw).hexdigest(), content_head_base64=base64.b64encode(raw[:3072]).decode())
        if got.get("url"):
            self.meko.post_file(got["url"], got.get("fields") or {}, name, raw)
        until = time.time() + wait
        while time.time() < until:
            state = self.meko.call("knowledgebase_document_status", agent_id=Record.owner, conversation_id=setup, document_key=got["key"])
            if state.get("state") == "completed":
                return state
            if state.get("state") == "failed":
                raise MekoError("policy_not_indexed", json.dumps(state)[:200])
            time.sleep(0.4)
        return state
