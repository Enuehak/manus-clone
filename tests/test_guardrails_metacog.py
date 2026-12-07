"""The mistake-proofing layer: self-verification, the user-action gate, metacognition, pinned context,
the twenty agent patterns and the 체험단 playbook.

These are the checks that keep the agent from *claiming* work: a risk gate that stops before money or
deletion, an effect check that reads a written file back, a syntax check on code it wrote, a retry
policy that only repeats a genuinely transient failure, and a ledger that keeps verified / assumed /
unchecked apart in the thought stream and in the closing note.
"""
from __future__ import annotations

import asyncio
import json
import os
import sys
import tempfile
from collections import deque
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")

from app.agent import context as ctxmod
from app.agent import guard, loop, metacog, patterns, playbooks, thinking
from app.agent.tools import tools_for_task


# ---------------------------------------------------------------- helpers
class Stream:
    def __init__(self):
        self.events = []

    async def emit(self, name, data):
        self.events.append((name, data))


class Script:
    model = "script"

    def __init__(self, *answers):
        self.answers = deque(answers)
        self.prompts = []

    async def json(self, messages):
        self.prompts.append([dict(m) for m in messages])
        answer = self.answers.popleft() if self.answers else {}
        if isinstance(answer, Exception):
            raise answer
        return answer


def call(tool, **args):
    return {"thought": "doing it", "tool": tool, "args": args}


def finish(result="evidence confirmed"):
    return call("step_complete", success=True, result=result)


def runner(monkeypatch, *answers, mode="fast"):
    s = Stream()
    monkeypatch.setattr(loop.streams, "get", lambda sid: s)
    monkeypatch.setattr(loop, "get_llm", lambda *a, **k: Script(*answers))
    r = loop.Runner("offline-guard", model="script", thinking_mode=mode)
    return r


def names(events):
    return [n for n, _ in events]


# ---------------------------------------------------------------- risk gate
@pytest.mark.parametrize("tool,args,kind", [
    ("browser_click", {"selector": "text=결제하기"}, "payment"),
    ("browser_click", {"text": "Place order"}, "payment"),
    ("browser_navigate", {"url": "https://shop.example/checkout"}, "payment"),
    ("browser_click", {"selector": "text=회원 탈퇴"}, "destructive"),
    ("shell_exec", {"command": "mysql -e 'drop table users'"}, "destructive"),
    ("browser_type", {"selector": "input[type=password]", "text": "abc", "label": "새 비밀번호"}, "credentials"),
    ("browser_type", {"selector": "input[name=otp]", "text": "123456"}, "verification"),
])
def test_risk_gate_stops_for_the_users_own_decision(tool, args, kind):
    assert guard.risk(tool, args) == kind


@pytest.mark.parametrize("tool,args", [
    ("browser_type", {"selector": "#email", "text": "a@b.c"}),
    ("browser_click", {"selector": "text=장바구니 담기"}),
    ("shell_exec", {"command": "ls -la"}),
    ("file_write", {"path": "note.md", "content": "결제하기"}),
    ("browser_type", {"selector": "input[type=password]", "text": "hunter2"}),   # signing in, not changing
])
def test_risk_gate_leaves_normal_work_alone(tool, args):
    assert guard.risk(tool, args) == ""


def test_risk_stops_the_run_with_a_user_action_event(monkeypatch):
    r = runner(monkeypatch, call("browser_click", selector="text=결제하기"))
    monkeypatch.setattr(loop, "get_db", lambda: SimpleNamespace(update_session=lambda *a, **k: None))
    assert asyncio.run(r._act(None, {"id": "1"}, "buy the thing", "Task", [])) is None
    assert "needs_user_action" in names(r.s.events)
    kind = dict(r.s.events)["needs_user_action"]["kind"]
    assert kind == "payment"
    assert "wait" in names(r.s.events)


