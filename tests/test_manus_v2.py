import asyncio
import base64
import errno
import hashlib
import io
import json
import os
import stat
import time
import zipfile
from functools import partial
from pathlib import Path, PurePosixPath
from unittest.mock import AsyncMock
from urllib.parse import urlsplit

import httpx
import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from fastapi.testclient import TestClient

from app.agent.loop import runners
from app.config import settings
from app.db import DB, get_db, set_db
from app.llm import MockLLM
from app.main import app
from app.manus_v2 import common, files, messages, outbound, pending, store, tasks, webhooks
from app.sandbox.base import K8sSandbox, LocalSandbox

ADMIN = {"authorization": "Bearer fixture-app-token"}


@pytest.fixture
def local(tmp_path, monkeypatch):
    previous = get_db()
    set_db(DB(str(tmp_path / "manus.db")))
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "app_token", "fixture-app-token")
    monkeypatch.setattr(settings, "public_base_url", "")
    monkeypatch.setattr(settings, "secret_key", "")
    try:
        with TestClient(app) as client:
            key = issue(client)
            client.headers["x-manus-api-key"] = key
            yield client
    finally:
        set_db(previous)


def issue(client):
    return success(client.post("/api/manus-v2/keys", headers=ADMIN, json={"name": "test integration"}))["key"]


def success(response):
    assert response.status_code == 200, response.text
    value = response.json()
    assert value["ok"] is True and value["request_id"].startswith("req_")
    return value


def failure(response, status, code):
    assert response.status_code == status, response.text
    value = response.json()
    assert value["ok"] is False and value["request_id"].startswith("req_")
    assert value["error"]["code"] == code
    assert value["error"]["message"]


def get(client, method, **params):
    return client.get("/v2/" + method, params=params)


def post(client, method, **data):
    return client.post("/v2/" + method, json=data)


def upload(client, name, data):
    result = success(post(client, "file.upload", filename=name))
    assert result["file"]["status"] == "pending"
    assert result["file"]["created_at"].isdigit()
    assert int(result["upload_expires_at"]) - int(result["file"]["created_at"]) == 180
    assert client.put(result["upload_url"], content=data).status_code == 200
    return result["file"]["id"]


def create(client, **data):
    return success(post(client, "task.create", message={"content": "Write a greeting"}, **data))["task_id"]


def settled(client, sid, status="stopped"):
    deadline = time.monotonic() + 7
    while time.monotonic() < deadline:
        result = success(get(client, "task.detail", task_id=sid))["task"]
        if result["status"] == status:
            return result
        time.sleep(0.08)
    pytest.fail(f"Task did not reach {status!r}: {result['status']!r}")


def test_user_me_and_hashed_key_management(local, monkeypatch):
    profile = success(get(local, "user.me"))
    second = issue(local)
    assert success(local.get("/v2/user.me", headers={"x-manus-api-key": second}))["user_id"] == profile["user_id"]
    assert all(second not in str(tuple(row)) for row in get_db().x("SELECT * FROM manus_resources"))
    values = success(local.get("/api/manus-v2/keys", headers=ADMIN))["data"]
    assert len(values) == 2 and all("key" not in value for value in values)
    second_metadata = get_db().x("SELECT data FROM manus_resources WHERE id=?", (hashlib.sha256(second.encode()).hexdigest(),))
    key_id = json.loads(second_metadata[0]["data"])["id"]
    success(local.delete(f"/api/manus-v2/keys/{key_id}", headers=ADMIN))
    failure(local.get("/v2/user.me", headers={"x-manus-api-key": second}), 401, "unauthenticated")
    failure(local.get("/api/manus-v2/keys"), 401, "unauthenticated")
    monkeypatch.setattr(settings, "app_token", "")
    failure(local.post("/api/manus-v2/keys", headers=ADMIN, json={"name": "blocked"}), 403, "permission_denied")
    assert local.get("/api/v1/sessions").status_code == 200


def test_task_create_and_detail(local):
    sid = create(local, title="Fixed task title", agent_profile="manus-1.6-lite")
    task = settled(local, sid)
    assert task["id"] == sid and task["title"] == "Fixed task title"
    assert task["agent_profile"] == "lite" and task["task_type"] == "standard"
    assert task["created_by_api_key"]["name"] == "test integration"
    assert task["task_url"].endswith("/#/task/" + sid)
    failure(get(local, "task.detail", task_id="absent"), 404, "not_found")
    failure(post(local, "task.create", message={}), 400, "invalid_argument")
    failure(post(local, "task.create", message={"content": "x", "connectors": ["remote"]}), 403, "permission_denied")
    failure(post(local, "task.create", message={"content": "x"}, execution_environment={"device_id": "remote"}), 403, "permission_denied")


