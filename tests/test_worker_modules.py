"""Worker-side modules: the HTTP worker client (http_worker), the remote task runner (agent_runner) and the
VPS worker's own FastAPI app (vps_server). No network: an httpx MockTransport, a scripted model and
TestClient stand in for the wire, the LLM and the host.
"""
import asyncio
import json
import os
import sys
import tempfile
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.workers import agent_runner as ar
from app.workers import http_worker as hw
from app.workers import vps_server as vs
from app.workers.errors import WorkerConfigError, WorkerError, WorkerTimeout


def run(coro):
    return asyncio.run(coro)


def node(**kw):
    base = dict(id="n1", kind="http", endpoint="https://worker.example/base", token="tok-1", options={})
    base.update(kw)
    return SimpleNamespace(**base)


@pytest.fixture
def routes(monkeypatch):
    table = {}

    def handler(req):
        fn = table.get(f"{req.method} {req.url.path}")
        if fn is None:
            return httpx.Response(404, text="no route")
        return fn(req) if callable(fn) else fn

    monkeypatch.setattr(hw, "_transport", httpx.MockTransport(handler))
    return table


# ================================================================ http_worker.health
def test_health_ok(routes):
    routes["GET /base/health"] = httpx.Response(200, json={"ok": True, "name": "vps-seoul", "inflight": 2})
    assert run(hw.health(node())) == {"ok": True, "name": "vps-seoul", "inflight": 2}


def test_health_needs_an_endpoint():
    with pytest.raises(WorkerConfigError):
        run(hw.health(node(endpoint="")))


def test_health_reports_http_and_json_problems(routes):
    routes["GET /base/health"] = httpx.Response(503, text="maintenance")
    with pytest.raises(WorkerError, match="health: HTTP 503"):
        run(hw.health(node()))

    routes["GET /base/health"] = httpx.Response(200, content=b"<html>nope</html>")
    with pytest.raises(WorkerError, match="not JSON"):
        run(hw.health(node()))

    routes["GET /base/health"] = httpx.Response(200, json=["not", "a", "dict"])
    with pytest.raises(WorkerError, match="unexpected body"):
        run(hw.health(node()))

    routes["GET /base/health"] = httpx.Response(200, json={"ok": False, "error": "disk full"})
    with pytest.raises(WorkerError, match="not ok"):
        run(hw.health(node()))


def test_health_that_cannot_be_reached(routes):
    def boom(req):
        raise httpx.ConnectError("refused", request=req)

    routes["GET /base/health"] = boom
    with pytest.raises(WorkerError, match="health: ConnectError"):
        run(hw.health(node()))


# ================================================================ http_worker.submit / collect
def test_submit_returns_immediately_when_the_worker_finished(routes):
    routes["POST /base/run"] = httpx.Response(200, json={"status": "completed", "result": "42", "elapsed_ms": 12})
    out = run(hw.submit(node(), {"job_id": "j1"}))
    assert out == {"status": "completed", "job_id": "j1", "result": "42", "elapsed_ms": 12}


def test_submit_can_return_accepted_without_waiting(routes):
    routes["POST /base/run"] = httpx.Response(202, json={"status": "accepted", "job_id": "j1"})
    assert run(hw.submit(node(), {"job_id": "j1"}, wait=False)) == {"status": "accepted", "job_id": "j1", "worker": "n1"}


def test_submit_polls_through_404_and_running_to_completion(routes):
    polls = []

    def job(req):
        polls.append(1)
        if len(polls) == 1:
            return httpx.Response(404, text="not yet")
        if len(polls) == 2:
            return httpx.Response(200, json={"status": "running"})
        return httpx.Response(200, json={"status": "completed", "result": "done"})

    routes["POST /base/run"] = httpx.Response(202, json={"status": "accepted"})
    routes["GET /base/jobs/j2"] = job
    out = run(hw.submit(node(options={"poll_interval": 0.01}), {"job_id": "j2"}, timeout=5))
    assert out["status"] == "completed" and out["result"] == "done" and len(polls) == 3


