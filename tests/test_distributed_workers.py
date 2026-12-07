"""Distributed workers: transports, selection, failover, fallback, callbacks, masking, REST, WS.

Everything here runs without network: GitHub and HTTP worker traffic goes through httpx.MockTransport,
ssh through an injected runner, and the VPS server through the ASGI transport in one event loop.
"""
import asyncio
import io
import json
import os
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.db import get_db
from app.workers import distributed as dw, github, http_worker, ssh_worker, store, security
from app.workers import entrypoint, vps_server, agent_runner
from app.workers.errors import WorkerConfigError, WorkerError, WorkerTimeout

TOKEN = "tok_" + "A1b2C3d4E5f6G7h8"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    dw.reset()
    security.forget_secrets()
    monkeypatch.setattr(settings, "worker_mode", "auto")
    monkeypatch.setattr(settings, "worker_pool", "")
    monkeypatch.setattr(settings, "vps_workers", "")
    monkeypatch.setattr(settings, "github_repo", "")
    monkeypatch.setattr(settings, "github_token", "")
    monkeypatch.setattr(settings, "worker_callback_base", "")
    monkeypatch.setattr(settings, "public_base_url", "")
    monkeypatch.setattr(settings, "worker_callback_secret", "")
    monkeypatch.setattr(settings, "worker_poll_interval", 0.001)
    monkeypatch.setattr(settings, "worker_health_timeout", 2.0)
    monkeypatch.setattr(settings, "worker_max_failures", 3)
    monkeypatch.setattr(settings, "worker_circuit_seconds", 60.0)
    monkeypatch.setattr(settings, "worker_max_attempts", 3)
    monkeypatch.setattr(settings, "worker_dispatch_timeout", 2.0)
    monkeypatch.setattr(settings, "worker_max_turns", 4)
    yield
    dw.reset()
    security.forget_secrets()


def http_node(nid="vps1", url="https://vps1.example", **kw):
    cfg = {"id": nid, "kind": "http", "endpoint": url, "token": TOKEN, "max_concurrency": 2,
           "options": {"poll_interval": 0.001}}
    cfg.update(kw)
    return dw.WorkerNode.from_config(cfg)


def events_sink():
    seen = []

    async def emit(ev):
        seen.append(ev)
    return seen, emit


# ================================================================ masking / redaction
def test_mask_and_redact_never_leak_a_token():
    assert security.mask_secret("ghp_" + "a" * 30).startswith("ghp_***")
    assert TOKEN not in security.mask_secret(TOKEN)
    assert security.mask_secret("short") == security.MASK
    security.register_secret(TOKEN)  # what build_pool() does for every configured node
    obj = {"token": TOKEN, "nested": {"api_key": "sk-" + "b" * 30}, "list": [TOKEN],
           "error": f"auth failed for Bearer {TOKEN}"}
    out = json.dumps(security.redact(obj))
    assert TOKEN not in out and "b" * 30 not in out
    assert "***" in out
    # the prefix stays on purpose (it says what kind of credential it was, not its value)
    assert "c" * 24 not in json.dumps(security.redact({"x": "ghp_" + "c" * 24}))


def test_build_payload_carries_no_credentials(monkeypatch):
    monkeypatch.setattr(settings, "github_token", "ghp_" + "z" * 30)
    monkeypatch.setattr(settings, "worker_callback_secret", "cb-secret-value")
    p = dw.build_payload("summarise x", session_id="s1", subagent_id="1.1", model="mock")
    blob = json.dumps(p)
    assert "ghp_" not in blob and "cb-secret-value" not in blob and TOKEN not in blob
    assert p["job_id"] and p["session_id"] == "s1" and p["mode"] == "agent"


# ================================================================ pool parsing / policy
def test_parse_pool_accepts_json_object_list_and_urls():
    nodes, errs = dw.parse_pool(json.dumps([
        {"id": "a", "url": "https://a.example", "token": TOKEN},
        {"name": "b", "type": "vps", "url": "http://127.0.0.1:8088"},
        {"id": "gh", "kind": "github_actions", "endpoint": "o/r"},
        {"id": "sh", "kind": "ssh", "host": "203.0.113.5", "user": "worker", "port": 2222},
    ]))
    assert [n.id for n in nodes] == ["a", "b", "gh", "sh"] and not errs
    assert [n.kind for n in nodes] == ["http", "http", "github", "ssh"]
    assert nodes[3].options["port"] == 2222 and nodes[3].options["user"] == "worker"
    n2, _ = dw.parse_pool(json.dumps({"nodes": [{"id": "only", "url": "https://x.example"}]}))
    assert n2[0].id == "only"
    n3, _ = dw.parse_pool("https://x.example, https://y.example/")
    assert [n.endpoint for n in n3] == ["https://x.example", "https://y.example"]
    assert n3[0].id == "http-1"


def test_parse_pool_rejects_bad_config_and_duplicates():
    nodes, errs = dw.parse_pool(json.dumps([
        {"id": "badkind", "kind": "pigeon"},
        {"id": "plain", "url": "http://public.example.com"},
        {"id": "dup", "url": "https://d.example"},
        {"id": "dup", "url": "https://e.example"},
    ]))
    assert [n.id for n in nodes] == ["dup"]
    assert len(errs) == 3 and any("https" in e for e in errs)
    assert dw.parse_pool("{not json")[1]
    assert dw.parse_pool("") == ([], [])


