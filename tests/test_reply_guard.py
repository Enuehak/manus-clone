"""Every line the agent shows the user is cleaned first: no raw tool-call JSON, no chat-template
tokens, and the instant acknowledgement speaks the user's language."""
import asyncio
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.update(DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")

from app.agent import reply, loop as loopmod  # noqa: E402
from app.db import get_db  # noqa: E402
from app.events import streams  # noqa: E402


def run(coro):
    return asyncio.run(coro)


# --------------------------------------------------------------------------------- ack
def test_ack_is_korean_for_korean_input():
    for msg in ("사이트 상태 좀 확인해줘", "지금 미친듯이 해!!!", "네가 해줘"):
        assert reply.ack_for(msg) == "네~ 바로 확인해서 진행해 볼게요!", msg
    assert reply.ACK_KO.startswith("네~") and "진행" in reply.ACK_KO


def test_ack_stays_english_for_english_input():
    assert reply.ack_for("Write hello") == "Got it — planning now."
    assert reply.ack_for("") == "Got it — planning now."


# --------------------------------------------------------------------------------- sanitize
def test_sanitize_drops_an_inline_tool_call():
    raw = 'Let me look. {"tool": "shell_exec", "args": {"command": "ls"}} Done.'
    out = reply.sanitize(raw)
    assert '"tool"' not in out and "shell_exec" not in out
    assert out.startswith("Let me look.") and out.endswith("Done."), out


def test_sanitize_drops_a_whole_tool_object_reply():
    assert reply.sanitize('{"thought": "x", "tool": "file_write", "args": {"path": "a"}}') == ""
    assert reply.sanitize('{"tool":"a","args":{}}', fallback="fallback") == "fallback"


def test_sanitize_keeps_prose_braces_and_normal_code():
    for text in ("Use {name} in the template.", "The set {1, 2, 3} is small.", "a = {'k': 1}"):
        assert reply.sanitize(text) == text, text


def test_sanitize_keeps_a_code_fence_that_is_not_a_tool_call():
    text = "Here:\n```python\nprint('hi')\n```\nthat is all."
    assert "print('hi')" in reply.sanitize(text)


def test_sanitize_drops_a_fenced_tool_call():
    text = 'Sure:\n```json\n{"tool": "web_search", "args": {"query": "x"}}\n```\nLooking now.'
    out = reply.sanitize(text)
    assert "web_search" not in out and "Looking now." in out, out


def test_sanitize_removes_chat_template_tokens_and_tool_blocks():
    raw = "<|im_start|>assistant<|im_end|>Done<|eot_id|> <tool_call>{\"name\":\"x\"}</tool_call>"
    out = reply.sanitize(raw)
    for junk in ("<|im_start|>", "<|im_end|>", "<|eot_id|>", "<tool_call>", "</tool_call>"):
        assert junk not in out, (junk, out)
    assert "Done" in out


def test_sanitize_is_safe_on_odd_input_and_caps_length():
    assert reply.sanitize(None) == ""
    assert reply.sanitize("   ") == ""
    assert len(reply.sanitize("a" * 9000)) == 4000
    out = reply.sanitize('{"tool": "x", "args": {"a": "not closed"')      # truncated JSON
    assert '"tool"' not in out or out == "", out


def test_summary_keeps_prose_and_drops_json_only_lines():
    s = reply.summary(["Step 1 (a): ok", 'Step 2 (b): {"tool":"x","args":{}}', "", "Step 3 (c): fine"])
    assert s.startswith("Done.")
    assert "Step 1 (a): ok" in s and "Step 3 (c): fine" in s
    assert '"tool"' not in s
    assert reply.summary([]) == "Done."
    assert reply.summary(["  ", '{"args":{}}']) == "Done."


# --------------------------------------------------------------------------------- in a real run
class _LLM:
    """Scripted model: one step, a JSON-polluted notify, then a JSON-only step result."""
    model = "scripted"
    turns = 0

    async def complete(self, messages):
        return "{}"

    async def json(self, messages):
        sys = messages[0]["content"]
        if sys.startswith("INTENT"):
            return {"goals": ["x"], "success_criteria": "a tool result"}
        if sys.startswith("PLANNER"):
            return {"title": "Leaky", "message": 'Ready. {"tool": "shell_exec", "args": {"command": "ls"}}',
                    "steps": [{"id": "1", "description": "do it"}]}
        if sys.startswith("PLAN_REVIEW"):
            return {"issues": "", "steps": []}
        if sys.startswith("VERIFIER"):
            return {"ok": True, "issue": ""}
        self.turns += 1
        if self.turns == 1:
            return {"thought": "notify", "tool": "message_notify",
                    "args": {"text": 'Working. {"tool": "web_search", "args": {"query": "x"}}'}}
        return {"thought": "finish", "tool": "step_complete",
                "args": {"success": True, "result": '{"tool": "step_complete", "args": {}}'}}


def _run_task(message):
    sid = "rp" + os.urandom(4).hex()
    get_db().create_session(sid=sid)
    q = streams.get(sid).subscribe()
    runner = loopmod.Runner(sid, "scripted")
    runner.llm = _LLM()
    run(runner.run(message))
    out = []
    while not q.empty():
        f = q.get_nowait()
        if f["event"] == "message":
            out.append(f["data"]["content"])
    return out


def test_korean_task_gets_korean_ack_and_no_json_bubbles():
    msgs = _run_task("사이트 상태 좀 봐줘")
    assert msgs[1] == "네~ 바로 확인해서 진행해 볼게요!", msgs[:3]
    joined = "\n".join(msgs)
    assert '"tool"' not in joined and "web_search" not in joined, joined
    assert "Working." in joined, joined                      # the prose part survives
    assert "Ready." in joined                                # plan message cleaned, not dropped
    assert any(m.startswith("Done.") for m in msgs), msgs    # a JSON-only step result leaves no line


def test_english_task_keeps_the_english_ack():
    msgs = _run_task("check the site")
    assert msgs[1] == "Got it — planning now.", msgs[:3]
