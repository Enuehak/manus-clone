"""Key pool: ten keys per provider, per-call rotation, 429/auth switching, exhaustion, status API.
Every key here is a made-up fixture and every provider call is a stub."""
import asyncio, json, logging, os, sys, tempfile
from types import SimpleNamespace
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.update(DATA_DIR=tempfile.mkdtemp(), DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")
import httpx
import litellm
import pytest
from fastapi.testclient import TestClient
from app import llm
from app.config import settings
from app.db import DB, get_db
from app.main import app, _llm_for
from app.models import keychat, pool, tiers

MODELS = ["gemini-2.5-pro", "gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-embedding-001"]
PROMPT = [{"role": "user", "content": "hi"}]


def fake_key(i: int) -> str:
    return "AIza" + "PoolFixtureKey0123456789abcdefg" + f"{i:04d}"     # Gemini-shaped, never issued


@pytest.fixture(autouse=True)
def clean():
    get_db().x("DELETE FROM api_keys")
    yield
    get_db().x("DELETE FROM api_keys")


def six():
    return [keychat.store_key(fake_key(i), "gemini", MODELS)["id"] for i in range(6)]


def provider(monkeypatch, fail=None):
    """Stub LiteLLM: `fail` maps a key to the exception class it answers with. Returns the keys it saw."""
    seen, fail = [], fail or {}

    async def completion(**kw):
        seen.append(kw["api_key"])
        exc = fail.get(kw["api_key"])
        if exc:
            extra = {"response": httpx.Response(403, request=httpx.Request("POST", "http://x"))} \
                if exc is litellm.PermissionDeniedError else {}
            raise exc(message="nope", model=kw["model"], llm_provider="gemini", **extra)
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="ok"))])

    monkeypatch.setattr(litellm, "acompletion", completion)
    return seen


def pooled(mode="balanced"):
    model, kw = _llm_for(get_db().x("SELECT id FROM api_keys ORDER BY created, id")[0]["id"], mode)
    return llm.get_llm(model, **kw)


def test_six_keys_take_turns(monkeypatch):
    six()
    seen = provider(monkeypatch)
    client = pooled()
    for _ in range(12):
        assert asyncio.run(client.complete(PROMPT)) == "ok"
    assert seen[:6] == [fake_key(i) for i in range(6)] and seen[6:] == seen[:6]
    assert [k["uses"] for k in pool.describe()] == [2] * 6


def test_rate_limited_key_cools_down_and_the_next_key_answers(monkeypatch):
    ids = six()
    seen = provider(monkeypatch, {fake_key(0): litellm.RateLimitError})
    client = pooled()
    assert asyncio.run(client.complete(PROMPT)) == "ok"          # no 15 s wait: it switched key instead
    assert seen == [fake_key(0), fake_key(1)]
    st = {k["id"]: k for k in pool.describe()}
    assert st[ids[0]]["status"] == "cooldown" and st[ids[0]]["last_error"] == "rate_limit"
    assert 0 < st[ids[0]]["cooldown_seconds"] <= pool.COOLDOWN_SECONDS
    for _ in range(5):
        asyncio.run(client.complete(PROMPT))
    assert fake_key(0) not in seen[2:]                           # skipped while it cools down
    get_db().x("UPDATE api_keys SET cooldown_until=1 WHERE id=?", (ids[0],))
    asyncio.run(client.complete(PROMPT))
    assert seen[-2] == fake_key(0)                               # and tried again afterwards


def test_rejected_key_is_disabled_until_it_is_registered_again(monkeypatch):
    ids = six()
    seen = provider(monkeypatch, {fake_key(0): litellm.AuthenticationError})
    client = pooled()
    for _ in range(7):
        assert asyncio.run(client.complete(PROMPT)) == "ok"
    assert seen.count(fake_key(0)) == 1
    st = {k["id"]: k for k in pool.describe()}
    assert st[ids[0]]["status"] == "disabled" and st[ids[0]]["last_error"] == "auth"
    assert keychat.store_key(fake_key(0), "gemini", MODELS)["reused"]
    assert {k["id"]: k for k in pool.describe()}[ids[0]]["status"] == "ok"