# ---------------------------------------------------------------- effect + syntax checks
def test_file_write_is_read_back_before_it_counts(monkeypatch):
    r = runner(monkeypatch, call("file_write", path="report.md", content="hello"), finish())

    async def tool(_, name, args, ctx):
        return {"content": args["content"]}          # claims the write

    async def read(path):
        return {"content": "something else entirely"}

    monkeypatch.setattr(loop, "run_tool", tool)
    r.sbx = SimpleNamespace(read=read, shell=lambda *a, **k: asyncio.sleep(0, result={"exit_code": 0, "output": ""}))
    r.pinned = ctxmod.Pinned()
    assert asyncio.run(r._act(r.sbx, {"id": "1"}, "write report.md", "Task", []))[0] is False


def test_code_that_does_not_compile_is_sent_back(monkeypatch):
    r = runner(monkeypatch, call("file_write", path="solver.py", content="def f(:"), finish())

    async def tool(_, name, args, ctx):
        return {"content": args["content"]}

    async def shell(cmd, timeout=20):
        return {"exit_code": 1, "output": "SyntaxError: invalid syntax"}

    async def read(path):
        return {"content": "def f(:"}

    monkeypatch.setattr(loop, "run_tool", tool)
    r.sbx = SimpleNamespace(read=read, shell=shell)
    assert asyncio.run(r._act(r.sbx, {"id": "1"}, "write solver.py", "Task", []))[0] is False
    assert any("SyntaxError" in str(m.get("content")) for m in r.llm.prompts[-1]) if r.llm.prompts else True


def test_effect_problem_reports_an_http_failure_and_a_missing_url():
    async def go():
        assert await guard.effect_problem(None, "web_fetch", {"url": "x"}, {"status": 404}) == "HTTP 404"
        assert await guard.effect_problem(None, "generate_image", {}, {}) == "generate_image returned no file URL"
        assert await guard.effect_problem(None, "web_fetch", {"url": "x"}, {"status": 200}) is None
    asyncio.run(go())


# ---------------------------------------------------------------- retry policy
def test_only_a_transient_failure_may_repeat_the_same_call():
    assert guard.classify("read timed out after 60s") == "transient"
    assert guard.classify("HTTP 503") == "transient"
    assert guard.classify("all search providers blocked (HTTP 429)") == "deterministic"
    assert guard.classify("selector did not match") == "deterministic"
    assert guard.retry_decision("timed out", 1) == ("retry", 0.6)
    assert guard.retry_decision("timed out", 2)[0] == "change"
    assert guard.retry_decision("permission denied", 1)[0] == "change"


def test_tool_budget_stops_a_runaway_step():
    b = guard.ToolBudget(2)
    assert b.spend() is True and b.spend() is True and b.spend() is False
    assert b.left() == 0


def test_completion_guard_flags_a_step_without_proof():
    steps = [{"id": "1", "status": "completed", "result": "wrote the file"},
             {"id": "2", "status": "completed", "result": ""},
             {"id": "3", "status": "failed", "result": "nope"}]
    issues = guard.completion_issues(steps)
    assert len(issues) == 1 and "step 2" in issues[0]


def test_call_key_separates_a_read_after_a_write():
    a = guard.call_key("file_read", {"path": "notes.md"})
    b = guard.call_key("file_read", {"path": "notes.md"})
    c = guard.call_key("file_write", {"path": "notes.md", "content": "x"})
    assert a == b and a != c


# ---------------------------------------------------------------- metacognition
def test_ledger_keeps_verified_assumed_and_open_apart():
    led = metacog.Ledger(korean=True)
    led.start("파일을 만든다")
    led.verified_by("file_write", "notes.md 12 bytes written")
    led.failed("web_fetch", "HTTP 403 forbes.com")
    v, a, u = led.counts()
    assert (v, a, u) == (1, 1, 1)
    assert "확인 1 · 추정 1 · 미확인 1" in led.pre_line()
    assert "file_write" in led.prompt_block()
    report = "\n".join(led.report_lines())
    assert "확인한 것" in report and "확인하지 못한 것" in report and "HTTP 403" in report
    assert 0 < led.confidence() < 1


