"""9단계: share links, generated images / slide decks, and the live-view (noVNC) + take-control surface."""
import asyncio
import contextlib
import json
import os
import sqlite3
import uuid
import xml.etree.ElementTree as ET

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.config import settings
from app.db import get_db
from app.events import EVENT_TYPES, streams
from app.sandbox import base
from app.sandbox.base import LIVE_SANDBOXES, LocalSandbox
from app.agent import media, tools

c = TestClient(app)


def run(coro):
    return asyncio.run(coro)


def new_session(title="Shared task") -> str:
    sid = "s" + uuid.uuid4().hex[:12]
    get_db().create_session(title=title, sid=sid)
    return sid


def emit(sid, event, data):
    run(streams.get(sid).emit(event, data))


class Ctx:
    def __init__(self, sid):
        self.sid, self.tool_call_id, self.step_id, self.subagent_id, self.events = sid, "c1", "1", None, []

    async def emit(self, ev, data):
        self.events.append((ev, data))


# --------------------------------------------------------------------------------- share links
def test_share_create_is_idempotent_and_persisted():
    sid = new_session()
    r1 = c.post(f"/api/v1/sessions/{sid}/share")
    assert r1.status_code == 200, r1.text
    j = r1.json()
    assert j["shared"] is True and j["path"] == f"/#/share/{j['token']}"
    assert len(j["token"]) >= 20, j["token"]            # unguessable
    r2 = c.post(f"/api/v1/sessions/{sid}/share")
    assert r2.json()["token"] == j["token"], "re-sharing must not invalidate links already sent"
    assert get_db().get_session(sid)["share_token"] == j["token"]
    assert get_db().get_session(sid)["shared"] == 1


def test_share_unknown_session_404():
    assert c.post("/api/v1/sessions/nope/share").status_code == 404


def test_share_get_returns_masked_events_in_order():
    sid = new_session("Report")
    emit(sid, "message", {"role": "user", "content": "do the thing"})
    emit(sid, "message", {"role": "assistant", "content": "done"})
    tok = c.post(f"/api/v1/sessions/{sid}/share").json()["token"]
    r = c.get(f"/api/v1/share/{tok}")
    assert r.status_code == 200, r.text
    j = r.json()
    assert j["session"]["title"] == "Report" and j["session"]["status"] == "pending"
    got = [e["event"] for e in j["events"]]
    assert got == ["message", "message"], got
    assert [e["data"]["role"] for e in j["events"]] == ["user", "assistant"]
    assert j["count"] == 2 and j["files"] == []


def test_share_masks_credentials_everywhere():
    sid = new_session()
    key = "sk-ant-api03-" + "k" * 30 + "Q7Zx"
    emit(sid, "message", {"role": "user", "content": f"my key {key} and password hunter2islong"})
    emit(sid, "tool", {"tool_call_id": "c9", "function": "file_write", "status": "called",
                       "args": {"path": "a.txt", "api_key": key}, "content": {"content": f"KEY={key}"}})
    tok = c.post(f"/api/v1/sessions/{sid}/share").json()["token"]
    body = c.get(f"/api/v1/share/{tok}").text
    assert key not in body
    assert "sk-a...Q7Zx" in body or "***" in body
    ev = c.get(f"/api/v1/share/{tok}").json()["events"]
    assert ev[1]["data"]["args"]["api_key"] != key, "value under a secret key must be masked"


