"""Small modules, edges and error paths: db helpers, keychat edges, worker security/store helpers,
sandbox process helpers, the scheduler loop and the GitHub-Actions/ssh entrypoint.
"""
import asyncio
import json
import os
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import pytest

from app import crypto, scheduler
from app.db import DB, get_db, set_db
from app.models import keychat
from app.models.providers import BadKey
from app.sandbox import base
from app.sandbox.base import K8sSandbox, LocalSandbox, _alive, _procs_under
from app.workers import entrypoint, security, store


def run(coro):
    return asyncio.run(coro)


# ================================================================ db
def test_db_session_helpers(tmp_path):
    d = DB(str(tmp_path / "x.db"))
    sid = d.create_session(title="t")
    d.update_session(sid)                       # no columns: a no-op, not a crash
    d.update_session(sid, status="running")
    assert d.get_session(sid)["status"] == "running"
    assert [s["id"] for s in d.list_sessions()] == [sid]
    d.append_event(sid, 1, "1-1", "message", {"a": 1}, time.time())
    fid = d.add_file(sid, "f.txt", "text/plain", str(tmp_path / "f.txt"), 3)
    assert d.get_file(fid)["name"] == "f.txt" and [f["id"] for f in d.list_files(sid)] == [fid]
    assert d.max_seq(sid) == 1 and [e["event"] for e in d.events_after(sid, 0)] == ["message"]
    d.delete_session(sid)
    assert d.get_session(sid) is None and d.events_after(sid, 0) == [] and d.list_files(sid) == []
    assert d.max_seq(sid) == 0


def test_db_memory_search_and_delete(tmp_path):
    d = DB(str(tmp_path / "m.db"))
    mid = d.add_memory("task_result", "made a hello file in the sandbox", "s1")
    assert [m["id"] for m in d.search_memory("hello sandbox")] == [mid]
    assert [m["id"] for m in d.search_memory("!!!")] or True     # no usable words: no crash
    assert [m["id"] for m in d.list_memories()] == [mid]
    d.delete_memory(mid)
    assert d.list_memories() == []
    assert d.search_memory("hello") == []


def test_db_search_falls_back_to_like_when_fts_errors(tmp_path, monkeypatch):
    d = DB(str(tmp_path / "l.db"))
    d.add_memory("note", "alpha beta gamma")
    real_x = d.x

    def flaky(sql, args=()):
        if "memories_fts MATCH" in sql:
            raise sqlite3.OperationalError("fts5: syntax error")
        return real_x(sql, args)

    monkeypatch.setattr(d, "x", flaky)
    hits = d.search_memory("alpha gamma")
    assert [h["kind"] for h in hits] == ["note"]


def test_set_db_swaps_the_connection(tmp_path, monkeypatch):
    d = DB(str(tmp_path / "s.db"))
    monkeypatch.setattr("app.db._db", None)
    set_db(d)
    assert get_db() is d


# ================================================================ keychat edges
def test_keychat_empty_inputs():
    assert keychat.find_keys("") == []
    assert keychat.sanitize("") == ""
    assert keychat.residual("") == ""
    assert run(keychat.maybe_register("nothing to see")) is None
    assert keychat.llm_model_name("openai", None) is None


def test_find_keys_honours_the_limit():
    text = " ".join(["sk-ant-api03-" + "a" * 30, "xai-" + "b" * 30])
    assert len(keychat.find_keys(text, explicit=True, limit=1)) == 1


def test_store_key_replaces_an_unreadable_row(tmp_path, monkeypatch):
    d = DB(str(tmp_path / "k.db"))
    d.x("INSERT INTO api_keys(id,provider,base_url,key_enc,key_last4,models,default_model,verified_at,created) "
        "VALUES(?,?,?,?,?,?,?,?,?)", ("old", "gemini", None, b"not a fernet token", "0jTg", "[]", None, 0, 0))
    rec = keychat.store_key("AQ." + "z" * 50, "gemini", ["gemini-3-flash"], db=d)
    assert rec["reused"] is False and len(d.x("SELECT id FROM api_keys")) == 2


