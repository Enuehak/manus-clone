"""Model picker: per-provider depth recommendations, the stored placement, routing by thinking mode,
the `model_choices` / `model_tiers` events and their replay. Provider calls are a fake verifier."""
import json, os, sqlite3, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")
import pytest
from fastapi.testclient import TestClient
from app.main import app, _llm_for
from app.models import keychat, tiers
from app.db import DB, get_db

KEY = "AIza" + "FakeKeyForTests0123456789abcdefgh" + "k9Qz"      # 39 chars, Gemini shape, not a real key

GEMINI = ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash",
          "gemini-2.0-flash-lite", "gemini-3-pro-preview", "gemini-flash-latest", "gemma-3-27b-it",
          "gemini-embedding-001", "text-embedding-004", "gemini-2.5-flash-preview-tts", "gemini-2.5-flash-image",
          "imagen-4.0-generate-001", "veo-3.0-generate-001", "gemini-2.5-flash-native-audio-latest", "aqa",
          "gemini-2.5-computer-use-preview-10-2025", "gemini-2.0-flash-live-001"]
OPENAI = ["gpt-4o", "gpt-4o-mini", "gpt-4.1", "gpt-4.1-mini", "gpt-4.1-nano", "gpt-5", "gpt-5-mini", "gpt-5-nano",
          "gpt-5-pro", "o3", "o4-mini", "gpt-4o-2024-08-06", "gpt-3.5-turbo", "gpt-5-chat-latest",
          "text-embedding-3-small", "whisper-1", "tts-1", "dall-e-3", "gpt-image-1", "omni-moderation-latest",
          "gpt-4o-realtime-preview", "gpt-4o-audio-preview", "gpt-3.5-turbo-instruct", "davinci-002", "sora-2",
          "gpt-4o-mini-tts", "gpt-4o-transcribe"]
ANTHROPIC = ["claude-opus-4-1-20250805", "claude-opus-4-20250514", "claude-sonnet-4-5-20250929",
             "claude-sonnet-4-20250514", "claude-3-7-sonnet-20250219", "claude-haiku-4-5-20251001",
             "claude-3-5-haiku-20241022", "claude-3-haiku-20240307"]
GROQ = ["llama-3.3-70b-versatile", "llama-3.1-8b-instant", "openai/gpt-oss-120b", "openai/gpt-oss-20b",
        "moonshotai/kimi-k2-instruct", "qwen/qwen3-32b", "meta-llama/llama-4-scout-17b-16e-instruct", "groq/compound",
        "whisper-large-v3", "whisper-large-v3-turbo", "meta-llama/llama-guard-4-12b", "playai-tts",
        "meta-llama/llama-prompt-guard-2-86m"]
OPENROUTER = ["anthropic/claude-opus-4.1", "anthropic/claude-sonnet-4.5", "anthropic/claude-haiku-4.5",
              "openai/gpt-5", "openai/gpt-5-mini", "openai/gpt-5-nano", "google/gemini-2.5-pro",
              "google/gemini-2.5-flash", "google/gemini-2.5-flash-lite", "meta-llama/llama-3.3-70b-instruct:free",
              "deepseek/deepseek-r1", "x-ai/grok-4", "openai/text-embedding-3-small", "google/gemini-2.5-flash-image"]


@pytest.fixture(autouse=True)
def clean_keys():
    get_db().x("DELETE FROM api_keys")
    yield
    get_db().x("DELETE FROM api_keys")


async def ok_gemini(key, cands, base_url=None):
    return "gemini", list(GEMINI)


def _collect(ws, n=260):
    out = []
    for _ in range(n):
        f = ws.receive_json()
        out.append(f)
        if f["type"] == "stream_end":
            break
    return out


def _paste(sid, monkeypatch, message=None):
    monkeypatch.setattr(keychat, "verify", ok_gemini)
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", "session_id": sid,
                      "message": message or f"register this api key {KEY}"})
        return _collect(ws)


def _events(frames, name):
    return [f["data"] for f in frames if f.get("event") == name]