def test_endpoint_policy():
    assert security.endpoint_allowed("https://vps.example")
    assert not security.endpoint_allowed("http://vps.example")
    assert security.endpoint_allowed("http://vps.example", allow_insecure=True)
    assert security.endpoint_allowed("http://127.0.0.1:8088")
    assert not security.endpoint_allowed("ftp://vps.example")


def test_pool_from_env_and_github_auto_node(monkeypatch):
    monkeypatch.setattr(settings, "worker_pool", json.dumps([{"id": "v1", "url": "https://v1.example"}]))
    monkeypatch.setattr(settings, "github_repo", "o/r")
    monkeypatch.setattr(settings, "github_token", "ghp_" + "q" * 30)
    pool = dw.build_pool(include_db=False)
    assert {n.id for n in pool.nodes} == {"v1", "github-actions"}
    assert next(n for n in pool.nodes if n.kind == "github").endpoint == "o/r"


# ================================================================ selection / health
def test_candidates_least_busy_round_robin_and_circuit():
    a, b, c = http_node("a"), http_node("b"), http_node("c")
    a.inflight, b.inflight, c.inflight = 2, 0, 1
    pool = dw.WorkerPool([a, b, c])
    assert [n.id for n in pool.candidates("least_busy")][:2] == ["b", "c"]
    rr1 = [n.id for n in pool.candidates("round_robin")]
    rr2 = [n.id for n in pool.candidates("round_robin")]
    assert rr1 != rr2 and sorted(rr1) == ["a", "b", "c"]
    c.circuit_open_until = time.time() + 60
    assert "c" not in [n.id for n in pool.candidates("least_busy")]
    assert [n.id for n in pool.candidates("least_busy", prefer=["c", "b"])][0] == "b"
    c.healthy = False
    assert "c" not in [n.id for n in pool.candidates("least_busy")]


def test_health_check_marks_nodes_and_masks_errors(monkeypatch):
    good, bad = http_node("good"), http_node("bad")

    async def fake_health(node, timeout=None):
        if node.id == "bad":
            raise WorkerError(f"HTTP 401 for token {TOKEN}")
        return {"ok": True, "inflight": 1}
    monkeypatch.setattr(http_worker, "health", fake_health)
    status = run(dw.WorkerPool([good, bad]).health_check(force=True))
    by = {n["id"]: n for n in status["nodes"]}
    assert by["good"]["healthy"] is True and by["good"]["inflight"] == 1
    assert by["bad"]["healthy"] is False and TOKEN not in json.dumps(status)


# ================================================================ HTTP dispatch
def _http_handler(seen, auths, final="remote says hi", post_status=202):
    def handler(req: httpx.Request):
        if req.method == "POST" and req.url.path == "/run":
            body = json.loads(req.content)
            seen.append(body)
            auths.append(req.headers.get("authorization", ""))
            if post_status == 202:
                return httpx.Response(202, json={"job_id": body["job_id"], "status": "accepted"})
            return httpx.Response(200, json={"job_id": body["job_id"], "status": "completed", "result": final})
        if req.method == "GET" and req.url.path.startswith("/jobs/"):
            return httpx.Response(200, json={"job_id": req.url.path.rsplit("/", 1)[1], "status": "completed",
                                             "result": final, "elapsed_ms": 3})
        return httpx.Response(404)
    return handler


def test_http_dispatch_completes_and_keeps_token_out_of_payload(monkeypatch):
    seen, auths = [], []
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(_http_handler(seen, auths)))
    node = http_node()
    events, emit = events_sink()
    payload = dw.build_payload("collect prices", session_id="s-http")
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch("collect prices", payload=payload,
                                                            session_id="s-http", emit=emit))
    assert res.ok and res.status == "completed" and res.worker_id == "vps1" and res.result == "remote says hi"
    assert seen[0]["task"] == "collect prices" and seen[0]["job_id"] == payload["job_id"]
    assert "token" not in json.dumps(seen[0]) and TOKEN not in json.dumps(seen[0])
    assert auths[0] == f"Bearer {TOKEN}"
    job = store.get_job(payload["job_id"])
    assert job["status"] == "completed" and job["worker_id"] == "vps1" and job["kind"] == "http"
    assert node.inflight == 0 and node.total_jobs == 1
    assert TOKEN not in json.dumps(events)
    assert [e["status"] for e in events][0] == "dispatching" and events[-1]["status"] == "completed"


def test_concurrent_dispatch_spreads_across_workers(monkeypatch):
    hits = {"a": 0, "b": 0}

    async def handler(req):
        await asyncio.sleep(0.01)  # a real worker answers over the network; make the coroutines interleave
        host = req.url.host
        body = json.loads(req.content)
        hits[host.split(".")[0]] += 1
        return httpx.Response(200, json={"job_id": body["job_id"], "status": "completed", "result": host})
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    pool = dw.WorkerPool([http_node("a", "https://a.example"), http_node("b", "https://b.example")])
    disp = dw.Dispatcher(pool)

    async def go():
        return await asyncio.gather(*(disp.dispatch(f"task {i}", session_id="s-par",
                                                    payload=dw.build_payload(f"task {i}", session_id="s-par"))
                                      for i in range(6)))
    results = run(go())
    assert all(r.status == "completed" for r in results)
    assert hits["a"] and hits["b"], hits
    assert all(n.inflight == 0 for n in pool.nodes)


