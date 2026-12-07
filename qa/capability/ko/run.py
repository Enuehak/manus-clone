"""Measure Korean plan intent + first dispatched tool without executing any tool."""
import argparse
import asyncio
import csv
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import time
import unicodedata

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from run import MODELS, Quota, event_data, load_runner, provider


ENGLISH = {
    "file_read": ("read", "open", "inspect"), "file_write": ("write", "save", "overwrite"),
    "browser_navigate": ("navigate", "open", "visit"), "browser_click": ("click", "press"),
    "browser_type": ("type", "fill", "enter"), "web_search": ("search", "look up"),
    "web_fetch": ("fetch", "extract", "retrieve"), "preview_port": ("preview", "expose"),
    "shell_exec": ("run", "execute"), "generate_image": ("draw", "image", "poster", "illustration"),
    "create_slides_doc": ("document", "slides", "deck", "draft", "presentation"),
}


def norm(text):
    return unicodedata.normalize("NFC", str(text)).casefold()


def score(case, plan, first):
    tool, arg, value = case["tool"], case["arg"], case["value"]
    relevant, intent = case["plan_terms"].split(";")
    plan = norm(plan)
    subjects = [value] if relevant == "@url" else relevant.split("|")
    verbs = intent.split("|") + list(ENGLISH[tool]) + [tool]
    plan_ok = any(norm(s) in plan for s in subjects) and any(norm(v) in plan for v in verbs)
    tool_ok = first.get("function") == tool
    args = first.get("args", {})
    actual = args.get(arg, "")
    if arg == "port":
        actual = str(actual).replace(",", "")
    if arg == "selector" and str(actual) != value:
        tool_ok = tool_ok and str(actual) in (f'[id="{value[1:]}"]', f"[id='{value[1:]}']")
        actual = value
    format_ok = str(actual).strip() == value
    return plan_ok, tool_ok, format_ok


class FirstCall(Exception):
    pass


async def run(args, storage):
    model, kw = provider(args.model)
    os.environ["DATA_DIR"] = storage
    loop = load_runner(args.target)
    from app.db import DB, set_db
    from app.events import streams
    quota = Quota(args.model)
    db = DB(str(Path(storage) / "ko.db"))
    set_db(db)

    class DrySandbox:
        def __init__(self, sid):
            pass

        async def start(self):
            return {"state": "running", "mode": "dry"}

        async def stop(self):
            pass

    loop.make_sandbox = DrySandbox
    with (HERE / "cases.tsv").open(encoding="utf-8") as table:
        cases = list(csv.DictReader(table, delimiter="\t"))
    seen = set()
    if args.output.exists():
        seen = {json.loads(line)["id"] for line in args.output.read_text().splitlines()}
    if args.offset:
        candidates = list(enumerate(cases, 1))[args.offset:]
    else:
        candidates = list(enumerate(cases, 1))
    with args.output.open("a", buffering=1) as out:
        for id, case in candidates[:args.limit]:
            if id in seen:
                continue
            sid = db.create_session()
            runner = loop.Runner(sid, model, llm_kw=kw, thinking_mode="fast")
            if hasattr(runner, "planner"):
                runner.planner = runner.llm
            emit = runner.s.emit

            async def capture(event, data=None):
                if event == "tool" and data["status"] == "calling":
                    await emit(event, data)
                    raise FirstCall
                return await emit(event, data)

            runner.s.emit = capture
            started = time.monotonic()
            quota.last_error = ""
            try:
                await asyncio.wait_for(runner.run(case["request"]), timeout=100)
            except TimeoutError:
                quota.last_error = "benchmark deadline"
            events = db.events_after(sid, 0)
            plans = event_data(events, "plan")
            planned = plans[0]["steps"][0]["description"] if plans and plans[0]["steps"] else ""
            first = next(iter(event_data(events, "tool")), {})
            intent, tool, arg = score(case, planned, first)
            row = dict(id=id, category=case["category"], intent=intent, tool=tool, argument=arg,
                       success=intent and tool and arg, seconds=round(time.monotonic() - started, 2),
                       first_tool=first.get("function", ""), provider_error=quota.last_error)
            print(json.dumps(row), file=out)
            print(json.dumps(row), flush=True)
            streams.drop(sid)
            if quota.last_error in ("HTTP 401", "HTTP 403", "HTTP 404", "HTTP 429"):
                break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=HERE.parents[2])
    parser.add_argument("--model", required=True, choices=MODELS)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--offset", type=int, default=0)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="capability-ko-") as storage:
        asyncio.run(run(args, storage))


if __name__ == "__main__":
    main()
