"""The web page: the month's invoices, one voucher at a time, and the answers people give. Local use only."""

import copy
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from urllib.parse import urlparse

from .explain import as_text, explain, reading_seconds
from .meko import MekoError
from .record import Record
from .report import audit

STATIC = Path(__file__).with_name("static")
TYPES = {".html": "text/html; charset=utf-8", ".woff2": "font/woff2", ".css": "text/css", ".js": "text/javascript",
         ".svg": "image/svg+xml"}
KINDS = {"P3": "price", "P4": "account"}


def questions(e):
    """What a person can be asked about a held case, and what saying yes would teach every agent."""
    out = []
    for r in e["reasons"]:
        kind = KINDS.get(r["rule"], "note")
        out.append({"rule": r["rule"], "kind": kind, "remembered": kind != "note"})
    return out


class App:
    def __init__(self, team, month):
        self.team, self.month, self.lock = team, month, Lock()

    def listing(self):
        done = self.team.books.decisions()
        rows = []
        for i in self.team.books.inbox():
            lines = i["text"].splitlines()
            rows.append({"id": i["id"], "supplier": lines[1][6:], "date": i["date"],
                         "total": next(x[7:] for x in lines if x.startswith("Total: ")), "decision": done.get(i["id"])})
        return {"rows": rows}

    def show(self, case):
        steps = self.team.record(case).steps()
        if not any(s["agent"] == "decider" for s in steps):
            i = self.team.books.invoice(case)
            return {"case": case, "decision": None, "text": i["text"], "email": i["email"]}
        e = explain(steps)
        i = self.team.books.invoice(case)
        return {**e, "text": i["text"], "email": i["email"], "seconds": reading_seconds(as_text(e)), "questions": questions(e),
                "ask": not e["answers"] and (e["decision"] == "hold" or any(r["rule"] == "P6" for r in e["reasons"]))}

    def decide(self, case):
        self.team.handle(case)
        return self.show(case)

    def answer(self, case, body):
        e = self.show(case)
        if e["decision"] is None or e["answers"]:
            raise ValueError("this case is not waiting for an answer")
        by, answer = str(body.get("by", "")).strip()[:80], body.get("answer")
        note = str(body.get("text", "")).strip()[:400]
        if not by or answer not in ("approve", "refuse") or not note:
            raise ValueError("a name, an answer and a reason are needed")
        rules, facts = {r["rule"] for r in e["reasons"]}, e["facts"]
        if answer == "refuse" and body.get("fraud"):
            detail = {"kind": "fraud", "account": facts["account"], "domain": facts["domain"]}
            on_file = self.team.books.supplier_by_name(facts["supplier"])
            if on_file and on_file["domain"] == facts["domain"]:
                detail.pop("domain")
            if on_file and on_file["account"] == facts["account"]:
                detail.pop("account")
        elif answer == "approve" and "P4" in rules:
            detail = {"kind": "account", "account": facts["account"]}
        elif answer == "approve" and "P3" in rules:
            detail = {"kind": "price", "price": facts["price"], "until": str(body.get("until") or facts["date"])[:10]}
        else:
            detail = {"kind": "note"}
        self.team.answer(case, answer, by, text=note, **detail)
        return self.show(case)

    def seal(self, case):
        """Edits one sentence in a copy of the record, to show that it would be noticed."""
        steps = self.team.record(case).steps()
        changed = copy.deepcopy(steps)
        f = changed[1]["findings"][-1]
        before, f["text"] = f["text"], f["text"].rstrip(".") + ", as agreed."
        return {"before": Record.problems(steps), "sentence": before, "edited": f["text"], "after": Record.problems(changed)}


def export(app, folder):
    """The page as plain files, read only, so a finished run can be shown on any web host."""
    folder = Path(folder)
    (folder / "data").mkdir(parents=True, exist_ok=True)
    for file in STATIC.iterdir():
        body = file.read_bytes()
        if file.suffix == ".html":
            body = body.replace(b"<html ", b'<html data-files="1" ', 1).replace(b'href="/report"', b'href="report.html"').replace(b'href="/"', b'href="./"')
        (folder / file.name).write_bytes(body)

    def write(name, value):
        (folder / "data" / f"{name}.json").write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    listing = app.listing()
    write("cases", listing)
    write("report", audit(app.team, [r["id"] for r in listing["rows"]]))
    for row in listing["rows"]:
        write(f"case-{row['id']}", {**app.show(row["id"]), "ask": False})
        write(f"seal-{row['id']}", app.seal(row["id"]))


def handler(app):
    class Handler(BaseHTTPRequestHandler):
        server_version = "Sanad"

        def log_message(self, *_):
            pass

        def send(self, status, body, kind="application/json"):
            body = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("content-type", kind)
            self.send_header("content-length", str(len(body)))
            self.send_header("x-content-type-options", "nosniff")
            self.send_header("content-security-policy", "default-src 'self'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'")
            try:
                self.end_headers()
                self.wfile.write(body)
            except ConnectionError:
                self.close_connection = True  # the reader closed the page

        def answer(self, work):
            try:
                with app.lock:
                    self.send(200, work())
            except (KeyError, ValueError) as error:
                self.send(400, {"error": str(error).strip("'")})
            except MekoError as error:
                self.send(502, {"error": f"Meko did not answer: {error}"})

        def do_GET(self):
            path = urlparse(self.path).path
            if path == "/api/cases":
                return self.answer(app.listing)
            if path == "/api/report":
                return self.answer(lambda: audit(app.team, [i["id"] for i in app.month.invoices]))
            if path.startswith("/api/case/"):
                return self.answer(lambda: app.show(path.rsplit("/", 1)[1]))
            name = {"/": "index.html", "/report": "report.html"}.get(path, path.lstrip("/"))
            file = (STATIC / name).resolve()
            if file.parent != STATIC.resolve() or not file.is_file():
                return self.send(404, {"error": "not found"})
            return self.send(200, file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream"))

        def do_POST(self):
            # Only this page may post: a form on another site cannot send this header.
            if self.headers.get("x-sanad") != "1":
                return self.send(403, {"error": "refused"})
            parts = urlparse(self.path).path.strip("/").split("/")
            size = min(int(self.headers.get("content-length") or 0), 10_000)
            try:
                body = json.loads(self.rfile.read(size) or b"{}")
            except ValueError:
                return self.send(400, {"error": "not JSON"})
            if len(parts) == 3 and parts[0] == "api" and parts[1] in ("decide", "answer", "seal"):
                work = {"decide": lambda: app.decide(parts[2]), "answer": lambda: app.answer(parts[2], body),
                        "seal": lambda: app.seal(parts[2])}[parts[1]]
                return self.answer(work)
            return self.send(404, {"error": "not found"})

    return Handler


def serve(team, month, port):
    server = ThreadingHTTPServer(("127.0.0.1", port), handler(App(team, month)))
    print(f"Sanad is at http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
