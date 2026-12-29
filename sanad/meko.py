"""A small client for Meko's MCP endpoint, local or cloud. Standard library only."""

import json
import os
import urllib.error
import urllib.parse
import urllib.request


class MekoError(RuntimeError):
    def __init__(self, code, detail=""):
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


class Meko:
    """Calls Meko's tools. Every call names the agent that makes it and the conversation it belongs to."""

    def __init__(self, url=None, token=None, datapack=None):
        self.url = url or os.environ.get("MEKO_URL", "http://127.0.0.1:7777/mcp")
        self.token = token or os.environ.get("MEKO_TOKEN", "")
        self.datapack = datapack
        self._n = 0

    def call(self, tool, **arguments):
        if self.datapack and "datapack_id" not in arguments and not tool.startswith("datapack_"):
            arguments["datapack_id"] = self.datapack
        for key in ("metadata", "filters"):
            if isinstance(arguments.get(key), dict):
                arguments[key] = json.dumps(arguments[key], ensure_ascii=False)
        self._n += 1
        body = {
            "jsonrpc": "2.0",
            "id": self._n,
            "method": "tools/call",
            "params": {"name": tool, "arguments": arguments},
        }
        request = urllib.request.Request(
            self.url,
            data=json.dumps(body).encode(),
            headers={
                "authorization": f"Bearer {self.token}",
                "content-type": "application/json",
                "accept": "application/json, text/event-stream",
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as reply:
                raw = reply.read().decode()
        except urllib.error.HTTPError as error:
            raise MekoError(f"http_{error.code}", error.read().decode(errors="replace")[:200]) from None
        except urllib.error.URLError as error:
            raise MekoError("unreachable", f"{self.url} ({error.reason})") from None
        return self._result(raw)

    @staticmethod
    def _result(raw):
        if raw.lstrip().startswith(("event:", "data:")):
            lines = [line[5:].strip() for line in raw.splitlines() if line.startswith("data:")]
            raw = lines[-1] if lines else "{}"
        message = json.loads(raw)
        if "error" in message:
            raise MekoError("rpc_error", message["error"].get("message", ""))
        result = message.get("result", {})
        text = "".join(part.get("text", "") for part in result.get("content", []))
        if result.get("isError"):
            raise MekoError("tool_error", text[:300])
        try:
            value = json.loads(text)
        except ValueError:
            return text
        if isinstance(value, dict) and set(value) <= {"error", "detail", "status"} and "error" in value:
            raise MekoError(value["error"], str(value.get("detail", "")))
        return value

    def use_datapack(self, name, description=""):
        """Finds a datapack by name, or makes it, and uses it for every later call."""
        setup = self.call("conversation_create", session_id="sanad:setup", title="Sanad set-up")["id"]
        for row in self.call("datapack_list", conversation_id=setup, query=name, limit=100):
            if row["datapack_name"] == name:
                self.datapack = row["datapack_id"]
                return False
        self.datapack = self.call(
            "datapack_create", conversation_id=setup, name=name, description=description
        )["datapack_id"]
        return True

    def post_file(self, url, fields, filename, content):
        """The upload Meko asks for: its own fields first, then the file, as multipart form data."""
        mark = "sanad-" + os.urandom(8).hex()
        parts = [f'--{mark}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode() for k, v in fields.items()]
        parts.append(f'--{mark}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                     "Content-Type: text/markdown\r\n\r\n".encode() + content + b"\r\n")
        parts.append(f"--{mark}--\r\n".encode())
        request = urllib.request.Request(urllib.parse.urljoin(self.url, url), data=b"".join(parts),
                                         headers={"content-type": f"multipart/form-data; boundary={mark}"})
        with urllib.request.urlopen(request, timeout=60) as reply:
            return reply.status
