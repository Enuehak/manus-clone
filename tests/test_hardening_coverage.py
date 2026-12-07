"""Coverage paths the earlier suites left dark.

* `providers.verify()` against every answer a provider can give (200 / 401 / network down / unknown),
  through an httpx MockTransport, plus the `detect()` shapes (AQ. Gemini keys, base_url, fallbacks).
* `crypto`: a Fernet key from SECRET_KEY, one generated into DATA_DIR, and a wrong key failing.
* `main.py`: auth middleware (and the WS close), files, schedules, models, every worker REST endpoint,
  HMAC callbacks (disabled / unsigned / oversized / bad JSON / mismatch / unknown / duplicate),
  stop_session + leave_session, and the startup hook.
"""
import asyncio
import json
import os
import sys
import time
from threading import Event
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import httpx
import pytest
from cryptography.fernet import Fernet, InvalidToken
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app import crypto, main
from app.agent import loop
from app.agent.loop import runners
from app.config import settings
from app.db import get_db
from app.main import app
from app.models import keychat, providers
from app.models.providers import BadKey, detect
from app.workers import store as worker_store
from app.workers.security import sign_body


def run(coro):
    return asyncio.run(coro)


# ================================================================ providers.detect
def test_detect_recognises_the_new_gemini_key_shape():
    key = "AQ." + "Ab8RN6" + "x" * 44
    assert detect(key) == [("gemini", .9)]
    other = "AQ.Ab8RN6" + "y1Z_" * 11
    assert detect(other)[0][0] == "gemini"


def test_detect_base_url_means_openai_compatible():
    assert detect("anything-goes", base_url="https://llm.example/v1") == [("openai_compatible", 1.0)]


def test_detect_unknown_shape_falls_back_to_three_providers():
    assert [p for p, _ in detect("Zz9" * 15)] == ["openai", "deepseek", "mistral"]


def test_detect_admin_key_is_refused_before_any_network_call():
    for key in ("sk-ant-admin01-abcdefghijkl", "sk-admin-abcdefghijkl"):
        with pytest.raises(BadKey) as e:
            detect(key)
        assert e.value.reason == "admin"


def test_detect_orders_by_confidence_and_keeps_a_fallback():
    cands = detect("sk-ant-api03-abcdefghijklmnop")
    assert cands[0] == ("anthropic", .99) and ("openai", .6) in cands   # strong prefix first, weak guess behind
    cands = detect("sk-" + "a1" * 16)
    assert sorted(p for p, _ in cands) == ["deepseek", "openai"]


# ================================================================ providers.verify
def _patch_client(monkeypatch, handler):
    real = httpx.AsyncClient

    def factory(*a, **k):
        k.setdefault("transport", httpx.MockTransport(handler))
        return real(*a, **k)

    monkeypatch.setattr(httpx, "AsyncClient", factory)


def test_verify_200_returns_provider_and_models(monkeypatch):
    seen = {}

    def handler(req):
        seen["url"], seen["key_header"] = str(req.url), req.headers.get("x-api-key")
        seen["version"] = req.headers.get("anthropic-version")
        return httpx.Response(200, json={"data": [{"id": "claude-a"}, {"id": "claude-b"}, "junk", 7]})

    _patch_client(monkeypatch, handler)
    prov, models = run(providers.verify("sk-ant-api03-testkey", [("anthropic", .99)]))
    assert prov == "anthropic" and models == ["claude-a", "claude-b"]
    assert seen["url"] == "https://api.anthropic.com/v1/models"
    assert seen["key_header"] == "sk-ant-api03-testkey" and seen["version"] == "2023-06-01"


def test_verify_uses_a_bearer_token_for_other_providers(monkeypatch):
    seen = {}

    def handler(req):
        seen["auth"] = req.headers.get("authorization")
        return httpx.Response(200, json={"data": [{"id": "gpt-5"}]})

    _patch_client(monkeypatch, handler)
    assert run(providers.verify("sk-proj-abc", [("openai", .99)])) == ("openai", ["gpt-5"])
    assert seen["auth"] == "Bearer sk-proj-abc"


def test_verify_401_falls_through_to_the_next_candidate(monkeypatch):
    def handler(req):
        if "anthropic" in str(req.url):
            return httpx.Response(401)
        return httpx.Response(200, json={"data": [{"id": "m"}]})

    _patch_client(monkeypatch, handler)
    prov, models = run(providers.verify("k", [("anthropic", .99), ("openrouter", .9)]))
    assert prov == "openrouter" and models == ["m"]


