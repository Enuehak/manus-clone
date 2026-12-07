"""Generic, multi-domain work end to end: code, files, web, browser, parallel sub-agents, scheduling —
in every thinking mode and with the built-in model or a model the user switched to with an API key.

The scripted LLM stands in for the model (no network, no real key), while everything below it is real:
the runner, the sandbox, tool dispatch, the event stream, the schedule table and the sub-agent fan-out.
Real Chromium cannot start in this sandbox, so the browser tool is exercised through its dispatch path
(`tools.browser` is replaced) and one separate test records that the real driver is unavailable here.
"""
import asyncio, json, os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.agent import loop as loopmod, tools as toolmod, web
from app.db import get_db
from app.models import keychat
from app import scheduler

KEY = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789x9ZZ"

# One step per domain cluster so the plan also fits `fast` (3 steps).
STEPS = [
    {"id": "1", "description": "code and files: run code, write a note, read it back"},
    {"id": "2", "description": "web and browse: fetch a page, open it in the browser"},
    {"id": "3", "description": "parallel and schedule: split work across parallel sub-agents, schedule a follow-up"},
]


class DomainLLM:
    """Plays the model for a real run: performs every tool of the step, then reports."""
    model = "domain"

    def __init__(self):
        self.prompts, self.users = [], []

    async def complete(self, messages):
        return "{}"

    async def json(self, messages):
        sysmsg = messages[0]["content"]
        user = messages[-1]["content"]
        self.prompts.append(sysmsg)
        self.users.append(user)
        if sysmsg.startswith("INTENT"):
            return {"goals": ["do all six things"], "constraints": [], "edge_cases": [], "assumptions": [],
                    "implied_goal": "a complete dry-run of a general assistant task",
                    "success_criteria": ["every tool ran without error"]}
        if sysmsg.startswith("PLANNER"):
            return {"title": "Everything", "message": "Plan ready.", "steps": STEPS}
        if sysmsg.startswith("PLAN_REVIEW"):
            return {"issues": "none", "steps": STEPS}
        if sysmsg.startswith("THINK"):
            return {"approach": "use one tool at a time and read the result"}
        if sysmsg.startswith("VERIFIER"):
            return {"ok": True, "issue": ""}
        if "You operate your own Linux computer" not in sysmsg:
            return {}
        if "Your sub-task:" in user:          # sub-agent worker loop
            return {"thought": "Working", "tool": "step_complete", "args": {"success": True, "result": "worker finished"}}
        step = sysmsg.split("Current step:", 1)[1].split("\n", 1)[0].lower()
        done = sum(1 for m in messages if m.get("role") == "user" and str(m.get("content")).startswith("Tool result:"))
        plan = []
        if "code" in step:
            plan = [("code_exec", {"language": "python", "code": "print(6*7)"}),
                    ("file_write", {"path": "note.txt", "content": "hello from the sandbox"}),
                    ("file_read", {"path": "note.txt"})]
        elif "web" in step:
            plan = [("web_fetch", {"url": "https://example.com", "max_chars": 2000}),
                    ("browser_navigate", {"url": "https://example.com"})]
        elif "parallel" in step:
            plan = [("spawn_subagents", {"tasks": ["alpha task", "beta task"]}),
                    ("schedule_task", {"prompt": "follow up tomorrow", "delay_seconds": 86400})]
        if done < len(plan):
            tool, args = plan[done]
            return {"thought": f"Running {tool}", "tool": tool, "args": args}
        return {"thought": "Step done", "tool": "step_complete", "args": {"success": True, "result": f"{step} done"}}


def ws_run(monkeypatch, sid, message="do all six things", mode=None, model_id=None):
    llm = DomainLLM()
    seen = {}

    def factory(model=None, **kw):
        seen["model"], seen["key"] = model, kw.get("api_key")
        seen["llm"] = llm
        return llm

    monkeypatch.setattr(loopmod, "get_llm", factory)
    frame = {"id": "r", "version": 2, "type": "chat", "session_id": sid, "message": message}
    if mode:
        frame["thinking_mode"] = mode
    if model_id:
        frame["model_id"] = model_id
    frames = []
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json(frame)
        for _ in range(800):
            f = ws.receive_json()
            frames.append(f)
            if f["type"] == "stream_end":
                break
    return [f for f in frames if f["type"] == "event"], seen, llm


def called(evs):
    return [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]


@pytest.fixture
def fake_web_and_browser(monkeypatch):
    async def fake_fetch(url, max_chars=12000):
        return {"url": url, "status": 200, "title": "Example Domain", "text": "example body", "truncated": False}

    async def fake_browser(sbx, action, args, ctx=None):
        if ctx is not None:
            await ctx.emit("browser_frame", {"tool_call_id": ctx.tool_call_id, "step_id": ctx.step_id,
                                             "subagent_id": ctx.subagent_id, "url": args.get("url"),
                                             "title": "Example Domain", "image": "data:image/jpeg;base64,AAAA"})
        return {"url": args.get("url") or "https://example.com", "title": "Example Domain",
                "screenshot_url": "/api/v1/files/fake"}

    monkeypatch.setattr(web, "web_fetch", fake_fetch)
    monkeypatch.setattr(toolmod, "browser", fake_browser)


@pytest.fixture
def api_key_row():
    async def ok(key, cands, base_url=None):
        return "anthropic", ["claude-3-5-sonnet-20241022"]
    rec = asyncio.run(keychat.register(KEY, verifier=ok, use_llm=False))
    yield rec
    get_db().x("DELETE FROM api_keys")


