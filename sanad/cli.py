"""sanad run | explain | report | compare | resume | seal | serve | export"""

import argparse
import copy
import json
import signal
import sys
import time

from .books import Books
from .case import Team
from .data import Month
from .explain import as_text, explain, reading_seconds
from .meko import Meko, MekoError
from .policy import Policy
from .record import Record
from .report import audit, compare
from .web import App, export, serve


def build(args, name=None, memory=True, quiet=False):
    meko, month = Meko(), Month()
    fresh = meko.use_datapack(name or args.datapack, "Sanad: supplier invoices, decided with a record")
    books = Books(args.books if memory and name is None else ":memory:")
    if not books.inbox():
        books.load(month)
    team = Team(meko, books, Policy(), memory=memory, model=args.model)
    if fresh:
        team.file_policy()
        if not quiet:
            print(f"Made the datapack {name or args.datapack} and filed the payment policy in it.")
    return team, month


def go(team, month, show=True, answers=True):
    decided = {}
    for i in month.invoices:
        steps = team.handle(i["id"])
        d = next(s for s in steps if s["agent"] == "decider")
        decided[i["id"]] = d["decision"]
        if show:
            print(f"{i['id']}  {i['date']}  {d['decision']:<6}  {d['why']}")
        if answers and i["id"] in month.answers and not any(s["agent"] == "person" for s in steps):
            team.answer(i["id"], **month.answers[i["id"]])
    return decided


def main(argv=None):
    p = argparse.ArgumentParser(prog="sanad", description=__doc__)
    p.add_argument("--datapack", default="sanad")
    p.add_argument("--books", default="sanad.db", help="the buyer's books, one SQLite file")
    p.add_argument("--model", action="store_true", help="read invoices with the model in SANAD_MODEL_URL")
    sub = p.add_subparsers(dest="do", required=True)
    sub.add_parser("run", help="decide the whole invented month, with the scripted answers of people")
    for name, words in (("explain", "explain one decision from its record"), ("resume", "stop a case half way, then pick it up"),
                        ("seal", "change one word in a copy of the record and see whether it shows")):
        sub.add_parser(name, help=words).add_argument("case")
    sub.add_parser("report", help="the audit report, as JSON").add_argument("--full", action="store_true")
    sub.add_parser("compare", help="the same month with and without shared memory")
    sub.add_parser("serve", help="the web page").add_argument("--port", type=int, default=8080)
    sub.add_parser("export", help="the page as plain files, read only").add_argument("folder")
    args = p.parse_args(argv)
    if args.do != "serve" and hasattr(signal, "SIGPIPE"):
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)  # `sanad run | head` ends quietly; the server must outlive a closed tab
    try:
        if args.do == "compare":
            out = {}
            for label, memory in (("with shared memory", True), ("without", False)):
                team, month = build(args, f"sanad-{'with' if memory else 'without'}-{int(time.time())}", memory, quiet=True)
                out[label] = compare(go(team, month, show=False), month)
            print(json.dumps(out, indent=2))
            return 0
        team, month = build(args)
        if args.do == "run":
            go(team, month)
        elif args.do == "explain":
            text = as_text(explain(team.record(args.case).steps()))
            print(text, f"\n\nAbout {reading_seconds(text)} seconds to read.")
        elif args.do == "resume":
            team.run = f"resume-{int(time.time())}"
            try:
                team.handle(args.case, stop_before="decider")
            except InterruptedError as stop:
                print(stop)
            print("In the record so far:", ", ".join(s["agent"] for s in team.record(args.case).steps()))
            steps = team.handle(args.case)
            print("Picked up at:", next(s["agent"] for s in steps if s["resumed"]))
            print("Decision:", next(s["decision"] for s in steps if s["agent"] == "decider"))
        elif args.do == "seal":
            steps = team.record(args.case).steps()
            print("As written:", Record.problems(steps) or "intact")
            changed = copy.deepcopy(steps)
            f = changed[1]["findings"][0]
            f["text"] = f["text"].replace("is", "was", 1) + " (edited)"
            print("With one sentence edited:", "; ".join(Record.problems(changed)))
        elif args.do == "report":
            r = audit(team, [i["id"] for i in month.invoices])
            if not args.full:
                r.pop("rows")
            print(json.dumps(r, indent=2, ensure_ascii=False))
        elif args.do == "serve":
            serve(team, month, args.port)
        elif args.do == "export":
            export(App(team, month), args.folder)
            print(f"Wrote {args.folder}")
    except MekoError as error:
        print(f"Meko: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