def test_task_list_keyset_and_filters(local):
    ids = [create(local, title=title) for title in ("First", "Second", "Third")]
    first = success(get(local, "task.list", limit=2, order="asc"))
    assert [row["id"] for row in first["data"]] == ids[:2] and first["has_more"]
    second = success(get(local, "task.list", limit=2, order="asc", cursor=first["next_cursor"]))
    assert [row["id"] for row in second["data"]] == ids[2:] and not second["has_more"]
    assert "next_cursor" not in second
    failure(get(local, "task.list", order="desc", cursor=first["next_cursor"]), 400, "invalid_argument")
    failure(get(local, "task.list", scope="project"), 400, "invalid_argument")
    matched = success(get(local, "task.list", sort="last_activity", keyword="Second"))
    assert [row["id"] for row in matched["data"]] == [ids[1]]


def test_task_list_messages_cursor_and_start(local):
    sid = create(local)
    settled(local, sid)
    full = success(get(local, "task.listMessages", task_id=sid, order="asc"))["messages"]
    assert full[0]["status_update"]["agent_status"] == "running"
    assert full[1]["user_message"]["content"] == "Write a greeting"
    assert full[-1]["status_update"]["agent_status"] == "stopped"
    first = success(get(local, "task.listMessages", task_id=sid, order="asc", limit=2))
    second = success(get(local, "task.listMessages", task_id=sid, order="asc", limit=2, cursor=first["next_cursor"]))
    assert first["messages"] + second["messages"] == full[:4]
    from_event = success(get(local, "task.listMessages", task_id=sid, order="asc", start_event_id=full[2]["id"]))
    assert from_event["messages"] == full[2:]
    failure(get(local, "task.listMessages", task_id=sid, start_event_id="absent"), 404, "not_found")
    failure(get(local, "task.listMessages", task_id=sid, limit=201), 400, "invalid_argument")


def test_task_structured_output_has_documented_zero_value(local):
    fields = {"name": {"type": "string"}, "age": {"type": ["integer", "null"]}}
    shape = {"type": "object", "properties": fields, "required": list(fields), "additionalProperties": False}
    sid = create(local, structured_output_schema=shape)
    settled(local, sid)
    events = success(get(local, "task.listMessages", task_id=sid))["messages"]
    result = next(e["structured_output_result"] for e in events if e["type"] == "structured_output_result")
    assert result == {"success": False, "value": {"name": "", "age": None},
                      "error": "The task result did not match the requested schema"}
    shape["additionalProperties"] = True
    failure(post(local, "task.create", message={"content": "hello"}, structured_output_schema=shape),
            400, "invalid_argument")


def test_task_uploaded_and_inline_attachments_are_staged(local, monkeypatch):
    fid = upload(local, "source.txt", b"file contents")
    monkeypatch.setattr(messages, "MAX_EMBEDDED_FILE", 5)
    parts = [{"type": "text", "text": "Read attachments"},
             {"type": "file", "file_id": fid},
             {"type": "file", "filename": "inline.txt", "file_data": "data:text/plain;base64,SGVsbG8="}]
    sid = success(post(local, "task.create", message={"content": parts}))["task_id"]
    settled(local, sid)
    events = success(get(local, "task.listMessages", task_id=sid))["messages"]
    attachments = next(e["user_message"]["attachments"] for e in events if e["type"] == "user_message")
    assert [f["path"] for f in attachments] == ["attachments/0/source.txt", "attachments/1/inline.txt"]
    parts[-1]["file_data"] = "data:text/plain;base64,SGVsbG8h"
    failure(post(local, "task.create", message={"content": parts}), 400, "invalid_argument")


def test_attachment_first_creates_private_storage_directories(local):
    assert not files.storage_dir().exists()
    previous_umask = os.umask(0o022)
    try:
        sid = success(post(local, "task.create", message={"content": [
            {"type": "file", "file_data": "data:text/plain;base64,MTIzNA=="},
        ]}))["task_id"]
    finally:
        os.umask(previous_umask)
    settled(local, sid)
    assert stat.S_IMODE(files.storage_dir().stat().st_mode) == 0o700
    assert stat.S_IMODE(files.attachment_dir().stat().st_mode) == 0o700


def test_url_attachment_rejects_short_disk_write(local, monkeypatch):
    async def target(url, **_kwargs):
        return url, {}, {}

    client_class = httpx.AsyncClient
    transport = httpx.MockTransport(lambda _request: httpx.Response(200, content=b"full attachment"))
    real_open = Path.open

    class ShortWriter:
        def __init__(self, output):
            self.output = output

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self.output.close()

        def write(self, data):
            return self.output.write(data[:4])

    def short_open(path, mode="r", *args, **kwargs):
        output = real_open(path, mode, *args, **kwargs)
        if mode == "xb" and path.name.startswith("attachment_"):
            return ShortWriter(output)
        return output

    monkeypatch.setattr(outbound, "target", target)
    monkeypatch.setattr(messages.httpx, "AsyncClient", partial(client_class, transport=transport))
    monkeypatch.setattr(Path, "open", short_open)
    result = post(local, "task.create", message={"content": [
        {"type": "file", "file_url": "https://example.com/input.txt"},
    ]})
    failure(result, 500, "internal")
    assert not list(files.attachment_dir().glob("attachment_*"))