def test_verify_all_rejected_names_the_first_provider(monkeypatch):
    _patch_client(monkeypatch, lambda req: httpx.Response(403))
    with pytest.raises(BadKey) as e:
        run(providers.verify("k", [("anthropic", .99), ("openrouter", .9)]))
    assert e.value.reason == "rejected" and e.value.provider == "anthropic"
    assert "anthropic rejected" in str(e.value)


def test_verify_network_down_is_unreachable_not_rejected(monkeypatch):
    def handler(req):
        raise httpx.ConnectError("no route", request=req)

    _patch_client(monkeypatch, handler)
    with pytest.raises(BadKey) as e:
        run(providers.verify("k", [("anthropic", .99)]))
    assert e.value.reason == "unreachable" and "reach" in str(e.value)


def test_verify_skips_a_provider_it_has_no_endpoint_for(monkeypatch):
    calls = []
    _patch_client(monkeypatch, lambda req: calls.append(1) or httpx.Response(200))
    with pytest.raises(BadKey) as e:
        run(providers.verify("k", [("some-new-provider", .5)]))
    assert e.value.reason == "unknown" and calls == []


def test_verify_openai_compatible_uses_base_url(monkeypatch):
    seen = {}

    def handler(req):
        seen["url"] = str(req.url)
        return httpx.Response(200, json={"data": [{"id": "local-model"}]})

    _patch_client(monkeypatch, handler)
    prov, models = run(providers.verify("sk-x", [("openai_compatible", 1.0)],
                                        base_url="https://llm.example/v1/"))
    assert prov == "openai_compatible" and models == ["local-model"]
    assert seen["url"] == "https://llm.example/v1/models"


def test_verify_200_with_a_body_it_cannot_parse(monkeypatch):
    _patch_client(monkeypatch, lambda req: httpx.Response(200, content=b"<html>not json</html>"))
    assert run(providers.verify("k", [("openai", .99)])) == ("openai", [])


# ================================================================ crypto
def test_crypto_uses_secret_key_and_writes_no_file(monkeypatch, tmp_path):
    monkeypatch.setattr(crypto.settings, "secret_key", Fernet.generate_key().decode())
    monkeypatch.setattr(crypto.settings, "data_dir", str(tmp_path))
    token = crypto.enc("hunter2")
    assert crypto.dec(token) == "hunter2" and token != b"hunter2"
    assert not (tmp_path / ".fernet.key").exists()


def test_crypto_generates_one_key_file_and_reuses_it(monkeypatch, tmp_path):
    monkeypatch.setattr(crypto.settings, "secret_key", "")
    monkeypatch.setattr(crypto.settings, "data_dir", str(tmp_path))
    a = crypto.enc("x")
    p = tmp_path / ".fernet.key"
    assert p.exists()
    if os.name != "nt":
        assert oct(p.stat().st_mode)[-3:] == "600"
    first = p.read_bytes()
    b = crypto.enc("y")
    assert p.read_bytes() == first                  # not regenerated on the second call
    assert crypto.dec(a) == "x" and crypto.dec(b) == "y"


def test_crypto_wrong_key_cannot_decrypt(monkeypatch, tmp_path):
    monkeypatch.setattr(crypto.settings, "secret_key", Fernet.generate_key().decode())
    monkeypatch.setattr(crypto.settings, "data_dir", str(tmp_path))
    token = crypto.enc("secret")
    monkeypatch.setattr(crypto.settings, "secret_key", Fernet.generate_key().decode())
    with pytest.raises(InvalidToken):
        crypto.dec(token)


# ================================================================ auth
def test_auth_middleware(monkeypatch):
    monkeypatch.setattr(settings, "app_token", "tok")
    c = TestClient(app)
    assert c.get("/api/v1/sessions").status_code == 401
    assert c.get("/api/health").status_code == 200                                   # always open
    assert c.get("/api/v1/sessions", headers={"authorization": "Bearer tok"}).status_code == 200
    assert c.get("/api/v1/sessions", cookies={"mc_token": "tok"}).status_code == 200
    assert c.get("/api/v1/sessions", headers={"authorization": "Bearer nope"}).status_code == 401


def test_ws_rejects_a_bad_token(monkeypatch):
    monkeypatch.setattr(settings, "app_token", "tok")
    with pytest.raises(WebSocketDisconnect) as e:
        with TestClient(app).websocket_connect("/api/v1/ws/chat"):
            pass
    assert e.value.code == 4001


