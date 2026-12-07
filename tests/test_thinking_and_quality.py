"""Thinking modes (fast/balanced/deep) and the agent-quality work: prompt, tool routing, JSON repair,
evidence-grounded self-verify, model-switch continuity and the seeded project memory."""
import asyncio, json, os, socket, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.agent import thinking, tools as toolmod
from app.agent import loop as loopmod
from app.agent.loop import Runner, exec_sys
from app.db import get_db
from app.llm import LLM, MockLLM, clean_messages, normalize, parse_json, strip_think
from app import memory_seed, crypto
from app.models import keychat
from app.sandbox import base as sandbox_base
from app.sandbox.base import preview_route_manifest


# ---------------------------------------------------------------- scripted model
class ScriptLLM:
    """Answers the loop prompts by hand; records every system/user prompt it was given."""
    model = "script"

    def __init__(self, verify=None, plan=None, first_tool=None, fail_json=0, review=None, fail_exec=0, fail_plan=0):
        self.prompts, self.users = [], []
        self.verify_replies = list(verify or [])
        self.plan = plan or [{"id": "1", "description": "do the thing"}]
        self.review = review
        self.first_tool = first_tool
        self.used_tool = False
        self.fail_json = fail_json
        self.fail_exec = fail_exec
        self.fail_plan = fail_plan

    async def complete(self, messages):
        return "{}"

    async def json(self, messages):
        sysmsg = messages[0]["content"]
        self.prompts.append(sysmsg)
        self.users.append(messages[-1]["content"])
        if self.fail_json:
            self.fail_json -= 1
            raise ValueError("no JSON object in model output")
        if sysmsg.startswith("INTENT"):
            return {"goals": ["do it"], "constraints": [], "edge_cases": [], "assumptions": [],
                    "success_criteria": ["the file exists"]}
        if sysmsg.startswith("PLAN_REVIEW"):
            return self.review or {"issues": "tighten it", "steps": self.plan}
        if sysmsg.startswith("PLANNER"):
            if self.fail_plan:
                self.fail_plan -= 1
                raise ValueError("no JSON object in model output")
            return {"title": "Scripted", "message": "Plan ready.", "steps": self.plan}
        if sysmsg.startswith("THINK"):
            return {"approach": "write it, then read it back"}
        if sysmsg.startswith("VERIFIER"):
            return self.verify_replies.pop(0) if self.verify_replies else {"ok": True, "issue": ""}
        if "You operate your own Linux computer" in sysmsg:
            if self.fail_exec:
                self.fail_exec -= 1
                raise ValueError("no JSON object in model output")
            if self.first_tool and not self.used_tool:
                self.used_tool = True
                tool, args = self.first_tool
                return {"thought": "Running a tool", "tool": tool, "args": args}
            return {"thought": "Finishing", "tool": "step_complete", "args": {"success": True, "result": "done"}}
        return {}


def run_ws(monkeypatch, message="do it", thinking_mode=None, llm=None, sid=None, model_id=None, client=None):
    llm = llm or ScriptLLM()
    monkeypatch.setattr(loopmod, "get_llm", lambda *a, **k: llm)
    sid = sid or "t" + os.urandom(4).hex()
    frame = {"id": "r1", "version": 2, "type": "chat", "session_id": sid, "message": message}
    if thinking_mode is not None:
        frame["thinking_mode"] = thinking_mode
    if model_id is not None:
        frame["model_id"] = model_id
    frames = []
    with (client or TestClient(app)).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json(frame)
        for _ in range(400):
            f = ws.receive_json()
            frames.append(f)
            if f["type"] == "stream_end":
                break
    return sid, frames, llm


def events(frames, name=None):
    return [f for f in frames if f["type"] == "event" and (name is None or f["event"] == name)]


def kinds(llm, prefix):
    return [p for p in llm.prompts if p.startswith(prefix)]