def test_k8s_attachments_are_written_via_pod_exec(tmp_path):
    source = tmp_path / "input.bin"
    payload = b"\x00binary\xff"
    source.write_bytes(payload)
    sandbox = K8sSandbox.__new__(K8sSandbox)
    sandbox.workdir = str(tmp_path / "pod-only-workdir")
    sandbox._exec = AsyncMock(return_value="__EXIT=0")

    asyncio.run(messages.stage(sandbox, [("input.bin", source, "application/octet-stream")]))

    commands = [call.args[0][-1] for call in sandbox._exec.await_args_list]
    assert len(commands) == 2
    assert "mkdir -p attachments/0" in commands[0]
    assert base64.b64encode(payload).decode() in commands[1]
    assert "attachments/0/input.bin" in commands[1]
    assert not (tmp_path / "pod-only-workdir").exists()


@pytest.mark.parametrize("action", ["resume", "delete"])
def test_task_keeps_inputs_while_asking(local, monkeypatch, action):
    original = {"inline.txt": b"hello", "remote.txt": b"remote content", "source.txt": b"uploaded content"}
    staged_turns = []
    real_stage = messages.stage

    async def download(_url, path):
        path.write_bytes(original["remote.txt"])

    async def record_stage(sandbox, attachments):
        await real_stage(sandbox, attachments)
        workdir = Path(sandbox.workdir)
        staged_turns.append((workdir, {
            name: (workdir / messages.attachment_path(index, name)).read_bytes()
            for index, (name, _, _) in enumerate(attachments)
        }))

    async def finish_turn(sid):
        await runners[sid].task
        await asyncio.gather(*tasks._monitors)

    sources = files.attachment_dir()
    monkeypatch.setattr(messages, "remote_file", download)
    monkeypatch.setattr(messages, "stage", record_stage)
    fid = upload(local, "source.txt", original["source.txt"])
    ask = 'MOCK_SCRIPT: [["message_ask_user",{"text":"Continue?"}]]'
    parts = [
        {"type": "text", "text": ask},
        {"type": "file", "filename": "inline.txt", "file_data": "data:text/plain;base64,aGVsbG8="},
        {"type": "file", "file_url": "https://example.com/remote.txt"},
        {"type": "file", "file_id": fid},
    ]
    sid = success(post(local, "task.create", agent_profile="lite", message={"content": parts}))["task_id"]
    settled(local, sid, "waiting")
    local.portal.call(finish_turn, sid)
    first_workspace, first_contents = staged_turns[0]
    assert first_contents == original
    assert not first_workspace.exists()

    if action == "resume":
        files.filepath(fid).unlink()  # An upload can expire while the task waits.
        success(post(local, "task.sendMessage", task_id=sid, message={
            "content": 'MOCK_SCRIPT: [["step_complete",{"result":"Done"}]]'
        }))
        settled(local, sid)
        local.portal.call(finish_turn, sid)
        resumed_workspace, resumed_contents = staged_turns[1]
        assert resumed_workspace != first_workspace
        assert resumed_contents == original
        assert not list(sources.iterdir())
    else:
        assert sorted(path.read_bytes() for path in sources.iterdir()) == sorted(original.values())
        success(post(local, "task.delete", task_id=sid))
        assert not list(sources.iterdir())
        assert files.filepath(fid).read_bytes() == original["source.txt"]


def test_task_send_message_follow_up_and_agent_main(local):
    sid = create(local)
    settled(local, sid)
    result = success(post(local, "task.sendMessage", task_id=sid, message={"content": "Follow up"}))
    assert result["delivery_mode"] == "interrupt" and result["status"] == "delivered"
    settled(local, sid)
    items = success(get(local, "task.listMessages", task_id=sid))["messages"]
    assert any(x.get("user_message", {}).get("content") == "Follow up" for x in items)
    failure(post(local, "task.sendMessage", task_id=sid, message={"content": 123}), 400, "invalid_argument")
    agent = success(get(local, "agent.detail", agent_id="agent-default"))["agent"]
    main = success(post(local, "task.sendMessage", task_id="agent-default-main_task", message={"content": "Hello"}))
    assert main["task_id"] == agent["task_id"]