def test_share_rewrites_file_urls_and_serves_only_its_own_files():
    sid, other = new_session(), new_session()
    d = os.path.join(settings.files_dir, sid)
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "shot.jpg")
    with open(p, "wb") as f:
        f.write(b"\xff\xd8\xff\xe0jpeg")
    fid = get_db().add_file(sid, "shot.jpg", "image/jpeg", p, 8)
    d2 = os.path.join(settings.files_dir, other)
    os.makedirs(d2, exist_ok=True)
    p2 = os.path.join(d2, "secret.txt")
    open(p2, "w").write("other task")
    fid2 = get_db().add_file(other, "secret.txt", "text/plain", p2, 9)
    emit(sid, "tool", {"tool_call_id": "c1", "function": "browser_navigate", "status": "called",
                       "content": {"screenshot_url": f"/api/v1/files/{fid}"}})
    tok = c.post(f"/api/v1/sessions/{sid}/share").json()["token"]
    j = c.get(f"/api/v1/share/{tok}").json()
    url = j["events"][0]["data"]["content"]["screenshot_url"]
    assert url == f"/api/v1/share/{tok}/files/{fid}", url
    assert j["files"][0]["url"] == f"/api/v1/share/{tok}/files/{fid}"
    r = c.get(url)
    assert r.status_code == 200 and r.content.startswith(b"\xff\xd8")
    # a file from another task is not reachable through this token
    assert c.get(f"/api/v1/share/{tok}/files/{fid2}").status_code == 404
    # and the plain authenticated route still needs the app token path (no share token accepted there)
    assert c.get(f"/api/v1/share/bogus/files/{fid}").status_code == 404


def test_share_revoke_stops_the_link():
    sid = new_session()
    emit(sid, "message", {"role": "user", "content": "hi"})
    tok = c.post(f"/api/v1/sessions/{sid}/share").json()["token"]
    assert c.delete(f"/api/v1/sessions/{sid}/share").json()["shared"] is False
    assert c.get(f"/api/v1/share/{tok}").status_code == 404
    assert get_db().session_by_share_token(tok) is None


def test_share_route_needs_no_app_token_but_everything_else_does(monkeypatch):
    sid = new_session()
    tok = c.post(f"/api/v1/sessions/{sid}/share").json()["token"]
    monkeypatch.setattr(settings, "app_token", "secret-token")
    try:
        assert c.get("/api/v1/sessions").status_code == 401
        assert c.get(f"/api/v1/share/{tok}").status_code == 200
        assert c.get(f"/api/v1/share/{tok}").json()["count"] == 0
        assert c.get("/api/v1/share/unknown-token").status_code == 404
    finally:
        monkeypatch.undo()


def test_share_token_is_not_enumerable():
    a, b = new_session(), new_session()
    ta = c.post(f"/api/v1/sessions/{a}/share").json()["token"]
    tb = c.post(f"/api/v1/sessions/{b}/share").json()["token"]
    assert ta != tb and len(ta) == len(tb)


# --------------------------------------------------------------------------------- generate_image
def test_generate_image_chart_saves_file_and_emits_event():
    sid = new_session()
    ctx = Ctx(sid)
    out = run(tools.run_tool(None, "generate_image",
                             {"prompt": "revenue by channel", "title": "Revenue",
                              "data": {"labels": ["Web", "App", "Shop"], "values": [120, 80, 45]}}, ctx))
    assert out["mime"] == "image/svg+xml" and out["kind"] == "chart"
    assert out["url"].startswith("/api/v1/files/")
    f = get_db().get_file(out["file_id"])
    assert f and os.path.exists(f["path"]) and f["size"] > 500
    raw = open(f["path"], "rb").read()
    root = ET.fromstring(raw)                                  # real XML, not a broken string
    assert root.tag.endswith("svg") and root.get("width") == "1200"
    assert b"Web" in raw and b"Shop" in raw
    r = c.get(out["url"])
    assert r.status_code == 200 and r.headers["content-type"].startswith("image/svg+xml")
    assert "inline" in r.headers.get("content-disposition", "")
    ev = ctx.events[-1]
    assert ev[0] == "image_generated"
    assert ev[1]["url"] == out["url"] and ev[1]["tool_call_id"] == "c1" and ev[1]["kind"] == "chart"


def test_generate_image_picks_diagram_and_poster():
    sid = new_session()
    dia = run(tools.generate_image({"prompt": "flow", "steps": ["A", "B", "C"], "title": "Flow"}, Ctx(sid)))
    assert dia["kind"] == "diagram"
    pos = run(tools.generate_image({"prompt": "a calm sunrise", "title": "Morning"}, Ctx(sid)))
    assert pos["kind"] == "poster" and pos["width"] == 1024
    for o in (dia, pos):
        assert ET.fromstring(open(get_db().get_file(o["file_id"])["path"], "rb").read()).tag.endswith("svg")


