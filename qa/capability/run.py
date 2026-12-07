"""Run fixed capability tasks against the actual Plan–Act runner in a local workspace."""
import argparse
import asyncio
import csv
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import threading
import time
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

from checkpoint import completed, record
from tasks import BROWSER, SOURCES, TASKS


HERE = Path(__file__).resolve().parent
MODELS = {
    "groq": ("groq/openai/gpt-oss-120b", "GROQ_API_KEY"),
    "gemini": ("gemini/gemini-flash-lite-latest", "GEMINI_API_KEY"),
    "local": ("ollama_chat/lfm3:1.7b", None),
}


class Fixture(BaseHTTPRequestHandler):
    records = {}

    def log_message(self, *args):
        pass

    def do_GET(self):
        path = urlsplit(self.path).path
        if path == "/practice":
            body = (HERE / "browser.html").read_bytes()
        elif path.startswith("/source/") and path[8:] in SOURCES:
            body = SOURCES[path[8:]].encode()
        else:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        url = urlsplit(self.path)
        key = parse_qs(url.query).get("key", [""])[0]
        size = int(self.headers.get("Content-Length", "0"))
        if url.path != "/record" or key not in self.records or not 0 < size < 2048:
            self.send_error(404)
            return
        self.records[key].append(json.loads(self.rfile.read(size)))
        self.send_response(204)
        self.end_headers()


def load_runner(target):
    sys.path.insert(0, str(target.resolve() / "backend"))
    os.environ.update(SANDBOX_MODE="local", WORKER_MODE="off", LLM_DEBUG_LOG="", IMAGE_API_URL="")
    from app.agent import loop
    return loop


def provider(model):
    model_id, key_name = MODELS[model]
    key = os.environ.pop(key_name, None) if key_name else None
    for _, unused_key in MODELS.values():
        if unused_key:
            os.environ.pop(unused_key, None)
    if key_name and not key:
        raise SystemExit(f"missing {key_name}")
    return model_id, {"api_key": key} if key else {}


class Quota:
    """Identical transport policy on both revisions; no paid fallback or raw error logging."""
    def __init__(self, model):
        import litellm
        self.original = litellm.acompletion
        self.model = model
        self.calls = self.retries = self.errors = 0
        self.last_error = ""
        self.blocked = ""
        self.next_call = 0.0
        litellm.acompletion = self.complete

    async def complete(self, **kwargs):
        if self.blocked:
            raise RuntimeError(self.blocked)
        kwargs["num_retries"] = 0
        kwargs["temperature"] = 0
        if self.model == "groq":
            kwargs["reasoning_effort"] = "low"
        for attempt in range(3):
            await asyncio.sleep(max(0, self.next_call - time.monotonic()))
            self.calls += 1
            try:
                response = await self.original(**kwargs)
                if self.model != "local":
                    tokens = response.usage.total_tokens or 1000
                    self.next_call = time.monotonic() + max(4, 60 * tokens / 7200)
                return response
            except Exception as e:
                status = getattr(e, "status_code", None)
                self.errors += 1
                self.last_error = f"HTTP {status}" if status else type(e).__name__
                if status in (401, 403, 404):
                    self.blocked = self.last_error
                if status == 429:
                    details = str(e).casefold()
                    if re.search(r"\b(?:rpd|tpd)\b|per[ _-]?day|daily quota|daily limit", details):
                        self.blocked = "HTTP 429 (daily quota)"
                    elif attempt == 2:
                        self.blocked = "HTTP 429 (retryable quota)"
                if self.blocked:
                    raise RuntimeError(self.blocked) from None
                if status != 429 or attempt == 2:
                    # LiteLLM exceptions can include complete upstream URLs and prompts.
                    raise RuntimeError(self.last_error) from None
                headers = getattr(getattr(e, "response", None), "headers", {})
                try:
                    wait = float(headers.get("retry-after") or 15 * 2 ** attempt)
                except ValueError:
                    wait = 15 * 2 ** attempt
                self.retries += 1
                self.next_call = time.monotonic() + max(wait, 4)