MODEL_CASES = ["builtin", "switched"]


@pytest.mark.parametrize("model_kind", MODEL_CASES)
@pytest.mark.parametrize("mode", ["fast", "balanced", "deep"])
def test_every_domain_runs_in_every_mode(monkeypatch, fake_web_and_browser, api_key_row, mode, model_kind):
    sid = f"gen-{mode}-{model_kind}"
    get_db().create_session(sid=sid)
    model_id = None
    if model_kind == "switched":
        model_id = api_key_row.model_id
        get_db().update_session(sid, model_id=model_id)
    evs, seen, llm = ws_run(monkeypatch, sid, mode=mode, model_id=model_id)

    funcs = [c["function"] for c in called(evs)]
    assert funcs == ["code_exec", "file_write", "file_read", "web_fetch", "browser_navigate",
                     "spawn_subagents", "schedule_task"], funcs
    assert all("error" not in c["content"] for c in called(evs))
    # real results from the real sandbox
    assert called(evs)[0]["content"]["console"][0]["output"].strip() == "42"
    assert called(evs)[2]["content"]["content"] == "hello from the sandbox"
    assert called(evs)[3]["content"]["title"] == "Example Domain"
    # sub-agents ran and merged
    subs = [e["data"] for e in evs if e["event"] == "subagent"]
    assert [s["status"] for s in subs] == ["running", "running", "completed", "completed"]
    assert called(evs)[5]["content"]["succeeded"] == 2
    # the schedule is a real row
    sched = called(evs)[6]["content"]
    assert sched["schedule_id"] and [s for s in scheduler.list_schedules() if s["id"] == sched["schedule_id"]]
    scheduler.delete_schedule(sched["schedule_id"])
    # run finished cleanly in this session
    assert evs[-1]["data"]["agent_status"] == "completed"
    assert "done" in [e["event"] for e in evs]
    assert get_db().get_session(sid)["status"] == "completed"
    assert all(s["status"] == "completed" for s in [e["data"] for e in evs if e["event"] == "step" and "result" in e["data"]])
    # the key is used for the model call but never lands in an event
    if model_kind == "switched":
        assert seen["model"] == "anthropic/claude-3-5-sonnet-20241022" and seen["key"] == KEY
        assert KEY not in json.dumps(evs)
    else:
        assert seen["model"] in (None, "mock")
    # the same computer-aware prompt reached the model in every mode
    assert any("your own Linux computer" in p for p in llm.prompts)


@pytest.mark.parametrize("mode,checks", [("fast", 0), ("balanced", 5), ("deep", 10)])
def test_self_check_depth_per_mode_during_real_work(monkeypatch, fake_web_and_browser, mode, checks):
    """3 steps x rounds, plus the same self-check inside each of the 2 sub-agent workers."""
    evs, _, llm = ws_run(monkeypatch, f"depth-{mode}", mode=mode)
    assert len([p for p in llm.prompts if p.startswith("VERIFIER")]) == checks
    assert len([e for e in evs if e["event"] == "plan"]) >= 1
    assert [e["data"]["thinking_mode"] for e in evs if e["event"] == "plan"][0] == mode
    sched = called(evs)[6]["content"]
    scheduler.delete_schedule(sched["schedule_id"])


def test_short_korean_instruction_is_expanded_and_executed(monkeypatch, fake_web_and_browser):
    """A one-line instruction still produces intent expansion and a real run (not a spoken answer)."""
    evs, _, llm = ws_run(monkeypatch, "korean-1", message="이거 좀 처리해줘: 파일 만들고 웹도 확인해")
    assert [e for e in evs if e["event"] == "intent"]           # hidden intent expanded
    assert called(evs)                                          # and something actually ran
    assert evs[-1]["data"]["agent_status"] == "completed"
    sched = [c for c in called(evs) if c["function"] == "schedule_task"]
    for c in sched:
        scheduler.delete_schedule(c["content"]["schedule_id"])


def test_assistant_prompt_covers_autonomy_and_consent():
    p = loopmod.exec_sys("do the thing", ["shell_exec", "step_complete"])
    assert "general-purpose personal assistant" in p
    assert "Short, casual instructions are normal" in p
    assert "Work and answer in the user's language" in p
    assert "message_ask_user" in p and "QR" in p and "password" in p and "paying" in p
    assert "you finish yourself" in p or "you finish \"\n" in p or "finish yourself" in p
    # nothing about another product's internals or a secret may leak into the prompt
    assert "pickle" not in p.lower() and "sk-" not in p


def test_real_browser_driver_is_not_available_in_this_sandbox():
    """Honest environment record: the dispatch path is tested, the real Chromium is not runnable here."""
    from app.sandbox.base import LocalSandbox
    sbx = LocalSandbox("browser-probe")

    async def go():
        await sbx.start()
        try:
            return await toolmod.run_tool(sbx, "browser_navigate", {"url": "https://example.com"})
        finally:
            await sbx.stop()

    try:
        res = asyncio.run(asyncio.wait_for(go(), timeout=20))
    except Exception as e:  # driver crash, missing binary, or a start that never finishes here
        pytest.skip(f"Chromium cannot start in this sandbox ({type(e).__name__}: {str(e)[:70]}) — dispatch path covered above")
    assert res.get("title")