# ---------------------------------------------------------------- recommendation rules
@pytest.mark.parametrize("provider,models,want", [
    ("gemini", GEMINI, ("gemini-2.5-flash-lite", "gemini-2.5-flash", "gemini-2.5-pro")),
    ("openai", OPENAI, ("gpt-5-nano", "gpt-5-mini", "gpt-5")),
    ("anthropic", ANTHROPIC, ("claude-haiku-4-5-20251001", "claude-sonnet-4-5-20250929", "claude-opus-4-1-20250805")),
    ("groq", GROQ, ("llama-3.1-8b-instant", "llama-3.3-70b-versatile", "openai/gpt-oss-120b")),
    ("openrouter", OPENROUTER, ("openai/gpt-5-nano", "openai/gpt-5-mini", "openai/gpt-5")),
])
def test_recommend_per_provider(provider, models, want):
    rec = tiers.recommend(provider, models)
    assert (rec["fast"], rec["balanced"], rec["deep"]) == want
    assert all(m in models for m in rec.values())


@pytest.mark.parametrize("models,count", [(GEMINI, 8), (OPENAI, 14), (ANTHROPIC, 8), (GROQ, 8), (OPENROUTER, 12)])
def test_non_chat_models_are_left_out(models, count):
    usable = tiers.chat_models(models)
    assert len(usable) == count
    bad = ("embed", "tts", "whisper", "image", "imagen", "veo", "sora", "dall-e", "moderation", "guard",
           "audio", "realtime", "transcribe", "davinci", "live", "computer-use", "aqa")
    assert not [m for m in usable if any(b in m for b in bad)]


def test_missing_depth_takes_the_nearest_one():
    assert tiers.recommend("gemini", ["gemini-2.5-flash-lite", "gemini-2.5-pro"]) == {
        "fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash-lite", "deep": "gemini-2.5-pro"}
    assert tiers.recommend("openai", ["gpt-4o", "gpt-4o-mini"]) == {
        "fast": "gpt-4o-mini", "balanced": "gpt-4o-mini", "deep": "gpt-4o"}
    assert tiers.recommend("anthropic", ["claude-sonnet-4-5"]) == dict.fromkeys(tiers.TIERS, "claude-sonnet-4-5")
    assert tiers.recommend("openai", ["whisper-1", "tts-1"]) == dict.fromkeys(tiers.TIERS, None)
    assert tiers.recommend("openai", []) == dict.fromkeys(tiers.TIERS, None)


def test_stable_beats_preview_and_newer_beats_older():
    rec = tiers.recommend("gemini", ["gemini-3-pro-preview", "gemini-2.5-pro", "gemini-1.5-pro"])
    assert rec["deep"] == "gemini-2.5-pro"
    assert tiers.recommend("gemini", ["gemini-3-pro-preview"])["deep"] == "gemini-3-pro-preview"
    assert tiers.recommend("gemini", ["gemma-3-27b-it", "gemini-2.0-flash"])["balanced"] == "gemini-2.0-flash"


# ---------------------------------------------------------------- storage + routing
def test_db_adds_the_tiers_column_to_an_older_file(tmp_path):
    path = str(tmp_path / "old.db")
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE api_keys(id TEXT PRIMARY KEY, provider TEXT, base_url TEXT, key_enc BLOB, key_last4 TEXT,"
                " models TEXT, default_model TEXT, is_default INTEGER DEFAULT 0, verified_at REAL, created REAL)")
    con.execute("INSERT INTO api_keys(id,provider,default_model) VALUES('old','openai','gpt-4o')")
    con.commit(); con.close()
    db = DB(path)
    row = db.x("SELECT * FROM api_keys WHERE id='old'")[0]
    assert "tiers" in row.keys() and row["tiers"] is None
    assert tiers.model_for(row, "deep") == "gpt-4o"
    DB(path)  # opening again is a no-op