def test_submit_reports_bad_statuses_and_bodies(routes):
    routes["POST /base/run"] = httpx.Response(500, text="boom")
    with pytest.raises(WorkerError, match="dispatch: HTTP 500"):
        run(hw.submit(node(), {"job_id": "j"}))

    routes["POST /base/run"] = httpx.Response(202, content=b"<html>")
    with pytest.raises(WorkerError, match="dispatch: response is not JSON"):
        run(hw.submit(node(), {"job_id": "j"}))

    routes["POST /base/run"] = httpx.Response(202, json=["nope"])
    with pytest.raises(WorkerError, match="dispatch: unexpected body"):
        run(hw.submit(node(), {"job_id": "j"}))

    routes["POST /base/run"] = httpx.Response(200, json={"status": "frobnicating"})
    with pytest.raises(WorkerTimeout):   # not a terminal status: the client waits for a poll that never comes
        run(hw.submit(node(options={"poll_interval": 0.01}), {"job_id": "j"}, timeout=0.05))


def test_submit_poll_errors(routes):
    routes["POST /base/run"] = httpx.Response(202, json={"status": "accepted"})
    routes["GET /base/jobs/j"] = httpx.Response(500, text="db down")
    with pytest.raises(WorkerError, match="poll: HTTP 500"):
        run(hw.submit(node(options={"poll_interval": 0.01}), {"job_id": "j"}, timeout=5))

    routes["GET /base/jobs/j"] = httpx.Response(200, content=b"not json")
    with pytest.raises(WorkerError, match="poll: response is not JSON"):
        run(hw.submit(node(options={"poll_interval": 0.01}), {"job_id": "j"}, timeout=5))


def test_submit_times_out_when_the_job_never_finishes(routes):
    routes["POST /base/run"] = httpx.Response(202, json={"status": "accepted"})
    routes["GET /base/jobs/j"] = httpx.Response(200, json={"status": "running"})
    with pytest.raises(WorkerTimeout):
        run(hw.submit(node(options={"poll_interval": 0.01}), {"job_id": "j"}, timeout=0.05))


def test_submit_network_error_becomes_a_worker_error(routes):
    def boom(req):
        raise httpx.ReadTimeout("slow", request=req)

    routes["POST /base/run"] = boom
    with pytest.raises(WorkerError, match="ReadTimeout"):
        run(hw.submit(node(), {"job_id": "j"}))


def test_submit_requires_an_endpoint():
    with pytest.raises(WorkerConfigError):
        run(hw.submit(node(endpoint=""), {"job_id": "j"}))


def test_submit_failed_status_carries_the_error(routes):
    routes["POST /base/run"] = httpx.Response(200, json={"status": "failed", "error": "no python"})
    out = run(hw.submit(node(), {"job_id": "j"}))
    assert out["status"] == "failed" and out["error"] == "no python"


def test_collect_fetches_an_accepted_job(routes):
    routes["GET /base/jobs/j3"] = httpx.Response(200, json={"status": "completed", "result": "ok"})
    assert run(hw.collect(node(), "j3"))["result"] == "ok"
    routes["GET /base/jobs/j3"] = httpx.Response(410, text="gone")
    with pytest.raises(WorkerError, match="collect: HTTP 410"):
        run(hw.collect(node(), "j3"))
    with pytest.raises(WorkerError, match="unknown status"):
        hw._normalize({"status": "frobnicating"}, "j3")        # a status this client does not understand
    assert hw._normalize({"status": "timeout", "error": "took too long"}, "j3")["status"] == "failed"


# ================================================================ agent_runner
class ScriptedLLM:
    def __init__(self, replies):
        self.replies, self.i, self.seen = list(replies), 0, []

    async def json(self, messages):
        self.seen.append(messages)
        r = self.replies[min(self.i, len(self.replies) - 1)]
        self.i += 1
        if isinstance(r, Exception):
            raise r
        return r


@pytest.fixture
def llm(monkeypatch):
    made = {}

    def install(replies):
        made["llm"] = ScriptedLLM(replies)
        monkeypatch.setattr(ar, "get_llm", lambda *a, **k: made["llm"])
        return made["llm"]

    monkeypatch.delenv("MC_WORKER_LLM_MODEL", raising=False)
    return install


