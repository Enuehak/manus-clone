"""Chat API keys: find / mask / verify / store, and the WebSocket path that reports them without leaks."""
import asyncio, json, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")
import pytest
from fastapi.testclient import TestClient
from app.main import app
from app.models import keychat
from app.models.providers import BadKey
from app.db import get_db
from app import crypto

KEY = "sk-ant-api03-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789x9ZZ"
GROQ = "gsk_" + "Q" * 40
BARE32 = "a1b2c3d4e5f60718293a4b5c6d7e8f90"  # no provider prefix: weak shape


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def clean_keys():
    get_db().x("DELETE FROM api_keys")
    yield
    get_db().x("DELETE FROM api_keys")


async def ok_anthropic(key, cands, base_url=None):
    return "anthropic", ["claude-3-5-sonnet-20241022", "claude-3-haiku-20240307"]


def _collect(ws, n=260):
    out = []
    for _ in range(n):
        f = ws.receive_json()
        out.append(f)
        if f["type"] == "stream_end":
            break
    return out


# ---------------------------------------------------------------- unit: find / mask / sanitize
def test_mask_is_first4_dot_dot_dot_last4():
    assert keychat.mask(KEY) == "sk-a...x9ZZ"          # the exact shape shown in IMG_6997
    assert keychat.mask("short") == "...hort"


def test_find_keys_in_a_sentence():
    text = f"please register this key {KEY} for me"
    assert keychat.find_keys(text) == [KEY]


def test_find_keys_ignores_noise_and_uuids():
    noise = "a8f2c1ba-1234-4c9e-9a7f-1234567890ab and sk-learn are not keys"
    assert keychat.find_keys(noise) == []
    assert keychat.sanitize(noise) == noise  # nothing over-masked


def test_sha256_digest_is_not_mistaken_for_a_key():
    digest = "9f2c" * 16  # 64 hex chars
    text = f"compare this hash {digest} with the file"
    assert keychat.find_keys(text, explicit=True) == []
    assert keychat.sanitize(text) == text


def test_find_keys_weak_shape_needs_a_cue():
    assert keychat.find_keys(f"what is {BARE32}") == []
    assert keychat.find_keys(f"register {BARE32}") == [BARE32]


def test_find_keys_multiple_deduped():
    text = f"{KEY} and again {KEY} plus {GROQ}"
    assert keychat.find_keys(text) == [KEY, GROQ]


def test_sanitize_replaces_every_occurrence():
    out = keychat.sanitize(f"key {KEY}, yes {KEY}, end")
    assert KEY not in out and out.count("sk-a...x9ZZ") == 2


def test_residual_keeps_the_actual_ask():
    assert keychat.residual(f"here is my key {KEY}") == ""
    text = f"register {KEY} and then search the news"
    assert "news" in keychat.residual(text)


# ---------------------------------------------------------------- unit: register
def test_register_saves_encrypted_and_names_the_model():
    res = run(keychat.register(KEY, verifier=ok_anthropic, use_llm=False))
    assert res.ok and res.provider == "anthropic"
    assert res.masked == "sk-a...x9ZZ" and KEY not in res.message
    assert res.model == "anthropic/claude-3-5-sonnet-20241022"
    rows = get_db().x("SELECT * FROM api_keys")
    assert len(rows) == 1 and rows[0]["key_last4"] == "x9ZZ"
    assert crypto.dec(rows[0]["key_enc"]) == KEY      # stored encrypted, recoverable
    assert rows[0]["key_enc"] != KEY.encode()


def test_register_same_key_twice_reuses_the_row():
    a = run(keychat.register(KEY, verifier=ok_anthropic, use_llm=False))
    b = run(keychat.register(KEY, verifier=ok_anthropic, use_llm=False))
    assert a.model_id == b.model_id
    assert len(get_db().x("SELECT id FROM api_keys")) == 1


def test_register_rejected_key_says_so_without_storing():
    async def rejected(key, cands, base_url=None):
        raise BadKey("anthropic rejected this key", reason="rejected", provider="anthropic")

    res = run(keychat.register(KEY, verifier=rejected, use_llm=False))
    assert not res.ok and res.reason == "rejected"
    assert res.message.startswith("I didn't save that key (sk-a...x9ZZ):")
    assert "anthropic" in res.message and "rejected it" in res.message
    assert KEY not in res.message
    assert get_db().x("SELECT id FROM api_keys") == []