def test_exhausted_pool_uses_the_configured_fallback_without_the_users_keys(monkeypatch):
    six()
    monkeypatch.setattr(settings, "default_model", "ollama_chat/primary")
    monkeypatch.setattr(settings, "llm_fallback_models", "ollama_chat/primary, groq/backup")
    attempts = []

    async def completion(**kw):
        attempts.append((kw["model"], kw["api_key"]))
        if kw["model"].startswith("gemini/"):
            raise litellm.RateLimitError(message="quota", model=kw["model"], llm_provider="gemini")
        if kw["model"] == "ollama_chat/primary":
            raise litellm.APIConnectionError(message="offline", model=kw["model"], llm_provider="ollama")
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content="from backup"))])

    monkeypatch.setattr(litellm, "acompletion", completion)
    assert asyncio.run(pooled().complete(PROMPT)) == "from backup"
    assert [m for m, _ in attempts] == ["gemini/gemini-2.5-pro"] * 6 + ["ollama_chat/primary", "groq/backup"]
    assert {k for _, k in attempts[:6]} == {fake_key(i) for i in range(6)}
    assert attempts[6][1] is None and attempts[7][1] is None       # other providers never see a user's key
    assert all(k["status"] == "cooldown" for k in pool.describe())


def test_exhausted_pool_without_a_fallback_fails_with_a_wrapped_error(monkeypatch):
    six()
    monkeypatch.setattr(settings, "llm_fallback_models", "")
    seen = provider(monkeypatch, {fake_key(i): litellm.AuthenticationError for i in range(6)})
    with pytest.raises(llm.ModelRequestError) as e:
        asyncio.run(pooled().complete(PROMPT))
    assert len(seen) == 6 and "AIza" not in str(e.value)
    assert all(k["status"] == "disabled" for k in pool.describe())


def test_other_errors_do_not_burn_through_the_pool(monkeypatch):
    six()
    seen = provider(monkeypatch, {fake_key(0): litellm.BadRequestError})
    with pytest.raises(llm.ModelRequestError):
        asyncio.run(pooled().complete(PROMPT))
    assert seen == [fake_key(0)] and all(k["status"] == "ok" for k in pool.describe())


def test_eleventh_key_is_refused_and_a_repeat_is_an_update():
    for i in range(10):
        keychat.store_key(fake_key(i), "gemini", MODELS)
    assert keychat.store_key(fake_key(3), "gemini", MODELS)["reused"]            # same key: refreshed, not added
    with pytest.raises(pool.PoolFull) as e:
        keychat.store_key(fake_key(10), "gemini", MODELS)
    assert "10 keys" in str(e.value) and fake_key(10) not in str(e.value)
    assert pool.size("gemini") == 10
    keychat.store_key("gsk_" + "PoolFixture0123456789abcdefghijklmnopqrstuvwxyz0", "groq", ["llama-3.3-70b-versatile"])
    assert pool.size("groq") == 1                                                # the limit is per provider


def test_eleventh_key_over_rest_and_chat(monkeypatch):
    async def ok(key, cands, base_url=None):
        return "gemini", list(MODELS)
    monkeypatch.setattr("app.main.verify", ok)
    c = TestClient(app)
    for i in range(10):
        assert c.post("/api/models", json={"api_key": fake_key(i)}).status_code == 200
    r = c.post("/api/models", json={"api_key": fake_key(10)})
    assert r.status_code == 409 and "10 keys" in r.json()["detail"] and fake_key(10) not in r.text
    res = asyncio.run(keychat.register(fake_key(11), verifier=ok, use_llm=False))
    assert not res.ok and res.reason == "pool_full" and fake_key(11) not in res.message


def test_placement_is_shared_by_the_pool():
    ids = six()
    tiers.save(ids[2], {"fast": "gemini-2.5-flash-lite", "balanced": "gemini-2.5-flash", "deep": "gemini-2.5-pro"})
    for i in ids:
        assert _llm_for(i, "deep")[0] == "gemini/gemini-2.5-pro"
        assert _llm_for(i, "fast")[0] == "gemini/gemini-2.5-flash-lite"
    late = keychat.store_key(fake_key(6), "gemini", MODELS)["id"]                # joins with the pool's placement
    assert tiers.get(late)["tiers"]["deep"] == "gemini-2.5-pro"
    assert tiers.get(late)["pool"] == {"provider": "gemini", "size": 7, "max": 10, "ok": 7, "cooldown": 0, "disabled": 0}