def test_agent_task_runs_tools_and_completes(llm):
    model = llm([{"tool": "shell_exec", "args": {"command": "echo hi"}},
                 {"tool": "step_complete", "args": {"success": True, "result": "printed hi"}}])
    out = run(ar.run_agent_task("say hi"))
    assert out["status"] == "completed" and out["result"] == "printed hi" and out["turns"] == 2
    assert out["steps"] == [{"tool": "shell_exec", "ok": True}]
    assert "Tool result:" in model.seen[1][-1]["content"]


def test_agent_task_reports_a_failed_step_as_failed(llm):
    llm([{"tool": "step_complete", "args": {"success": False, "result": "could not reach the site"}}])
    out = run(ar.run_agent_task("do something impossible"))
    assert out["status"] == "failed" and out["error"] == "could not reach the site"


def test_agent_task_survives_a_failing_tool_and_unknown_tools(llm):
    model = llm([{"tool": "file_read", "args": {"path": "../escape"}},
                 {"tool": "no_such_tool", "args": {}},
                 {"tool": "step_complete", "args": {"success": True, "result": "gave up gracefully"}}])
    out = run(ar.run_agent_task("try things"))
    assert out["status"] == "completed"
    assert out["steps"][0]["ok"] is False and "escapes" in out["steps"][0]["error"]
    assert any("Unknown tool 'no_such_tool'" in m["content"] for m in model.seen[2])


def test_agent_task_stops_at_the_turn_limit(llm):
    llm([{"tool": "shell_exec", "args": {"command": "true"}}])
    out = run(ar.run_agent_task("loop forever", max_turns=2))
    assert out["status"] == "failed" and out["error"] == "turn limit reached" and len(out["steps"]) == 2


def test_agent_task_times_out_and_reports_exceptions(llm):
    llm([{"tool": "shell_exec", "args": {"command": "true"}}])
    out = run(ar.run_agent_task("x", timeout_seconds=-1))
    assert out["status"] == "failed" and out["error"] == "worker task timeout"

    llm([ValueError("model exploded")])
    out = run(ar.run_agent_task("x"))
    assert out["status"] == "failed" and "ValueError" in out["error"]


def test_agent_task_accepts_non_dict_args(llm):
    llm([{"tool": "shell_exec", "args": ["not", "a", "dict"]},
         {"tool": "step_complete", "args": {"success": True, "result": "ok"}}])
    assert run(ar.run_agent_task("x"))["status"] == "completed"


def test_llm_from_env_and_a_pinned_model(llm, monkeypatch):
    monkeypatch.setenv("MC_WORKER_LLM_API_KEY", "sk-test")
    monkeypatch.setenv("MC_WORKER_LLM_API_BASE", "https://llm.example/v1")
    assert ar.llm_from_env() == (settings.default_model, {"api_key": "sk-test", "api_base": "https://llm.example/v1"})
    monkeypatch.setenv("MC_WORKER_LLM_MODEL", "openai/gpt-5")
    assert ar.llm_from_env()[0] == "openai/gpt-5"


def test_shell_tasks(llm, tmp_path):
    ok = ar.run_shell_task("echo hello")
    assert ok["status"] == "completed" and ok["result"] == "hello" and ok["exit_code"] == 0
    win = os.name == "nt"                                        # Windows shell jobs run under PowerShell
    bad = ar.run_shell_task("[Console]::Error.WriteLine('oops'); exit 3" if win else "echo oops >&2; exit 3")
    assert bad["status"] == "failed" and bad["exit_code"] == 3 and "oops" in bad["error"]
    slow = ar.run_shell_task("Start-Sleep 5" if win else "sleep 5", timeout_seconds=1)
    assert slow["status"] == "failed" and slow["error"] == "shell task timeout"
    boom = ar.run_shell_task("echo x", cwd=str(tmp_path / "missing"))
    assert boom["status"] == "failed" and ("FileNotFoundError" in boom["error"] or "NotADirectoryError" in boom["error"])


