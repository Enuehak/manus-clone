import asyncio

import pytest

from app.agent import loop
from qa.patterns.checks import (
    compaction_preserves_goal_and_latest_evidence,
    limits_stop_usage,
    search_changes_source,
)
from qa.patterns.measure import measure


def test_offline_agent_patterns(monkeypatch):
    recorded_lessons = []
    monkeypatch.setattr(loop.lessons, "record", lambda *lesson: recorded_lessons.append(lesson))
    assert asyncio.run(measure()) == {
        "search_completed": 1,
        "identical_search_executions": 1,
        "replan_completed": 1,
        "replan_events": 1,
        "memory_in_planner": 1,
        "memory_events": 1,
        "captcha_paused_and_premature_resume_blocked": 1,
        "captcha_completed_after_resume": 1,
        "code_paused_and_premature_resume_blocked": 1,
        "code_completed_after_resume": 1,
    }
    assert recorded_lessons.count(("general", "web_search", "tool_error", "recovered_by_replan")) == 1


def test_empty_search_changes_source():
    asyncio.run(search_changes_source())


def test_context_compaction():
    compaction_preserves_goal_and_latest_evidence()


def test_time_and_estimated_token_limits():
    asyncio.run(limits_stop_usage())


@pytest.mark.parametrize("calls", [
    [("browser_navigate", {"url": "https://example.invalid/first"}),
     ("browser_inspect", {}), ("browser_click", {"index": 1}),
     ("browser_inspect", {}), ("browser_click", {"index": 1}),
     ("browser_navigate", {"url": "https://example.invalid/second"}),
     ("browser_inspect", {}), ("browser_click", {"index": 1})],
    [("file_read", {"path": "./note.txt"}), ("file_write", {"path": "note.txt", "content": "updated"}),
     ("file_read", {"path": "./note.txt"})],
    [("file_read", {"path": "note.txt/"}), ("file_read", {"path": "note.txt"})],
])
def test_dedup_allows_actions_on_refreshed_state(monkeypatch, calls):
    recorded = []
    turns = iter(calls + [("step_complete", {"success": True, "result": "done"})])

    async def choose(*_):
        name, args = next(turns)
        return {"tool": name, "args": args}

    async def perform(_, name, args, ctx):
        recorded.append((name, args))
        if name == "file_read" and args["path"].endswith("/"):
            raise NotADirectoryError(args["path"])
        return {"text": f"observation {len(recorded)}"}

    runner = loop.Runner(loop.get_db().create_session(), thinking_mode="fast")
    monkeypatch.setattr(runner, "_json", choose)
    monkeypatch.setattr(loop, "run_tool", perform)
    monkeypatch.setattr(loop.settings, "max_turns_per_step", 10)
    asyncio.run(runner._act(None, {"id": "1"}, "Inspect the browser and files", "", []))
    assert recorded == calls


def test_subagent_takeover_suspends_parent_budget(monkeypatch):
    async def run():
        from app.agent.recovery import Budget, BudgetExceeded

        runner = loop.Runner(loop.get_db().create_session(), thinking_mode="fast")
        runner.budget = Budget(0.1, 1000)
        waiting = asyncio.Event()

        async def emit(event, data):
            if event == "status_update" and data["agent_status"] == "waiting":
                waiting.set()

        async def finish_after_takeover():
            await asyncio.gather(runner._take_control({"id": "1"}, 0, "captcha"))
            await asyncio.sleep(1)

        monkeypatch.setattr(runner.s, "emit", emit)
        parent = asyncio.create_task(runner.budget.run(finish_after_takeover))
        await asyncio.wait_for(waiting.wait(), 1)
        await asyncio.sleep(0.15)
        assert not parent.done()
        runner.takeover.set()
        with pytest.raises(BudgetExceeded, match="time budget exhausted"):
            await asyncio.wait_for(parent, 0.5)

    asyncio.run(run())