def test_retained_inputs_share_the_upload_quota(local, monkeypatch):
    monkeypatch.setattr(files, "MAX_STORAGE", 10)
    fid = upload(local, "source.txt", b"1234")
    message = {"content": [
        {"type": "text", "text": 'MOCK_SCRIPT: [["message_ask_user",{"text":"Continue?"}]]'},
        {"type": "file", "file_id": fid},
    ]}
    sid = success(post(local, "task.create", agent_profile="lite", message=message))["task_id"]
    settled(local, sid, "waiting")
    success(post(local, "task.stop", task_id=sid))
    failure(post(local, "task.create", message=message), 429, "resource_exhausted")
    pending_upload = success(post(local, "file.upload", filename="other.txt"))
    failure(local.put(pending_upload["upload_url"], content=b"123"), 429, "resource_exhausted")
    success(post(local, "task.delete", task_id=sid))
    assert local.put(pending_upload["upload_url"], content=b"123").status_code == 200


def test_backend_startup_recovers_quota_from_lost_queued_inputs(local, monkeypatch):
    from app.agent.loop import Runner

    prepared = asyncio.Event()

    async def keep_running(runner, _text, *, prepare, **_options):
        sandbox = LocalSandbox(runner.sid)
        try:
            await prepare(sandbox)
            prepared.set()
            await asyncio.Event().wait()
        finally:
            await sandbox.stop()

    async def wait_for_prepare():
        await asyncio.wait_for(prepared.wait(), timeout=5)

    monkeypatch.setattr(Runner, "run", keep_running)
    monkeypatch.setattr(files, "MAX_STORAGE", 9)
    message = {"content": [{"type": "file", "file_data": "data:text/plain;base64,MTIzNA=="}]}
    sid = success(post(local, "task.create", message=message))["task_id"]
    local.portal.call(wait_for_prepare)
    success(post(local, "task.sendMessage", task_id=sid, delivery_mode="queue", message=message))
    queued, = tasks._queued.pop(sid)
    orphan, = queued["temporary"]
    retained, = set(files.attachment_dir().glob("attachment_*")) - {orphan}
    assert orphan.read_bytes() == retained.read_bytes() == b"1234"

    local.portal.call(tasks.cancel, sid)
    runners.pop(sid)
    with TestClient(app) as restarted:
        restarted.headers.update(local.headers)
        upload(restarted, "new.txt", b"12345")
        assert not orphan.exists()
        assert retained.read_bytes() == b"1234"


@pytest.mark.parametrize("legacy", [False, True])
def test_startup_preserves_attachments_owned_by_another_database(local, monkeypatch, tmp_path, legacy):
    message = {"content": [
        {"type": "text", "text": 'MOCK_SCRIPT: [["message_ask_user",{"text":"Continue?"}]]'},
        {"type": "file", "file_data": "data:text/plain;base64,MTIzNA=="},
    ]}
    sid = success(post(local, "task.create", agent_profile="lite", message=message))["task_id"]
    settled(local, sid, "waiting")

    async def finish_turn():
        await runners[sid].task
        await asyncio.gather(*tasks._monitors)

    local.portal.call(finish_turn)
    retained, = files.storage_dir().rglob("attachment_*")
    original_db = get_db()
    if legacy:
        retained = retained.rename(files.storage_dir() / retained.name)
    monkeypatch.setattr(settings, "database_url", f"sqlite:///{tmp_path / 'other.db'}")
    set_db(None)
    try:
        with TestClient(app) as other:
            other.headers["x-manus-api-key"] = issue(other)
            monkeypatch.setattr(files, "MAX_STORAGE", 4)
            assert retained.read_bytes() == b"1234"
            upload(other, "new.txt", b"1234")
    finally:
        set_db(original_db)

    monkeypatch.setattr(settings, "database_url", f"sqlite:///{original_db.path}")
    set_db(None)
    with TestClient(app) as restarted:
        restarted.headers.update(local.headers)
        success(post(restarted, "task.sendMessage", task_id=sid, message={
            "content": 'MOCK_SCRIPT: [["step_complete",{"result":"Done"}]]',
        }))
        settled(restarted, sid)
        restarted.portal.call(finish_turn)
        assert not list(files.attachment_dir().glob("attachment_*"))
        assert list(files.storage_dir().rglob("attachment_*")) == ([retained] if legacy else [])


def test_both_databases_can_migrate_the_same_legacy_attachment(local, tmp_path):
    original_db = get_db()
    source = store.new_id("attachment")
    legacy = files.filepath(source)
    legacy.write_bytes(b"shared input")
    inputs = [["input.txt", source, "text/plain"]]
    first = original_db.create_session()
    store.put("task_inputs", first, inputs)
    other_db = DB(str(tmp_path / "other.db"))

    try:
        set_db(other_db)
        second = other_db.create_session()
        store.put("task_inputs", second, inputs)
        set_db(original_db)
        with TestClient(app):
            first_copy = files.attachment_dir() / source
            assert first_copy.read_bytes() == b"shared input"
            assert first_copy.samefile(legacy)

        set_db(other_db)
        with TestClient(app) as restarted:
            second_copy = files.attachment_dir() / source
            assert second_copy.read_bytes() == b"shared input"
            assert second_copy != first_copy
            restarted.headers["x-manus-api-key"] = issue(restarted)
            success(post(restarted, "task.delete", task_id=second))
            assert not second_copy.exists()
            assert first_copy.read_bytes() == legacy.read_bytes() == b"shared input"
    finally:
        set_db(original_db)