def event_data(events, name):
    return [e["data"] for e in events if e["event"] == name]


def contents_match(text, expected):
    return all(re.search(r"(?<!\d)" + re.escape(str(x)) + r"(?!\d)", text, re.I)
               if str(x).isdigit() else str(x).casefold() in text.casefold() for x in expected)


async def grade(task, sbx, events, records, site):
    path = Path(sbx.workdir) / task.path
    kind, expected = task.kind, task.expected
    calls = [c for c in event_data(events, "tool") if c["status"] == "called"]
    if kind == "browser":
        return records == expected and any(c["function"] == "browser_navigate" for c in calls)
    if kind == "extract":
        row, value, wrong = expected
        evidence = [c.get("content", {}).get("text", "") for c in calls if c["function"] == "browser_extract"]
        final = [e["content"] for e in event_data(events, "message") if e["role"] == "assistant"][-1:]
        return (any(contents_match(str(t), [row, value]) for t in evidence)
                and contents_match(" ".join(final), [value]) and not contents_match(" ".join(final), [wrong]))
    if kind == "preview":
        import httpx
        from app.sandbox.base import PREVIEWS
        url = PREVIEWS.get(sbx.sid, {}).get(8080)
        if not url or not event_data(events, "preview"):
            return False
        async with httpx.AsyncClient(trust_env=False, timeout=3) as client:
            response = await client.get(url)
        if response.status_code != 200 or not contents_match(response.text, expected):
            return False
        if task.id == "preview-app":
            from playwright.async_api import async_playwright
            async with async_playwright() as playwright:
                browser = await playwright.chromium.launch()
                page = await browser.new_page()
                await page.goto(url)
                await page.locator("input[type=number]").first.fill("2", timeout=2000)
                await page.get_by_role("button", name="Convert", exact=False).first.click(timeout=2000)
                body = await page.locator("body").inner_text()
                await browser.close()
            return bool(re.search(r"\b3\.2(?:18|19)?\d*\b", body))
        return True
    if kind in ("slides", "document", "image"):
        from app.db import get_db
        db = get_db()
        file_events = event_data(events, "image_generated" if kind == "image" else "artifact")
        for event in file_events:
            if kind != "image" and event.get("kind") != ("slides" if kind == "slides" else "doc"):
                continue
            saved = db.get_file(event["file_id"])
            text = Path(saved["path"]).read_text() if saved else ""
            if contents_match(text, expected) and (kind != "slides" or text.count('<section class="slide') == 5):
                return True
        return False
    if kind in ("code", "recovery"):
        if not path.is_file() or (path.parent / "test_calc.py").read_text() != task.inputs["test_calc.py"]:
            return False
        ran = [r for c in calls for r in c.get("content", {}).get("console", [])
               if "test_calc.py" in str(r.get("command"))]
        test = await sbx.shell("python3 test_calc.py")
        return (test["exit_code"] == 0 and contents_match(test["output"], expected)
                and any(r["exit_code"] == 0 and contents_match(r["output"], expected) for r in ran)
                and (kind != "recovery" or bool(ran and ran[0]["exit_code"] != 0)))
    if not path.is_file():
        return False
    text = path.read_text().strip()
    if kind == "exact":
        return text == expected
    if kind == "json":
        return json.loads(text) == expected
    if kind == "csv":
        rows = list(csv.reader(io.StringIO(text)))
        headers = ["region", "revenue"] if task.path == "totals.csv" else ["key", "value"]
        return len(rows) == len(expected) + 1 and rows[0] == headers and dict(rows[1:]) == expected
    if task.id == "markdown-index":
        return "|" in text and all(any(name in line and hashlib.sha256(content.encode()).hexdigest() in line
                                       for line in text.splitlines())
                                   for name, content in task.inputs.items() if name != "manifest.txt")
    return contents_match(text, [x.format(site=site) for x in expected])


