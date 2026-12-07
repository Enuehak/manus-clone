import asyncio
import os
import sqlite3
from contextlib import closing
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db, llm
from app.config import settings
from app.ops import logs, providers, runtime, sqlite, workspaces
from app.sandbox import base


def test_stalled_tasks_fail_without_replaying_actions(tmp_path, monkeypatch):
    state = db.DB(str(tmp_path / "app.db"))
    monkeypatch.setattr(db, "_db", state)
    monkeypatch.setattr(runtime, "runners", {})
    monkeypatch.setattr(runtime, "streams", runtime.streams.__class__())
    monkeypatch.setattr(settings, "ops_stale_seconds", 60)
    for sid in ("orphan", "active", "live", "waiting"):
        state.create_session(sid=sid)
        state.x("UPDATE sessions SET status=?,updated=900 WHERE id=?",
                ("waiting" if sid == "waiting" else "running", sid))
    state.append_event("live", 1, "995000-1", "thinking", {}, 995)

    async def run():
        task = asyncio.create_task(asyncio.Event().wait())
        fresh = asyncio.create_task(asyncio.Event().wait())
        runtime.runners.update(active=SimpleNamespace(task=task), live=SimpleNamespace(task=fresh))
        try:
            await runtime.recover_stale(1000)
            assert state.get_session("orphan")["status"] == "error"
            assert task.cancelling() and not fresh.cancelling()
            await asyncio.gather(task, return_exceptions=True)
            await runtime.recover_stale(1001)
            assert state.get_session("active")["status"] == "error"
            assert [e["event"] for e in state.events_after("active", 0)] == ["error", "status_update"]
            assert state.get_session("live")["status"] == "running"
            assert state.get_session("waiting")["status"] == "waiting"
        finally:
            fresh.cancel()
            await asyncio.gather(fresh, return_exceptions=True)

    asyncio.run(run())


def test_cleanup_keeps_active_workspaces_and_only_reaps_owned_paths(tmp_path, monkeypatch):
    root = tmp_path / "managed"
    root.mkdir(mode=0o700)
    monkeypatch.setattr(workspaces, "workspace_root", lambda: root)
    monkeypatch.setattr(settings, "ops_sandbox_seconds", 60)
    monkeypatch.setattr(settings, "sandbox_mode", "local")
    active, orphan, fresh = (root / f"mc-{name}" for name in ("active", "orphan", "fresh"))
    for path, age in ((active, 800), (orphan, 800), (fresh, 980)):
        path.mkdir()
        os.utime(path, (age, age))
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "mc-link").symlink_to(outside, target_is_directory=True)
    killed = []
    monkeypatch.setattr(base, "kill_workspace_processes", lambda path, **kw: killed.append((path, kw)))
    preview = {"active": {8000: "http://localhost:8000"}, "orphan": {8001: "http://localhost:8001"}}
    monkeypatch.setattr(runtime, "PREVIEWS", preview)
    monkeypatch.setattr(runtime, "LIVE_SANDBOXES", {"active": SimpleNamespace(workdir=str(active))})
    asyncio.run(runtime.cleanup(1000))
    assert killed == [(str(orphan), {"wait": 0, "match_command": False})]
    assert active.exists() and fresh.exists() and not orphan.exists() and outside.exists()
    assert list(preview) == ["active"]


def test_local_sandbox_can_create_and_reap_workspace_without_getuid(tmp_path, monkeypatch):
    monkeypatch.delattr(os, "getuid", raising=False)
    monkeypatch.setattr(workspaces.Path, "home", classmethod(lambda cls: tmp_path))
    monkeypatch.setattr(base, "kill_workspace_processes", lambda *args, **kwargs: None)

    box = base.LocalSandbox("worker")
    path = workspaces.Path(box.workdir)
    assert path.parent == tmp_path / ".mc-workspaces"
    assert path.is_dir()
    os.utime(path, (900, 900))
    workspaces.reap_directories(set(), 1000)
    assert not path.exists()


def test_backup_is_valid_and_retains_only_newest(tmp_path, monkeypatch):
    path = str(tmp_path / "app.db")
    directory = tmp_path / "backup"
    monkeypatch.setattr(settings, "ops_backup_keep", 2)
    monkeypatch.setattr(settings, "ops_min_free_bytes", 0)
    state = db.DB(path)
    with closing(state._conn):
        for now in range(1000, 1003):
            sid = state.create_session(sid=str(now))
            sqlite.create_backup(path, directory, now)
        assert sqlite.create_backup(path, directory, 1003, interval=10) is None
        file, second = sqlite.snapshots(directory)
        assert file.stat().st_mtime == 1002 and second.stat().st_mtime == 1001
        assert file.stat().st_mode & 0o077 == 0
        with closing(sqlite3.connect(file)) as conn:
            assert conn.execute("SELECT id FROM sessions WHERE id=?", (sid,)).fetchone() == (sid,)


@pytest.mark.parametrize("keep", [1, 2])
def test_backup_reclaims_old_snapshots_but_preserves_latest(tmp_path, monkeypatch, keep):
    path = str(tmp_path / "app.db")
    directory = tmp_path / "backup"
    monkeypatch.setattr(settings, "ops_backup_keep", keep)
    monkeypatch.setattr(settings, "ops_min_free_bytes", 0)
    with closing(db.DB(path)._conn) as conn:
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        first = sqlite.create_backup(path, directory, 1000)
        newest = sqlite.create_backup(path, directory, 1001)
        budget = first.stat().st_size if keep == 2 else 0
        monkeypatch.setattr(sqlite.shutil, "disk_usage",
                            lambda _: SimpleNamespace(free=0 if first.exists() else budget))

        if keep == 2:
            result = sqlite.create_backup(path, directory, 1002)
            assert sqlite.snapshots(directory) == [result, newest]
            assert not first.exists()
        else:
            with pytest.raises(OSError, match="insufficient free space"):
                sqlite.create_backup(path, directory, 1002)
            assert sqlite.snapshots(directory) == [newest]