def test_legacy_attachment_survives_startup_when_copy_runs_out_of_space(local, monkeypatch, caplog):
    source = store.new_id("attachment")
    legacy = files.filepath(source)
    legacy.write_bytes(b"original attachment")
    sid = get_db().create_session()
    store.put("task_inputs", sid, [["input.txt", source, "text/plain"]])
    copyfile = files.shutil.copyfile
    link = os.link
    attempted = []
    staged = []
    stage = messages.stage

    def unavailable_link(src, dst, *args, **kwargs):
        if Path(src) == legacy:
            attempted.append("link")
            raise OSError(errno.EXDEV, "hardlink unavailable")
        return link(src, dst, *args, **kwargs)

    def disk_full(src, dst, *args, **kwargs):
        if Path(src) == legacy:
            attempted.append("copy")
            Path(dst).write_bytes(b"partial copy")
            raise OSError(errno.ENOSPC, "no space left")
        return copyfile(src, dst, *args, **kwargs)

    async def record_stage(sandbox, attachments):
        await stage(sandbox, attachments)
        staged.append((Path(sandbox.workdir) / "attachments/0/input.txt").read_bytes())

    monkeypatch.setattr(os, "link", unavailable_link)
    monkeypatch.setattr(files.shutil, "copyfile", disk_full)
    monkeypatch.setattr(messages, "stage", record_stage)
    with TestClient(app) as restarted:
        assert attempted[:2] == ["link", "copy"]
        assert any(entry.levelname == "WARNING" and source in entry.getMessage() for entry in caplog.records)
        assert not list(files.attachment_dir().glob("attachment_*"))
        restarted.headers.update(local.headers)
        success(post(restarted, "task.sendMessage", task_id=sid, message={"content": "Read the input"}))
        settled(restarted, sid)
    assert staged == [b"original attachment"]
    assert legacy.read_bytes() == b"original attachment"


@pytest.mark.parametrize("migration_fails", [True, False])
def test_retained_legacy_attachment_counts_once_toward_quota(local, monkeypatch, migration_fails):
    source = store.new_id("attachment")
    legacy = files.filepath(source)
    legacy.write_bytes(b"1234")
    files.filepath(store.new_id("attachment")).write_bytes(b"unowned legacy attachment")
    for _ in range(2):
        sid = get_db().create_session()
        store.put("task_inputs", sid, [["input.txt", source, "text/plain"]])

    if migration_fails:
        def disk_full(_legacy, _destination):
            raise OSError(errno.ENOSPC, "no space left")

        monkeypatch.setattr(files, "migrate_attachment", disk_full)

    monkeypatch.setattr(files, "MAX_STORAGE", 5)
    with TestClient(app) as restarted:
        restarted.headers.update(local.headers)
        resolved = files.retained_attachment_filepath(source)
        assert resolved == (legacy if migration_fails else files.attachment_dir() / source)
        assert resolved.read_bytes() == b"1234"
        pending_upload = success(post(restarted, "file.upload", filename="new.txt"))
        failure(restarted.put(pending_upload["upload_url"], content=b"12"), 429, "resource_exhausted")
        assert restarted.put(pending_upload["upload_url"], content=b"1").status_code == 200


def test_failed_attachment_staging_does_not_poison_follow_up(local, monkeypatch):
    stage_file = messages.stage_file

    async def limited_stage(sandbox, relative, stream):
        if len(stream.read(5)) > 4:
            raise OSError("Fixture sandbox storage limit exceeded")
        stream.seek(0)
        await stage_file(sandbox, relative, stream)

    monkeypatch.setattr(messages, "stage_file", limited_stage)
    fid = upload(local, "too-large.txt", b"12345")
    sid = success(post(local, "task.create", message={"content": [{"type": "file", "file_id": fid}]}))["task_id"]
    settled(local, sid, "error")
    events = get_db().events_after(sid, 0)
    assert any("Fixture sandbox storage limit exceeded" in e["data"].get("error", "") for e in events)

    success(post(local, "task.sendMessage", task_id=sid, message={"content": "Continue without the file"}))

    async def finish_turn():
        await runners[sid].task
        await asyncio.gather(*tasks._monitors)

    local.portal.call(finish_turn)
    assert get_db().get_session(sid)["status"] == "completed"
    assert list(files.attachment_dir().glob("attachment_*")) == []


