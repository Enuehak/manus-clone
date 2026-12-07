import asyncio
from collections import deque
from types import SimpleNamespace

import pytest

from app.agent import loop
from app.agent.reply import final_report
from app.agent.tools import tools_for_task
from app.llm import LLM, ModelRequestError, managed_agent_models


class Stream:
    def __init__(self):
        self.events = []

    async def emit(self, name, data):
        self.events.append((name, data))


def call(tool, **args):
    return {"tool": tool, "args": args}


def finish(result="evidence confirmed"):
    return call("step_complete", success=True, result=result)


def test_schedule_replay_does_not_create_a_second_schedule(monkeypatch):
    scheduled = []
    first = call("schedule_task", prompt="Water plants", interval_seconds=60)
    duplicate = call("schedule_task", prompt="Water plants", interval_seconds="60", delay_seconds=0)
    r = runner(monkeypatch, first, finish(), duplicate, finish())

    async def tool(_, name, args, ctx):
        scheduled.append(name)
        return {"schedule_id": "one"}

    monkeypatch.setattr(loop, "run_tool", tool)

    async def run():
        assert (await r._act(None, {"id": "1"}, "Schedule plants", "", []))[0]
        assert (await r._act(None, {"id": "2"}, "Confirm schedule", "", []))[0]

    asyncio.run(run())
    assert scheduled == ["schedule_task"]


@pytest.mark.parametrize("instruction,ok", [
    ("Run `pytest -q` and report the output.", True),
    ("Run pytest -q and report the output.", True),
    ("Run pytest -q, then report the output.", True),
    ("Run `pytest -q tests/test_api.py` and report the output.", False),
    ("Run pytest -q tests/test_api.py and report the output.", False),
    ("Run pytest -q tests/test_api.py, then report the output.", False),
    ("Fix the failing test, then run `pytest -q` and report the output.", False),
])
def test_reporting_requested_command_output_is_not_claiming_it_passed(monkeypatch, instruction, ok):
    r = runner(monkeypatch, call("shell_exec", command="pytest -q"),
               finish("pytest -q exited with code 1. Output:\nAssertionError: 2 != 3"),
               call("step_complete", success=False, result="test failed"))

    async def tool(_, name, args, ctx):
        return {"console": [{"command": "pytest -q", "exit_code": 1, "output": "AssertionError: 2 != 3"}]}

    monkeypatch.setattr(loop, "run_tool", tool)
    result = asyncio.run(r._act(None, {"id": "1"}, "Run tests", instruction, []))
    assert result[0] is ok
    if ok:
        assert result[1] == "pytest -q exited with code 1. Output:\nAssertionError: 2 != 3"


def test_report_only_uses_observed_result_not_executor_verdict(monkeypatch):
    r = runner(monkeypatch, call("shell_exec", command="pytest -q"), finish("It passed"))

    async def tool(*args):
        return {"console": [{"exit_code": 1, "output": "AssertionError: 2 != 3"}]}

    monkeypatch.setattr(loop, "run_tool", tool)
    instruction = "Run `pytest -q` and report the output."
    result = asyncio.run(r._act(None, {"id": "1"}, "Run tests", instruction, []))
    assert result == (True, "pytest -q exited with code 1. Output:\nAssertionError: 2 != 3")


@pytest.mark.parametrize("ok", [True, False])
def test_command_failure_preserves_explanation_and_completion_status(monkeypatch, ok):
    explanation = ("The expected values differ." if ok else "Could not explain the discrepancy.")
    r = runner(monkeypatch, call("shell_exec", command="pytest -q"),
               call("step_complete", success=ok, result=explanation))

    async def tool(*args):
        return {"console": [{"exit_code": 1, "output": "AssertionError: 2 != 3"}]}

    monkeypatch.setattr(loop, "run_tool", tool)
    instruction = "Run `pytest -q` and report the output and explain the failure."
    result = asyncio.run(r._act(None, {"id": "1"}, "Run and explain", instruction, []))
    assert result[0] is ok
    assert explanation in result[1]
    if ok:
        assert "AssertionError: 2 != 3" in result[1]
    else:
        report = final_report([{"description": "Run and explain", "status": "failed", "result": result[1]}], instruction)
        assert "exited with code 1" in report
        assert "AssertionError: 2 != 3" in report
        assert explanation in report


