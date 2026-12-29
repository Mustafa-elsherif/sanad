"""One case's conversation in Meko, and the links between its steps."""

import hashlib
import json

OWNER = "sanad"


def plain(value):
    """The same value however it was stored: a database may hand 37962.0 back as 37962."""
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def link(step):
    """The fingerprint of one step, over everything in it except the fingerprint itself."""
    body = plain({k: v for k, v in step.items() if k != "hash"})
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


class Record:
    """The steps of one case, in order, as turns of one Meko conversation."""

    owner = OWNER

    def __init__(self, meko, case, title="", run="1"):
        self.meko = meko
        self.case = case
        made = meko.call("conversation_create", agent_id=OWNER, session_id=f"sanad:{meko.datapack}:{case}:{run}",
                         title=title or case, metadata={"case": case})
        self.id = made["id"]

    def steps(self):
        got = self.meko.call("conversation_get", agent_id=OWNER, conversation_id=self.id, include_messages=True)
        out = []
        for m in sorted(got.get("messages") or [], key=lambda m: (m.get("metadata") or {}).get("n", 0)):
            meta = m.get("metadata") or {}
            if isinstance(meta, str):
                meta = json.loads(meta)
            if "agent" in meta:
                out.append(meta)
        return out

    def add(self, step, asked, said, plan):
        self.meko.call("conversation_add_message", agent_id=OWNER, conversation_id=self.id, input=asked, output=said,
                       reasoning=step.get("why", ""), plan=plan, metadata=step, seed=f"{self.id}:{step['n']}")

    @staticmethod
    def problems(steps):
        out, before = [], ""
        for n, step in enumerate(steps, 1):
            if step["n"] != n:
                out.append(f"step {n} is missing")
                break
            if step["prev"] != before:
                out.append(f"step {n} does not follow the step before it")
            if link(step) != step["hash"]:
                out.append(f"step {n} was changed after it was written")
            before = step["hash"]
        return out