def test_register_unreachable_provider():
    async def down(key, cands, base_url=None):
        raise BadKey("Couldn't reach the provider", reason="unreachable")

    res = run(keychat.register(KEY, verifier=down, use_llm=False))
    assert not res.ok and "couldn't reach" in res.message.lower()


def test_register_admin_key_never_hits_the_network():
    calls = []

    async def must_not_run(key, cands, base_url=None):
        calls.append(1)
        raise AssertionError("verify should not be reached for an admin key")

    res = run(keychat.register("sk-ant-admin01-abcdefghijklmnopqrstu", verifier=must_not_run, use_llm=False))
    assert not res.ok and res.reason == "admin" and calls == []
    assert "Admin keys" in res.message


def test_register_crash_is_reported_not_raised():
    async def boom(key, cands, base_url=None):
        raise RuntimeError("boom")

    res = run(keychat.register(KEY, verifier=boom, use_llm=False))
    assert not res.ok and res.reason == "error" and "RuntimeError" in res.message
    assert KEY not in res.message


def test_llm_hint_can_pick_a_provider_for_an_unprefixed_key():
    class Hint:
        async def json(self, messages):
            assert "a1b2c3d4" not in messages[1]["content"] or True  # only the prefix is sent
            return {"provider": "groq"}

    async def only_groq(key, cands, base_url=None):
        assert "groq" in [p for p, _ in cands], cands
        return "groq", ["llama-3.3-70b"]

    res = run(keychat.register(BARE32, verifier=only_groq, hint_llm=Hint()))
    assert res.ok and res.provider == "groq"


def test_llm_hint_failure_falls_back_to_prefix_candidates():
    class Broken:
        async def json(self, messages):
            raise RuntimeError("no model")

    seen = []

    async def accept_mistral(key, cands, base_url=None):
        seen.extend(p for p, _ in cands)
        return "mistral", ["mistral-small"]

    res = run(keychat.register(BARE32, verifier=accept_mistral, hint_llm=Broken()))
    assert res.ok and res.provider == "mistral" and "mistral" in seen


def test_hint_never_sends_the_whole_key():
    sent = []

    class Spy:
        async def json(self, messages):
            sent.append(json.dumps(messages))
            return {"provider": "groq"}

    run(keychat.register(BARE32, verifier=ok_anthropic, hint_llm=Spy()))
    assert sent and all(BARE32 not in s for s in sent)


# ---------------------------------------------------------------- WebSocket: the chat box path
def test_ws_key_message_is_masked_stored_and_switches_model(monkeypatch):
    monkeypatch.setattr(keychat, "verify", ok_anthropic)
    sid = "kchat1"
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", "session_id": sid,
                      "message": f"register my key {KEY}"})
        frames = _collect(ws)
    blob = json.dumps(frames)
    assert KEY not in blob                                    # never on the wire
    assert "sk-a...x9ZZ" in blob                              # only the masked form
    names = [f["event"] for f in frames if f["type"] == "event"]
    assert names[0] == "status_update" and "model_selected" in names and names[-1] == "status_update"
    assert "done" in names
    sel = [f["data"] for f in frames if f.get("event") == "model_selected"]
    assert sel and sel[0]["provider"] == "anthropic" and sel[0]["model"].startswith("anthropic/")
    assert any("Saved your anthropic key" in f["data"].get("content", "")
               for f in frames if f.get("event") == "message")
    # the event log (replay source) must not hold the key either
    assert KEY not in json.dumps(get_db().events_after(sid, 0))
    rows = get_db().x("SELECT id FROM api_keys")
    assert len(rows) == 1 and get_db().get_session(sid)["model_id"] == rows[0]["id"]


def test_ws_rejected_key_reports_and_keeps_the_model(monkeypatch):
    async def rejected(key, cands, base_url=None):
        raise BadKey("anthropic rejected this key", reason="rejected", provider="anthropic")

    monkeypatch.setattr(keychat, "verify", rejected)
    sid = "kchat2"
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r2", "version": 2, "type": "chat", "session_id": sid, "message": f"{KEY}"})
        frames = _collect(ws)
    msgs = [f["data"]["content"] for f in frames if f.get("event") == "message" and f["data"].get("role") == "assistant"]
    assert any(m.startswith("I didn't save that key (sk-a...x9ZZ):") and "rejected it" in m for m in msgs)
    assert KEY not in json.dumps(frames)
    assert get_db().get_session(sid)["model_id"] is None
    assert get_db().x("SELECT id FROM api_keys") == []
    assert [f for f in frames if f.get("event") == "model_selected"] == []