# ---------------------------------------------------------------- thinking modes
def test_resolve_is_lenient():
    assert thinking.resolve(None).name == "balanced"
    assert thinking.resolve("").name == "balanced"
    assert thinking.resolve("nonsense").name == "balanced"
    assert thinking.resolve("FAST").name == "fast"
    assert thinking.resolve(" deep ").name == "deep"
    assert thinking.resolve(None).description == "Plan, act, verify once"


def test_fast_is_a_short_plan_without_self_check(monkeypatch):
    sid, frames, llm = run_ws(monkeypatch, thinking_mode="fast")
    assert kinds(llm, "INTENT") == []
    assert kinds(llm, "VERIFIER") == []
    assert kinds(llm, "PLAN_REVIEW") == [] and kinds(llm, "THINK") == []
    plans = [p for p in llm.prompts if p.startswith("PLANNER")]
    assert plans and plans[0].startswith("PLANNER. Write the shortest plan that can work (1-3 steps")
    plan_ev = events(frames, "plan")[0]["data"]
    assert plan_ev["thinking_mode"] == "fast"
    assert "done" in [e["event"] for e in events(frames)]


def test_balanced_is_the_default_and_verifies_once(monkeypatch):
    sid, frames, llm = run_ws(monkeypatch)  # no thinking_mode in the frame
    assert len(kinds(llm, "INTENT")) == 1
    assert len(kinds(llm, "VERIFIER")) == 1          # one step, one check
    assert kinds(llm, "PLAN_REVIEW") == [] and kinds(llm, "THINK") == []
    assert events(frames, "plan")[0]["data"]["thinking_mode"] == "balanced"


def test_unknown_mode_falls_back_to_balanced(monkeypatch):
    sid, frames, llm = run_ws(monkeypatch, thinking_mode="ultra")
    assert len(kinds(llm, "INTENT")) == 1 and len(kinds(llm, "VERIFIER")) == 1
    assert events(frames, "plan")[0]["data"]["thinking_mode"] == "balanced"


def test_deep_reviews_the_plan_and_verifies_twice(monkeypatch):
    plan = [{"id": "1", "description": "one"}, {"id": "2", "description": "two"}]
    sid, frames, llm = run_ws(monkeypatch, thinking_mode="deep", llm=ScriptLLM(plan=plan))
    assert len(kinds(llm, "PLAN_REVIEW")) == 1
    assert len(kinds(llm, "VERIFIER")) == 4          # 2 steps x 2 checks
    assert len(kinds(llm, "THINK")) >= 1
    thinking_evs = events(frames, "thinking")
    assert any(e["data"].get("depth") == "deep" for e in thinking_evs)
    assert any("Reviewing the plan" == e["data"].get("text") for e in thinking_evs)


def test_deep_reports_reasoning_as_detail(monkeypatch):
    class Reasoner(ScriptLLM):
        async def json(self, messages):
            sysmsg = messages[0]["content"]
            if "You operate your own Linux computer" in sysmsg:
                self.prompts.append(sysmsg)
                return {"thought": "Checking the file", "reasoning": "read it back first",
                        "tool": "step_complete", "args": {"success": True, "result": "ok"}}
            return await super().json(messages)

    sid, frames, llm = run_ws(monkeypatch, thinking_mode="deep", llm=Reasoner())
    assert any(e["data"].get("detail") == "read it back first" for e in events(frames, "thinking"))


def test_failed_self_check_sends_the_step_back(monkeypatch):
    plan = [{"id": "1", "description": "one"}]
    llm = ScriptLLM(plan=plan, verify=[{"ok": False, "issue": "no proof"}, {"ok": True, "issue": ""}])
    sid, frames, llm = run_ws(monkeypatch, thinking_mode="fast" if False else "balanced", llm=llm)
    assert len(kinds(llm, "VERIFIER")) == 2          # one failure + one re-check after the fix
    assert any("Verifier found an issue: no proof" in u for u in llm.users)
    step_evs = [e["data"]["status"] for e in events(frames, "step")]
    assert step_evs[-1] == "completed"