def test_register_with_a_rejected_key_it_cannot_name(monkeypatch):
    async def rejected(key, cands, base_url=None):
        raise BadKey("nope", reason="rejected", provider=None)

    res = run(keychat.register("Zz9" * 12, verifier=rejected, use_llm=False))
    assert not res.ok and res.message.endswith("The provider rejected it.") and res.provider is None


def test_register_with_an_unknown_reason():
    async def confused(key, cands, base_url=None):
        raise BadKey("who knows", reason="confused")

    res = run(keychat.register("Zz9" * 12, verifier=confused, use_llm=False))
    assert not res.ok and "couldn't tell which provider" in res.message


def test_register_reports_a_storage_failure():
    class BrokenDB:
        def x(self, *a, **k):
            raise sqlite3.OperationalError("disk full")

    async def ok(key, cands, base_url=None):
        return "gemini", ["gemini-3-flash"]

    res = run(keychat.register("AQ." + "q" * 50, verifier=ok, db=BrokenDB(), use_llm=False))
    assert not res.ok and res.reason == "store_error" and "OperationalError" in res.message


def test_provider_hint_uses_the_default_model(monkeypatch):
    class Fake:
        async def json(self, msgs):
            assert "never the key itself" in msgs[0]["content"]
            return {"provider": "gemini"}

    monkeypatch.setattr("app.llm.get_llm", lambda *a, **k: Fake())
    assert run(keychat.llm_provider_hint("AQ." + "w" * 50)) == "gemini"


# ================================================================ security helpers
def test_mask_secret_shapes():
    assert security.mask_secret(None) == "" and security.mask_secret("") == ""
    assert security.mask_secret("short") == security.MASK
    masked = security.mask_secret("ghp_" + "abcdefghijklmnop")
    assert masked.startswith("ghp_") and masked.endswith("mnop") and "abcdefgh" not in masked
    assert security.mask_secret("plain-secret-value").endswith("alue")


def test_register_secret_is_bounded():
    security.forget_secrets()
    security.register_secret("short")
    assert not security._KNOWN
    for i in range(205):
        security.register_secret(f"secret-value-{i}")
    assert len(security._KNOWN) <= 200
    security.forget_secrets()
    assert security._KNOWN == set()


def test_redact_handles_every_shape():
    assert security.redact_text(7) == 7
    assert security.redact(b"bytes") == security.MASK
    assert security.redact({"api_key": "sk-live-abcdefghijkl", "nested": [{"token": "tok-value-here"}]})["api_key"].endswith("ijkl")
    deep = {}
    node = deep
    for _ in range(12):
        node["n"] = {}
        node = node["n"]
    assert security.MASK in json.dumps(security.redact(deep))
    assert "abcdefgh" not in security.dumps_redacted({"text": "use sk-live-abcdefghijklmnop now"})


def test_endpoint_allowed_rules():
    assert security.endpoint_allowed("https://worker.example/", False)
    assert security.endpoint_allowed("http://127.0.0.1:8088/", False)
    assert not security.endpoint_allowed("http://worker.example/", False)
    assert security.endpoint_allowed("http://worker.example/", True)
    assert security.endpoint_allowed("http://10.0.0.4:8088/", False, True)
    assert not security.endpoint_allowed("http://public.example/", False, True)
    assert not security.endpoint_allowed("ftp://worker.example/", False)
    assert not security.endpoint_allowed("http://[::1", False)          # urlsplit raises: refused, not a crash
    assert security._is_private_host("not-an-ip") is False


def test_public_endpoint_and_callback_url(monkeypatch):
    assert security.public_endpoint("https://u:p@worker.example:8443/base/?q=1#f") == "https://worker.example:8443/base"
    assert security.public_endpoint("http://[::1") == security.MASK
    monkeypatch.setattr(security, "settings_callback_base", lambda: "")
    assert security.callback_url_for("j1") == ""
    monkeypatch.setattr(security, "settings_callback_base", lambda: "http://insecure.example")
    assert security.callback_url_for("j1") == ""                        # callbacks must be https
    monkeypatch.setattr(security, "settings_callback_base", lambda: "https://backend.example/")
    assert security.callback_url_for("j1") == "https://backend.example/api/v1/workers/callback/j1"