def test_ledger_with_only_proof_has_no_caveat_section():
    led = metacog.Ledger()
    led.verified_by("shell_exec", "created hello.txt")
    assert led.report_lines() == []


def test_meta_reply_is_validated_and_decides_the_lever():
    led = metacog.Ledger()
    led.start("search for the price")
    state = metacog.assess({"verified": ["page title"], "assumed": ["price is on page 1"],
                            "unknown": ["shipping cost"], "confidence": 0.2,
                            "blocker": "site blocks bots", "next": "escalate"}, led)
    assert state["confidence"] == 0.2 and state["next"] == "escalate"
    assert metacog.decide(state, led, can_escalate=True, attempts=2) == "escalate"
    assert metacog.decide(state, led, can_escalate=False, attempts=2) == "change_tool"
    assert metacog.decide({}, led, can_escalate=True, attempts=1, blocked_by_auth=True) == "ask_user"
    assert "chance" in metacog.meta_line(state, led, "escalate")
    assert metacog.assess({"confidence": "abc", "next": "fly"}, led)["next"] == "continue"


def test_goal_verdict_requires_a_real_boolean():
    assert metacog.goal_verdict({"done": True}) == {"done": True, "missing": [], "unverified": []}
    assert metacog.goal_verdict({"done": "yes"}) is None
    assert metacog.goal_verdict(None) is None


def test_goal_check_judges_the_whole_task_in_max_mode(monkeypatch):
    r = runner(monkeypatch, {"done": False, "missing": ["the file was never created"], "unverified": []},
               call("file_write", path="x.txt", content="x"), finish())
    monkeypatch.setattr(loop, "run_tool", lambda *a, **k: asyncio.sleep(0, result={"content": "x"}))
    r.request_text, r.criteria = "make x.txt", "x.txt exists"
    steps = [{"id": "1", "description": "something", "status": "completed", "result": "ok"}]
    paused = asyncio.run(r._goal_repair(None, steps, []))
    assert paused is False
    assert any(p[0]["content"].startswith("GOAL_CHECK") for p in r.llm.prompts)
    assert steps[-1]["description"].startswith("Repair") or steps[-1]["description"].startswith("보완")
    assert steps[-1]["status"] == "completed"
    assert r.ledger.unknown == []  # the repair proved it, so nothing stays open


# ---------------------------------------------------------------- five depths + escalation
def test_five_depths_and_the_old_three_still_resolve():
    assert [m.name for m in thinking.ORDER] == ["instant", "fast", "balanced", "deep", "max"]
    assert thinking.resolve("instant").verify_rounds == 0
    assert thinking.resolve("max").verify_rounds == 3 and thinking.resolve("max").goal_check
    assert thinking.resolve("deep").name == "deep" and thinking.resolve("fast").name == "fast"
    assert thinking.resolve("균형").name == "balanced" and thinking.resolve("최대").name == "max"
    assert thinking.resolve("nonsense").name == "balanced"


def test_escalation_walks_one_level_and_stops_at_max():
    assert thinking.escalate(thinking.INSTANT).name == "fast"
    assert thinking.escalate(thinking.BALANCED).name == "deep"
    assert thinking.escalate(thinking.MAX).name == "max"


def test_metacognition_lines_reach_the_thought_stream(monkeypatch):
    r = runner(monkeypatch, {"verified": ["a tool showed the page title"], "assumed": ["the price is on page 2"],
                             "unknown": ["shipping cost"], "confidence": 0.2, "blocker": "site blocks bots",
                             "next": "escalate"}, mode="deep")
    r.ledger.start("read the price")
    r.ledger.failed("web_fetch", "HTTP 403 forbes.com")
    decision = asyncio.run(r._judge({"id": "1", "description": "read the price"}, "HTTP 403 forbes.com"))
    assert decision == "escalate"
    meta = [d for n, d in r.s.events if n == "thinking" and d.get("depth") == "meta"]
    assert meta and any(d.get("meta") == "strategy" for d in meta)
    assert any("chance" in d.get("text", "") for d in meta)
    asyncio.run(r._escalate({"id": "1"}))
    assert r.mode.name == "max"            # deep -> max, the last lever
    assert "escalate" in [d.get("kind") for n, d in r.s.events if n == "agent_activity"]