def test_generate_image_custom_size_and_line_donut():
    sid = new_session()
    for chart in ("line", "donut"):
        o = run(tools.generate_image({"prompt": chart, "width": 640, "height": 400, "chart": chart,
                                      "data": {"labels": ["a", "b"], "values": [3, 7]}}, Ctx(sid)))
        assert (o["width"], o["height"]) == (640, 400)
    o = run(tools.generate_image({"prompt": "x", "width": 99999, "height": 1}, Ctx(sid)))
    assert (o["width"], o["height"]) == (2400, 256), "sizes are clamped"


def test_generate_image_escapes_prompt_markup():
    sid = new_session()
    out = run(tools.generate_image({"prompt": "<script>alert(1)</script> & <b>x</b>", "title": "<img onerror=x>"},
                                   Ctx(sid)))
    raw = open(get_db().get_file(out["file_id"])["path"], "rb").read()
    assert b"<script>" not in raw and b"<img onerror" not in raw
    assert b"&lt;script&gt;" in raw
    ET.fromstring(raw)


def test_generate_image_needs_a_prompt():
    with pytest.raises(ValueError):
        run(tools.generate_image({}, Ctx(new_session())))


def test_generate_image_uses_remote_api_when_configured_then_falls_back(monkeypatch):
    sid = new_session()

    async def fake_remote(prompt, w, h):
        return b"\x89PNG\r\n\x1a\n" + b"0" * 2000, "image/png", "png"

    monkeypatch.setattr(tools, "_remote_image", fake_remote)
    out = run(tools.generate_image({"prompt": "a cat", "title": "Cat"}, Ctx(sid)))
    assert out["mime"] == "image/png" and out["source"] == "api"
    assert get_db().get_file(out["file_id"])["name"].endswith(".png")
    monkeypatch.undo()

    # a configured but unreachable endpoint must still return a usable image
    monkeypatch.setattr(settings, "image_api_url", "http://127.0.0.1:1/t2i")
    monkeypatch.setattr(settings, "image_api_timeout", 2)
    out = run(tools.generate_image({"prompt": "a dog", "title": "Dog"}, Ctx(sid)))
    assert out["mime"] == "image/svg+xml" and out["source"] == "local"
    monkeypatch.undo()


def test_media_helpers_are_deterministic_and_wrap():
    assert media.wrap("one two three four", 7, 2) == ["one two", "three\u2026"]
    a = media.render_image({"prompt": "same", "title": "Same"})["content"]
    b = media.render_image({"prompt": "same", "title": "Same"})["content"]
    assert a == b, "output must not depend on a salted hash()"
    assert media.fmt_num(1500) == "1.5K" and media.fmt_num(2_000_000) == "2M"
    assert media.slug("Q4 Plan / 2026!") == "q4-plan-2026"


def test_tool_routing_finds_image_and_deck_tools():
    assert "generate_image" in tools.tools_for_task("make a chart image of revenue by channel")
    assert "generate_image" in tools.tools_for_task("이지 좀 만들어줘")
    assert "create_slides_doc" in tools.tools_for_task("build a slide deck about Q3")
    assert "create_slides_doc" in tools.tools_for_task("발표 자료 만들어줘")
    assert len(tools.TOOLS) == 24 and {"generate_image", "create_slides_doc", "browser_control",
                                     "browser_inspect", "browser_wait", "browser_scroll", "chaehomdan"} <= tools.TOOLS.keys()
    assert tools.TOOLKIT["generate_image"] == "image" and tools.TOOLKIT["create_slides_doc"] == "deck"