class Script:
    model = "script"

    def __init__(self, *answers):
        self.answers = deque(answers)
        self.prompts = []

    async def json(self, messages):
        self.prompts.append([dict(message) for message in messages])
        answer = self.answers.popleft()
        if isinstance(answer, Exception):
            raise answer
        return answer


def runner(monkeypatch, *answers, mode="fast"):
    s = Stream()
    monkeypatch.setattr(loop.streams, "get", lambda sid: s)
    monkeypatch.setattr(loop, "get_llm", lambda *a, **kwargs: Script(*answers))
    return loop.Runner("offline", model="script", thinking_mode=mode)


@pytest.mark.parametrize("failure", [
    RuntimeError("injected tool exception"),
    {"console": [{"command": "first", "exit_code": 9, "output": "crash"}]},
    {"console": [{"command": "first", "exit_code": -1, "output": "timeout"}]},
    RuntimeError("selector did not match"),
    RuntimeError("page did not load"),
    {"error": "all search providers blocked (HTTP 202)"},
    {"error": "all search providers blocked (HTTP 429)"},
    FileNotFoundError("file missing"),
    PermissionError("file permission denied"),
])
def test_failed_tool_requires_observed_recovery(monkeypatch, failure):
    good = call("file_read", path="backup.txt")
    r = runner(monkeypatch, call("file_read", path="primary.txt"), finish("fabricated"),
               call("file_read", path="primary.txt"), good, finish())
    used = []

    async def tool(_, name, args, ctx):
        used.append(args["path"])
        if args["path"] == "primary.txt":
            if isinstance(failure, Exception):
                raise failure
            return failure
        return {"content": "evidence confirmed"}

    monkeypatch.setattr(loop, "run_tool", tool)
    result = asyncio.run(r._act(None, {"id": "1"}, "Read the file", "Need the content", []))
    assert result == (True, "evidence confirmed")
    assert used == ["primary.txt", "backup.txt"]
    assert any("last tool failed" in m["content"] for m in r.llm.prompts[2])


def test_page_load_failure_allows_one_navigation_retry(monkeypatch):
    navigate = call("browser_navigate", url="http://fixture.test/")
    r = runner(monkeypatch, navigate, navigate, finish())
    calls = []

    async def tool(_, name, args, ctx):
        calls.append(name)
        if len(calls) == 1:
            raise RuntimeError("injected navigation failure")
        return {"status": 200}

    monkeypatch.setattr(loop, "run_tool", tool)
    assert asyncio.run(r._act(None, {"id": "1"}, "Open the browser page", "Open page", []))[0]
    assert calls == ["browser_navigate", "browser_navigate"]


@pytest.mark.parametrize("bad", ["", "not {json"])
def test_invalid_or_empty_model_response_gets_corrected(monkeypatch, bad):
    model = LLM("mock")
    replies = iter([bad, '{"tool":"file_read","args":{"path":"input.txt"}}'])

    async def complete(messages):
        return next(replies)

    monkeypatch.setattr(model, "complete", complete)
    assert asyncio.run(model.json([{"role": "user", "content": "Read input.txt"}])) == call("file_read", path="input.txt")


@pytest.mark.parametrize("status", [429, 503])
def test_overload_falls_back_to_other_configured_role(monkeypatch, status):
    r = runner(monkeypatch, ModelRequestError(status, "injected"))
    r.planner = Script(finish(), finish("alternate continued"))
    got = asyncio.run(r._model_json(r.llm, [{"role": "user", "content": "work"}]))
    assert got == finish()
    assert any(data.get("retry") for _, data in r.s.events)
    assert asyncio.run(r._model_json(r.llm, [{"role": "user", "content": "continue"}])) == finish("alternate continued")
    assert len(r.llm.prompts) == 1


def test_rate_limit_waits_before_retry_and_does_not_leak_error(monkeypatch):
    import litellm

    delay, calls = [], []

    async def complete(**kwargs):
        calls.append(kwargs)
        error = ModelRequestError(429, "not visible")
        error.response = SimpleNamespace(headers={"retry-after": "21"})
        raise error

    async def wait(seconds):
        delay.append(seconds)

    monkeypatch.setattr(litellm, "acompletion", complete)
    monkeypatch.setattr(asyncio, "sleep", wait)
    with pytest.raises(ModelRequestError, match=r"HTTP 429"):
        asyncio.run(LLM("groq/test").complete([{"role": "user", "content": "work"}]))
    assert delay == [21, 30]
    assert len(calls) == 3