def test_verifier_gets_real_tool_evidence_and_the_success_criteria(monkeypatch):
    llm = ScriptLLM(first_tool=("shell_exec", {"command": "echo proof-of-work"}))
    sid, frames, llm = run_ws(monkeypatch, llm=llm)
    ver = [u for p, u in zip(llm.prompts, llm.users) if p.startswith("VERIFIER")]
    assert ver and "Tool results (evidence):" in ver[0]
    assert "proof-of-work" in ver[0]                  # the verifier judges the actual output
    assert "the file exists" in ver[0]                # and the intent's success criteria


# ---------------------------------------------------------------- prompt + routing
def test_prompt_installs_the_computer_and_the_evidence_rule():
    p = exec_sys("write a report", ["shell_exec", "file_write", "step_complete"])
    assert "your own Linux computer" in p
    assert "Never answer from memory" in p
    assert "only report a result that a tool result" in p
    assert "- browser_navigate" not in p              # only the routed tools are advertised


def test_tool_routing_matches_the_work():
    web = toolmod.tools_for_task("open the website and click login")
    assert "browser_click" in web and "code_exec" not in web and len(web) <= 9
    code = toolmod.tools_for_task("write a python script to parse a csv")
    assert "code_exec" in code and "browser_navigate" not in code
    plain = toolmod.tools_for_task("do the thing")
    assert plain[:4] == ["shell_exec", "file_read", "file_write", "step_complete"]
    assert "spawn_subagents" not in toolmod.tools_for_task("run these in parallel sub-agents".replace("sub-agents", "parallel"), subagent=True)


def test_routed_tools_reach_the_actual_step_prompt(monkeypatch):
    llm = ScriptLLM(plan=[{"id": "1", "description": "open the website and click login"}])
    run_ws(monkeypatch, llm=llm)
    step_sys = [p for p in llm.prompts if "You operate your own Linux computer" in p]
    assert step_sys and "- browser_click" in step_sys[0] and "- code_exec" not in step_sys[0]


# ---------------------------------------------------------------- JSON repair / provider normalisation
@pytest.mark.parametrize("text", [
    '```json\n{"tool": "shell_exec", "args": {"command": "ls"}}\n```',
    '```\n{"tool": "shell_exec", "args": {"command": "ls"}}\n```',
    'Sure, here you go:\n{"tool": "shell_exec", "args": {"command": "ls"}}',
    '{"tool": "shell_exec", "args": {"command": "ls"},}',
    "{'tool': 'shell_exec', 'args': {'command': 'ls'}}",
    'prefix {"tool": "shell_exec", "args": {"command": "ls"}} trailing words',
    '{"tool": "shell_exec", "args": {"command": "echo }{\\"quoted\\"}"}}',
])
def test_parse_json_survives_common_model_shapes(text):
    assert parse_json(text)["tool"] == "shell_exec"


def test_parse_json_prefers_the_json_over_relaxed_text():
    assert parse_json('tool: shell_exec\nargs: {"command": "pwd"}')["args"] == {"command": "pwd"}
    assert parse_json('{"title": "t", "steps": [{"id": "1", "description": "d"}]}')["steps"][0]["id"] == "1"


def test_parse_json_rejects_noise():
    with pytest.raises(ValueError):
        parse_json("I could not do that.")
    with pytest.raises(ValueError):
        parse_json("")


def test_think_tags_and_reasoning_are_stripped():
    assert strip_think("<think>hmm</think>answer") == "answer"
    assert strip_think("a</reasoning>b") == "ab"
    assert normalize('```json\n{"a":1}\n```') == '{"a":1}'
    assert parse_json("<think>plan</think>{\"tool\": \"step_complete\"}") == {"tool": "step_complete"}