def test_save_validates_and_routes_by_thinking_mode():
    rec = keychat.store_key(KEY, "gemini", GEMINI)
    mid = rec["id"]
    # no placement: every depth runs default_model, as before
    for mode in (None, "fast", "balanced", "deep", "nonsense"):
        assert _llm_for(mid, mode)[0] == "gemini/gemini-2.5-pro"
    d = tiers.save(mid, {"fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash", "deep": "gemini-2.5-pro"})
    assert d["tiers"] == {"fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash", "deep": "gemini-2.5-pro"}
    assert _llm_for(mid, "fast")[0] == "gemini/gemini-2.5-flash-lite"
    assert _llm_for(mid, "balanced")[0] == "gemini/gemini-2.5-flash"
    assert _llm_for(mid, "deep")[0] == "gemini/gemini-2.5-pro"
    assert _llm_for(mid, " FAST ")[0] == "gemini/gemini-2.5-flash-lite"
    assert _llm_for(mid, None)[0] == "gemini/gemini-2.5-flash"          # no mode in the frame -> balanced
    assert _llm_for(mid, "fast")[1]["api_key"] == KEY                    # the runner still gets the key
    # a partial placement: the unplaced depth falls back to default_model
    tiers.save(mid, {"fast": "gemini-2.0-flash-lite"})
    assert _llm_for(mid, "fast")[0] == "gemini/gemini-2.0-flash-lite"
    assert _llm_for(mid, "deep")[0] == "gemini/gemini-2.5-pro"
    with pytest.raises(ValueError):
        tiers.save(mid, {"fast": "gpt-4o"})                             # not in this key's list
    with pytest.raises(ValueError):
        tiers.save(mid, {"deep": "gemini-embedding-001"})               # listed, but not a chat model
    assert tiers.get(mid)["tiers"] == {"fast": "gemini-2.0-flash-lite"}  # a refused save changes nothing
    assert tiers.save(mid, {})["tiers"] is None                         # cleared
    assert tiers.save("nope", {}) is None and tiers.get("nope") is None
    assert _llm_for("builtin", "deep") == (None, {})


def test_placement_on_a_model_the_key_lost_falls_back():
    mid = keychat.store_key(KEY, "gemini", GEMINI)["id"]
    tiers.save(mid, {"fast": "gemini-2.0-flash-lite", "deep": "gemini-2.5-pro"})
    assert keychat.store_key(KEY, "gemini", ["gemini-2.5-pro", "gemini-2.5-flash"])["id"] == mid   # same row
    assert tiers.get(mid)["tiers"] == {"deep": "gemini-2.5-pro"}
    default = get_db().x("SELECT default_model FROM api_keys WHERE id=?", (mid,))[0]["default_model"]
    assert _llm_for(mid, "fast")[0] == "gemini/" + default
    assert _llm_for(mid, "deep")[0] == "gemini/gemini-2.5-pro"


def test_runner_gets_the_model_of_its_thinking_mode(monkeypatch):
    rec = keychat.store_key(KEY, "gemini", GEMINI)
    tiers.save(rec["id"], {"fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash", "deep": "gemini-2.5-pro"})
    seen = []

    def factory(model=None, **kw):
        seen.append(model)
        from app.llm import MockLLM
        return MockLLM()

    import app.agent.loop as loopmod
    monkeypatch.setattr(loopmod, "get_llm", factory)
    for i, mode in enumerate(("fast", "balanced", "deep")):
        with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
            ws.send_json({"id": "r", "version": 2, "type": "chat", "session_id": f"route{i}",
                          "message": "MOCK_SCRIPT: []", "model_id": rec["id"], "thinking_mode": mode})
            _collect(ws)
    assert seen == ["gemini/gemini-2.5-flash-lite", "gemini/gemini-2.5-flash", "gemini/gemini-2.5-pro"]