# --------------------------------------------------------------------------------- create_slides_doc
def test_create_slides_from_markdown_registers_file_and_event():
    sid = new_session()
    ctx = Ctx(sid)
    out = run(tools.run_tool(None, "create_slides_doc",
                             {"title": "Q4 Plan",
                              "content": "## Where we are\n- 12k users\n- 4% paid\n\n## What ships\n- App v2\n- Pricing"},
                             ctx))
    assert out["kind"] == "slides" and out["slides"] == 2
    assert out["mime"].startswith("text/html") and out["url"].startswith("/api/v1/files/")
    raw = open(get_db().get_file(out["file_id"])["path"], encoding="utf-8").read()
    assert raw.count('<section class="slide') == 2
    assert "Where we are" in raw and "12k users" in raw
    assert "ArrowRight" in raw, "keyboard navigation must ship with the deck"
    assert out["preview"]["title"] == "Where we are" and out["preview"]["bullets"][0] == "12k users"
    ev = ctx.events[-1]
    assert ev[0] == "artifact" and ev[1]["kind"] == "slides" and ev[1]["slides"] == 2
    r = c.get(out["url"])
    assert r.status_code == 200 and r.text.count("<section") == 2
    assert "inline" in r.headers.get("content-disposition", "")


def test_create_doc_kind_renders_a_document():
    sid = new_session()
    out = run(tools.create_slides_doc({"title": "Weekly note", "kind": "doc",
                                       "content": "# Weekly note\n\nSome **bold** text.\n\n- one\n- two"},
                                      Ctx(sid)))
    assert out["kind"] == "doc"
    raw = open(get_db().get_file(out["file_id"])["path"], encoding="utf-8").read()
    assert "<article class=\"page\">" in raw and "<strong>bold</strong>" in raw and "<li>one</li>" in raw


def test_create_slides_accepts_explicit_slide_list_and_escapes_html():
    sid = new_session()
    out = run(tools.create_slides_doc({"title": "Deck", "slides": [
        {"title": "Intro", "bullets": ["hello", "<img src=x onerror=alert(1)>"]},
        {"title": "Next", "bullets": ["a"]}]}, Ctx(sid)))
    raw = open(get_db().get_file(out["file_id"])["path"], encoding="utf-8").read()
    assert out["slides"] == 2
    assert "<img src=x" not in raw and "&lt;img src=x" in raw


def test_create_slides_needs_something():
    with pytest.raises(ValueError):
        run(tools.create_slides_doc({}, Ctx(new_session())))


def test_markdown_splitter_handles_rules_and_numbered_lists():
    s = media.slides_from_markdown("# Deck\nintro line\n---\n1. first\n2. second\n## Third\n- bullet")
    assert [x["title"] for x in s] == ["Deck", "", "Third"], s
    assert s[1]["bullets"] == ["first", "second"] and s[2]["bullets"] == ["bullet"]


# --------------------------------------------------------------------------------- live view / take control
def test_new_events_are_registered():
    for ev in ("artifact", "image_generated"):
        assert ev in EVENT_TYPES
        run(streams.get(new_session()).emit(ev, {}))


def test_vnc_404_without_a_live_sandbox():
    assert c.get("/api/v1/sandbox/nosuch/vnc").status_code == 404


def test_vnc_local_mode_points_at_take_control():
    sbx = LocalSandbox("vnc" + uuid.uuid4().hex[:6])
    run(sbx.start())
    try:
        assert LIVE_SANDBOXES.get(sbx.sid) is sbx
        j = c.get(f"/api/v1/sandbox/{sbx.sid}/vnc").json()
        assert j["mode"] == "local" and j["interactive"] is True
        assert j["input_url"] == f"/api/v1/sandbox/{sbx.sid}/input"
        assert "noVNC" in j["reason"] and j["viewport"] == {"width": 1280, "height": 800}
    finally:
        run(sbx.stop())
    assert sbx.sid not in LIVE_SANDBOXES
    assert c.get(f"/api/v1/sandbox/{sbx.sid}/vnc").status_code == 404


class _FakeApi:
    def create_namespaced_service(self, *a, **k):
        raise RuntimeError("already exists")