def test_clean_messages_drops_empty_and_reasoning():
    msgs = [{"role": "system", "content": "<think>x</think>"}, {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "  "}, {"role": "user", "content": 5}]
    out = clean_messages(msgs)
    assert [m["role"] for m in out] == ["user", "user"] and out[1]["content"] == "5"


def test_llm_json_repairs_without_a_second_call(monkeypatch):
    llm = LLM("ollama_chat/test-model")
    calls = []

    async def fake_complete(messages):
        calls.append(messages)
        return '```json\n{"tool": "shell_exec", "args": {"command": "ls"},}\n```'

    monkeypatch.setattr(llm, "complete", fake_complete)
    got = asyncio.run(llm.json([{"role": "user", "content": "go"}]))
    assert got["tool"] == "shell_exec" and len(calls) == 1


def test_llm_json_spends_one_repair_call_when_needed(monkeypatch):
    llm = LLM("anthropic/whatever")
    replies = ["I cannot do that.", '{"tool": "step_complete", "args": {"success": true}}']
    calls = []

    async def fake_complete(messages):
        calls.append(messages)
        return replies[len(calls) - 1]

    monkeypatch.setattr(llm, "complete", fake_complete)
    got = asyncio.run(llm.json([{"role": "user", "content": "go"}]))
    assert got["tool"] == "step_complete" and len(calls) == 2


# ---------------------------------------------------------------- loop recovery paths
def test_garbled_reply_is_retried_not_fatal(monkeypatch):
    sid, frames, llm = run_ws(monkeypatch, llm=ScriptLLM(fail_exec=1))
    assert any(e["data"].get("text") == "Fixing my reply format" for e in events(frames, "thinking"))
    assert events(frames)[-1]["data"]["agent_status"] == "completed"


def test_unparseable_plan_falls_back_to_doing_the_work(monkeypatch):
    sid, frames, llm = run_ws(monkeypatch, llm=ScriptLLM(fail_plan=1))
    assert any(e["data"].get("text") == "Skipping straight to the work" for e in events(frames, "thinking"))
    assert events(frames)[-1]["data"]["agent_status"] == "completed"
    assert events(frames, "step")          # the message itself became the single step


def test_unknown_tool_is_corrected(monkeypatch):
    class Confused(ScriptLLM):
        def __init__(self, **kw):
            super().__init__(**kw)
            self.asked = 0

        async def json(self, messages):
            sysmsg = messages[0]["content"]
            if "You operate your own Linux computer" in sysmsg and self.asked < 1:
                self.asked += 1
                self.prompts.append(sysmsg)
                return {"thought": "Using a tool", "tool": "teleport", "args": {}}
            return await super().json(messages)

    sid, frames, llm = run_ws(monkeypatch, llm=Confused())
    assert any("There is no tool called 'teleport'" in u for u in llm.users)
    assert events(frames)[-1]["data"]["agent_status"] == "completed"


# ---------------------------------------------------------------- memory seed + model continuity
@pytest.mark.parametrize("timeout_words", ["1초 안에", "timeout=1"])
def test_user_timeout_is_enforced_when_model_omits_argument(monkeypatch, timeout_words):
    llm = ScriptLLM(first_tool=("code_exec", {"code": "import time; time.sleep(3)"}))
    _, frames, _ = run_ws(monkeypatch, message=f"코드를 {timeout_words} 실행해 주세요.",
                          thinking_mode="fast", llm=llm)
    tool = next(e["data"] for e in events(frames, "tool") if e["data"]["status"] == "called")
    assert tool["args"]["timeout"] == 1
    assert tool["content"]["timed_out"] and tool["content"]["duration_ms"] < 2500


