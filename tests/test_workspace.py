import asyncio
import base64
import sqlite3
import time
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.agent import loop
from app.agent.loop import relevant_memory
from app.agent.tools import save_generated, save_screenshot
from app.config import settings
from app.db import DB, get_db, set_db
from app.events import streams
from app.main import app


@pytest.fixture
def workspace(tmp_path):
    original = get_db()
    database = DB(str(tmp_path / "workspace.db"))
    set_db(database)
    try:
        yield TestClient(app), database
    finally:
        for row in database.x("SELECT id FROM sessions"):
            streams.drop(row["id"])
        set_db(original)


def test_projects_crud_move_and_persistence(workspace):
    client, db = workspace
    assert client.post("/api/v1/projects", json={"name": " "}).status_code == 422
    response = client.post("/api/v1/projects", json={"name": " 회의 자료 "})
    assert response.status_code == 201
    pid = response.json()["id"]
    assert response.json()["name"] == "회의 자료"
    assert client.patch(f"/api/v1/projects/{pid}", json={"name": "새 자료"}).json()["name"] == "새 자료"
    assert client.get("/api/v1/projects").json()[0]["name"] == "새 자료"
    path = "/api/v1/sessions"
    sid = client.post(path, json={"title": "기존 작업"}).json()["id"]
    attached = client.post(path, json={"title": "새 작업", "project_id": pid})
    assert attached.status_code == 201
    assert attached.json()["project_id"] == pid
    task = f"{path}/{sid}"
    assert client.patch(task, json={"project_id": "missing"}).status_code == 404
    assert client.patch(task, json={"project_id": pid}).json()["project_id"] == pid
    reopened = DB(db.path)
    assert reopened.get_session(sid)["project_id"] == pid
    assert client.patch(task, json={"project_id": None}).json()["project_id"] is None
    assert client.delete(f"/api/v1/projects/{pid}").status_code == 204
    assert client.get("/api/v1/projects").json() == []
    assert client.get(f"{path}/{attached.json()['id']}").json()["project_id"] is None


def test_task_menu_renames_pins_favorites_shares_and_deletes(workspace):
    client, db = workspace
    sid = db.create_session("first")
    other = db.create_session("second")
    task = f"/api/v1/sessions/{sid}"
    db.set_automatic_title(sid, "First automatic title")
    result = client.patch(task, json={"title": "Manual", "pinned": True, "favorite": True}).json()
    assert result["title"] == "Manual" and result["favorite"] and result["pinned"]
    assert not db.set_automatic_title(sid, "Later automatic title")
    assert db.events_after(sid, 0)[0]["data"]["title"] == "Manual"
    assert [s["id"] for s in client.get("/api/v1/sessions").json()] == [sid, other]
    share = client.post(task + "/share").json()
    public = "/api/v1/share/" + share["token"]
    assert client.get(public).json()["session"]["title"] == "Manual"
    assert client.delete(task + "/share").status_code == 200
    assert client.get(public).status_code == 404
    share = client.post(task + "/share").json()
    assert client.delete(task).status_code == 204
    assert client.get("/api/v1/share/" + share["token"]).status_code == 404
    assert client.get(task).status_code == 404
    with client.websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"type": "join_session", "version": 2, "session_id": sid})
        assert ws.receive_json()["code"] == 404
    assert client.get(task).status_code == 404


def test_delete_task_removes_generated_files_and_screenshots(workspace, tmp_path, monkeypatch):
    client, db = workspace
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    sid = db.create_session()
    other = db.create_session()
    artifact = save_generated(sid, "report.txt", b"report", "text/plain")
    screenshot = save_screenshot(sid, base64.b64encode(b"screenshot").decode())
    retained = save_generated(other, "report.txt", b"other report", "text/plain")
    screenshot_id = screenshot.rsplit("/", 1)[1]
    paths = list((tmp_path / "files" / sid).iterdir())
    assert len(paths) == 2

    assert client.delete(f"/api/v1/sessions/{sid}").status_code == 204
    assert all(not path.exists() for path in paths)
    assert db.get_file(artifact["file_id"]) is None
    assert db.get_file(screenshot_id) is None
    assert (tmp_path / "files" / other / retained["filename"]).read_bytes() == b"other report"


@pytest.mark.parametrize("use_fts", [True, False])
def test_deleted_task_memory_is_not_supplied_to_planner(workspace, use_fts):
    client, db = workspace
    if use_fts and not db.fts:
        pytest.skip("SQLite does not support FTS5")
    db.fts = use_fts
    sid = db.create_session()
    other = db.create_session()
    removed = db.add_memory("task_result", "Northern Forecast: deleted result", sid)
    retained = db.add_memory("task_result", "Northern Forecast: retained result", other)
    preference = db.add_memory("preference", "Northern Forecast: global preference")

    def planner_memory():
        query = "Northern Forecast"
        return {row["id"] for row in relevant_memory(query, db.search_memory(query))}

    assert planner_memory() == {removed, retained, preference}
    assert client.delete(f"/api/v1/sessions/{sid}").status_code == 204
    assert planner_memory() == {retained, preference}
    assert removed not in {row["id"] for row in db.list_memories()}
    if use_fts:
        assert not db.x("SELECT id FROM memories_fts WHERE id=?", (removed,))