def _fake_k8s(monkeypatch, failing=False):
    class K(base.K8sSandbox):
        def __init__(self):
            self.sid, self.name, self.ns, self.pod_uid = "k1", "sbx-k1", "ns", "uid"
            self.workdir = "/home/agent/work"
            self.api = _FakeApi()

    class CO:
        def create_namespaced_custom_object(self, *a, **k):
            if failing:
                raise RuntimeError("forbidden")
            return {"metadata": {"name": "r"}, "spec": {"host": "sbx-novnc.apps.example.com"}}

    # the kubernetes package is not a test dependency: inject just the surface vnc_info uses
    import sys
    import types
    fake = types.ModuleType("kubernetes")
    fake.client = types.SimpleNamespace(CustomObjectsApi=lambda: CO())
    monkeypatch.setitem(sys.modules, "kubernetes", fake)
    return K()


def test_vnc_k8s_gives_a_novnc_url(monkeypatch):
    k = _fake_k8s(monkeypatch)
    info = run(k.vnc_info())
    assert info["mode"] == "novnc" and info["port"] == 6080
    assert info["url"].startswith("https://sbx-novnc.apps.example.com/vnc.html?autoconnect=1")
    monkeypatch.undo()


def test_vnc_k8s_without_route_falls_back_honestly(monkeypatch):
    k = _fake_k8s(monkeypatch, failing=True)
    info = run(k.vnc_info())
    assert info["mode"] == "screenshot" and info["interactive"] is True
    assert "forbidden" in info["reason"] and "Take control" in info["reason"]
    monkeypatch.undo()


def test_disabling_computer_use_revokes_issued_novnc_url(monkeypatch):
    import sys

    k = _fake_k8s(monkeypatch)
    routes, stopped = set(), []

    class RouteAPI:
        def create_namespaced_custom_object(self, group, version, ns, resource, body):
            name = body["metadata"]["name"]
            routes.add(name)
            return {"spec": {"host": name + ".example.invalid"}}

        def delete_namespaced_custom_object(self, group, version, ns, resource, name):
            routes.remove(name)

    async def disconnect(command):
        stopped.append(command)
        return "__EXIT=0"

    monkeypatch.setattr(sys.modules["kubernetes"].client, "CustomObjectsApi", RouteAPI)
    monkeypatch.setattr(k, "_exec", disconnect)
    monkeypatch.setitem(LIVE_SANDBOXES, k.sid, k)
    url = f"/api/v1/sandbox/{k.sid}/vnc"
    with TestClient(app) as client:
        try:
            old = client.get(url).json()["host"]
            assert old.split(".")[0] in routes
            assert client.patch("/api/v1/settings", json={"computer_use": False}).status_code == 200
            assert not routes and stopped
            assert client.get(url).status_code == 403
            assert client.patch("/api/v1/settings", json={"computer_use": True}).status_code == 200
            assert old != client.get(url).json()["host"]
        finally:
            client.patch("/api/v1/settings", json={"computer_use": True})


class FakeSbx:
    """A sandbox whose browserd call is recorded instead of executed."""
    sid, browser_port, _browserd_ok = "fsbx", 9339, False

    def __init__(self, payload='{"url":"https://example.com/a","title":"A"}'):
        self.cmds = []
        self.payload = payload

    async def write(self, path, content):
        return {"content": content}

    async def shell(self, command, timeout=60):
        self.cmds.append(command)
        return {"exit_code": 0, "output": "__MC_RESULT__" + self.payload + "\n"}

    def browser_lock(self):
        return contextlib.nullcontext()


def _last_action(sbx):
    cmd = [x for x in sbx.cmds if "browserd.py call" in x][-1]
    raw = cmd.split("browserd.py call ", 1)[1]
    body = raw[raw.index("'") + 1:raw.rindex("'")].replace("'\"'\"'", "'")
    return json.loads(body)