# ---------------------------------------------------------------- REST
def test_rest_get_put_tiers():
    c = TestClient(app)
    mid = keychat.store_key(KEY, "gemini", GEMINI)["id"]
    d = c.get(f"/api/models/{mid}/tiers").json()
    assert d["provider"] == "gemini" and d["key_last4"] == KEY[-4:] and d["tiers"] is None
    assert d["models"] == tiers.chat_models(GEMINI) and len(d["models"]) == 8
    assert d["recommended"] == {"fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash", "deep": "gemini-2.5-pro"}
    r = c.put(f"/api/models/{mid}/tiers", json=d["recommended"])
    assert r.status_code == 200 and r.json()["tiers"] == d["recommended"]
    assert c.get(f"/api/models/{mid}/tiers").json()["tiers"] == d["recommended"]
    row = [m for m in c.get("/api/models").json() if m["id"] == mid][0]
    assert row["tiers"] == d["recommended"]
    assert c.put(f"/api/models/{mid}/tiers", json={"fast": "not-a-model"}).status_code == 400
    assert c.get("/api/models/builtin/tiers").status_code == 404
    assert c.put("/api/models/missing/tiers", json={}).status_code == 404
    blob = json.dumps([d, r.json(), c.get("/api/models").json()])
    assert KEY not in blob and "key_enc" not in blob


# ---------------------------------------------------------------- events, plaintext, replay
def test_ws_key_emits_model_choices_without_the_key(monkeypatch, caplog):
    sid = "tier-ws1"
    with caplog.at_level("DEBUG"):
        frames = _paste(sid, monkeypatch)
    names = [f["event"] for f in frames if f["type"] == "event"]
    assert names.index("model_selected") < names.index("model_choices") < names.index("done")
    ch = _events(frames, "model_choices")
    assert len(ch) == 1
    d = ch[0]
    assert d["provider"] == "gemini" and d["key_last4"] == KEY[-4:] and d["tiers"] is None
    assert d["model_id"] == get_db().get_session(sid)["model_id"]
    assert d["models"] == tiers.chat_models(GEMINI)
    assert d["recommended"] == {"fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash", "deep": "gemini-2.5-pro"}
    # plaintext: not on the wire, not in the event log, not in a log line, not in any REST answer
    c = TestClient(app)
    rest = [c.get("/api/models").json(), c.get(f"/api/models/{d['model_id']}/tiers").json(),
            c.put(f"/api/models/{d['model_id']}/tiers", json={**d["recommended"], "session_id": sid}).json(),
            c.get(f"/api/v1/sessions/{sid}/events").json()]
    for blob in (json.dumps(frames), json.dumps(get_db().events_after(sid, 0)), json.dumps(rest), caplog.text):
        assert KEY not in blob and KEY[4:-4] not in blob
    raw = get_db().x("SELECT key_enc, tiers FROM api_keys")[0]
    assert KEY.encode() not in bytes(raw["key_enc"]) and KEY not in (raw["tiers"] or "")


def test_no_chat_models_means_no_picker(monkeypatch):
    async def only_speech(key, cands, base_url=None):
        return "openai", ["whisper-1", "tts-1"]
    monkeypatch.setattr(keychat, "verify", only_speech)
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", "session_id": "tier-none",
                      "message": "register sk-proj-" + "A1b2" * 10})
        frames = _collect(ws)
    assert _events(frames, "model_selected") and not _events(frames, "model_choices")


def test_rejected_key_emits_no_choices(monkeypatch):
    from app.models.providers import BadKey

    async def rejected(key, cands, base_url=None):
        raise BadKey("gemini rejected this key", reason="rejected", provider="gemini")
    monkeypatch.setattr(keychat, "verify", rejected)
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", "session_id": "tier-rej", "message": KEY})
        frames = _collect(ws)
    assert not _events(frames, "model_choices") and KEY not in json.dumps(frames)