def test_managed_free_models_and_explicit_selection(monkeypatch):
    monkeypatch.setenv("DEFAULT_MODEL", "ollama_chat/lfm3:1.7b")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    assert managed_agent_models() == (None, None)
    monkeypatch.setenv("GROQ_API_KEY", "fixture")
    assert managed_agent_models() == ("groq/openai/gpt-oss-120b",) * 2
    monkeypatch.setenv("GEMINI_API_KEY", "fixture")
    assert managed_agent_models() == ("gemini/gemini-flash-lite-latest", "groq/openai/gpt-oss-120b")
    monkeypatch.setenv("DEFAULT_MODEL", "mock")
    assert managed_agent_models() == (None, None)


def test_exhausted_verifier_cannot_report_success(monkeypatch):
    r = runner(monkeypatch, call("file_write", path="report.txt", content="draft"), finish("made it"),
               {"ok": False, "issue": "missing data"}, finish("made it again"),
               {"ok": False, "issue": "still missing data"}, mode="balanced")

    async def tool(*args):
        return {"content": "draft"}

    monkeypatch.setattr(loop, "run_tool", tool)
    assert asyncio.run(r._act(None, {"id": "1", "description": "write report"}, "write report", "task", [])) == (
        False, "unverified: still missing data")


def test_replan_keeps_failure_visible_and_uses_observed_state(monkeypatch):
    r = runner(monkeypatch, {"steps": [{"description": "try backup"}, {}, None, {"description": "try backup"}]})
    steps = asyncio.run(r._replan("Read input", ["primary failed: forbidden"], [{"description": "write summary"}], 2))
    assert steps == ["try backup"]
    assert "primary failed: forbidden" in r.planner.prompts[-1][-1]["content"]
    report = final_report([{"description": "primary", "status": "failed", "result": "forbidden", "replanned": True},
                           {"status": "completed", "result": "backup verified"}], "Read input")
    assert "Earlier failed attempts" in report and "forbidden" in report and "backup verified" in report


def test_empty_replan_does_not_run_pending_steps(monkeypatch):
    from app.db import get_db

    r = runner(monkeypatch, {"steps": [{"description": "Read required input"}, {"description": "Send report"}]},
               {"steps": []})
    r.sid = get_db().create_session()
    executed = []

    async def step(sbx, st, ctx, history):
        executed.append(st["description"])
        return False, "source unavailable"

    monkeypatch.setattr(r, "_step", step)
    asyncio.run(r.run("Read the source and send a report"))
    assert executed == ["Read required input"]
    assert any(event == "step" and data["status"] == "skipped" for event, data in r.s.events)


def test_user_steering_is_applied_before_next_tool_and_retained_across_steps(monkeypatch):
    r = runner(monkeypatch, call("file_read", path="initial.txt"), finish(), finish())

    async def tool(*args):
        r.inbox.put_nowait("Use corrected.txt instead")
        return {"content": "read"}

    monkeypatch.setattr(loop, "run_tool", tool)

    async def run():
        for id in ("1", "2"):
            await r._act(None, {"id": id}, "Check the file", "Task", [])

    asyncio.run(run())
    assert "Use corrected.txt instead" in r.llm.prompts[1][-1]["content"]
    assert "Use corrected.txt instead" in r.llm.prompts[2][1]["content"]


def test_context_compaction_retains_anchors_and_latest_user_instruction():
    msgs = [{"role": "system", "content": "system contract"}, {"role": "user", "content": "initial task"}]
    msgs.extend({"role": "user", "content": "Tool result: " + "noise " * 700} for _ in range(7))
    msgs.append({"role": "user", "content": "New instruction from user: verify corrected.txt"})
    bounded = loop._bounded_messages(msgs)
    assert bounded[:2] == msgs[:2]
    assert bounded[-1] == msgs[-1]
    assert sum(len(m["content"]) for m in bounded) <= 12000


def test_context_compaction_keeps_action_at_end_of_correction_after_later_tool_results():
    correction = {"role": "user", "content": "New instruction from user: " + "background " * 400
                  + "DO NOT SEND. Save only to revised.txt."}
    msgs = [{"role": "system", "content": "contract"}, {"role": "user", "content": "task"}, correction]
    msgs.extend({"role": "user", "content": "Tool result: " + "noise " * 950} for _ in range(3))
    bounded = loop._bounded_messages(msgs)
    assert correction in bounded
    assert bounded.index(correction) < len(bounded) - 1
    assert sum(len(m["content"]) for m in bounded) <= 12000


