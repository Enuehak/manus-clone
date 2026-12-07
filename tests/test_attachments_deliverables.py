"""Composer attachments (upload -> computer -> agent) and deliverables (task files on the final answer).
Mock model; MOCK_SCRIPT drives the tools deterministically."""
import json
import os

from fastapi.testclient import TestClient

from app.main import app


def _run(c, frame, n=400):
    frames = []
    with c.websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", **frame})
        for _ in range(n):
            f = ws.receive_json()
            frames.append(f)
            if f["type"] == "stream_end":
                break
    return [f for f in frames if f["type"] == "event"]


def _script(*steps):
    return "Run this task. MOCK_SCRIPT: " + json.dumps([list(s) for s in steps])


def test_upload_is_stored_and_served():
    c = TestClient(app)
    r = c.post("/api/v1/uploads?name=../../evil/notes.txt", content=b"hello upload",
               headers={"content-type": "text/plain"})
    assert r.status_code == 201, r.text
    d = r.json()
    assert d["filename"] == "notes.txt" and d["bytes"] == 12 and d["type"] == "file"
    assert d["path"] == "upload/notes.txt"
    got = c.get(d["asset"])
    assert got.status_code == 200 and got.content == b"hello upload"
    img = c.post("/api/v1/uploads?name=pic.png", content=b"\x89PNG....", headers={"content-type": "image/png"}).json()
    assert img["type"] == "image" and img["content_type"] == "image/png"


def test_upload_rejects_oversize(monkeypatch):
    from app import uploads
    monkeypatch.setattr(uploads, "MAX_BYTES", 10)
    r = TestClient(app).post("/api/v1/uploads?name=big.bin", content=b"x" * 64)
    assert r.status_code == 413


def test_attachment_reaches_the_agent_computer_and_the_user_bubble():
    c = TestClient(app)
    up = c.post("/api/v1/uploads?name=data.csv", content=b"city,pop\nSeoul,9400000\n",
                headers={"content-type": "text/csv"}).json()
    sid = "att" + os.urandom(4).hex()
    evs = _run(c, {"session_id": sid, "message": _script(["shell_exec", {"command": "cat upload/data.csv"}]),
                   "attachments": [{"id": up["id"]}]})
    user = [e["data"] for e in evs if e["event"] == "message" and e["data"]["role"] == "user"]
    assert user and user[0]["attachments"][0]["filename"] == "data.csv"
    assert user[0]["attachments"][0]["asset"] == up["asset"]
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    assert "Seoul,9400000" in json.dumps(called[0]["content"]), called[0]["content"]
    # bound to the session: another session cannot claim it
    other = _run(c, {"session_id": "att-other" + os.urandom(3).hex(), "message": "Write hello",
                     "attachments": [up["id"]]})
    u2 = [e["data"] for e in other if e["event"] == "message" and e["data"]["role"] == "user"]
    assert "attachments" not in u2[0]


def test_agent_note_quotes_small_text_files():
    from app import uploads
    row = {"name": "a.md", "mime": "text/markdown", "size": 5, "path": __file__}
    note = uploads.agent_note([row])
    assert "upload/a.md" in note and "Start of upload/a.md" in note
    assert uploads.agent_note([]) == ""


def test_written_files_are_attached_to_the_final_answer():
    c = TestClient(app)
    sid = "dl" + os.urandom(4).hex()
    evs = _run(c, {"session_id": sid, "message": _script(
        ["file_write", {"path": "report.md", "content": "# Report\nAll good."}],
        ["shell_exec", {"command": "mkdir -p out && printf 'a,b\\n1,2\\n' > out/table.csv && mkdir -p .hidden && echo x > .hidden/x"}])})
    finals = [e["data"] for e in evs if e["event"] == "message" and e["data"]["role"] == "assistant"
              and e["data"].get("attachments")]
    assert finals, [e["data"] for e in evs if e["event"] == "message"]
    cards = finals[-1]["attachments"]
    names = [a["filename"] for a in cards]
    assert names[0] == "report.md" and "table.csv" in names and "x" not in names, names
    md = next(a for a in cards if a["filename"] == "report.md")
    assert md["content_type"] == "text/markdown"
    assert c.get(md["asset"]).content == b"# Report\nAll good."
    lib = c.get("/api/v1/library").json()
    flat = json.dumps(lib)
    assert "report.md" in flat


def test_connector_toggle_switches_a_tool_off():
    c = TestClient(app)
    sid = "tg" + os.urandom(4).hex()
    evs = _run(c, {"session_id": sid, "message": _script(["web_search", {"query": "x"}]),
                   "disabled_tools": ["web_search", "step_complete"]})
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    assert called[0]["function"] == "web_search"
    assert "switched web_search off" in called[0]["content"]["error"]
    from app.main import _disabled
    assert _disabled(["step_complete", "web_search", 3]) == {"web_search"}