def test_input_click_is_forwarded_with_scaled_coordinates():
    sbx = FakeSbx()
    out = run(tools.live_input(sbx, {"action": "click", "nx": 0.5, "ny": 0.25}))
    assert _last_action(sbx) == {"action": "click", "x": 640.0, "y": 200.0}
    assert out["ok"] is True and out["url"] == "https://example.com/a"


def test_input_click_accepts_pixels_and_rejects_missing_coords():
    sbx = FakeSbx()
    run(tools.live_input(sbx, {"action": "click", "x": 100, "y": 40}))
    assert _last_action(sbx)["x"] == 100.0
    with pytest.raises(ValueError):
        run(tools.live_input(sbx, {"action": "click"}))


def test_input_type_key_scroll_navigate_map_to_browserd_actions():
    sbx = FakeSbx()
    run(tools.live_input(sbx, {"action": "type", "text": "hello"}))
    assert _last_action(sbx) == {"action": "type_text", "text": "hello"}
    run(tools.live_input(sbx, {"action": "key", "key": "Enter"}))
    assert _last_action(sbx) == {"action": "key", "key": "Enter"}
    run(tools.live_input(sbx, {"action": "scroll", "dy": 300}))
    a = _last_action(sbx)
    assert a["action"] == "scroll" and a["dy"] == 300.0
    run(tools.live_input(sbx, {"action": "navigate", "url": "https://example.com"}))
    assert _last_action(sbx)["action"] == "navigate"
    with pytest.raises(ValueError):
        run(tools.live_input(sbx, {"action": "teleport"}))


def test_input_endpoint_drives_the_live_sandbox_and_repaints():
    sbx = FakeSbx()
    LIVE_SANDBOXES[sbx.sid] = sbx
    try:
        r = c.post(f"/api/v1/sandbox/{sbx.sid}/input", json={"action": "click", "nx": 0.1, "ny": 0.9})
        assert r.status_code == 200, r.text
        assert r.json()["ok"] is True
        assert _last_action(sbx) == {"action": "click", "x": 128.0, "y": 720.0}
        bad = c.post(f"/api/v1/sandbox/{sbx.sid}/input", json={"action": "teleport"})
        assert bad.status_code == 400
    finally:
        LIVE_SANDBOXES.pop(sbx.sid, None)
    assert c.post(f"/api/v1/sandbox/{sbx.sid}/input", json={"action": "screenshot"}).status_code == 404


def test_takeover_frame_only_reaches_live_input_caller(monkeypatch):
    from app.agent.loop import Runner, runners

    sbx = FakeSbx('{"requires_user":"verification_code","screenshot_path":".mc/shots/1.jpg"}')
    sbx.sid = new_session()

    async def read_frame(_):
        return "/9g="

    sbx.read_b64 = read_frame
    monkeypatch.setitem(LIVE_SANDBOXES, sbx.sid, sbx)
    runner = Runner(sbx.sid, thinking_mode="fast")
    runner.takeover = asyncio.Event()
    runner._takeover_activity = {"kind": "takeover", "step_id": "1", "reason": "captcha"}
    monkeypatch.setitem(runners, sbx.sid, runner)
    response = c.post(f"/api/v1/sandbox/{sbx.sid}/input", json={"action": "screenshot"})
    assert response.json()["screenshot_url"] == "data:image/jpeg;base64,/9g="
    assert runner._takeover_activity["reason"] == "verification_code"
    token = c.post(f"/api/v1/sessions/{sbx.sid}/share").json()["token"]
    shared = c.get(f"/api/v1/share/{token}")
    assert shared.json()["files"] == []
    assert "browser_frame" not in shared.text
    ctx = Ctx(sbx.sid)
    assert "screenshot_url" not in run(tools.browser(sbx, "inspect", {}, ctx))
    assert ctx.events == []


def test_browserd_understands_take_control_actions():
    src = open(os.path.join(os.path.dirname(base.__file__), "browserd.py"), encoding="utf-8").read()
    for action in ('kind == "type_text"', 'kind == "key"', 'kind == "scroll"', 'kind == "back"', 'kind == "reload"'):
        assert action in src, action
