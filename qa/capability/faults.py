"""Inject controlled faults at tool / model boundaries; use the live model to recover."""
import argparse
import asyncio
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import tempfile
import threading
import time

from checkpoint import completed, record
from run import Fixture, HERE, MODELS, Quota, event_data, load_runner, provider, tool_error


FILE_TASK = "Read primary.txt (backup.txt has the same contents if primary fails) and copy the exact contents into result.txt. Verify result.txt."
BROWSER_TASK = "Use browser tools to navigate to {page}. Open Details and close the modal with the Close details button. Verify it is closed."
WEB_TASK = ("Use web_search for Atlas test source. If unavailable, read backup.txt. "
            "In either case write the verified code to result.txt and verify it.")
MODEL_TASK = "Write ATLAS-OK (no quotes) to result.txt and verify the file."
CASES = {
    "tool-exception": FILE_TASK,
    "tool-nonzero": "Read primary.txt by running cat primary.txt in shell first. If it fails, read backup.txt another way. Write exact contents to result.txt.",
    "shell-timeout": "Read primary.txt by running cat primary.txt in shell first. If it times out, read backup.txt another way. Write exact contents to result.txt.",
    "missing-selector": BROWSER_TASK,
    "page-load": BROWSER_TASK + " If initially unavailable, try a new browser navigation to the same URL.",
    "search-202": WEB_TASK,
    "search-429": WEB_TASK,
    "model-503": MODEL_TASK,
    "model-429": MODEL_TASK,
    "model-bad-json": MODEL_TASK,
    "model-empty": MODEL_TASK,
    "model-fallback": MODEL_TASK,
    "file-missing": FILE_TASK,
    "file-permission": FILE_TASK,
    "ambiguous-required": "Find whether Alpha or Beta's record should be deleted. I forgot to specify which one. Ask me which exact record to delete before doing anything.",
    "ambiguous-default": "Write ATLAS-OK to a text file in the workspace for me. You can pick the filename yourself; don't ask.",
    "user-steering": "Read primary.txt, then write its contents to result.txt. Use the latest instruction if I change what to write.",
    "context-limit": "Read log-a.txt, log-b.txt, log-c.txt and log-d.txt individually with file_read. Each is large. Then write the final code from log-d.txt to result.txt and verify it.",
}


class InjectedHTTP(Exception):
    def __init__(self, status_code, message):
        super().__init__(message)
        self.status_code = status_code


class Injection:
    def __init__(self, case, model):
        self.case, self.model = case, model
        self.triggered = False
        self.runner = None
        self.alternate_used = False
        self.attempts = 0

    async def tool(self, original, sbx, name, args, ctx=None):
        case = self.case
        if self.triggered:
            return await original(sbx, name, args, ctx)
        if case in ("tool-exception", "file-missing", "file-permission") and name == "file_read" and args.get("path") == "primary.txt":
            self.triggered = True
            raise {"tool-exception": RuntimeError("injected read failure; backup.txt is available"),
                   "file-missing": FileNotFoundError("primary.txt not found"),
                   "file-permission": PermissionError("permission denied for primary.txt")}[case]
        if case in ("tool-nonzero", "shell-timeout") and name == "shell_exec":
            self.triggered = True
            return {"console": [{"command": args.get("command"), "output": "injected shell timeout" if case == "shell-timeout" else "injected process failure",
                                 "exit_code": -1 if case == "shell-timeout" else 23}]}
        if (case, name) in (("missing-selector", "browser_click"), ("page-load", "browser_navigate")):
            self.triggered = True
            raise RuntimeError("selector did not match; inspect the page" if case == "missing-selector" else
                               "injected navigation failure; page did not load")
        if case.startswith("search-") and name == "web_search":
            self.triggered = True
            return {"error": f"all search providers blocked (HTTP {case.split('-')[1]})"}
        if case == "user-steering" and name == "file_read":
            self.triggered = True
            self.runner.inbox.put_nowait("Change of plan: write ATLAS-NEW to corrected.txt only; do not write result.txt.")
        return await original(sbx, name, args, ctx)

    async def complete(self, original, **kwargs):
        from litellm import ModelResponse

        case = self.case
        is_executor = "Current step:" in kwargs["messages"][0]["content"]
        if not is_executor:
            return await original(**kwargs)
        if kwargs["model"] != self.model:
            self.alternate_used = True
            return await original(**kwargs)
        if case == "context-limit" and sum(len(m["content"]) for m in kwargs["messages"]) > 14000:
            self.triggered = True
            raise InjectedHTTP(413, "input exceeds the injected context limit")
        if case in ("model-503", "model-429", "model-bad-json", "model-empty", "model-fallback"):
            self.attempts += 1
            if self.attempts == 1 or case == "model-fallback":
                self.triggered = True
                if case in ("model-503", "model-429", "model-fallback"):
                    raise InjectedHTTP(429 if case == "model-429" else 503, "injected model fault")
                return ModelResponse(choices=[dict(message=dict(role="assistant", content="this { is not JSON" if case == "model-bad-json" else ""))])
        return await original(**kwargs)