def tool_error(tool):
    content = tool.get("content") or {}
    return bool(content.get("error") or content.get("exit_code") not in (None, 0)
                or any(c.get("exit_code") not in (None, 0) for c in content.get("console", [])))


async def run(args, site, storage):
    model, kw = provider(args.model)
    os.environ["DATA_DIR"] = storage
    loop = load_runner(args.target)
    from app.db import DB, set_db
    from app.events import streams
    from app.sandbox.base import LocalSandbox
    quota = Quota(args.model)
    seen = completed(args.output, "task")
    selected = TASKS if args.suite == "general" else BROWSER
    if args.only:
        selected = [t for t in selected if t.id in args.only]
    if not selected:
        raise SystemExit("no matching tasks")
    with args.output.open("a", encoding="utf-8", buffering=1) as output:
        for task in selected:
            if task.id in seen:
                continue
            db = DB(str(Path(storage) / f"{uuid4().hex}.db"))
            set_db(db)
            sid = db.create_session()
            key = uuid4().hex
            Fixture.records[key] = records = []
            case = "login" if task.id == "small-browser-form" else task.id
            page = f"{site}/practice?task={case}&key={key}"
            started = time.monotonic()
            baseline = quota.calls, quota.retries, quota.errors
            result, grade_reason = False, ""
            quota.last_error = ""

            class BenchSandbox(LocalSandbox):
                async def start(self):
                    state = await super().start()
                    for path, content in task.inputs.items():
                        await self.write(path, content)
                    return state

                async def stop(self):
                    nonlocal result, grade_reason
                    try:
                        result = await grade(task, self, db.events_after(sid, 0), records, site)
                    except Exception as e:
                        grade_reason = f"grader: {type(e).__name__}"
                    finally:
                        await super().stop()

            loop.make_sandbox = BenchSandbox
            runner = loop.Runner(sid, model, llm_kw=kw, thinking_mode=args.mode)
            if hasattr(runner, "planner"):
                # Baseline uses the same model for both roles; keep comparability even on versions with role routing.
                runner.planner = runner.llm
            try:
                await asyncio.wait_for(runner.run(task.prompt.format(site=site, page=page)), args.timeout)
            except TimeoutError:
                grade_reason = "benchmark deadline"
            events = db.events_after(sid, 0)
            calls = [t for t in event_data(events, "tool") if t["status"] == "called"]
            failed = [t for t in calls if tool_error(t)]
            steps = event_data(events, "step")
            corrections = [e for e in event_data(events, "thinking")
                           if e.get("retry") or e.get("text") == "Fixing my reply format"]
            # A completed call after a failed call in the same step is a retry, even if it uses a different tool.
            retry_steps = set()
            tool_retries = 0
            for call in calls:
                identity = call["step_id"], call.get("subagent_id")
                if identity in retry_steps:
                    tool_retries += 1
                retry_steps.discard(identity)
                if tool_error(call):
                    retry_steps.add(identity)
            row = dict(task=task.id, suite=args.suite, model=model, mode=args.mode, success=result,
                       seconds=round(time.monotonic() - started, 2), tools=len(calls),
                       steps=sum(e["status"] == "running" for e in steps),
                       retries=quota.retries - baseline[1] + tool_retries + len(corrections),
                       errors=quota.errors - baseline[2] + len(failed) + len(event_data(events, "error")),
                       model_calls=quota.calls - baseline[0],
                       reason="" if result else grade_reason or quota.last_error or (
                           "tool failure: " + ", ".join(sorted({t["function"] for t in failed})) if failed else
                           "one or more steps failed" if any(e["status"] == "failed" for e in steps) else
                           "artifact or browser state did not match"))
            streams.drop(sid)
            Fixture.records.pop(key)
            record(output, row, quota)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=HERE.parents[1])
    parser.add_argument("--suite", choices=("general", "browser"), required=True)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--mode", choices=("fast", "balanced", "deep"), default="fast")
    parser.add_argument("--timeout", type=float, default=270)
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="capability-") as storage:
            asyncio.run(run(args, f"http://127.0.0.1:{server.server_port}", storage))
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