def test_status_api_lists_and_deletes_keys_without_key_text(monkeypatch, caplog):
    ids = six()
    provider(monkeypatch, {fake_key(0): litellm.RateLimitError, fake_key(1): litellm.AuthenticationError})
    with caplog.at_level(logging.DEBUG):
        asyncio.run(pooled().complete(PROMPT))
    c = TestClient(app)
    body = c.get("/api/models/keys")
    keys = body.json()["keys"]
    assert body.json()["max_per_provider"] == 10 and len(keys) == 6
    assert [k["status"] for k in keys] == ["cooldown", "disabled", "ok", "ok", "ok", "ok"]
    assert [k["key_last4"] for k in keys] == [f"{i:04d}" for i in range(6)]
    assert set(keys[0]) == {"id", "provider", "key_last4", "status", "last_error", "uses", "cooldown_seconds",
                            "default_model", "verified_at"}
    rows = c.get("/api/models")
    listed = [r for r in rows.json() if r["id"] != "builtin"]
    assert listed[0]["pool"]["size"] == 6 and listed[0]["status"] == "cooldown"
    sid = get_db().create_session()
    get_db().update_session(sid, model_id=ids[0])
    d = c.delete(f"/api/models/{ids[0]}")
    assert d.status_code == 200 and d.json()["replacement"] == ids[1] and d.json()["pool"]["size"] == 5
    assert get_db().get_session(sid)["model_id"] == ids[1]                       # the chat moves to a pool mate
    assert c.delete(f"/api/models/{ids[0]}").status_code == 404
    everything = body.text + rows.text + d.text + caplog.text + json.dumps(c.get(f"/api/models/{ids[1]}/tiers").json())
    for i in range(6):
        assert fake_key(i) not in everything


def test_keys_are_never_tried_on_another_provider(monkeypatch):
    six()
    keychat.store_key("gsk_" + "PoolFixture0123456789abcdefghijklmnopqrstuvwxyz0", "groq", ["llama-3.3-70b-versatile"])
    monkeypatch.setattr(settings, "llm_fallback_models", "")
    seen = provider(monkeypatch, {fake_key(i): litellm.AuthenticationError for i in range(6)})
    with pytest.raises(llm.ModelRequestError):
        asyncio.run(pooled().complete(PROMPT))
    assert all(k.startswith("AIza") for k in seen)


# ---------------------------------------------------------------- asking for a key in the chat
@pytest.mark.parametrize("text,want", [
    ("제미나이 키 등록해 줘", "gemini"), ("Add my Gemini API key", "gemini"), ("오픈라우터 API 키 추가해줘", "openrouter"),
    ("API 키 등록하고 싶어", ""), ("please register my Claude key", "anthropic"),
    ("제미나이 키 등록하는 파이썬 스크립트를 만들어서 테스트해 줘", None), ("what is an API key?", None),
    ("Write a blog post about Gemini", None), ("register this api key " + fake_key(1), None),
])
def test_registration_intent(text, want):
    assert keychat.registration_intent(text) == want


def _chat(message, sid):
    with TestClient(app).websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r1", "version": 2, "type": "chat", "session_id": sid, "message": message})
        out = []
        for _ in range(260):
            f = ws.receive_json()
            out.append(f)
            if f["type"] == "stream_end":
                break
        return out


def test_asking_for_a_key_shows_the_form_and_calls_no_model(monkeypatch):
    called = []
    monkeypatch.setattr(llm, "get_llm", lambda *a, **k: called.append(a) or (_ for _ in ()).throw(AssertionError("model called")))
    frames = _chat("제미나이 키 등록해 줘", "pool-ask1")
    asks = [f["data"] for f in frames if f.get("event") == "key_request"]
    assert len(asks) == 1 and not called
    assert asks[0]["provider"] == "gemini" and asks[0]["url"] == "https://aistudio.google.com/apikey"
    assert asks[0]["max"] == 10 and asks[0]["pool"]["size"] == 0
    assert any(f.get("event") == "done" for f in frames)


def test_pasted_keys_join_the_pool_and_open_one_picker(monkeypatch):
    async def ok(key, cands, base_url=None):
        return "gemini", list(MODELS)
    monkeypatch.setattr(keychat, "verify", ok)
    sid = "pool-form1"
    get_db().create_session("t", sid=sid)
    c = TestClient(app)
    text = "\n".join(fake_key(i) for i in range(6))
    r = c.post("/api/models/keys", json={"text": text, "session_id": sid})
    assert r.status_code == 200 and [x["ok"] for x in r.json()["results"]] == [True] * 6
    assert len(pool.members("gemini")) == 6
    evs = [dict(e) for e in get_db().x("SELECT * FROM events WHERE session_id=?", (sid,))]
    assert any(e["type"] == "model_choices" for e in evs)
    blob = r.text + json.dumps(evs, default=str)
    assert not [i for i in range(6) if fake_key(i) in blob]
    # a key that joins a placed pool still gets its picker, marked as inherited
    mid = r.json()["model_id"]
    assert c.put(f"/api/models/{mid}/tiers", json={"fast": "gemini-2.5-flash-lite"}).status_code == 200
    frames = _chat("register this api key " + fake_key(7), "pool-form2")
    ch = [f["data"] for f in frames if f.get("event") == "model_choices"]
    assert len(ch) == 1 and ch[0]["inherited"] is True and ch[0]["tiers"]["fast"] == "gemini-2.5-flash-lite"
    assert c.post("/api/models/keys", json={"text": "no key here"}).status_code == 400