def test_dispatch_fails_over_to_next_worker(monkeypatch):
    def handler(req):
        if req.url.host.startswith("dead"):
            raise httpx.ConnectError("no route", request=req)
        body = json.loads(req.content)
        return httpx.Response(200, json={"job_id": body["job_id"], "status": "completed", "result": "ok-b"})
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    dead, alive = http_node("a-dead", "https://dead.example"), http_node("b-alive", "https://alive.example")
    res = run(dw.Dispatcher(dw.WorkerPool([dead, alive])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-fo")))
    assert res.status == "completed" and res.worker_id == "b-alive"
    assert [a["worker_id"] for a in res.attempts] == ["a-dead", "b-alive"]
    assert res.attempts[0]["ok"] is False and "ConnectError" in res.attempts[0]["error"]
    assert dead.consecutive_failures == 1


def test_all_workers_fail_falls_back_to_local(monkeypatch):
    def handler(req):
        return httpx.Response(500, text="upstream boom")
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    calls = []

    async def local(payload):
        calls.append(payload)
        return {"success": True, "result": "local result"}
    res = run(dw.Dispatcher(dw.WorkerPool([http_node("a")])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-lf"), local_executor=local))
    assert res.ok and res.fallback and res.worker_id == "local" and res.result == "local result"
    assert res.attempts and res.attempts[0]["status"] == "failed"
    assert calls and calls[0]["job_id"] == res.job_id
    job = store.get_job(res.job_id)
    assert job["status"] == "completed" and job["worker_id"] == "local"


def test_no_local_executor_reports_failure(monkeypatch):
    monkeypatch.setattr(http_worker, "_transport",
                        httpx.MockTransport(lambda req: httpx.Response(503, text="down")))
    res = run(dw.Dispatcher(dw.WorkerPool([http_node("a")])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-nf")))
    assert not res.ok and res.status == "failed" and "all workers failed" in res.error
    assert store.get_job(res.job_id)["status"] == "failed"


def test_dispatch_timeout_fails_over(monkeypatch):
    async def slow(req):
        if req.method == "POST":
            return httpx.Response(202, json={"job_id": "x", "status": "accepted"})
        await asyncio.sleep(0.3)
        return httpx.Response(200, json={"job_id": "x", "status": "completed"})
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(slow))
    node = http_node("slow")
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-to"), timeout=0.05,
        local_executor=None))
    assert not res.ok and res.status == "failed"
    assert "timeout" in res.error.lower() or "timed out" in res.error.lower()
    assert node.consecutive_failures == 1


def test_circuit_breaker_opens_and_skips_node(monkeypatch):
    monkeypatch.setattr(http_worker, "_transport",
                        httpx.MockTransport(lambda req: httpx.Response(500, text="nope")))
    node = http_node("only")
    disp = dw.Dispatcher(dw.WorkerPool([node]))
    for i in range(3):
        run(disp.dispatch("x", payload=dw.build_payload(f"x{i}", session_id="s-cb")))
    assert node.consecutive_failures == 3 and node.circuit_open()
    seen, emit = events_sink()
    res = run(disp.dispatch("y", payload=dw.build_payload("y", session_id="s-cb"), emit=emit))
    assert res.status == "failed" and "no available worker" in res.error
    assert any(e["status"] == "fallback" for e in seen)


def test_dry_run_makes_no_remote_call(monkeypatch):
    monkeypatch.setattr(settings, "worker_mode", "dry_run")
    called = []

    def handler(req):
        called.append(req.url)
        return httpx.Response(500)
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    events, emit = events_sink()

    async def local(payload):
        return {"success": True, "result": "local"}
    res = run(dw.Dispatcher(dw.WorkerPool([http_node()])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-dry"), local_executor=local, emit=emit))
    assert res.fallback and res.result == "local" and not called
    assert events[0]["status"] == "dry_run" and events[0]["candidates"] == ["vps1"]


def test_mode_off_never_touches_the_pool(monkeypatch):
    monkeypatch.setattr(settings, "worker_mode", "off")
    monkeypatch.setattr(settings, "worker_pool", json.dumps([{"id": "v1", "url": "https://v1.example"}]))
    dw.reset()
    assert not dw.dispatch_enabled()
    hits = []
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(lambda r: hits.append(r) or httpx.Response(200)))

    async def local(payload):
        return {"success": True, "result": "local"}
    res = run(dw.get_dispatcher().dispatch("x", payload=dw.build_payload("x"), local_executor=local))
    assert res.fallback and res.result == "local" and not hits


# ================================================================ GitHub Actions
def _gh_zip(job_id="jobgh1", result="gha done", status="completed", error=""):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("result.json", json.dumps({"job_id": job_id, "status": status, "result": result,
                                              "error": error, "elapsed_ms": 12}))
    return buf.getvalue()


def _gh_handler(job_id, *, run_title=None, conclusion="success", dispatches=None, run_visible=True,
                artifacts=True, zip_bytes=None):
    zip_bytes = zip_bytes if zip_bytes is not None else _gh_zip(job_id)

    def handler(req: httpx.Request):
        p, m = req.url.path, req.method
        if m == "POST" and p.endswith("/dispatches"):
            if dispatches is not None:
                dispatches.append(json.loads(req.content))
            return httpx.Response(204)
        if m == "GET" and p.endswith("/runs"):
            runs = [{"id": 42, "display_title": run_title if run_title is not None else f"worker-{job_id}"}] \
                if run_visible else []
            return httpx.Response(200, json={"workflow_runs": runs})
        if m == "GET" and p.endswith("/actions/runs/42"):
            return httpx.Response(200, json={"id": 42, "status": "completed", "conclusion": conclusion})
        if m == "GET" and p.endswith("/actions/runs/42/artifacts"):
            arts = [{"id": 7, "name": f"worker-result-{job_id}",
                     "archive_download_url": "https://api.github.com/repos/o/r/actions/artifacts/7/zip"}] if artifacts else []
            return httpx.Response(200, json={"artifacts": arts})
        if m == "GET" and p.endswith("/artifacts/7/zip"):
            return httpx.Response(200, content=zip_bytes)
        return httpx.Response(404, text="unexpected " + m + " " + p)
    return handler


def gh_node():
    return dw.WorkerNode.from_config({"id": "gha", "kind": "github", "endpoint": "o/r",
                                      "token": "ghp_" + "k" * 30,
                                      "options": {"workflow": "worker-dispatch.yml", "ref": "main",
                                                  "poll_interval": 0.001}})


def test_github_dispatch_follows_run_and_reads_artifact(monkeypatch):
    job_id = "jobgh" + str(int(time.time() * 1000))
    dispatches = []
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(_gh_handler(job_id, dispatches=dispatches)))
    node = gh_node()
    payload = dw.build_payload("summarise the repo", session_id="s-gh", job_id=job_id)
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch("summarise the repo", payload=payload,
                                                            session_id="s-gh"))
    assert res.ok and res.status == "completed" and res.worker_id == "gha" and res.result == "gha done"
    sent = dispatches[0]
    assert sent["ref"] == "main"
    assert sent["inputs"]["job_id"] == job_id and isinstance(sent["inputs"]["payload"], str)
    assert json.loads(sent["inputs"]["payload"])["task"] == "summarise the repo"
    assert "ghp_" not in json.dumps(sent)
    assert store.get_job(job_id)["status"] == "completed"


def test_github_health_ok_and_rejected(monkeypatch):
    node = gh_node()
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(
        lambda r: httpx.Response(200, json={"name": "worker-dispatch", "state": "active"})))
    assert run(github.health(node))["ok"] is True
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(lambda r: httpx.Response(401, text="Bad credentials")))
    with pytest.raises(WorkerError):
        run(github.health(node))