def test_health_reports_the_configured_modes():
    body = TestClient(app).get("/api/health").json()
    assert body["ok"] is True and body["sandbox_mode"] == settings.sandbox_mode
    assert body["model"] == settings.default_model and "worker_mode" in body


# ================================================================ files, schedules, models
def test_files_endpoint_serves_and_404s(tmp_path):
    p = tmp_path / "note.txt"
    p.write_text("hello file")
    fid = get_db().add_file("files-sess", "note.txt", "text/plain", str(p), p.stat().st_size)
    c = TestClient(app)
    r = c.get(f"/api/v1/files/{fid}")
    assert r.status_code == 200 and r.text == "hello file" and r.headers["content-type"].startswith("text/plain")
    assert "note.txt" in r.headers.get("content-disposition", "")
    assert c.get("/api/v1/files/does-not-exist").status_code == 404


def test_schedules_rest_validates_and_lists():
    c = TestClient(app)
    assert c.post("/api/v1/schedules", json={"prompt": "   "}).status_code == 400
    assert c.post("/api/v1/schedules", json={"prompt": "x", "interval_seconds": 5}).status_code == 400
    created = c.post("/api/v1/schedules", json={"prompt": "check the mail", "delay_seconds": 60})
    assert created.status_code == 200
    sid = created.json()["schedule_id"]
    assert any(s["id"] == sid for s in c.get("/api/v1/schedules").json())
    assert c.delete(f"/api/v1/schedules/{sid}").json() == {"ok": True}
    assert not any(s["id"] == sid for s in c.get("/api/v1/schedules").json())


def test_models_list_and_llm_for_read_the_encrypted_row():
    rec = keychat.store_key("sk-ant-api03-" + "q" * 30, "anthropic", ["claude-test"], model="claude-test")
    rows = TestClient(app).get("/api/models").json()
    assert rows[0]["id"] == "builtin" and any(r["id"] == rec["id"] for r in rows[1:])
    model, kw = main._llm_for(rec["id"])
    assert model == "anthropic/claude-test"
    assert kw["api_key"].endswith("q" * 30) and kw["api_base"] is None   # decrypted on the way to LiteLLM
    assert main._llm_for("builtin") == (None, {}) and main._llm_for(None) == (None, {})
    assert main._llm_for("no-such-row") == (None, {})


# ================================================================ workers REST
def test_workers_status_and_health_endpoints():
    c = TestClient(app)
    assert isinstance(c.get("/api/v1/workers").json(), dict)
    assert c.get("/api/v1/workers?health=1").status_code == 200
    assert c.post("/api/v1/workers/health").status_code == 200


def test_worker_node_add_validates_and_deletes():
    c = TestClient(app)
    bad = c.post("/api/v1/workers/nodes", json={"id": "n0", "kind": "carrier-pigeon"})
    assert bad.status_code == 400
    ok = c.post("/api/v1/workers/nodes", json={"id": "node-1", "kind": "http", "endpoint": "http://127.0.0.1:9/",
                                               "allow_private": True, "token": "tok-123"})
    assert ok.status_code == 200 and ok.json()["ok"]
    assert c.delete("/api/v1/workers/nodes/node-1").json() == {"ok": True}


def test_worker_dispatch_requires_a_task_and_returns_the_result(monkeypatch):
    c = TestClient(app)
    assert c.post("/api/v1/workers/dispatch", json={}).status_code == 400

    class Res:
        def to_dict(self):
            return {"job_id": "job-x", "status": "completed"}

    class Disp:
        async def dispatch(self, *a, **k):
            return Res()

    monkeypatch.setattr(main.dw, "get_dispatcher", lambda: Disp())
    r = c.post("/api/v1/workers/dispatch", json={"task": "collect prices"})
    assert r.json() == {"job_id": "job-x", "status": "completed"}


def _job(job_id="job-cb", session_id=""):
    row = {"id": job_id, "session_id": session_id, "subagent_id": "1.1", "task": "t", "mode": "agent",
           "worker_id": "", "kind": "http", "status": "dispatched", "result": "", "error": "", "attempts": []}
    worker_store.save_job(row)
    return row


def test_worker_job_get_and_404():
    _job("job-get")
    c = TestClient(app)
    assert c.get("/api/v1/workers/jobs/job-get").json()["id"] == "job-get"
    assert c.get("/api/v1/workers/jobs/nope").status_code == 404