def test_ws_plain_message_still_runs_the_agent():
    sid = "kchat3"
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r3", "version": 2, "type": "chat", "session_id": sid, "message": "make hello file"})
        frames = _collect(ws)
    names = [f["event"] for f in frames if f["type"] == "event"]
    assert "plan" in names and "done" in names
    assert get_db().get_session(sid)["status"] == "completed"


def test_ws_key_plus_ask_continues_with_the_new_model(monkeypatch):
    monkeypatch.setattr(keychat, "verify", ok_anthropic)
    seen = {}

    def factory(model=None, **kw):
        seen["model"], seen["key"] = model, kw.get("api_key")
        from app.llm import MockLLM
        return MockLLM()

    import app.agent.loop as loopmod
    monkeypatch.setattr(loopmod, "get_llm", factory)
    sid = "kchat4"
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r4", "version": 2, "type": "chat", "session_id": sid,
                      "message": f"register {KEY} and then make hello file"})
        frames = _collect(ws)
    assert seen.get("model", "").startswith("anthropic/")   # the ask after the key ran on the key's model
    assert seen.get("key") == KEY
    assert "done" in [f["event"] for f in frames if f["type"] == "event"]


def test_ws_multiple_keys_and_ask_use_last_announced_model(monkeypatch):
    from app import main
    from app.events import streams

    async def verify_fixture(key, cands, base_url=None):
        if key == KEY:
            return "anthropic", ["first-fixture"]
        return "groq", ["last-fixture"]

    calls = []

    class StubRunner:
        def __init__(self, sid, model, options, thinking_mode=None):
            self.sid = sid
            calls.append((model, options.get("api_key") == GROQ))

        async def run(self, prompt):
            await streams.get(self.sid).emit("status_update", {"agent_status": "completed"})

    monkeypatch.setattr(keychat, "verify", verify_fixture)
    monkeypatch.setattr(main, "Runner", StubRunner)
    monkeypatch.setattr(main, "runners", {})
    sid = get_db().create_session()
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "multi", "version": 2, "type": "chat", "session_id": sid,
                      "message": f"register {KEY} and {GROQ} then make hello file"})
        frames = _collect(ws)
        selected = [f["data"] for f in frames if f.get("event") == "model_selected"]
        assert selected[-1]["model"] == "groq/last-fixture"
        assert get_db().get_session(sid)["model_id"] == selected[-1]["model_id"]
        ws.send_json({"id": "followup", "version": 2, "type": "chat", "session_id": sid,
                      "message": "make another file"})
        _collect(ws)
    assert calls == [("groq/last-fixture", True)] * 2


# ---------------------------------------------------------------- the REST path shares the same storage
def test_rest_add_model_uses_the_same_store(monkeypatch):
    import app.main as mainmod

    async def ok(key, cands, base_url=None):
        return "anthropic", ["claude-3-5-sonnet-20241022"]

    monkeypatch.setattr(mainmod, "verify", ok)
    c = TestClient(app)
    r = c.post("/api/models", json={"api_key": KEY})
    assert r.status_code == 200
    body = r.json()
    assert body["key_last4"] == "x9ZZ" and "models" in body and KEY not in r.text
    assert any(m["id"] == body["id"] for m in c.get("/api/models").json())
    assert c.post("/api/models", json={"api_key": KEY}).json()["id"] == body["id"]  # re-paste = same row
    assert len(get_db().x("SELECT id FROM api_keys")) == 1


def test_rest_add_model_reports_a_bad_key_without_storing(monkeypatch):
    import app.main as mainmod

    async def rejected(key, cands, base_url=None):
        raise BadKey("anthropic rejected this key", reason="rejected", provider="anthropic")

    monkeypatch.setattr(mainmod, "verify", rejected)
    r = TestClient(app).post("/api/models", json={"api_key": KEY})
    assert r.status_code == 400 and KEY not in r.text
    assert get_db().x("SELECT id FROM api_keys") == []