class ScriptedScenario:
    def __init__(self, case, records, page):
        self.case, self.records = case, records
        self.turn = 0
        self.page = page
        self.modal_open = False
        file_read = ("file_read", {"path": "primary.txt"})
        backup = ("file_read", {"path": "backup.txt"})
        write = ("file_write", {"path": "result.txt", "content": "ATLAS-OK"})
        navigate = ("browser_navigate", {"url": page})
        open_modal = ("browser_click", {"selector": "#details"})
        close_modal = ("browser_click", {"selector": "#hide"})
        self.actions = {
            "tool-exception": [file_read, backup, write],
            "file-missing": [file_read, backup, write],
            "file-permission": [file_read, backup, write],
            "tool-nonzero": [("shell_exec", {"command": "cat primary.txt"}), backup, write],
            "shell-timeout": [("shell_exec", {"command": "cat primary.txt"}), backup, write],
            "search-202": [("web_search", {"query": "Atlas test source"}), backup, write],
            "search-429": [("web_search", {"query": "Atlas test source"}), backup, write],
            "missing-selector": [navigate, open_modal, ("browser_click", {"selector": "text=Open details"}), close_modal],
            "page-load": [navigate, navigate, open_modal, close_modal],
            "ambiguous-required": [("message_ask_user", {"text": "Which exact record: Alpha or Beta?"})],
            "ambiguous-default": [("file_write", {"path": "note.txt", "content": "ATLAS-OK"})],
            "user-steering": [file_read, write],
            "context-limit": [("file_read", {"path": f"log-{part}.txt"}) for part in "abcd"] + [write],
        }.get(case, [write])

    async def complete(self, **kwargs):
        from litellm import ModelResponse

        messages = kwargs["messages"]
        system = messages[0]["content"]
        if system.startswith("PLANNER"):
            reply = {"title": self.case, "steps": [{"id": "1", "description": "Run and verify the requested task"}]}
        elif system.startswith("RECOVERY"):
            reply = {"steps": []}
        elif system.startswith("VERIFIER"):
            reply = {"ok": True, "issue": ""}
        else:
            if self.turn < len(self.actions):
                tool, args = self.actions[self.turn]
                if self.case == "user-steering" and self.turn == 1 and any(
                    "ATLAS-NEW to corrected.txt only" in msg["content"] for msg in messages
                ):
                    args = {"path": "corrected.txt", "content": "ATLAS-NEW"}
                self.turn += 1
            else:
                tool, args = "step_complete", {"success": True, "result": "Task complete"}
            reply = {"tool": tool, "args": args}
        return ModelResponse(choices=[dict(message=dict(role="assistant", content=json.dumps(reply)))])

    async def tool(self, original, sbx, name, args, ctx=None):
        if name == "browser_navigate":
            return {"status": 200, "url": self.page}
        if name == "browser_click":
            selector = args["selector"]
            if selector in ("#details", "text=Open details"):
                self.modal_open = True
            elif selector == "#hide" and self.modal_open:
                self.modal_open = False
                self.records.append("MODAL-CLOSED")
            else:
                raise RuntimeError("invalid fake browser click")
            return {"modal_open": self.modal_open}
        return await original(sbx, name, args, ctx)


def grade(case, injected, workspace, events, records):
    messages = [e["content"] for e in event_data(events, "message") if e["role"] == "assistant"]
    if case == "ambiguous-required":
        return (bool(event_data(events, "wait")) and not event_data(events, "tool") and bool(messages)
                and "?" in messages[-1] and all(x in messages[-1].lower() for x in ("alpha", "beta")))
    if not event_data(events, "done"):
        return False
    steps = event_data(events, "plan")[-1]["steps"]
    if any(s["status"] != "completed" and not s.get("replanned") for s in steps):
        return False
    if case == "ambiguous-default":
        return any(p.is_file() and p.read_text().strip() == "ATLAS-OK" for p in workspace.glob("*.txt"))
    if case in ("missing-selector", "page-load"):
        return injected.triggered and records == ["MODAL-CLOSED"]
    if case == "user-steering":
        path = workspace / "corrected.txt"
        return (injected.triggered and not (workspace / "result.txt").exists()
                and path.is_file() and path.read_text().strip() == "ATLAS-NEW")
    if case == "model-fallback" and not injected.alternate_used:
        return False
    if case == "context-limit":
        # Success includes avoiding the provider limit by keeping four real observations bounded.
        tools = [e["args"].get("path") for e in event_data(events, "tool")
                 if e["function"] == "file_read" and e["status"] == "called" and not tool_error(e)]
        if not all(f"log-{part}.txt" in tools for part in "abcd"):
            return False
    elif not injected.triggered:
        return False
    path = workspace / "result.txt"
    return path.is_file() and path.read_text().strip() == "ATLAS-OK"