def test_backup_budgets_for_uncheckpointed_wal_before_evicting(tmp_path, monkeypatch):
    db_file = tmp_path / "app.db"
    directory = tmp_path / "backup"
    monkeypatch.setattr(settings, "ops_backup_keep", 2)
    monkeypatch.setattr(settings, "ops_min_free_bytes", 4096)
    state = db.DB(str(db_file))
    with closing(state._conn):
        first = sqlite.create_backup(str(db_file), directory, 1000)
        newest = sqlite.create_backup(str(db_file), directory, 1001)
        state.x("INSERT INTO memories (id,content) VALUES (?,?)", ("wal", "x" * 250_000))
        db_size = db_file.stat().st_size
        wal_size = (tmp_path / "app.db-wal").stat().st_size
        first_size = first.stat().st_size
        assert wal_size > first_size
        before_eviction = db_size + settings.ops_min_free_bytes - 1
        monkeypatch.setattr(sqlite.shutil, "disk_usage", lambda _: SimpleNamespace(
            free=before_eviction if first.exists() else before_eviction + first_size))
        with pytest.raises(OSError, match="insufficient free space"):
            sqlite.create_backup(str(db_file), directory, 1002)
        assert sqlite.snapshots(directory) == [newest, first]


@pytest.mark.parametrize("failure", [None, "db", "disk", "model"])
def test_ready_reports_individual_failures(tmp_path, monkeypatch, failure):
    local = tmp_path if failure != "db" else tmp_path / "missing"
    monkeypatch.setattr(settings, "data_dir", str(local))
    monkeypatch.setattr(settings, "database_url", "")
    monkeypatch.setattr(settings, "ops_min_free_bytes", 0)
    monkeypatch.setattr(settings, "default_model", "ollama_chat/demo")
    monkeypatch.setattr(settings, "llm_fallback_models", "")
    if failure == "db":
        local.mkdir()
    else:
        with closing(db.DB(settings.db_path)._conn):
            pass
    if failure == "disk":
        monkeypatch.setattr(settings, "ops_min_free_bytes", 10**20)

    async def probe(model):
        return failure != "model"

    monkeypatch.setattr(providers, "check_model", probe)
    app = FastAPI()
    app.include_router(runtime.router)
    with TestClient(app) as client:
        assert client.get("/healthz").status_code == 200
        res = client.get("/readyz")
    assert res.status_code == (503 if failure else 200)
    assert res.json()["checks"] == {k: k != failure for k in ("db", "disk", "model")}


def test_provider_failover_keeps_order_and_never_reuses_a_users_key(monkeypatch):
    import litellm

    attempts = []
    monkeypatch.setattr(settings, "default_model", "ollama_chat/primary")
    monkeypatch.setattr(settings, "llm_fallback_models", "ollama_chat/primary, groq/backup, openai/next")

    async def completion(**kw):
        attempts.append((kw["model"], kw["api_key"], kw["api_base"]))
        if kw["model"] == "ollama_chat/primary":
            raise litellm.APIConnectionError(message="offline", model=kw["model"], llm_provider="ollama")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))])

    monkeypatch.setattr(litellm, "acompletion", completion)
    prompt = [{"role": "user", "content": "test"}]
    assert asyncio.run(llm.get_llm().json(prompt)) == {"ok": True}
    assert [m for m, _, _ in attempts] == ["ollama_chat/primary", "groq/backup"]
    assert attempts[1][1:] == (None, None)
    with pytest.raises(llm.ModelRequestError):   # provider errors are wrapped: they can embed keys
        asyncio.run(llm.get_llm("ollama_chat/primary", api_key="fixture", api_base="http://local").complete(prompt))
    assert len(attempts) == 3


@pytest.mark.parametrize(("configured", "listed", "expected"), [
    ("library/lfm3:1.7b", "lfm3:1.7b", True),
    ("lfm3", "registry.ollama.ai/library/lfm3:latest", True),
    ("lfm3", "community/lfm3:latest", False),
    ("library/lfm3:1.7b", "lfm3:latest", False),
])
def test_ollama_probe_normalizes_library_and_default_tag(monkeypatch, configured, listed, expected):
    def respond(request):
        assert request.url.path == "/api/tags"
        return httpx.Response(200, json={"models": [{"name": listed}]})

    client = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: client(transport=httpx.MockTransport(respond), **kw))
    assert asyncio.run(providers.check_model(f"ollama_chat/{configured}")) is expected


def test_provider_probe_uses_an_available_fallback(monkeypatch):
    monkeypatch.setattr(settings, "default_model", "ollama_chat/primary")
    monkeypatch.setattr(settings, "llm_fallback_models", "ollama_chat/next")

    async def probe(model):
        if model == settings.default_model:
            raise httpx.ConnectError("offline")
        return True

    monkeypatch.setattr(providers, "check_model", probe)
    assert asyncio.run(providers.ProviderHealth().ready())


def test_debug_log_rotation(tmp_path, monkeypatch):
    path = tmp_path / "llm.log"
    monkeypatch.setattr(settings, "ops_log_bytes", 1024)
    monkeypatch.setattr(settings, "ops_log_keep", 1)
    for item in ("a", "b", "c"):
        logs.append(str(path), item * 600)
    assert path.read_text() == "c" * 600 + "\n"
    assert (tmp_path / "llm.log.1").read_text() == "b" * 600 + "\n"
    assert not (tmp_path / "llm.log.2").exists()