# ================================================================ worker store
def test_store_nodes_jobs_and_unreadable_values():
    store.save_node({"id": "n1", "kind": "http", "endpoint": "https://w.example", "token": "tok-1234",
                     "max_concurrency": 2, "tags": ["gpu"], "options": {}, "insecure": False, "enabled": True})
    nodes = store.list_nodes(include_tokens=False)
    assert nodes[0]["token"].endswith("1234") and "tok-1234" != nodes[0]["token"]
    get_db().x("UPDATE worker_nodes SET token_enc=? WHERE id=?", (b"corrupt", "n1"))
    assert store.list_nodes(include_tokens=True)[0]["token"] == ""           # rotated SECRET_KEY: no crash
    store.save_job({"id": "j1", "session_id": "s1", "subagent_id": "", "task": "t", "mode": "agent",
                    "worker_id": "", "kind": "http", "status": "pending", "result": "", "error": "",
                    "attempts": ["broken" * 4]})
    assert [j["id"] for j in store.list_jobs("s1")] == ["j1"]
    assert store.list_jobs("other") == []
    assert store.pending_jobs()[0]["attempts"] == ["broken" * 4]
    get_db().x("UPDATE worker_jobs SET attempts=? WHERE id=?", ("{not json", "j1"))
    assert store.get_job("j1")["attempts"] == []          # unparsable attempts degrade to empty
    store.delete_node("n1")


def test_store_text_coercion():
    assert store._as_text(None) == "" and store._as_text("x") == "x"
    assert store._as_text({"a": 1}) == '{"a": 1}'
    assert store._as_text(object()).startswith("<object")


# ================================================================ sandbox process helpers
def test_read_b64_local_roundtrip_and_cap():
    sbx = LocalSandbox("b64test")
    try:
        run(sbx.write("blob.bin", "abcdef"))
        assert run(sbx.read_b64("blob.bin")) == "YWJjZGVm"
        with pytest.raises(ValueError, match="too large"):
            run(sbx.read_b64("blob.bin", max_bytes=2))
    finally:
        run(sbx.stop())


def test_alive_and_procs_under_edges(monkeypatch, tmp_path):
    assert _alive(999_999_999) is False                 # no such pid
    monkeypatch.setattr(base.os, "listdir", lambda p: (_ for _ in ()).throw(OSError("no /proc")))
    assert _procs_under(str(tmp_path)) == []    # no /proc: ps/lsof fallback, nothing lives in a fresh dir


def test_browser_lock_outside_a_running_loop():
    sbx = LocalSandbox("lockloop")
    try:
        lock = sbx.browser_lock()                        # sync context: no running loop to bind to
        assert lock is sbx.browser_lock()
    finally:
        run(sbx.stop())


def test_stop_survives_failures_in_cleanup(monkeypatch):
    class Bad(LocalSandbox):
        async def _stop_browser(self):
            raise RuntimeError("daemon is wedged")

        def kill_leftover_processes(self, wait=2.0):
            raise PermissionError("no /proc in this container")

    sbx = Bad("badstop")
    sbx._browserd_ok = True
    run(sbx.stop())
    assert not os.path.exists(sbx.workdir)


def test_k8s_read_write_and_b64_with_a_fake_exec():
    k = K8sSandbox.__new__(K8sSandbox)
    k.sid, k.name, k.ns, k.workdir, k.browser_port = "kx", "sbx-kx", "proj", "/home/agent/work", 9339
    cmds = []

    async def fake_exec(cmd):
        cmds.append(cmd)
        return "ZmlsZQ==\n" if "base64" in " ".join(cmd) else "file body"

    async def fake_shell(command, timeout=60):
        cmds.append(command)
        return {"exit_code": 0, "output": "file body"}

    k._exec, k.shell = fake_exec, fake_shell
    assert run(k.read("a.txt"))["content"] == "file body"
    assert run(k.read_b64("a.txt")) == "ZmlsZQ=="
    assert run(k.write("dir/a.txt", "payload"))["content"] == "payload"
    assert any("base64 -d" in c for c in cmds)