def test_distinct_user_timeouts_do_not_shorten_the_second_command(monkeypatch):
    class TwoCommands(ScriptLLM):
        async def json(self, messages):
            if "You operate your own Linux computer" in messages[0]["content"]:
                calls = sum(m["content"].startswith("Tool result: ") for m in messages)
                if calls < 2:
                    return {"tool": "code_exec", "args": {
                        "code": "import time; time.sleep(2)", "timeout": [1, 10][calls],
                    }}
            return await super().json(messages)

    _, frames, _ = run_ws(monkeypatch, message="첫 코드를 1초 안에, 두 번째 코드를 10초 안에 실행해 주세요.",
                          thinking_mode="fast", llm=TwoCommands())
    calls = [e["data"] for e in events(frames, "tool") if e["data"]["status"] == "called"]
    assert [c["args"]["timeout"] for c in calls] == [1, 10]
    assert [c["content"]["timed_out"] for c in calls] == [True, False]


def test_memory_seed_is_idempotent_and_recallable():
    added = memory_seed.ensure_seeded()
    assert memory_seed.ensure_seeded() == 0
    hits = get_db().search_memory("Linux computer tool results")
    blob = json.dumps(hits)
    assert "own Linux computer" in blob or "bash shell" in blob


def test_preview_links_in_prior_task_memory_are_not_sent_to_the_model(monkeypatch):
    stale = "/api/v1/preview/old-session/8788/"
    external = "https://example.org/documentation"
    get_db().add_memory("task_result", f"Preview startup: Port 8788 at {stale}; docs at {external}")
    _, _, llm = run_ws(monkeypatch, message="Preview startup port 8788", thinking_mode="fast")
    assert any(external in prompt for prompt in llm.users)
    assert all(stale not in prompt and "[expired preview]" not in prompt for prompt in llm.users)


def test_openshift_preview_links_in_prior_task_memory_are_not_sent_to_the_model(monkeypatch):
    pod = "sbx-123456789abc-abcd"
    route = preview_route_manifest(pod, 8788, domain="apps.example.org")
    default_route = preview_route_manifest(pod, 8788)
    configured = f"https://{route['spec']['host']}/"
    assigned = f"https://{default_route['metadata']['name']}-manus-sandbox.apps.example.org/"
    external = "https://docs.apps.example.org/manual"
    get_db().add_memory("task_result", f"OpenShift preview routes: [{configured}]({assigned}); docs at {external}")
    _, _, llm = run_ws(monkeypatch, message="OpenShift preview routes", thinking_mode="fast")
    assert any(external in prompt for prompt in llm.users)
    assert all(configured not in prompt and assigned not in prompt and "[expired preview]" not in prompt for prompt in llm.users)


def test_final_preview_report_shows_only_current_tool_url(monkeypatch):
    stale = "/api/v1/preview/old-session/8788/"
    sid = "fresh-preview"
    current = f"/api/v1/preview/{sid}/8788/"
    get_db().add_memory("task_result", f"Preview startup: Old preview {stale} [expired preview]")

    class PreviewLLM(ScriptLLM):
        async def json(self, messages):
            reply = await super().json(messages)
            if reply.get("tool") == "step_complete":
                reply["args"]["result"] = f"The old address was {stale} [expired preview]. (URL: /api/v1/preview/.../8788/)"
            return reply

    _, frames, llm = run_ws(monkeypatch, message="Preview startup 8788", thinking_mode="fast", sid=sid,
                           llm=PreviewLLM(first_tool=("preview_port", {"port": 8788})))
    report = [e["data"]["content"] for e in events(frames, "message") if e["data"]["role"] == "assistant"][-1]
    assert current in report
    assert stale not in report and "[expired preview]" not in report
    assert "/api/v1/preview/.../" not in report and "(URL:" not in report
    assert all(stale not in prompt and "[expired preview]" not in prompt for prompt in llm.users)