def test_github_missing_repo_or_token_is_a_config_error(monkeypatch):
    node = dw.WorkerNode(id="g", kind="github", endpoint="", token="", max_concurrency=1)
    monkeypatch.setattr(settings, "github_repo", "")
    monkeypatch.setattr(settings, "github_token", "")
    with pytest.raises(WorkerConfigError):
        run(github.submit(node, dw.build_payload("x")))


def test_github_run_never_appears_times_out(monkeypatch):
    job_id = "jobgh-missing"
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(_gh_handler(job_id, run_visible=False)))
    node = gh_node()
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-gh2", job_id=job_id), timeout=0.1))
    assert not res.ok and "never appeared" in res.error


def test_github_failed_conclusion_is_an_error(monkeypatch):
    job_id = "jobgh-fail"
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(_gh_handler(job_id, conclusion="failure")))
    node = gh_node()
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-gh3", job_id=job_id)))
    assert not res.ok and "concluded failure" in res.error


def test_github_artifact_with_error_field_fails(monkeypatch):
    job_id = "jobgh-err"
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(
        _gh_handler(job_id, zip_bytes=_gh_zip(job_id, status="failed", error="task failed inside runner"))))
    node = gh_node()
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-gh4", job_id=job_id)))
    assert not res.ok and "task failed inside runner" in res.error


def test_github_async_dispatch_when_callback_is_configured(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_base", "https://backend.example")
    job_id = "jobgh-async"
    dispatches = []
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(
        _gh_handler(job_id, dispatches=dispatches, run_visible=False)))
    node = gh_node()
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-gh5", job_id=job_id), session_id="s-gh5"))
    assert res.ok and res.status == "pending" and res.worker_id == "gha"
    payload = json.loads(dispatches[0]["inputs"]["payload"])
    assert payload["callback_url"].endswith(f"/api/v1/workers/callback/{job_id}")
    assert store.get_job(job_id)["status"] == "pending"


# ================================================================ ssh
def test_ssh_submit_sends_payload_on_stdin_only(monkeypatch):
    calls = []

    async def fake_run(argv, stdin, timeout):
        calls.append((argv, stdin, timeout))
        return 0, "__MC_RESULT__" + json.dumps({"status": "completed", "result": "ssh ok", "elapsed_ms": 5}), ""
    monkeypatch.setattr(ssh_worker, "_run", fake_run)
    node = dw.WorkerNode.from_config({"id": "s1", "kind": "ssh",
                                      "options": {"host": "203.0.113.9", "user": "worker", "port": 2222}})
    payload = dw.build_payload("run reports", session_id="s-ssh")
    out = run(ssh_worker.submit(node, payload))
    assert out["status"] == "completed" and out["result"] == "ssh ok"
    argv = calls[0][0]
    assert "BatchMode=yes" in argv and "StrictHostKeyChecking=accept-new" in argv
    assert argv[-2] == "worker@203.0.113.9" and "2222" in argv
    assert "run reports" not in " ".join(argv)          # task never on the remote command line
    assert json.loads(calls[0][1])["task"] == "run reports"  # ... only on stdin


