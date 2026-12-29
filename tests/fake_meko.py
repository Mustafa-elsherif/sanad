"""A stand-in for Meko that keeps everything in memory, so the tests need no server. Search matches words."""

import json
import re
import uuid


class FakeMeko:
    datapack = "test"

    def __init__(self):
        self.conversations, self.memories, self.chunks, self.calls, self.files = {}, [], [], [], {}

    def call(self, tool, **a):
        self.calls.append((tool, a.get("agent_id")))
        for key in ("metadata", "filters"):
            if isinstance(a.get(key), str):
                a[key] = json.loads(a[key])
        return getattr(self, tool)(**json.loads(json.dumps(a)))

    def conversation_create(self, session_id, title="", metadata=None, agent_id=None):
        return self.conversations.setdefault(session_id, {"id": session_id, "title": title, "messages": []})

    def conversation_add_message(self, conversation_id, metadata, seed, **turn):
        messages = self.conversations[conversation_id]["messages"]
        if all(m["seed"] != seed for m in messages):
            messages.append({**turn, "metadata": metadata, "seed": seed})
        return {"status": "accepted"}

    def conversation_get(self, conversation_id, **_):
        return self.conversations[conversation_id]

    def memory_add(self, text, metadata, agent_id, conversation_id):
        self.memories.append({"id": str(uuid.uuid4()), "memory": text, "metadata": metadata})
        return {"results": [self.memories[-1]]}

    def artifact_put(self, filename, content_base64, **_):
        self.files[filename] = content_base64
        return {"artifact_id": filename}

    def context_search(self, query, force_source, limit, filters=None, **_):
        if force_source == "knowledge_base":
            code = re.match(r"P\d+ ", query).group(0)
            return {"results": {"knowledge_base": [c for c in self.chunks if code in c["chunk_text"]][:limit]}}
        hits = [m for m in self.memories if all(m["metadata"].get(k) == v for k, v in (filters or {}).items())]
        return {"results": {"memory": hits[:limit]}}