def test_task_stop_and_delete(local, monkeypatch):
    from app.agent.loop import Runner

    async def keep_running(self, text, **kwargs):
        await self.s.emit("message", {"role": "user", "content": text})
        await asyncio.Event().wait()

    monkeypatch.setattr(Runner, "run", keep_running)
    sid = create(local)
    failure(post(local, "task.delete", task_id=sid), 400, "invalid_argument")
    success(post(local, "task.stop", task_id=sid))
    assert settled(local, sid)["status"] == "stopped"
    assert any(e["type"] == "user_stop" for e in success(get(local, "task.listMessages", task_id=sid))["messages"])
    assert success(post(local, "task.delete", task_id=sid))["deleted"] is True
    failure(post(local, "task.stop", task_id=sid), 404, "not_found")
    failure(post(local, "task.delete", task_id=sid), 404, "not_found")
    deleted = success(get(local, "task.list", include_deleted=True))["data"][0]
    assert deleted["status"] == "deleted" and deleted["title"] == "" and deleted["deleted_at"] > 0


def test_task_update_reuses_public_share(local):
    sid = create(local)
    settled(local, sid)
    updated = success(post(local, "task.update", task_id=sid, title="Updated", share_visibility="public", is_archived=True))
    assert updated["task_title"] == "Updated" and updated["share_visibility"] == "public"
    token = urlsplit(updated["share_url"]).fragment.rsplit("/", 1)[-1]
    assert local.get("/api/v1/share/" + token).status_code == 200
    assert success(get(local, "task.detail", task_id=sid))["task"]["is_archived"] is True
    success(post(local, "task.update", task_id=sid, share_visibility="private"))
    assert local.get("/api/v1/share/" + token).status_code == 404
    failure(post(local, "task.update", task_id=sid, share_visibility="team"), 403, "permission_denied")
    failure(post(local, "task.update", task_id=sid), 400, "invalid_argument")


def test_task_confirm_action_once_and_not_for_questions(local):
    sid = create(local)
    settled(local, sid)
    failure(post(local, "task.confirmAction", task_id=sid, event_id="ordinary-question"), 404, "not_found")
    shape = {"type": "object", "properties": {"accept": {"type": "boolean"}}, "required": ["accept"]}
    local.portal.call(partial(pending.register_pending_action, sid, "pending-test", "terminalExecute", shape))
    events = success(get(local, "task.listMessages", task_id=sid))["messages"]
    assert events[0]["status_update"]["status_detail"]["waiting_for_event_id"] == "pending-test"
    failure(post(local, "task.confirmAction", task_id=sid, event_id="pending-test", input={"accept": "yes"}), 400, "invalid_argument")
    assert success(post(local, "task.confirmAction", task_id=sid, event_id="pending-test", input={"accept": False}))["confirmed"]
    settled(local, sid)
    assert any(e.get("user_message", {}).get("content") == '{"accept": false}'
               for e in success(get(local, "task.listMessages", task_id=sid))["messages"])
    failure(post(local, "task.confirmAction", task_id=sid, event_id="pending-test"), 404, "not_found")


def test_project_create_list_detail_update_and_task(local):
    project = success(post(local, "project.create", name="Workspace", instruction="Respond concisely"))["project"]
    pid = project["id"]
    assert success(get(local, "project.list"))["data"] == [project]
    assert success(get(local, "project.detail", project_id=pid))["project"] == project
    new = success(post(local, "project.update", project_id=pid, name="Changed", skill_ids=[]))["project"]
    assert new["name"] == "Changed" and new["instruction"] == "Respond concisely"
    sid = create(local, project_id=pid)
    assert settled(local, sid)["task_type"] == "project"
    failure(post(local, "project.create", name=""), 400, "invalid_argument")
    failure(post(local, "project.list"), 400, "invalid_argument")
    failure(get(local, "project.detail", project_id="absent"), 404, "not_found")
    failure(post(local, "project.update", project_id=pid), 400, "invalid_argument")
    failure(post(local, "project.update", project_id=pid, connector_ids=["remote"]), 403, "permission_denied")


def test_file_upload_and_project_file_methods(local):
    failure(post(local, "file.upload", filename="invalid.sh"), 400, "invalid_argument")
    pending = success(post(local, "file.upload", filename="input.txt"))
    invalid_url = pending["upload_url"] + "-invalid"
    failure(local.put(invalid_url, content=b"bad"), 403, "permission_denied")
    fid = upload(local, "input.txt", b"test content")
    pid = success(post(local, "project.create", name="Files"))["project"]["id"]
    failure(post(local, "project.addFile", project_id=pid, file_id=pending["file"]["id"]), 400, "invalid_argument")
    first = success(post(local, "project.addFile", project_id=pid, file_id=fid))["file"]
    second = success(post(local, "project.addFile", project_id=pid, file_id=fid, filename="renamed.txt"))["file"]
    assert second["filename"] == "renamed.txt" and second["bytes"] == "12"
    page1 = success(get(local, "project.listFiles", project_id=pid, limit=1))
    assert page1["data"] == [second]
    page2 = success(get(local, "project.listFiles", project_id=pid, limit=1, cursor=page1["next_cursor"]))
    assert page2["data"] == [first] and not page2["has_more"]
    failure(get(local, "project.listFiles", project_id=pid, cursor="garbage"), 400, "invalid_argument")
    failure(post(local, "project.deleteFile", project_id=pid, file_id=fid), 404, "not_found")
    success(post(local, "project.deleteFile", project_id=pid, file_id=first["id"]))
    assert success(get(local, "project.listFiles", project_id=pid))["data"] == [second]