def test_ssh_rejects_option_injection_and_missing_marker(monkeypatch):
    with pytest.raises(WorkerConfigError):
        ssh_worker._argv(dw.WorkerNode.from_config(
            {"id": "s2", "kind": "ssh", "options": {"host": "-oProxyCommand=evil", "user": "u"}}), "true")
    with pytest.raises(WorkerConfigError):
        ssh_worker._argv(dw.WorkerNode.from_config(
            {"id": "s3", "kind": "ssh", "options": {"host": "host", "user": "u;rm -rf /"}}), "true")

    async def fake_run(argv, stdin, timeout):
        return 0, "no marker here", ""
    monkeypatch.setattr(ssh_worker, "_run", fake_run)
    node = dw.WorkerNode.from_config({"id": "s4", "kind": "ssh", "options": {"host": "h.example", "user": "u"}})
    with pytest.raises(WorkerError):
        run(ssh_worker.submit(node, dw.build_payload("x")))


# ================================================================ status / storage
def test_status_masks_tokens_and_store_encrypts_at_rest():
    node = http_node("secret-node")
    store.save_node({"id": node.id, "kind": node.kind, "endpoint": node.endpoint, "token": TOKEN,
                     "max_concurrency": 2, "tags": ["eu"], "options": {}, "insecure": False, "enabled": True})
    row = get_db().x("SELECT token_enc FROM worker_nodes WHERE id=?", (node.id,))[0]
    assert isinstance(row["token_enc"], bytes) and TOKEN.encode() not in row["token_enc"]
    assert store.list_nodes(include_tokens=True)[0]["token"] == TOKEN
    assert TOKEN not in json.dumps(store.list_nodes(include_tokens=False))

    pool = dw.WorkerPool([node])
    blob = json.dumps(pool.status())
    assert TOKEN not in blob and "***" in blob
    assert node.public()["token"] != TOKEN
    store.delete_node(node.id)


def test_rest_workers_endpoints(monkeypatch):
    c = TestClient(app)
    r = c.get("/api/v1/workers")
    assert r.status_code == 200 and "nodes" in r.json() and r.json()["mode"] == "auto"
    assert c.post("/api/v1/workers/nodes", json={"id": "bad", "kind": "http",
                                                 "endpoint": "http://public.example"}).status_code == 400
    ok = c.post("/api/v1/workers/nodes", json={"id": "rest1", "kind": "http",
                                               "endpoint": "https://rest.example", "token": TOKEN})
    assert ok.status_code == 200 and ok.json()["node"]["id"] == "rest1"
    listed = c.get("/api/v1/workers").json()
    assert TOKEN not in json.dumps(listed) and any(n["id"] == "rest1" for n in listed["nodes"])
    assert c.delete("/api/v1/workers/nodes/rest1").json()["ok"] is True
    assert c.get("/api/v1/workers/jobs/nope").status_code == 404


# ================================================================ callbacks
def _signed(body: bytes, secret: str) -> dict:
    return {"x-mc-signature": security.sign_body(body, secret), "content-type": "application/json"}


def test_async_callback_completes_job_and_emits_once(monkeypatch):
    monkeypatch.setattr(settings, "worker_pool", json.dumps([{"id": "vps1", "url": "https://vps1.example",
                                                              "token": TOKEN}]))
    dw.reset()
    job_id = "cb" + str(int(time.time() * 1000))
    store.save_job({"id": job_id, "session_id": "s-cb-1", "subagent_id": "1.1", "task": "t",
                    "mode": "agent", "kind": "github", "status": "pending", "attempts": []})
    secret = "callback-secret-" + "x" * 10
    c = TestClient(app)
    body = json.dumps({"job_id": job_id, "status": "completed", "result": f"late {TOKEN}", "worker": "gha"}).encode()

    monkeypatch.setattr(settings, "worker_callback_secret", "")
    assert c.post(f"/api/v1/workers/callback/{job_id}", content=body).status_code == 503

    monkeypatch.setattr(settings, "worker_callback_secret", secret)
    assert c.post(f"/api/v1/workers/callback/{job_id}", content=body,
                  headers={"x-mc-signature": "sha256=deadbeef"}).status_code == 401
    other = json.dumps({"job_id": "different", "status": "completed"}).encode()
    assert c.post(f"/api/v1/workers/callback/{job_id}", content=other, headers=_signed(other, secret)).status_code == 400

    r = c.post(f"/api/v1/workers/callback/{job_id}", content=body, headers=_signed(body, secret))
    assert r.status_code == 200 and r.json()["status"] == "completed"
    job = store.get_job(job_id)
    assert job["status"] == "completed" and TOKEN not in json.dumps(job)

    evs = [e for e in get_db().events_after("s-cb-1", 0) if e["event"] == "worker"]
    assert len(evs) == 1 and evs[0]["data"]["late"] is True and evs[0]["data"]["job_id"] == job_id
    dup = c.post(f"/api/v1/workers/callback/{job_id}", content=body, headers=_signed(body, secret))
    assert dup.json().get("duplicate") is True
    assert len([e for e in get_db().events_after("s-cb-1", 0) if e["event"] == "worker"]) == 1