def test_shell_task_hides_worker_credentials(llm, monkeypatch):
    monkeypatch.setenv("MC_WORKER_LLM_API_KEY", "k-should-not-leak")
    monkeypatch.setenv("WORKER_CALLBACK_SECRET", "s-should-not-leak")
    monkeypatch.setenv("MC_VISIBLE", "visible")
    out = ar.run_shell_task('python -c "import os; print(sorted(k for k in os.environ if k.startswith((\'MC_\', \'WORKER_\'))))"')
    assert out["status"] == "completed", out
    assert "MC_VISIBLE" in out["result"]
    assert "MC_WORKER_LLM_API_KEY" not in out["result"] and "WORKER_CALLBACK_SECRET" not in out["result"]


def test_shell_task_powershell_exit_status(llm):
    import shutil
    if not shutil.which("pwsh"):
        pytest.skip("pwsh not installed")
    gone = ar.run_shell_task("Get-Item ./no-such-file-xyz", shell="pwsh")       # cmdlet error: only `$?` is set
    assert gone["status"] == "failed" and gone["exit_code"] == 1
    native = ar.run_shell_task('python -c "import sys; sys.exit(3)"', shell="pwsh")
    assert native["status"] == "failed" and native["exit_code"] == 3
    ok = ar.run_shell_task("echo a; echo b", shell="pwsh")
    assert ok["status"] == "completed" and ok["result"].split() == ["a", "b"]


def test_shell_task_shell_selection(llm, tmp_path, monkeypatch):
    import shutil
    monkeypatch.setattr(ar.os, "name", "posix")
    monkeypatch.setattr(shutil, "which", lambda n: "/bin/" + n)
    assert ar._shell_argv("echo a") is None                      # posix default: sh -c
    assert ar._shell_argv("echo a", "cmd") is None
    assert ar._shell_argv("echo a", "bash")[1:] == ["-c", "echo a"]
    monkeypatch.setattr(shutil, "which", lambda n: None)
    assert ar._shell_argv("echo a", "pwsh") is None and ar._shell_argv("echo a", "bash") is None
    # Windows default is PowerShell so `a; b` runs both commands (cmd.exe echoes the `;` as text)
    monkeypatch.setattr(ar.os, "name", "nt")
    monkeypatch.setattr(shutil, "which", lambda n: "C:/pwsh.exe" if n == "pwsh" else None)
    argv = ar._shell_argv("echo a; python -V")
    assert argv[0] == "C:/pwsh.exe" and argv[-2] == "-Command"
    assert argv[-1].startswith("echo a; python -V") and "exit $LASTEXITCODE" in argv[-1] and "-not $?" in argv[-1]
    monkeypatch.setattr(shutil, "which", lambda n: "C:/powershell.exe" if n == "powershell" else None)
    assert ar._shell_argv("echo a")[0] == "C:/powershell.exe"
    monkeypatch.setattr(shutil, "which", lambda n: None)
    assert ar._shell_argv("echo a") is None                      # no PowerShell at all: cmd.exe


def test_shell_job_workdir_repo_and_shell_field(llm, tmp_path, monkeypatch):
    monkeypatch.setenv("MC_WORKER_REPO", str(tmp_path))
    (tmp_path / "marker.txt").write_text("in-repo\n")
    out = run(ar.run_payload({"mode": "shell", "command": "cat marker.txt; echo two", "workdir": "repo",
                              "shell": "bash"}))
    assert out["status"] == "completed" and out["result"].split() == ["in-repo", "two"], out
    assert (tmp_path / "marker.txt").exists()                    # the checkout is never removed


def test_shell_task_cleans_its_own_scratch_dir(llm, tmp_path):
    tmp = tempfile.gettempdir()
    before = {d for d in os.listdir(tmp) if d.startswith("mc-worker-")}
    ar.run_shell_task("echo hi")
    ar.run_shell_task("exit 2")
    after = {d for d in os.listdir(tmp) if d.startswith("mc-worker-")}
    assert after == before, "a shell task left its scratch dir behind"
    keep = tmp_path / "keep"
    keep.mkdir()
    ar.run_shell_task("echo x > out.txt", cwd=str(keep))
    assert (keep / "out.txt").exists(), "a caller-supplied cwd must not be deleted"