def package(entry="hello/SKILL.md"):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr(entry, "---\nname: Hello\ndescription: A fixture skill\n---\nGreetings.")
    return stream.getvalue()


def test_enabled_skill_stages_bundle_and_mentions_its_directory(local, monkeypatch):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("hello/SKILL.md", "---\nname: Hello\n---\nRead refs/data.txt.")
        archive.writestr("hello/refs/data.txt", "bundle reference")
    fid = upload(local, "skill.zip", stream.getvalue())
    skill = success(post(local, "skill.upload", file_id=fid))["skill"]
    path = f"skills/{skill['id']}/hello"
    staged = {}
    prompts = []
    complete = MockLLM.complete

    async def inspect(llm, dialogue):
        prompts.append(dialogue[1]["content"])
        return await complete(llm, dialogue)

    read = LocalSandbox.read

    async def record(sandbox, relative):
        result = await read(sandbox, relative)
        staged[relative] = result["content"]
        return result

    monkeypatch.setattr(MockLLM, "complete", inspect)
    monkeypatch.setattr(LocalSandbox, "read", record)
    script = json.dumps([["file_read", {"path": f"{path}/refs/data.txt"}]])
    sid = success(post(local, "task.create", agent_profile="lite", message={
        "content": f"MOCK_SCRIPT: {script}", "enable_skills": [skill["id"]],
    }))["task_id"]
    settled(local, sid)
    assert staged.get(f"{path}/refs/data.txt") == "bundle reference"
    assert any(f"Skill Hello (files: {path}/):" in prompt and "Read refs/data.txt." in prompt
               for prompt in prompts)


@pytest.mark.parametrize("sandbox_type", [LocalSandbox, K8sSandbox])
def test_skill_bundle_preserves_file_permissions(tmp_path, sandbox_type):
    source = tmp_path / "skill.zip"
    with zipfile.ZipFile(source, "w") as archive:
        archive.writestr("SKILL.md", "---\nname: Hello\n---\nGreetings.")
        for name, mode in (("run script.sh", 0o4751), ("refs/data.txt", 0o640)):
            entry = zipfile.ZipInfo(name)
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | mode) << 16
            archive.writestr(entry, "fixture")

    workspace = tmp_path / "workspace"
    workspace.mkdir()
    sandbox = sandbox_type.__new__(sandbox_type)
    sandbox.workdir = str(workspace)

    async def pod_exec(command):
        process = await asyncio.create_subprocess_exec(*command, stdout=asyncio.subprocess.PIPE)
        output, _ = await process.communicate()
        return output.decode()

    if sandbox_type is K8sSandbox:
        sandbox._exec = pod_exec

    destination = PurePosixPath("skills/hello")
    asyncio.run(messages.stage_skills(sandbox, [(source, destination)]))
    assert stat.S_IMODE((workspace / destination / "run script.sh").stat().st_mode) == 0o751
    assert stat.S_IMODE((workspace / destination / "refs/data.txt").stat().st_mode) == 0o640


def test_skill_list_detail_upload(local):
    data = package()
    fid = upload(local, "skill.zip", data)
    result = success(post(local, "skill.upload", file_id=fid))
    skill = result["skill"]
    assert result["created"] and skill["name"] == "Hello" and skill["owner_type"] == "personal"
    assert success(get(local, "skill.list"))["data"] == [skill]
    info = success(get(local, "skill.detail", skill_id=skill["id"]))
    assert info["skill"] == skill
    dl = info["download_info"]["download_url"]
    assert local.get(dl).content == data
    failure(local.get(dl + "bad"), 404, "not_found")
    failure(get(local, "skill.detail", skill_id="absent"), 404, "not_found")
    failure(get(local, "skill.list", scope="team"), 403, "permission_denied")
    failure(post(local, "skill.upload", file_id=fid), 409, "already_exists")
    assert not success(post(local, "skill.upload", file_id=fid, overwrite=True))["created"]
    failure(post(local, "skill.upload", file_id=fid, scope="team"), 403, "permission_denied")
    malicious = upload(local, "bad.zip", package("../SKILL.md"))
    failure(post(local, "skill.upload", file_id=malicious), 400, "invalid_argument")