def test_task_result_is_searchable_by_title_renamed_during_run(workspace, monkeypatch):
    _, db = workspace
    sid = db.create_session()

    async def plan(_):
        return {"title": "Obsolete Label", "steps": [{"description": "Independent step"}]}

    async def start():
        return {}

    async def stop():
        pass

    async def step(*_):
        db.update_session(sid, title="Borealis Ledger", manual_title=True)
        return True, "Synthetic summary"

    monkeypatch.setattr(loop, "get_llm", lambda *a, **kw: SimpleNamespace(model="mock", json=plan))
    monkeypatch.setattr(loop, "make_sandbox", lambda _: SimpleNamespace(start=start, stop=stop))
    monkeypatch.setattr(loop.Runner, "_step", step)
    async def run():
        await loop.Runner(sid, thinking_mode="fast").run("Do the task")

    asyncio.run(run())

    rows = relevant_memory("Borealis Ledger", db.search_memory("Borealis Ledger"))
    assert len(rows) == 1
    assert rows[0]["session_id"] == sid and rows[0]["content"].startswith("Borealis Ledger: ")
    assert not db.search_memory("Obsolete Label")


def test_search_title_and_message_content(workspace):
    client, db = workspace
    sid = db.create_session("Straße % 이름")
    db.append_event(sid, 1, "1-1", "message", {"role": "user", "content": "내용 속 검색어"}, time.time())
    db.append_event(sid, 2, "1-2", "tool", {"content": "not a message"}, time.time())
    def search(q):
        return client.get("/api/v1/search", params={"q": q}).json()
    assert search("STRASSE")[0]["id"] == sid
    assert search("%")[0]["id"] == sid
    assert search("검색어")[0]["snippet"] == "내용 속 검색어"
    assert search("not a message") == []
    assert search(" ") == []
    client.delete(f"/api/v1/sessions/{sid}")
    assert search("검색어") == []


def test_library_artifacts_only_and_favorite(workspace, tmp_path):
    client, db = workspace
    sid = db.create_session("문서 작업")
    path = tmp_path / "made.txt"
    path.write_text("preview text")
    fid = db.add_file(sid, "made.txt", "text/plain", str(path), path.stat().st_size)
    screenshot = db.add_file(sid, "browser.jpg", "image/jpeg", str(path), 12, kind="screenshot")
    library = "/api/v1/library"
    result = client.get(library).json()
    assert [row["id"] for row in result] == [fid]
    assert result[0]["session_title"] == "문서 작업" and "path" not in result[0]
    assert client.get(f"/api/v1/files/{fid}").text == "preview text"
    preview = client.get(f"/api/v1/files/{fid}", params={"preview": 1})
    assert preview.text == "preview text"
    assert "default-src 'none'" in preview.headers["content-security-policy"]
    assert "sandbox allow-scripts" in preview.headers["content-security-policy"]
    assert client.patch(f"{library}/{screenshot}", json={"favorite": True}).status_code == 404
    assert client.patch(f"{library}/{fid}", json={"favorite": True}).json()["favorite"]
    assert DB(db.path).library_files()[0]["favorite"]
    client.delete(f"/api/v1/sessions/{sid}")
    assert client.get(library).json() == []
    assert client.get(f"/api/v1/files/{fid}").status_code == 404


def test_workspace_migrates_existing_sqlite(tmp_path):
    path = str(tmp_path / "old.db")
    with sqlite3.connect(path) as connection:
        connection.executescript("""
            CREATE TABLE sessions (id TEXT PRIMARY KEY, title TEXT, status TEXT, model_id TEXT,
                created REAL, updated REAL, shared INTEGER DEFAULT 0, share_token TEXT);
            CREATE TABLE files (id TEXT PRIMARY KEY, session_id TEXT, name TEXT, mime TEXT, path TEXT, size INTEGER, created REAL);
            INSERT INTO sessions VALUES ('old', 'Legacy', 'completed', NULL, 0, 0, 0, NULL);
            INSERT INTO files VALUES ('artifact', 'old', 'legacy.txt', 'text/plain', '', 0, 0);
            INSERT INTO files VALUES ('browser', 'old', 'shot_0102030405.jpg', 'image/jpeg', '', 0, 0);
        """)
    db = DB(path)
    assert db.get_session("old")["title"] == "Legacy"
    assert db.get_session("old")["project_id"] is None
    assert [row["id"] for row in db.library_files()] == ["artifact"]
    assert DB(path).get_file("browser")["kind"] == "screenshot"