def test_callback_disabled_without_a_secret(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_secret", "")
    assert TestClient(app).post("/api/v1/workers/callback/j", content=b"{}").status_code == 503


def test_callback_rejects_bad_signature_and_bad_bodies(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_secret", "sec")
    c = TestClient(app)
    body = json.dumps({"job_id": "j"}).encode()
    assert c.post("/api/v1/workers/callback/j", content=body, headers={"x-mc-signature": "nope"}).status_code == 401
    assert c.post("/api/v1/workers/callback/j", content=body).status_code == 401        # no header at all
    big = b"x" * 2_000_001
    assert c.post("/api/v1/workers/callback/j", content=big,
                  headers={"x-mc-signature": sign_body(big, "sec")}).status_code == 413
    assert c.post("/api/v1/workers/callback/j", content=b"{not json",
                  headers={"x-mc-signature": sign_body(b"{not json", "sec")}).status_code == 400
    mismatch = json.dumps({"job_id": "other"}).encode()
    assert c.post("/api/v1/workers/callback/j", content=mismatch,
                  headers={"x-mc-signature": sign_body(mismatch, "sec")}).status_code == 400
    assert c.post("/api/v1/workers/callback/j", content=body,
                  headers={"x-mc-signature": sign_body(body, "sec")}).status_code == 404   # unknown job


def test_callback_completes_a_job_once_and_emits_worker_event(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_secret", "sec")
    _job("job-cb2", session_id="cb-sess")
    c = TestClient(app)
    body = json.dumps({"job_id": "job-cb2", "status": "completed", "result": "all done",
                       "worker": "w1", "error": ""}).encode()
    h = {"x-mc-signature": sign_body(body, "sec")}
    first = c.post("/api/v1/workers/callback/job-cb2", content=body, headers=h)
    assert first.json() == {"ok": True, "job_id": "job-cb2", "status": "completed"}
    evs = get_db().events_after("cb-sess", 0)
    assert [e["event"] for e in evs] == ["worker"]
    assert evs[0]["data"]["late"] is True and evs[0]["data"]["result"] == "all done"
    assert worker_store.get_job("job-cb2")["result"] == "all done"
    again = c.post("/api/v1/workers/callback/job-cb2", content=body, headers=h)
    assert again.json().get("duplicate") is True
    assert len(get_db().events_after("cb-sess", 0)) == 1


def test_callback_for_a_job_without_a_session_emits_nothing(monkeypatch):
    monkeypatch.setattr(settings, "worker_callback_secret", "sec")
    _job("job-cb3", session_id="")
    body = json.dumps({"job_id": "job-cb3", "status": "failed", "error": "boom"}).encode()
    r = TestClient(app).post("/api/v1/workers/callback/job-cb3", content=body,
                             headers={"x-mc-signature": sign_body(body, "sec")})
    assert r.json()["status"] == "failed"
    assert worker_store.get_job("job-cb3")["error"] == "boom"


# ================================================================ WS session ops
def test_ws_stop_session_cancels_the_runner_and_leaves():
    class Task:
        def __init__(self):
            self.cancelled = False

        def cancel(self, reason):
            assert reason is loop.USER_CANCELLATION
            self.cancelled = True

        def done(self):
            return False

    task = Task()
    runners["ws-stop"] = SimpleNamespace(task=task, cleaning_up=False)
    try:
        with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
            ws.send_json({"version": 2, "type": "join_session", "session_id": "ws-stop", "id": "r1"})
            assert ws.receive_json()["type"] == "joined"
            ws.send_json({"version": 2, "type": "stop_session", "session_id": "ws-stop"})
            stopped = False
            for _ in range(8):
                if ws.receive_json().get("type") == "stopped":
                    stopped = True
                    break
            assert stopped and task.cancelled
            evs = get_db().events_after("ws-stop", 0)   # emitted before "stopped" was sent, and persisted
            names = [e["event"] for e in evs]
            assert "done" in names
            status = [e["data"]["agent_status"] for e in evs if e["event"] == "status_update"]
            assert status == ["completed"]
            assert get_db().get_session("ws-stop")["status"] == "completed"
            ws.send_json({"type": "leave_session", "session_id": "ws-stop"})
            left = []
            for _ in range(6):                              # event frames can still be in flight
                left.append(ws.receive_json())
                if left[-1].get("type") == "left":
                    break
            assert {"type": "left", "session_id": "ws-stop"} in left
    finally:
        runners.pop("ws-stop", None)


@pytest.mark.parametrize("user_requested", [True, False])
def test_runner_records_only_unexpected_cancellations(monkeypatch, user_requested):
    recorded = []
    monkeypatch.setattr(loop.bugs, "record", lambda *args, **kwargs: recorded.append((args, kwargs)))

    async def run():
        entered = asyncio.Event()

        class Sandbox:
            async def start(self):
                entered.set()
                await asyncio.Event().wait()

            async def stop(self):
                pass

        monkeypatch.setattr(loop, "make_sandbox", lambda sid: Sandbox())
        runner = loop.Runner(get_db().create_session(), "mock")
        task = asyncio.create_task(runner.run("Run a task"))
        await asyncio.wait_for(entered.wait(), timeout=5)
        if user_requested:
            task.cancel(loop.USER_CANCELLATION)
        else:
            task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
    assert recorded == ([] if user_requested else [(("task", "cancelled"), {"impact": True})])


def test_ws_stop_session_without_a_runner_still_answers():
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"version": 2, "type": "stop_session", "session_id": "ws-idle"})
        assert ws.receive_json() == {"type": "stopped", "session_id": "ws-idle"}


def test_ws_stop_session_keeps_the_status_of_an_already_finished_runner():
    runners["ws-finished"] = SimpleNamespace(task=SimpleNamespace(done=lambda: True))
    get_db().create_session(sid="ws-finished")
    get_db().update_session("ws-finished", status="error")
    try:
        with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
            ws.send_json({"version": 2, "type": "stop_session", "session_id": "ws-finished"})
            assert ws.receive_json() == {"type": "stopped", "session_id": "ws-finished"}
        assert get_db().get_session("ws-finished")["status"] == "error"
        assert not get_db().events_after("ws-finished", 0)
    finally:
        runners.pop("ws-finished", None)


def test_ws_stop_session_preserves_error_during_sandbox_cleanup(monkeypatch):
    sid = "ws-error-cleanup"
    cleanup_started, release_cleanup = Event(), Event()

    class Sandbox:
        async def start(self):
            raise RuntimeError("sandbox unavailable")

        async def stop(self):
            cleanup_started.set()
            await asyncio.to_thread(release_cleanup.wait, 5)

    monkeypatch.setattr(loop, "make_sandbox", lambda sid: Sandbox())
    try:
        with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
            ws.send_json({"version": 2, "type": "chat", "session_id": sid, "message": "Start a task"})
            assert ws.receive_json()["type"] == "ack"
            assert cleanup_started.wait(5)
            assert get_db().get_session(sid)["status"] == "error"
            assert not runners[sid].task.done()
            ws.send_json({"version": 2, "type": "stop_session", "session_id": sid})
            while (frame := ws.receive_json())["type"] != "stopped":
                pass
            assert frame["session_id"] == sid
            assert runners[sid].task.cancelling() == 0
            assert get_db().get_session(sid)["status"] == "error"
            events = get_db().events_after(sid, 0)
            assert [e["data"]["agent_status"] for e in events if e["event"] == "status_update"] == ["running", "error"]
            assert not any(e["event"] == "done" for e in events)
    finally:
        release_cleanup.set()
        runners.pop(sid, None)


def test_ws_chat_while_a_task_runs_is_steered_not_restarted():
    class Busy:
        def __init__(self):
            self.inbox = asyncio.Queue()
            self.task = SimpleNamespace(done=lambda: False)

    busy = Busy()
    runners["ws-busy"] = busy
    try:
        with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
            ws.send_json({"version": 2, "type": "chat", "session_id": "ws-busy", "id": "r9",
                          "message": "also check the second page"})
            frames = [ws.receive_json()]
            assert frames[0]["type"] == "ack" and frames[0]["request_id"] == "r9"
            for _ in range(100):        # the steer lands just after the ack
                if not busy.inbox.empty():
                    break
                time.sleep(0.05)
            assert busy.inbox.get_nowait() == "also check the second page"
    finally:
        runners.pop("ws-busy", None)


# ================================================================ startup hook
def test_startup_seeds_memory_and_starts_the_scheduler(monkeypatch):
    monkeypatch.setattr(main.scheduler, "enabled", lambda: True)

    async def fake_loop():
        await asyncio.sleep(3600)

    monkeypatch.setattr(main.scheduler, "loop", fake_loop)
    with TestClient(app) as c:
        assert c.get("/api/health").json()["ok"] is True
        assert getattr(app.state, "sched", None) is not None


def test_startup_survives_a_seed_failure(monkeypatch):
    import app.memory_seed as ms

    def boom():
        raise RuntimeError("database is locked")

    monkeypatch.setattr(ms, "ensure_seeded", boom)
    monkeypatch.setattr(main.scheduler, "enabled", lambda: False)
    with TestClient(app) as c:
        assert c.get("/api/health").json()["ok"] is True