def test_agent_list_detail_update(local):
    agent, = success(get(local, "agent.list"))["data"]
    assert success(get(local, "agent.detail", agent_id=agent["id"]))["agent"] == agent
    changed = success(post(local, "agent.update", agent_id=agent["id"], nickname="Helper", about="Local assistant"))["agent"]
    assert changed["nickname"] == "Helper" and changed["about"] == "Local assistant"
    assert changed["task_id"] == agent["task_id"]
    assert success(get(local, "task.detail", task_id="agent-default-main_task"))["task"]["id"] == agent["task_id"]
    failure(post(local, "agent.list"), 400, "invalid_argument")
    failure(get(local, "agent.detail", agent_id="absent"), 404, "not_found")
    failure(post(local, "agent.update", agent_id="absent"), 404, "not_found")


def test_webhook_methods_signature_and_lifecycle(local, monkeypatch):
    deliveries = []
    real_send = webhooks.send

    async def target(_url):
        return "https://example.com", {}, {}

    def mock_client(**kwargs):
        return client_class(transport=httpx.MockTransport(capture), **kwargs)

    def capture(request):
        deliveries.append((request.headers, request.content))
        return httpx.Response(200)

    client_class = httpx.AsyncClient
    monkeypatch.setattr(outbound, "target", target)
    monkeypatch.setattr(webhooks.httpx, "AsyncClient", mock_client)
    url = "https://example.com/hooks?project=local"
    key_result = success(get(local, "webhook.publicKey"))
    assert key_result["algorithm"] == "RSA-SHA256"
    failure(local.get("/v2/webhook.publicKey", headers={"x-manus-api-key": "invalid"}), 401, "unauthenticated")
    failure(post(local, "webhook.create", url="http://localhost"), 400, "invalid_argument")
    hook = success(post(local, "webhook.create", url=url))["webhook"]
    assert success(get(local, "webhook.list"))["data"] == [hook]
    assert json.loads(deliveries[0][1])["event_type"] == "ping"
    sid = create(local, title="Hook job", agent_profile="lite")
    settled(local, sid)
    waiting = success(post(local, "task.create", agent_profile="lite", message={"content":
        'Run this task. MOCK_SCRIPT: [["message_ask_user",{"text":"Which input?"}]]'}))["task_id"]
    settled(local, waiting, "waiting")
    success(post(local, "task.delete", task_id=sid))
    end = time.monotonic() + 3
    while len(deliveries) < 6 and time.monotonic() < end:
        time.sleep(0.03)
    public = serialization.load_pem_public_key(key_result["public_key"].encode())
    payloads = []
    for headers, body in deliveries:
        timestamp = headers["x-webhook-timestamp"]
        assert abs(int(timestamp) - time.time()) < 300
        signature = base64.b64decode(headers["x-webhook-signature"])
        digest = hashlib.sha256(body).hexdigest()
        public.verify(signature, f"{timestamp}.{url}.{digest}".encode(), padding.PKCS1v15(), hashes.SHA256())
        with pytest.raises(InvalidSignature):
            public.verify(signature, f"{timestamp}.{url}.tampered".encode(), padding.PKCS1v15(), hashes.SHA256())
        payloads.append(json.loads(body))
    assert {p["task_detail"]["stop_reason"] for p in payloads if p["event_type"] == "task_stopped"} == {"finish", "ask"}
    assert any(p["event_type"] == "task_created" for p in payloads)
    assert any(p["event_type"] == "task_deleted" for p in payloads)
    success(post(local, "webhook.delete", webhook_id=hook["id"]))
    failure(post(local, "webhook.delete", webhook_id=hook["id"]), 404, "not_found")
    assert success(get(local, "webhook.list"))["data"] == []
    assert webhooks.send is real_send


def test_per_user_shared_rate_buckets(local):
    second = issue(local)
    pid = success(post(local, "project.create", name="Initial"))["project"]["id"]
    for _ in range(99):
        success(get(local, "project.detail", project_id=pid))
    success(local.get("/v2/project.list", headers={"x-manus-api-key": second}))
    failure(get(local, "project.list"), 429, "rate_limited")
    for _ in range(10):
        failure(post(local, "skill.upload", file_id="absent"), 400, "invalid_argument")
    failure(post(local, "skill.upload", file_id="absent"), 429, "resource_exhausted")
    for _ in range(30):
        failure(post(local, "project.addFile", project_id=pid, file_id="absent"), 400, "invalid_argument")
    failure(post(local, "project.deleteFile", project_id=pid, file_id="absent"), 429, "resource_exhausted")


def test_unknown_method_and_internal_wrapper(local, monkeypatch):
    failure(get(local, "missing.method"), 404, "not_found")

    async def fails(*args):
        raise RuntimeError("not sent to the caller")

    monkeypatch.setitem(common.methods, "user.me", ("GET", 100, fails))
    failure(get(local, "user.me"), 500, "internal")