def test_saved_placement_is_replayed_after_a_reload(monkeypatch):
    sid = "tier-replay"
    d = _events(_paste(sid, monkeypatch), "model_choices")[0]
    c = TestClient(app)
    want = {"fast": "gemini-2.0-flash-lite", "balanced": "gemini-2.5-flash", "deep": "gemini-2.5-pro"}
    assert c.put(f"/api/models/{d['model_id']}/tiers", json={**want, "session_id": sid}).status_code == 200
    # REST replay (share / reload source)
    log = c.get(f"/api/v1/sessions/{sid}/events").json()
    names = [e["event"] for e in log]
    assert names.index("model_choices") < names.index("model_tiers") and names.count("model_tiers") == 1
    saved = [e["data"] for e in log if e["event"] == "model_tiers"][0]
    assert saved["tiers"] == want and saved["model_id"] == d["model_id"] and saved["key_last4"] == KEY[-4:]
    # WebSocket replay: a fresh socket joining from the start gets both, in order
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "j", "version": 2, "type": "join_session", "session_id": sid, "last_event_id": None})
        got = []
        while "model_tiers" not in got:
            f = ws.receive_json()
            if f["type"] == "event":
                got.append(f["event"])
                assert KEY not in json.dumps(f)
    assert got.index("model_choices") < got.index("model_tiers")
    # joining after the last event replays nothing old; the server still answers with the saved placement
    assert c.get(f"/api/models/{d['model_id']}/tiers").json()["tiers"] == want
    # a save without session_id (Settings) stores it and appends no event
    assert c.put(f"/api/models/{d['model_id']}/tiers", json=want).status_code == 200
    assert [e["event"] for e in c.get(f"/api/v1/sessions/{sid}/events").json()].count("model_tiers") == 1
    # pasting the same key again offers the picker with the stored placement
    again = _events(_paste("tier-replay2", monkeypatch), "model_choices")[0]
    assert again["model_id"] == d["model_id"] and again["tiers"] == want


def test_key_pasted_mid_task_also_offers_the_picker(monkeypatch):
    import asyncio
    from app import main as mainmod
    from app.events import streams
    monkeypatch.setattr(keychat, "verify", ok_gemini)

    class Busy:
        inbox = asyncio.Queue()

    sid = get_db().create_session(sid="tier-busy")
    asyncio.run(mainmod._chat_message(sid, f"use this key {KEY}", None, None, Busy()))
    log = get_db().events_after(sid, 0)
    names = [e["event"] for e in log]
    assert "model_choices" in names and "done" not in names           # the running task is not ended
    assert KEY not in json.dumps(log) and KEY not in Busy.inbox.get_nowait()


def test_gemini_ids_lose_the_models_prefix(monkeypatch):
    """providers.verify: Gemini's OpenAI-compatible list answers `models/<id>`; OpenRouter's key check is
    followed by its public catalogue. httpx is faked, nothing leaves the process."""
    import asyncio, httpx
    from app.models import providers

    class Resp:
        def __init__(self, data): self.status_code, self._d = 200, data
        def json(self): return self._d

    class Client:
        def __init__(self, *a, **k): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url, headers=None):
            if "generativelanguage" in url:
                return Resp({"data": [{"id": "models/gemini-2.5-flash"}, {"id": "models/gemini-2.5-pro"}]})
            if url.endswith("/key"):
                return Resp({"data": {"label": "x"}})
            seen.append(url)
            if url.endswith("/models/user"):
                if not user_list:
                    r = Resp({}); r.status_code = 404
                    return r
                assert headers and headers["Authorization"] == "Bearer sk-or-x"
                return Resp({"data": [{"id": "openai/gpt-5"}]})
            assert not headers                                   # the public catalogue is asked without the key
            return Resp({"data": [{"id": "openai/gpt-5"}, {"id": "anthropic/claude-haiku-4.5"}]})

    seen, user_list = [], True
    monkeypatch.setattr(httpx, "AsyncClient", Client)
    # OpenRouter: the account's own list first (a restricted key must not be offered models it cannot call)
    assert asyncio.run(providers.verify("sk-or-x", [("openrouter", .99)])) == ("openrouter", ["openai/gpt-5"])
    assert not any(u.endswith("/v1/models") for u in seen)
    user_list = False                                            # no such list -> the public catalogue
    assert asyncio.run(providers.verify(KEY, [("gemini", .9)])) == ("gemini", ["gemini-2.5-flash", "gemini-2.5-pro"])
    assert asyncio.run(providers.verify("sk-or-x", [("openrouter", .99)])) == (
        "openrouter", ["openai/gpt-5", "anthropic/claude-haiku-4.5"])