def test_context_compaction_preserves_latest_tool_result_when_anchors_fill_budget():
    task = {"role": "user", "content": "task " * 925}
    correction = {"role": "user", "content": "New instruction from user: " + "context " * 800 + " Verify revised.txt."}
    old = {"role": "user", "content": "Tool result: " + "obsolete " * 50}
    latest = {"role": "user", "content": "Tool result: " + "log " * 200 + "Final count: 567."}
    msgs = [{"role": "system", "content": "contract"}, task, old, latest, correction]
    bounded = loop._bounded_messages(msgs, budget=12000)
    assert bounded[:2] == msgs[:2]
    assert bounded[-2:] == [latest, correction]
    assert old not in bounded
    assert sum(len(m["content"]) for m in bounded) <= 12000


def test_context_compaction_keeps_new_verifier_feedback_alongside_tool_evidence():
    system = {"role": "system", "content": "contract"}
    task = {"role": "user", "content": "task " * 1000}
    correction = {"role": "user", "content": "New instruction from user: " + "context " * 900}
    tool = {"role": "user", "content": "Tool result: The record contains an old value."}
    verifier = {"role": "user", "content": "Verifier found an issue: check the revised record."}
    old = {"role": "user", "content": "Tool result: obsolete"}
    bounded = loop._bounded_messages([system, task, correction, old, tool, verifier])
    assert bounded == [system, task, correction, tool, verifier]


def test_clarification_and_reasonable_default(monkeypatch, tmp_path):
    ask = runner(monkeypatch, call("message_ask_user", text="Which record: Alpha or Beta?"))
    monkeypatch.setattr(loop, "get_db", lambda: SimpleNamespace(update_session=lambda *a, **kw: None))
    assert asyncio.run(ask._act(None, {"id": "1"}, "Identify a record", "Unknown target", [])) is None
    assert any(name == "wait" for name, _ in ask.s.events)

    assume = runner(monkeypatch, call("file_write", path="note.txt", content="confirmed"), finish())

    async def tool(_, name, args, ctx):
        (tmp_path / args["path"]).write_text(args["content"])
        return {"content": args["content"]}

    monkeypatch.setattr(loop, "run_tool", tool)
    assert asyncio.run(assume._act(None, {"id": "1"}, "Choose a file", "Any name is fine", []))[0]
    assert (tmp_path / "note.txt").read_text() == "confirmed"


def test_chat_clarification_resumes_original_step_and_sandbox(monkeypatch):
    from app import main

    r = runner(monkeypatch, call("message_ask_user", text="Which record?"),
               call("file_write", path="answer.txt", content="Beta"), finish())
    statuses, writes = [], []
    monkeypatch.setattr(loop, "get_db", lambda: SimpleNamespace(
        update_session=lambda _, status: statuses.append(status)))
    monkeypatch.setattr(main, "get_db", lambda: None)
    sbx = object()

    async def tool(box, name, args, ctx):
        assert box is sbx
        writes.append(args)
        return {"content": args["content"]}

    monkeypatch.setattr(loop, "run_tool", tool)

    async def run():
        r.wait_for_clarification = True
        task = asyncio.create_task(r._act(sbx, {"id": "1"}, "Write answer.txt", "Original request: pick a record", []))
        await asyncio.sleep(0)
        assert statuses == ["waiting"]
        await main._chat_message(r.sid, "Beta", None, "fast", r)
        assert (await task)[0]

    asyncio.run(run())
    assert statuses == ["waiting", "running"]
    assert writes == [{"path": "answer.txt", "content": "Beta"}]
    resumed = r.llm.prompts[1]
    assert "Original request: pick a record" in resumed[1]["content"]
    assert resumed[-1]["content"].endswith(": Beta")


