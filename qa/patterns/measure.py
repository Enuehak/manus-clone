"""Offline, identical scenarios against either checkout: python qa/patterns/measure.py --repo PATH."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch


class Model:
    model = "scripted"

    def __init__(self, case):
        self.case = case
        self.turn = 0
        self.saw_memory = False

    async def json(self, messages):
        system, initial = (m["content"] for m in messages[:2])
        last = messages[-1]["content"]
        if system.startswith("PLANNER"):
            self.saw_memory = "Found spruce marker in registry" in initial
            task = {"search": "Search spruce registry", "replan": "Find registry proof", "captcha": "Open signup page",
                    "verification_code": "Open signup page", "memory": "Read marker"}.get(self.case, "Read marker")
            return {"title": "Lookup", "steps": [{"id": "1", "description": task}]}
        if system.startswith("REPLAN"):
            assert "Last failure:" in last
            return {"cause": "registry search empty", "strategy": "Use the official spruce registry page"}
        if system.startswith("INTENT"):
            return {}
        if system.startswith("VERIFIER"):
            return {"ok": "registry" in last or "signup ready" in last}
        self.turn += 1
        if self.case in ("captcha", "verification_code"):
            if self.turn == 1:
                return {"tool": "browser_navigate", "args": {"url": "https://example.invalid/signup"}}
            if self.turn == 2:
                return {"tool": "browser_extract", "args": {}}
            return {"tool": "step_complete", "args": {"success": "signup ready" in last, "result": "signup ready"}}
        if self.case == "replan" and "Alternative:" not in system:
            return {"tool": "web_search", "args": {"query": "unknown"}} if self.turn == 1 else {
                "tool": "step_complete", "args": {"success": False, "result": "No direct hits"}}
        if self.case == "search" and self.turn <= 2:
            return {"tool": "web_search", "args": {"query": "unknown"}}
        if "Found spruce marker in registry" not in last:
            return {"tool": "web_fetch", "args": {"url": "https://example.invalid/registry"}}
        return {"tool": "step_complete", "args": {"result": "Found spruce marker in registry"}}


class Sandbox:
    async def start(self):
        return {}

    async def stop(self):
        pass


async def measure():
    from app.agent import loop
    from app.db import DB, get_db, set_db
    from app.config import settings

    def executed(events, tool):
        return sum(e["event"] == "tool" and e["data"].get("status") == "called"
                   and e["data"].get("function") == tool for e in events)

    def complete(events, expected):
        return any(e["event"] == "step" and e["data"]["status"] == "completed"
                   and expected in e["data"].get("result", "") for e in events)

    async def run(case, prompt):
        model, sbx = Model(case), Sandbox()
        reason = case if case in ("captcha", "verification_code") else None
        sid = get_db().create_session()
        holder = {}

        async def tool(_, name, args, ctx):
            if name == "web_search":
                return {"query": args["query"], "results": [], **({"error": "source unavailable"} if case == "search" else {})}
            if name == "browser_navigate":
                return {"requires_user": reason}
            if name == "browser_extract":
                holder["browser_actions"] = holder.get("browser_actions", 0) + 1
                return {"text": "signup ready" if holder.get("cleared") else "verification unresolved"}
            return {"text": "Found spruce marker in registry"}

        async def browser(*args):
            return {"requires_user": None if holder.get("cleared") else reason}

        with patch.object(loop, "get_llm", return_value=model), patch.object(loop, "make_sandbox", return_value=sbx), \
                patch.object(loop, "run_tool", tool), patch.object(loop, "browser", browser, create=True):
            runner = loop.Runner(sid, thinking_mode="fast")
            task = asyncio.create_task(runner.run(prompt))
            paused = False
            while not task.done():
                await asyncio.sleep(0)
                if getattr(runner, "takeover", None) is not None:
                    paused = not holder.get("browser_actions") and not await runner.resume_browser(sbx)
                    holder["cleared"] = True
                    assert await runner.resume_browser(sbx)
                    break
            await asyncio.wait_for(task, timeout=2)
        return get_db().events_after(sid, 0), model, paused

    before = get_db()
    with TemporaryDirectory() as tmp:
        set_db(DB(str(Path(tmp) / "qa.sqlite")))
        try:
            with patch.object(settings, "max_turns_per_step", 6):
                search, _, _ = await run("search", "Search spruce registry")
                replanned, _, _ = await run("replan", "Find registry proof")
                await run("memory", "Please use the blue spruce marker for new routine")
                memory_events, model, _ = await run("memory", "Find my blue spruce marker")
                captcha, _, paused = await run("captcha", "Open signup page")
                manual_code, _, code_paused = await run("verification_code", "Open signup page")
            return {
                "search_completed": int(complete(search, "Found spruce marker in registry")),
                "identical_search_executions": executed(search, "web_search"),
                "replan_completed": int(complete(replanned, "Found spruce marker in registry")),
                "replan_events": sum(e["event"] == "agent_activity" and e["data"].get("kind") == "replan" for e in replanned),
                "memory_in_planner": int(model.saw_memory),
                "memory_events": sum(e["event"] == "agent_activity" and e["data"].get("kind") == "memory" for e in memory_events),
                "captcha_paused_and_premature_resume_blocked": int(paused),
                "captcha_completed_after_resume": int(paused and complete(captcha, "signup ready")),
                "code_paused_and_premature_resume_blocked": int(code_paused and any(
                    e["event"] == "agent_activity" and e["data"].get("reason") == "verification_code" for e in manual_code
                )),
                "code_completed_after_resume": int(code_paused and complete(manual_code, "signup ready")),
            }
        finally:
            set_db(before)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo", type=Path, default=Path(__file__).resolve().parents[2])
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        os.environ["DATA_DIR"] = tmp
        sys.path.insert(0, str(args.repo.resolve() / "backend"))
        print(json.dumps(asyncio.run(measure()), indent=2))


if __name__ == "__main__":
    main()