def test_rotation_passes_over_keys_whose_account_lacks_the_model(tmp_path):
    db = DB(str(tmp_path / "m.db"))
    for i, models in enumerate((["a"], ["a", "b"], [])):
        db.x("INSERT INTO api_keys(id,provider,key_enc,key_last4,default_model,models,created,verified_at) "
             "VALUES(?,?,?,?,?,?,?,?)", (f"k{i}", "openrouter", "x", "0000", "a", json.dumps(models), i, i))
    got = [pool.take("openrouter", db=db, model="openrouter/b")["id"] for _ in range(4)]
    assert set(got) == {"k1", "k2"}  # k0 does not list "b"; a key with no list is not ruled out
    assert pool.take("openrouter", db=db, model="openrouter/zzz")["id"] in {"k0", "k1", "k2"}  # nobody lists it: any key


def test_deleting_a_key_moves_schedules_to_the_surviving_key(tmp_path):
    db = DB(str(tmp_path / "m.db"))
    for i in range(2):
        db.x("INSERT INTO api_keys(id,provider,key_enc,key_last4,default_model,models,created,verified_at) "
             "VALUES(?,?,?,?,?,?,?,?)", (f"k{i}", "gemini", "x", "0000", "a", "[]", i, i))
    db.x("INSERT INTO schedules(id,prompt,interval_seconds,next_run,enabled,created,model_id) VALUES('s','p',60,0,1,0,'k0')")
    assert pool.delete("k0", db=db)["replacement"] == "k1"
    assert db.x("SELECT model_id FROM schedules")[0]["model_id"] == "k1"


def test_denied_key_rests_and_a_key_without_the_model_is_not_marked(monkeypatch):
    ids = six()
    provider(monkeypatch, {fake_key(0): litellm.PermissionDeniedError, fake_key(1): litellm.NotFoundError})
    client = pooled()
    for _ in range(6):
        assert asyncio.run(client.complete(PROMPT)) == "ok"
    st = {k["id"]: k for k in pool.describe()}
    assert st[ids[0]]["status"] == "cooldown" and st[ids[0]]["last_error"] == "denied"
    assert st[ids[1]]["status"] == "ok" and not st[ids[1]]["last_error"]


def test_keys_that_list_the_model_are_the_only_ones_tried_when_some_key_lists_it(tmp_path):
    db = DB(str(tmp_path / "m.db"))
    for i, models in enumerate((["a"], ["a", "b"])):
        db.x("INSERT INTO api_keys(id,provider,key_enc,key_last4,default_model,models,created,verified_at) "
             "VALUES(?,?,?,?,?,?,?,?)", (f"k{i}", "openrouter", "x", "0000", "a", json.dumps(models), i, i))
    db.x("UPDATE api_keys SET cooldown_until=? WHERE id='k1'", (4e9,))
    assert pool.take("openrouter", db=db, model="openrouter/b") is None  # k0 cannot serve "b": the pool is exhausted


def test_cut_off_catalog_rules_nothing_out_and_a_denied_key_is_the_last_one_waited_on(tmp_path):
    db = DB(str(tmp_path / "m.db"))
    full = [f"m{i}" for i in range(pool.CATALOG_CAP)]
    for i, models in enumerate((["a", "b"], full)):
        db.x("INSERT INTO api_keys(id,provider,key_enc,key_last4,default_model,models,created,verified_at) "
             "VALUES(?,?,?,?,?,?,?,?)", (f"k{i}", "openrouter", "x", "0000", "a", json.dumps(models), i, i))
    pool.mark_error("k0", "rate_limit", db=db)
    assert pool.take("openrouter", db=db, model="openrouter/b")["id"] == "k1"  # its stored list was cut off
    pool.mark_error("k1", "denied", db=db, now=1.0)                            # frees up first, but was denied
    assert pool.soonest("openrouter", db=db)["id"] == "k0"