# ---------------------------------------------------------------- pinned context
def test_constraints_are_kept_from_the_users_own_words():
    got = ctxmod.constraints("얼굴 케어만 신청하고 선결제는 빼고, 3건까지 해줘. 사진은 찍지 마.")
    assert any("얼굴 케어만" in g for g in got)
    assert any("빼고" in g for g in got)


def test_pinned_block_carries_request_constraints_steering_and_proof():
    p = ctxmod.Pinned("무료 배송형만 3건 신청해줘", korean=True)
    p.add_steering("페이백은 절대 하지 마")
    p.add_fact("reviewplace: 신청 완료")
    block = p.block()
    assert "요청:" in block and "지켜야 할 조건:" in block and "실행 중 지시" in block and "reviewplace" in block


def test_trim_keeps_the_contract_and_the_latest_instruction():
    msgs = [{"role": "system", "content": "system"}, {"role": "user", "content": "goal: 결제는 하지 마"}]
    msgs += [{"role": "user", "content": "Tool result: " + "noise " * 900} for _ in range(7)]
    msgs.append({"role": "user", "content": "New instruction from user: only 리뷰노트"})
    out = ctxmod.trim(msgs)
    assert out[:2] == msgs[:2] and out[-1] == msgs[-1]
    assert sum(len(m["content"]) for m in out) <= 12000
    assert "New instruction from user" in out[-1]["content"] or any("New instruction" in m["content"] for m in out)


# ---------------------------------------------------------------- the twenty patterns
def test_all_twenty_patterns_point_at_code_that_exists():
    assert patterns.count() == 20
    assert patterns.verify() == {}
    repos = {p.repo for p in patterns.PATTERNS}
    assert "All-Hands-AI/OpenHands" in repos and "Aider-AI/aider" in repos and "continuedev/continue" in repos
    assert "20" in patterns.note() or "20" in patterns.note(korean=False)


# ---------------------------------------------------------------- 체험단 playbook
def test_campaign_rules_match_the_users_standing_decision():
    assert playbooks.is_request("리뷰플레이스 체험단 신청해줘")
    assert not playbooks.is_request("오늘 날씨 알려줘")
    ok = playbooks.eligibility("수분 진정 마스크팩 무료 배송형")
    assert ok["ok"] is True
    for bad in ("선결제 후 페이백 스킨케어", "성인 용품 체험단", "여드름 치료 크림", "얼굴 노출 필수 세럼"):
        assert playbooks.eligibility(bad)["ok"] is False, bad
    out = playbooks.checklist({"platform": "reviewnote", "campaign": "선결제 페이백 마스크팩"})
    assert out["platforms"][0]["name"] == "리뷰노트"
    assert out["campaign_check"]["ok"] is False
    assert "captcha" in out["handoff"]
    assert "선결제" in out["rules"]


def test_the_playbook_travels_with_a_campaign_request(monkeypatch):
    r = runner(monkeypatch, mode="balanced")
    seen = {}

    async def plan(reply=None):
        return None

    r.planner = Script({"title": "t", "steps": [{"id": "1", "description": "리뷰노트 신청"}]})
    r.llm = r.planner
    assert tools_for_task("리뷰노트 체험단 신청")[:4] == ["shell_exec", "file_read", "file_write", "step_complete"]
    assert "chaehomdan" in tools_for_task("체험단 신청해줘")


def test_checklist_tool_returns_the_playbook():
    from app.agent.tools import run_tool
    out = asyncio.run(run_tool(None, "chaehomdan", {"campaign": "수분 크림 무료 배송형"}))
    assert out["campaign_check"]["ok"] is True
    assert len(out["platforms"]) >= 3