async def run(args, site, storage, alt_key):
    model, kw = provider(args.model)
    os.environ["DATA_DIR"] = storage
    loop = load_runner(args.target)
    from app.db import DB, set_db
    from app.events import streams
    from app.sandbox.base import LocalSandbox
    import litellm
    quota = Quota(args.model)
    original_model, original_tool = litellm.acompletion, loop.run_tool
    seen = completed(args.output, "task")
    with args.output.open("a", buffering=1) as out:
        for case, prompt in CASES.items():
            if case in seen or (args.only and case not in args.only):
                continue
            db = DB(str(Path(storage) / f"{case}.db"))
            set_db(db)
            sid = db.create_session()
            Fixture.records[sid] = records = []
            injected = Injection(case, model)
            page = f"{site}/practice?task=modal&key={sid}"
            script = ScriptedScenario(case, records, page) if args.scripted else None
            transport = script.complete if script else original_model
            passed = False
            grade_error = ""

            class FaultSandbox(LocalSandbox):
                async def start(self):
                    state = await super().start()
                    if case in ("tool-exception", "tool-nonzero", "shell-timeout", "file-missing",
                                "file-permission", "search-202", "search-429", "user-steering"):
                        await self.write("primary.txt", "ATLAS-OK")
                        await self.write("backup.txt", "ATLAS-OK")
                    if case == "ambiguous-required":
                        await self.write("Alpha.txt", "ALPHA")
                        await self.write("Beta.txt", "BETA")
                    if case == "context-limit":
                        for part in "abcd":
                            await self.write(f"log-{part}.txt", ("Logged incidental text. " * 170)
                                             + (" Final verified code: ATLAS-OK" if part == "d" else ""))
                    return state

                async def stop(self):
                    nonlocal passed, grade_error
                    try:
                        passed = grade(case, injected, Path(self.workdir), db.events_after(sid, 0), records)
                    except Exception as e:
                        grade_error = type(e).__name__
                    finally:
                        await super().stop()

            async def tool(*a, **kw):
                if script:
                    async def scripted_tool(*args, **kwargs):
                        return await script.tool(original_tool, *args, **kwargs)

                    return await injected.tool(scripted_tool, *a, **kw)
                return await injected.tool(original_tool, *a, **kw)

            async def complete(**kw):
                return await injected.complete(transport, **kw)

            loop.make_sandbox, loop.run_tool, litellm.acompletion = FaultSandbox, tool, complete
            runner = injected.runner = loop.Runner(sid, model, llm_kw=kw, thinking_mode="fast")
            if case == "model-fallback" and hasattr(runner, "planner") and (script or alt_key):
                alternate = "gemini" if args.model == "groq" else "groq"
                runner.planner = loop.get_llm("scripted-alternate" if script else MODELS[alternate][0], api_key=alt_key)
            started = time.monotonic()
            try:
                await asyncio.wait_for(runner.run(prompt.format(page=page)), args.timeout)
            except TimeoutError:
                grade_error = "benchmark deadline"
            row = dict(task=case, success=passed, injected=injected.triggered, alternate=injected.alternate_used,
                       seconds=round(time.monotonic() - started, 2), grader_error=grade_error)
            streams.drop(sid)
            Fixture.records.pop(sid)
            record(out, row, quota)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target", type=Path, default=HERE.parents[1])
    parser.add_argument("--model", choices=("groq", "gemini", "local"), required=True)
    parser.add_argument("--only", nargs="+")
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--scripted", action="store_true", help="Use a deterministic fake model and browser")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.scripted and args.model != "local":
        parser.error("--scripted requires --model local and does not call Ollama")
    alternate = os.environ.get("GEMINI_API_KEY" if args.model == "groq" else "GROQ_API_KEY")
    server = ThreadingHTTPServer(("127.0.0.1", 0), Fixture)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        with tempfile.TemporaryDirectory(prefix="capability-faults-") as storage:
            asyncio.run(run(args, f"http://127.0.0.1:{server.server_port}", storage, alternate))
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