# ================================================================ scheduler
def test_scheduler_loop_survives_a_failing_tick(monkeypatch):
    calls = {"n": 0}

    async def boom():
        calls["n"] += 1
        if calls["n"] >= 2:
            raise asyncio.CancelledError()
        raise RuntimeError("db locked")

    async def sleeper(period=15.0):
        return None

    monkeypatch.setattr(scheduler, "tick", boom)
    monkeypatch.setattr(scheduler.asyncio, "sleep", sleeper)
    with pytest.raises(asyncio.CancelledError):
        run(scheduler.loop())
    assert calls["n"] == 2


def test_scheduler_enabled_flag(monkeypatch):
    monkeypatch.setenv("SCHEDULER_ENABLED", "0")
    assert scheduler.enabled() is False
    monkeypatch.setenv("SCHEDULER_ENABLED", "1")
    assert scheduler.enabled() is True


# ================================================================ entrypoint (GitHub Actions / ssh)
class _CB(BaseHTTPRequestHandler):
    status = 200

    def log_message(self, *a):
        pass

    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        self.rfile.read(n)
        self.send_response(self.status)
        self.send_header("content-length", "2")
        self.end_headers()
        self.wfile.write(b"ok")


@pytest.fixture
def callback_server():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _CB)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}/callback"
    srv.shutdown()


def test_entrypoint_callback_paths(monkeypatch, callback_server):
    payload = {"job_id": "j1", "callback_url": callback_server}
    env = {"job_id": "j1", "status": "completed", "result": "ok"}
    monkeypatch.delenv("WORKER_CALLBACK_SECRET", raising=False)
    assert entrypoint._callback(payload, env).startswith("skipped")
    monkeypatch.setenv("WORKER_CALLBACK_SECRET", "sec")
    assert entrypoint._callback({"job_id": "j1"}, env).startswith("skipped")          # no url
    assert entrypoint._callback({"job_id": "j1", "callback_url": "http://remote.example/x"},
                                env).startswith("skipped")                            # must be https
    assert entrypoint._callback(payload, env) == "delivered HTTP 200"
    _CB.status = 500
    try:
        assert entrypoint._callback(payload, env) == "callback HTTP 500"
    finally:
        _CB.status = 200
    assert entrypoint._callback({"job_id": "j1", "callback_url": "http://127.0.0.1:1/x"}, env).startswith(
        "callback failed")


def test_entrypoint_read_payload(monkeypatch, tmp_path):
    f = tmp_path / "payload.json"
    f.write_text(json.dumps({"job_id": "j", "task": "x"}))
    args = SimpleNamespace(payload_file=str(f), stdin=False)
    assert entrypoint._read_payload(args)["job_id"] == "j"
    monkeypatch.setenv("MC_WORKER_PAYLOAD", json.dumps({"job_id": "env-job"}))
    assert entrypoint._read_payload(SimpleNamespace(payload_file="", stdin=False))["job_id"] == "env-job"
    monkeypatch.delenv("MC_WORKER_PAYLOAD")
    with pytest.raises(SystemExit, match="no payload"):
        entrypoint._read_payload(SimpleNamespace(payload_file="", stdin=False))
    monkeypatch.setenv("MC_WORKER_PAYLOAD", json.dumps(["not", "an", "object"]))
    with pytest.raises(SystemExit, match="job_id"):
        entrypoint._read_payload(SimpleNamespace(payload_file="", stdin=False))


def test_entrypoint_main_writes_the_artifact(monkeypatch, tmp_path):
    out = tmp_path / "result.json"
    monkeypatch.setenv("MC_WORKER_PAYLOAD", json.dumps({"job_id": "j9", "mode": "shell", "command": "echo hi"}))
    code = entrypoint.main(["--result-out", str(out)])
    assert code == 0
    assert json.loads(out.read_text())["result"] == "hi"
    monkeypatch.setenv("MC_WORKER_PAYLOAD", json.dumps({"job_id": "j10", "mode": "shell", "command": "exit 4"}))
    assert entrypoint.main(["--result-stdout"]) == 1