def test_callback_for_unknown_job(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_secret", "s3cret-value")
    body = json.dumps({"job_id": "ghost", "status": "completed"}).encode()
    assert TestClient(app).post("/api/v1/workers/callback/ghost", content=body,
                                headers=_signed(body, "s3cret-value")).status_code == 404


def test_stale_pending_job_is_expired_by_status_read():
    job_id = "stale-" + str(int(time.time() * 1000))[-6:]
    store.save_job({"id": job_id, "task": "t", "status": "pending", "kind": "github"})
    get_db().x("UPDATE worker_jobs SET created=? WHERE id=?", (time.time() - 10_000, job_id))
    st = dw.pool_status()
    assert job_id in st["expired_jobs"]
    assert store.get_job(job_id)["status"] == "failed"


def test_dispatcher_collect_reads_finished_pending_job():
    job_id = "collect-" + str(int(time.time() * 1000))[-6:]
    store.save_job({"id": job_id, "task": "t", "status": "pending", "worker_id": "", "kind": "github"})
    res = run(dw.Dispatcher(dw.WorkerPool([])).collect(job_id))
    assert res.ok and res.status == "pending"  # accepted: nothing to collect yet
    store.update_job(job_id, status="completed", result="done later")
    res2 = run(dw.Dispatcher(dw.WorkerPool([])).collect(job_id))
    assert res2.ok and res2.result == "done later"


def test_http_async_wait_false_returns_pending(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_base", "https://backend.example")

    def handler(req):
        if req.method == "POST":
            body = json.loads(req.content)
            return httpx.Response(202, json={"job_id": body["job_id"], "status": "accepted"})
        raise AssertionError("client must not poll when wait=False")
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    node = http_node(options={"wait": False, "poll_interval": 0.001})
    t0 = time.monotonic()
    res = run(dw.Dispatcher(dw.WorkerPool([node])).dispatch(
        "long job", payload=dw.build_payload("long job", session_id="s-async")))
    assert res.status == "pending" and res.ok and time.monotonic() - t0 < 1.0
    assert store.get_job(res.job_id)["status"] == "pending"


# ================================================================ VPS worker server
def test_vps_server_auth_run_and_idempotency(monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN", "wtoken-" + "9" * 12)
    monkeypatch.setenv("WORKER_NAME", "test-vps")

    async def scenario():
        tr = httpx.ASGITransport(app=vps_server.app)
        async with httpx.AsyncClient(transport=tr, base_url="http://vps") as c:
            h = await c.get("/health")
            token = "wtoken-" + "9" * 12
            assert h.status_code == 200 and h.json()["ok"] and "token" not in json.dumps(h.json())
            assert (await c.post("/run", json={"job_id": "v1", "mode": "shell", "command": "echo hi"})).status_code == 401
            assert (await c.post("/run", json={"job_id": "v1"}, headers={"Authorization": "Bearer wrong"})).status_code == 401
            assert (await c.get("/jobs/v1", headers={"Authorization": f"Bearer {token}"})).status_code == 404
            r = await c.post("/run", json={"job_id": "v1", "mode": "shell", "command": "echo from-vps"},
                             headers={"Authorization": f"Bearer {token}"})
            assert r.status_code == 202 and r.json()["status"] == "accepted"
            for _ in range(200):
                g = await c.get("/jobs/v1", headers={"Authorization": f"Bearer {token}"})
                if g.json()["status"] != "running":
                    break
                await asyncio.sleep(0.02)
            assert g.json()["status"] == "completed" and "from-vps" in g.json()["result"]
            again = await c.post("/run", json={"job_id": "v1", "mode": "shell", "command": "echo twice"},
                                 headers={"Authorization": f"Bearer {token}"})
            assert again.status_code == 200 and "twice" not in json.dumps(again.json())
    run(scenario())


def test_vps_server_refuses_without_token(monkeypatch):
    monkeypatch.delenv("WORKER_TOKEN", raising=False)

    async def scenario():
        tr = httpx.ASGITransport(app=vps_server.app)
        async with httpx.AsyncClient(transport=tr, base_url="http://vps") as c:
            r = await c.post("/run", json={"job_id": "v2"}, headers={"Authorization": "Bearer anything"})
            assert r.status_code == 503
    run(scenario())


def test_vps_server_capacity_rejects(monkeypatch):
    monkeypatch.setenv("WORKER_TOKEN", "wtoken-" + "7" * 12)
    monkeypatch.setattr(vps_server, "_MAX_CONCURRENT", 1)

    async def scenario():
        tr = httpx.ASGITransport(app=vps_server.app)
        auth = {"Authorization": "Bearer " + "wtoken-" + "7" * 12}
        async with httpx.AsyncClient(transport=tr, base_url="http://vps") as c:
            a = await c.post("/run", json={"job_id": "busy1", "mode": "shell", "command": "sleep 0.4; echo a"},
                             headers=auth)
            assert a.status_code == 202
            await asyncio.sleep(0.1)  # let the task take the only slot
            b = await c.post("/run", json={"job_id": "busy2", "mode": "shell", "command": "echo b"}, headers=auth)
            assert b.status_code == 429
            for _ in range(200):
                g = await c.get("/jobs/busy1", headers=auth)
                if g.json()["status"] != "running":
                    break
                await asyncio.sleep(0.02)
            assert g.json()["status"] == "completed"
    run(scenario())


# ================================================================ entrypoint
def test_entrypoint_shell_mode_writes_result(tmp_path, capsys):
    payload = {"job_id": "ep1", "mode": "shell", "command": "echo hello-entry"}
    pf = tmp_path / "payload.json"
    pf.write_text(json.dumps(payload))
    out = tmp_path / "result.json"
    assert entrypoint.main(["--payload-file", str(pf), "--result-out", str(out), "--result-stdout"]) == 0
    data = json.loads(out.read_text())
    assert data["status"] == "completed" and "hello-entry" in data["result"] and data["job_id"] == "ep1"
    assert "__MC_RESULT__" in capsys.readouterr().out


def test_entrypoint_requires_payload_and_reports_shell_failure(tmp_path, monkeypatch):
    monkeypatch.delenv("MC_WORKER_PAYLOAD", raising=False)
    with pytest.raises(SystemExit):
        entrypoint.main(["--env", "--result-out", str(tmp_path / "r.json")])
    payload = {"job_id": "ep3", "mode": "shell", "command": "exit 3"}
    pf = tmp_path / "p.json"
    pf.write_text(json.dumps(payload))
    out = tmp_path / "r3.json"
    assert entrypoint.main(["--payload-file", str(pf), "--result-out", str(out)]) == 1
    data = json.loads(out.read_text())
    assert data["status"] == "failed" and "exit 3" in data["error"]


def test_entrypoint_callback_is_signed(tmp_path, monkeypatch):
    captured = {}

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            n = int(self.headers.get("content-length", 0))
            captured["body"] = self.rfile.read(n)
            captured["sig"] = self.headers.get("x-mc-signature", "")
            self.send_response(200)
            self.send_header("content-length", "0")
            self.end_headers()

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        secret = "s3cret-" + "y" * 12
        monkeypatch.setenv("WORKER_CALLBACK_SECRET", secret)
        payload = {"job_id": "ep2", "callback_url": f"http://127.0.0.1:{srv.server_address[1]}/cb"}
        envelope = {"job_id": "ep2", "status": "completed", "result": "r"}
        out = entrypoint._callback(payload, envelope)
        assert "delivered HTTP 200" in out
        assert security.verify_signature(captured["body"], captured["sig"], secret)
        assert not security.verify_signature(captured["body"], captured["sig"], "other-secret")
    finally:
        srv.shutdown()


def test_agent_runner_prompt_formats_and_completes(monkeypatch):
    """The worker-side prompt contains a literal JSON example; a stray brace would break .format()."""
    monkeypatch.setenv("MC_WORKER_LLM_MODEL", "mock")
    out = run(agent_runner.run_agent_task("say hi", model="mock", max_turns=3))
    assert out["status"] == "completed", out


# ================================================================ loop integration (WS)
def _ws_run(msg, sid, n=400):
    c = TestClient(app)
    with c.websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r", "version": 2, "type": "chat", "session_id": sid, "message": msg})
        frames = []
        for _ in range(n):
            f = ws.receive_json()
            frames.append(f)
            if f["type"] == "stream_end":
                break
    return [f for f in frames if f["type"] == "event"]


def _script(steps):
    return "do the scripted thing\nMOCK_SCRIPT: " + json.dumps(steps) + "\n"


def test_ws_subagents_dispatch_to_remote_worker(monkeypatch):
    def handler(req):
        body = json.loads(req.content)
        return httpx.Response(200, json={"job_id": body["job_id"], "status": "completed",
                                         "result": "REMOTE:" + body["task"]})
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(settings, "worker_pool", json.dumps([{"id": "vps-rem", "url": "https://vps-rem.example",
                                                              "token": TOKEN, "max_concurrency": 2}]))
    dw.reset()
    evs = _ws_run(_script([["spawn_subagents", {"tasks": ["alpha", "beta"]}]]), "ws-dist")
    workers = [e["data"] for e in evs if e["event"] == "worker"]
    subs = [e["data"] for e in evs if e["event"] == "subagent"]
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    spawn = [c for c in called if c["function"] == "spawn_subagents"][0]
    assert workers and {w["status"] for w in workers} >= {"dispatching", "completed"}
    assert all(w["worker_id"] == "vps-rem" for w in workers if "worker_id" in w)
    assert all(s["worker_id"] == "vps-rem" for s in subs if s["status"] == "completed")
    assert "REMOTE:alpha" in spawn["content"]["merged"] and spawn["content"]["distributed"] is True
    assert not [c for c in called if c.get("subagent_id")]  # nothing ran in the local sandbox
    assert TOKEN not in json.dumps(evs)


@pytest.mark.skipif(os.name == "nt", reason="local sandbox shell_exec needs bash")
def test_ws_subagents_local_when_dispatch_off(monkeypatch):
    monkeypatch.setattr(settings, "worker_mode", "off")
    dw.reset()
    evs = _ws_run(_script([["spawn_subagents", {"tasks": ["alpha"]}]]), "ws-dist-off")
    assert not [e for e in evs if e["event"] == "worker"]
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    spawn = [c for c in called if c["function"] == "spawn_subagents"][0]
    assert "ALPHA" in spawn["content"]["merged"] and spawn["content"]["distributed"] is False


def test_ws_async_github_subagent_reports_pending(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_base", "https://backend.example")
    monkeypatch.setattr(settings, "worker_pool", json.dumps([
        {"id": "gha", "kind": "github", "endpoint": "o/r", "token": "ghp_" + "w" * 30,
         "options": {"workflow": "worker-dispatch.yml", "poll_interval": 0.001}}]))
    dw.reset()
    dispatched = []
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(
        _gh_handler("ignored", dispatches=dispatched, run_visible=False)))
    evs = _ws_run(_script([["spawn_subagents", {"tasks": ["alpha"]}]]), "ws-pending")
    subs = [e["data"] for e in evs if e["event"] == "subagent" and e["data"]["status"] == "completed"]
    workers = [e["data"] for e in evs if e["event"] == "worker"]
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    spawn = [c for c in called if c["function"] == "spawn_subagents"][0]
    assert subs and "queued" in subs[0]["result"] and subs[0]["dispatch_status"] == "pending"
    assert any(w["status"] == "pending" for w in workers)
    assert "queued" in spawn["content"]["merged"]


# ================================================================ wide fan-out / runner_os
def test_fanout_limit_follows_pool_and_setting(monkeypatch):
    pool = dw.WorkerPool([http_node("a"), http_node("b"), http_node("c")])  # 3 nodes x 2 slots
    monkeypatch.setattr(dw, "get_pool", lambda refresh=False: pool)
    monkeypatch.setattr(settings, "distributed_max_workers", 0)
    assert dw.fanout_limit() == 10  # max(10, pool capacity 6): never below the old fixed limit
    monkeypatch.setattr(settings, "distributed_max_workers", 24)
    assert dw.fanout_limit() == 24
    monkeypatch.setattr(settings, "distributed_max_workers", 3)
    assert dw.fanout_limit() == 10  # concurrency cap != queue cap
    assert dw.remote_semaphore() is not None
    monkeypatch.setattr(settings, "distributed_max_workers", 0)
    assert dw.remote_semaphore() is None  # unlimited: pool capacity is the only bound


def test_ws_fanout_beyond_max_subagents_is_remote(monkeypatch):
    monkeypatch.setattr(settings, "max_subagents", 2)
    live, peak = 0, 0

    async def handler(req):
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        await asyncio.sleep(0.05)
        body = json.loads(req.content)
        live -= 1
        return httpx.Response(200, json={"job_id": body["job_id"], "status": "completed",
                                         "result": "R:" + body["task"]})
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(settings, "worker_pool", json.dumps([
        {"id": "w1", "url": "https://w1.example", "max_concurrency": 2},
        {"id": "w2", "url": "https://w2.example", "max_concurrency": 2}]))
    dw.reset()
    tasks = [f"t{i}" for i in range(8)]
    evs = _ws_run(_script([["spawn_subagents", {"tasks": tasks}]]), "ws-fan")
    subs = [e["data"] for e in evs if e["event"] == "subagent" and e["data"]["status"] == "completed"]
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    spawn = [c for c in called if c["function"] == "spawn_subagents"][0]
    assert len(subs) == 8 and spawn["content"]["succeeded"] == 8
    assert peak > 2, f"remote fan-out stayed inside MAX_SUBAGENTS (peak {peak})"
    assert "R:t7" in spawn["content"]["merged"]
    assert not [c for c in called if c.get("subagent_id")]  # local pods: at most MAX_SUBAGENTS, here zero
    ack = next(i for i, e in enumerate(evs) if e["event"] == "message" and e["data"].get("role") == "assistant")
    first_worker = next(i for i, e in enumerate(evs) if e["event"] == "worker")
    assert ack < first_worker  # instant ack lands before fan-out


def test_ws_fanout_respects_distributed_max_workers(monkeypatch):
    monkeypatch.setattr(settings, "max_subagents", 2)
    monkeypatch.setattr(settings, "distributed_max_workers", 2)
    live, peak = 0, 0

    async def handler(req):
        nonlocal live, peak
        live += 1
        peak = max(peak, live)
        await asyncio.sleep(0.03)
        body = json.loads(req.content)
        live -= 1
        return httpx.Response(200, json={"job_id": body["job_id"], "status": "completed", "result": body["task"]})
    monkeypatch.setattr(http_worker, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(settings, "worker_pool", json.dumps([{"id": "w1", "url": "https://w1.example"}]))
    dw.reset()
    evs = _ws_run(_script([["spawn_subagents", {"tasks": [f"x{i}" for i in range(6)]}]]), "ws-fan-cap")
    subs = [e["data"] for e in evs if e["event"] == "subagent" and e["data"]["status"] == "completed"]
    assert len(subs) == 6 and peak <= 2


def test_github_runner_os_default_is_windows_and_overridable(monkeypatch):
    monkeypatch.setattr(settings, "github_runner_os", "windows-latest")
    dispatched = []
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(
        _gh_handler("jobos", dispatches=dispatched)))
    res = run(dw.Dispatcher(dw.WorkerPool([gh_node()])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-os", job_id="jobos")))
    assert res.ok and dispatched[0]["inputs"]["runner_os"] == "windows-latest"
    assert json.loads(dispatched[0]["inputs"]["payload"])["job_id"] == "jobos"

    dispatched.clear()
    monkeypatch.setattr(github, "_transport", httpx.MockTransport(
        _gh_handler("jobos2", dispatches=dispatched)))
    node = dw.WorkerNode.from_config({"id": "gh-linux", "kind": "github", "endpoint": "o/r",
                                      "token": "ghp_" + "m" * 30,
                                      "options": {"runner_os": "ubuntu-latest", "poll_interval": 0.001}})
    run(dw.Dispatcher(dw.WorkerPool([node])).dispatch(
        "x", payload=dw.build_payload("x", session_id="s-os", job_id="jobos2")))
    assert dispatched[0]["inputs"]["runner_os"] == "ubuntu-latest"

    payload = dw.build_payload("x", runner_os="windows-2022")
    assert payload["runner_os"] == "windows-2022"
