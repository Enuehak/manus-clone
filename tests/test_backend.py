import os, sys, tempfile, time
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), DEFAULT_MODEL="mock", SANDBOX_MODE="local")
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.config import settings
from app.models.providers import detect, BadKey
from app.sandbox.base import pod_manifest

@pytest.mark.parametrize("key,prov", [("sk-ant-api03-x", "anthropic"), ("sk-or-v1-abc", "openrouter"),
    ("AIza" + "a" * 35, "gemini"), ("gsk_abc", "groq"), ("xai-abc", "xai"), ("sk-proj-abc", "openai"),
    ("sk-" + "A" * 48, "openai"), ("sk-" + "a1" * 16, "deepseek"), ("pplx-x", "perplexity")])
def test_detect(key, prov):
    assert detect(key)[0][0] == prov

def test_reject_admin():
    with pytest.raises(BadKey): detect("sk-ant-admin01-x")

def test_single_user_entry(monkeypatch):
    monkeypatch.setattr(settings, "app_token", "")
    c = TestClient(app)
    assert c.get("/api/session").json() == {"configured": False, "requires_token": False}
    r = c.post("/api/session")
    assert r.json() == {"configured": True}
    assert "HttpOnly" in r.headers["set-cookie"]
    assert c.get("/api/session").json() == {"configured": True, "requires_token": False}

def test_single_user_entry_respects_app_token(monkeypatch):
    monkeypatch.setattr(settings, "app_token", "test-only-app-token")
    c = TestClient(app, base_url="https://testserver")
    assert c.get("/api/session").json() == {"configured": False, "requires_token": True}
    assert c.post("/api/session").status_code == 401
    assert c.get("/api/v1/sessions").status_code == 401
    r = c.post("/api/session", headers={"Authorization": "Bearer test-only-app-token"})
    assert r.json() == {"configured": True}
    assert all(flag in r.headers["set-cookie"] for flag in ("HttpOnly", "Secure", "SameSite=strict"))
    assert c.get("/api/session").json() == {"configured": True, "requires_token": True}
    assert c.get("/api/v1/sessions").status_code == 200

def test_pod_manifest_limits():
    p = pod_manifest("sbx-1")
    c = p["spec"]["containers"][0]
    assert c["resources"]["limits"] == {"cpu": "500m", "memory": "1Gi"}
    assert p["spec"]["securityContext"]["runAsNonRoot"] and not p["spec"]["automountServiceAccountToken"]

def _collect(ws, until="stream_end", n=200):
    out = []
    for _ in range(n):
        f = ws.receive_json()
        out.append(f)
        if f["type"] == until: break
    return out

def test_ws_event_stream_and_resume():
    c = TestClient(app)
    with c.websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", "session_id": "s1", "message": "make hello file"})
        frames = _collect(ws)
    evs = [f for f in frames if f["type"] == "event"]
    names = [e["event"] for e in evs]
    for need in ["status_update", "message", "plan", "step", "tool", "thinking", "done"]:
        assert need in names, need
    assert names[0] == "status_update" and names[-1] == "status_update"
    assert evs[-1]["data"]["agent_status"] == "completed"
    for e in evs:
        assert "event_id" in e["data"] and isinstance(e["data"]["timestamp"], int)
    tools = [e["data"] for e in evs if e["event"] == "tool"]
    assert [t["status"] for t in tools] == ["calling", "called", "calling", "called"]
    assert tools[1]["function"] == "file_write" and tools[3]["content"]["console"][0]["output"] == "hi"
    steps = [e["data"]["status"] for e in evs if e["event"] == "step"]
    assert steps == ["running", "completed", "running", "completed"]
    # resume: join with a mid cursor replays only later events
    mid = evs[5]["data"]["event_id"]
    with c.websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r2", "version": 2, "type": "join_session", "session_id": "s1", "last_event_id": mid})
        got = [ws.receive_json() for _ in range(len(evs) - 6 + 1)]
    replay = [g for g in got if g["type"] == "event"]
    assert replay[0]["data"]["event_id"] == evs[6]["data"]["event_id"]

def test_bad_version():
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"type": "chat", "message": "x"})
        assert ws.receive_json()["code"] == 4000