@pytest.mark.parametrize("ask_again", [False, True])
def test_last_turn_clarification_answer_gets_one_executor_turn(monkeypatch, ask_again):
    r = runner(monkeypatch, call("message_ask_user", text="Which record?"),
               call("message_ask_user", text="Another question?") if ask_again else finish("Selected Beta"))
    monkeypatch.setattr(loop.settings, "max_turns_per_step", 1)
    monkeypatch.setattr(loop, "get_db", lambda: SimpleNamespace(update_session=lambda *a, **kw: None))
    r.wait_for_clarification = True
    r.inbox.put_nowait("Beta")
    # A real reply arrives during the wait, not via the pre-turn steering drain.
    monkeypatch.setattr(r, "_drain", lambda: [])
    result = asyncio.run(r._act(None, {"id": "1"}, "Select a record", "Record choice", []))
    assert result[0] is not ask_again
    assert r.llm.prompts[1][-1]["content"].endswith(": Beta")
    assert [name for name, _ in r.s.events].count("wait") == 1


@pytest.mark.parametrize("confirm", [True, False])
def test_last_turn_clarification_allows_confirmation_but_not_another_action(monkeypatch, confirm):
    write = call("file_write", path="answer.txt", content="Beta")
    r = runner(monkeypatch, call("message_ask_user", text="Which record?"), write,
               finish("Saved Beta") if confirm else write)
    monkeypatch.setattr(loop.settings, "max_turns_per_step", 1)
    monkeypatch.setattr(loop, "get_db", lambda: SimpleNamespace(update_session=lambda *a, **kw: None))
    monkeypatch.setattr(r, "_drain", lambda: [])
    writes = []

    async def tool(_, name, args, ctx):
        writes.append(args)
        return {"content": args["content"]}

    monkeypatch.setattr(loop, "run_tool", tool)
    r.wait_for_clarification = True
    r.inbox.put_nowait("Beta")
    result = asyncio.run(r._act(None, {"id": "1"}, "Write answer.txt", "Pick a record", []))
    assert result[0] is confirm
    assert writes == [{"path": "answer.txt", "content": "Beta"}]
    assert "No more tool calls are available" in r.llm.prompts[2][-1]["content"]


def test_korean_routing_and_literal_arguments_are_preserved():
    assert "preview_port" in tools_for_task("이미 킨 서버를 8124번 포트 미리보긔로 노출")
    assert "web_fetch" in tools_for_task("웹 본문 텍스트를 가져오기")
    assert "web_search" in tools_for_task("웹검 ㄱㄱ")
    assert "browser_control" in tools_for_task("팝업 닫고 탭 이동")
    name, args = loop.normalize_call({"name": "read_file", "arguments": '{"filename":"목룍.txt"}'})
    assert (name, args) == ("file_read", {"path": "목룍.txt"})
    assert loop.normalize_call({"tool": "preview_port", "port": "8,124"}) == ("preview_port", {"port": 8124})


def test_sensitive_judgment_instructions_reach_planner_and_executor(monkeypatch):
    r = runner(monkeypatch, call("message_ask_user", text="Can you confirm the $29 charge?"))
    monkeypatch.setattr(loop, "get_db", lambda: SimpleNamespace(update_session=lambda *a, **kw: None))
    asyncio.run(r._act(None, {"id": "1"}, "Confirm the payment", "Checkout requires payment approval", []))
    system = r.llm.prompts[0][0]["content"]
    assert "- message_ask_user:" in system and "Never solve or bypass a CAPTCHA" in system
    assert "permanently delete" in loop.PLAN_GUIDE and "Report conflicts" in loop.PLAN_GUIDE


def test_literal_first_action_and_local_practice_form_guidance():
    assert "action verb and its exact target" in loop.PLAN_GUIDE
    assert "quote the literal unchanged" in loop.PLAN_GUIDE
    prompt = loop.exec_sys("Complete the requested local practice form", ["browser_control", "browser_type"])
    assert "explicitly supplied synthetic fixtures" in prompt
    assert "inspect visible controls before typing" in prompt
    assert "Fill all required fields before submitting" in prompt
    assert "Never solve or bypass a CAPTCHA" in prompt
    assert "browser_control" in tools_for_task("Enter the demo ID and practice code in the browser")


def test_browser_inspect_alias_dispatches_the_read_only_control(monkeypatch):
    r = runner(monkeypatch, call("browser_inspect", selector="form"), finish())
    used = []

    async def tool(_, name, args, ctx):
        used.append((name, args))
        return {"controls": [{"selector": "#account"}]}

    monkeypatch.setattr(loop, "run_tool", tool)
    assert asyncio.run(r._act(None, {"id": "1"}, "Inspect the web form", "Find the current form", []))[0]
    assert used == [("browser_control", {"selector": "form", "action": "inspect"})]