def test_run_payload_dispatches_by_mode(llm):
    llm([{"tool": "step_complete", "args": {"success": True, "result": "agent done"}}])
    assert run(ar.run_payload({"mode": "shell", "command": "echo hi"}))["result"] == "hi"
    assert run(ar.run_payload({"mode": "agent", "task": "x"}))["status"] == "completed"
    unknown = run(ar.run_payload({"mode": "telepathy", "task": "x"}))
    assert unknown["status"] == "failed" and "unknown mode" in unknown["error"]


# ================================================================ vps_server (the worker's own app)
@pytest.fixture
def worker(monkeypatch):
    monkeypatch.setattr(vs, "_inflight", 0)
    vs.JOBS.clear()
    monkeypatch.setenv("WORKER_TOKEN", "tok-abc")
    with TestClient(vs.app) as client:   # one portal, so the background job task actually runs
        yield SimpleNamespace(client=client, jobs=vs.JOBS)
    vs.JOBS.clear()


def test_worker_health_is_open(worker, monkeypatch):
    monkeypatch.setenv("WORKER_NAME", "vps-seoul")
    body = worker.client.get("/health").json()
    assert body["ok"] is True and body["name"] == "vps-seoul" and "max_concurrent" in body


def test_worker_refuses_everything_without_a_configured_token(monkeypatch):
    monkeypatch.delenv("WORKER_TOKEN", raising=False)
    c = TestClient(vs.app)
    assert c.post("/run", json={"job_id": "j"}).status_code == 503
    assert c.get("/jobs/j").status_code == 503


def test_worker_auth_rejects_bad_tokens(worker):
    c = worker.client
    assert c.post("/run", json={"job_id": "j"}).status_code == 401
    assert c.post("/run", json={"job_id": "j"}, headers={"authorization": "Bearer wrong"}).status_code == 401
    assert c.get("/jobs/j", headers={"authorization": "Basic tok-abc"}).status_code == 401


def test_worker_validates_the_payload(worker):
    h = {"authorization": "Bearer tok-abc"}
    assert worker.client.post("/run", content=b"not json", headers=h).status_code == 400
    assert worker.client.post("/run", json={"task": "no job id"}, headers=h).status_code == 400
    assert worker.client.post("/run", json={"job_id": "x" * 200}, headers=h).status_code == 400


def test_worker_at_capacity_answers_429(worker, monkeypatch):
    monkeypatch.setattr(vs, "_MAX_CONCURRENT", 0)
    r = worker.client.post("/run", json={"job_id": "j"}, headers={"authorization": "Bearer tok-abc"})
    assert r.status_code == 429


def test_worker_runs_a_shell_job_and_reports_it(worker):
    h = {"authorization": "Bearer tok-abc"}
    r = worker.client.post("/run", json={"job_id": "shell-1", "mode": "shell", "command": "echo worker-ok"},
                           headers=h)
    assert r.status_code == 202 and r.json() == {"job_id": "shell-1", "status": "accepted"}
    for _ in range(100):
        job = worker.client.get("/jobs/shell-1", headers=h).json()
        if job["status"] != "running":
            break
        asyncio.run(asyncio.sleep(0.05))
    assert job["status"] == "completed" and job["result"] == "worker-ok" and job["elapsed_ms"] is not None
    again = worker.client.post("/run", json={"job_id": "shell-1", "mode": "shell", "command": "echo twice"},
                               headers=h)
    assert again.status_code == 200 and again.json()["job_id"] == "shell-1"   # idempotent replay


def test_worker_reports_failed_jobs_and_unknown_ids(worker):
    h = {"authorization": "Bearer tok-abc"}
    worker.client.post("/run", json={"job_id": "bad-1", "mode": "telepathy"}, headers=h)
    for _ in range(100):
        job = worker.client.get("/jobs/bad-1", headers=h).json()
        if job["status"] != "running":
            break
        asyncio.run(asyncio.sleep(0.05))
    assert job["status"] == "failed" and "unknown mode" in job["error"]
    assert worker.client.get("/jobs/nope", headers=h).status_code == 404


def test_worker_describe_never_shows_the_token(worker):
    d = vs.describe()
    assert d["token"] and "tok-abc" not in d["token"] and d["max_concurrent"] >= 1