def test_preview_recovers_from_empty_shell_and_is_served_after_completion(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    code = ("import subprocess, sys\n"
            "open('index.html', 'w').write('preview-is-ready')\n"
            f"subprocess.Popen([sys.executable, '-m', 'http.server', '{port}', '--bind', '127.0.0.1'], "
            "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)")
    llm = ScriptLLM(first_tool=("shell_exec", {}))
    with TestClient(app) as client:
        sid, frames, _ = run_ws(
            monkeypatch, message=f"code_exec으로 실행한 다음 preview_port 도구로 {port} 포트를 열어 주세요.\n```python\n{code}\n```",
            thinking_mode="fast", llm=llm, client=client)
        calls = [e["data"] for e in events(frames, "tool") if e["data"]["status"] == "called"]
        assert [c["function"] for c in calls] == ["shell_exec", "code_exec", "preview_port"]
        assert "needs a non-empty args.command" in calls[0]["content"]["error"]
        assert any("needs a non-empty args.command" in prompt for prompt in llm.users)
        url = calls[-1]["content"]["url"]
        assert url in events(frames, "message")[-1]["data"]["content"]
        assert client.get(url).text == "preview-is-ready"
    assert sid not in sandbox_base.PREVIEWS


def test_preview_targets_the_port_named_in_the_preview_instruction(monkeypatch):
    async def ready(self, port):
        return port == 8789

    monkeypatch.setattr(sandbox_base.LocalSandbox, "preview_ready", ready)
    message = "Start services on port 8788 and port 8789, then open preview_port for port 8789."
    with TestClient(app) as client:
        _, frames, _ = run_ws(monkeypatch, message=message, thinking_mode="fast",
                              llm=ScriptLLM(first_tool=("preview_port", {"port": 8789})), client=client)
        assert [e["data"]["port"] for e in events(frames, "preview")] == [8789]


def test_korean_preview_request_allows_the_port_before_the_verb(monkeypatch):
    async def ready(self, port):
        return port == 8789

    monkeypatch.setattr(sandbox_base.LocalSandbox, "preview_ready", ready)
    with TestClient(app) as client:
        sid, frames, _ = run_ws(monkeypatch, message="미리보기를 8789 포트로 열어줘", thinking_mode="fast", client=client)
        assert [e["data"]["port"] for e in events(frames, "preview")] == [8789]
        assert sid in sandbox_base.PREVIEWS


def test_preview_port_parser_ignores_a_time_limit():
    assert loopmod._requested_preview_port("Call preview_port within 10 seconds for port 8789.") == 8789
    assert loopmod._requested_preview_port("Call preview_port within 1200 seconds for port 8789.") == 8789


def test_new_preview_can_reuse_a_retained_local_port(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    with TestClient(app) as client:
        urls = []
        for marker in ("first-preview", "second-preview"):
            code = (
                "import subprocess, sys\n"
                f"open('index.html', 'w').write({marker!r})\n"
                f"subprocess.Popen([sys.executable, '-m', 'http.server', '{port}', '--bind', '127.0.0.1'], "
                "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)"
            )
            _, frames, _ = run_ws(
                monkeypatch, message=f"Use code_exec then open preview_port {port}.\n```python\n{code}\n```",
                thinking_mode="fast", client=client)
            previews = events(frames, "preview")
            assert previews, events(frames, "message")[-1]["data"]["content"]
            urls.append(previews[-1]["data"]["url"])
            assert client.get(urls[-1]).text == marker
        assert client.get(urls[0]).status_code == 404


def test_preview_reuses_a_server_started_with_shell_without_replaying_setup(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    code = (
        "import subprocess, sys\n"
        "with open('index.html', 'a') as f:\n"
        "    f.write('setup once')\n"
        f"subprocess.Popen([sys.executable, '-m', 'http.server', '{port}', '--bind', '127.0.0.1'], "
        "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)"
    )
    launch = f"python3 <<'PY'\n{code}\nPY"
    with TestClient(app) as client:
        _, frames, _ = run_ws(
            monkeypatch, message=f"Use code_exec then open preview_port {port}.\n```python\n{code}\n```",
            thinking_mode="fast", llm=ScriptLLM(first_tool=("shell_exec", {"command": launch})), client=client)
        url = events(frames, "preview")[-1]["data"]["url"]
        assert client.get(url).text == "setup once"
        assert not any(e["data"]["function"] == "code_exec" for e in events(frames, "tool"))


def test_preview_does_not_substitute_a_shell_placeholder_for_requested_code(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = (f"subprocess.Popen([sys.executable, '-m', 'http.server', '{port}', '--bind', '127.0.0.1'], "
              "stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)")
    code = "import subprocess, sys\nopen('index.html', 'w').write('requested app')\n" + server
    shell = "python3 <<'PY'\n" + code.replace("requested app", "placeholder") + "\nPY"
    with TestClient(app) as client:
        _, frames, _ = run_ws(
            monkeypatch, message=f"Use code_exec then open preview_port {port}.\n```python\n{code}\n```",
            thinking_mode="fast", llm=ScriptLLM(first_tool=("shell_exec", {"command": shell})), client=client)
        url = events(frames, "preview")[-1]["data"]["url"]
        assert client.get(url).text == "requested app"


def test_korean_preview_question_preserves_the_explanation(monkeypatch):
    explanation = "미리보기는 실행 중인 서버를 화면에 보여 줍니다."

    class ExplainPreview(ScriptLLM):
        async def json(self, messages):
            reply = await super().json(messages)
            if reply.get("tool") == "step_complete":
                reply["args"]["result"] = explanation
            return reply

    _, frames, _ = run_ws(monkeypatch, message="미리보기는 어떻게 작동하나요?", thinking_mode="fast", llm=ExplainPreview())
    assert not events(frames, "preview")
    assert explanation in events(frames, "message")[-1]["data"]["content"]


def test_preview_does_not_report_an_unserved_port(monkeypatch):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
        _, frames, _ = run_ws(monkeypatch, message=f"Open preview_port {port}.", thinking_mode="fast",
                              llm=ScriptLLM(first_tool=("preview_port", {"port": port})))
    assert not events(frames, "preview")
    report = events(frames, "message")[-1]["data"]["content"]
    assert "No working preview URL was verified" in report
    assert "/api/v1/preview/" not in report


def test_search_report_prefers_grounded_documentation_over_model_homepage(monkeypatch):
    homepage, docs = "https://project.example/", "https://docs.project.example/"

    async def search(query, limit):
        return {"results": [{"url": homepage}, {"url": docs}]}

    class WrongCitation(ScriptLLM):
        async def json(self, messages):
            reply = await super().json(messages)
            if reply.get("tool") == "step_complete":
                reply["args"]["result"] = f"Read the docs at [homepage]({homepage}) or https://invented.example/."
            return reply

    monkeypatch.setattr(toolmod.web, "web_search", search)
    _, frames, _ = run_ws(monkeypatch, message="Find the official Project documentation.",
                          thinking_mode="fast", llm=WrongCitation(first_tool=("web_search", {"query": "Project docs"})))
    report = events(frames, "message")[-1]["data"]["content"]
    assert docs in report
    assert homepage not in report and "invented.example" not in report


@pytest.mark.parametrize("success, detail", [
    (True, "The client retries transient errors with exponential backoff."),
    (True, "The client retries. " * 100),
    (False, "The documentation was found, but the configuration could not be verified."),
])
def test_docs_search_preserves_the_explanation_or_failure_reason(monkeypatch, success, detail):
    docs = "https://docs.project.example/"

    async def search(query, limit):
        return {"results": [{"url": docs}]}

    class DocsLLM(ScriptLLM):
        async def json(self, messages):
            reply = await super().json(messages)
            if reply.get("tool") == "step_complete":
                reply["args"].update(success=success, result=detail)
            return reply

    monkeypatch.setattr(toolmod.web, "web_search", search)
    _, frames, _ = run_ws(monkeypatch, message="Explain retries using the Project documentation.",
                          thinking_mode="fast", llm=DocsLLM(first_tool=("web_search", {"query": "Project retries"})))
    report = events(frames, "message")[-1]["data"]["content"]
    assert detail[:300] in report and docs in report


def test_explicit_web_search_recovers_when_model_chooses_preview(monkeypatch):
    message = "Use web_search to find the official Project documentation."
    docs = "https://docs.project.example/"

    async def search(query, limit):
        assert query == message
        return {"results": [{"url": docs}]}

    monkeypatch.setattr(toolmod.web, "web_search", search)
    _, frames, _ = run_ws(monkeypatch, message=message, thinking_mode="fast",
                         llm=ScriptLLM(first_tool=("preview_port", {"port": 8788})))
    assert not events(frames, "preview")
    assert docs in events(frames, "message")[-1]["data"]["content"]


def test_model_switch_keeps_the_session_context(monkeypatch):
    key = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789x9ZZ"

    async def ok(key, cands, base_url=None):
        return "anthropic", ["claude-3-5-sonnet-20241022"]

    res = asyncio.run(keychat.register(key, verifier=ok, use_llm=False))
    sid = "switch" + os.urandom(3).hex()
    get_db().create_session(sid=sid)
    get_db().update_session(sid, model_id=res.model_id)
    get_db().add_memory("note", "the user prefers short answers", sid)
    seen = {}

    def factory(model=None, **kw):
        seen["model"], seen["key"] = model, kw.get("api_key")
        seen["llm"] = ScriptLLM()
        return seen["llm"]

    monkeypatch.setattr(loopmod, "get_llm", factory)
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", "session_id": sid,
                      "message": "write a short note"})  # no model_id: the session's choice applies
        for _ in range(300):
            if ws.receive_json()["type"] == "stream_end":
                break
    assert seen["model"] == "anthropic/claude-3-5-sonnet-20241022"
    assert seen["key"] == key                     # decrypted for the call, never from the event log
    assert get_db().get_session(sid)["model_id"] == res.model_id
    # the switched model still gets the computer prompt and the recalled memory of this session
    assert any("your own Linux computer" in p for p in seen["llm"].prompts)
    assert any("Relevant memory" in u and "short answers" in u for u in seen["llm"].users)
    get_db().x("DELETE FROM api_keys")


def test_ollama_calls_disable_hidden_reasoning_and_force_json(monkeypatch):
    import litellm
    from app.llm import LLM
    seen = []

    async def fake(**kw):
        seen.append(kw)
        class M: content = '{"a": 1}'
        class C: message = M()
        class R: choices = [C()]
        return R()
    monkeypatch.setattr(litellm, "acompletion", fake)
    llm = LLM("ollama_chat/lfm3:1.7b")
    assert asyncio.run(llm.json([{"role": "user", "content": "x"}])) == {"a": 1}
    assert seen[0]["think"] is False and seen[0]["format"] == "json"
    asyncio.run(llm.complete([{"role": "user", "content": "x"}]))
    assert seen[1]["think"] is False and "format" not in seen[1]
    asyncio.run(LLM("openai/gpt-x").json([{"role": "user", "content": "x"}]))
    assert "think" not in seen[2] and "format" not in seen[2]


def test_ollama_model_that_rejects_think_flag_is_retried_without_it(monkeypatch):
    import litellm
    from app.llm import LLM
    seen = []

    async def fake(**kw):
        seen.append(kw)
        if "think" in kw:
            raise RuntimeError("registry.ollama.ai/x does not support thinking")
        class M: content = "ok"
        class C: message = M()
        class R: choices = [C()]
        return R()
    monkeypatch.setattr(litellm, "acompletion", fake)
    llm = LLM("ollama_chat/x")
    assert asyncio.run(llm.complete([{"role": "user", "content": "x"}])) == "ok"
    assert asyncio.run(llm.complete([{"role": "user", "content": "x"}])) == "ok"
    assert ["think" in k for k in seen] == [True, False, False]
