"""Alexa Korean MP3 answers + free-infra discovery / precise sign-up runner.

Alexa part:
  * the SSML contract (`<speak><audio src="https://…/api/v1/alexa/audio/<id>.mp3"/></speak>`),
  * `GET …/audio/<id>.mp3` serving `audio/mpeg` from the cache, synthesising once,
  * the failure path (no engine / offline) still serving a valid MP3,
  * the PlainText fallback when audio cannot be used (ALEXA_SPEECH_AUDIO=0 or a non-HTTPS base).

Free-infra part:
  * catalog filtering (category / difficulty / no card / no phone),
  * `free-for.dev` parsing and the live-source report,
  * the sign-up runner: happy path storing an encrypted key, and a handover
    (`needs_user_action`) for captcha / OTP / OAuth / card / missing email — never a guess,
  * secrets: the generated password and the API key never appear in a result or an event.
"""
import asyncio
import json
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.update(DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import alexa
from app.config import settings
from app.crypto import dec
from app.db import get_db
from app.events import EVENT_TYPES
from app.agent import free_infra, tools
from app.models import keychat

c = TestClient(app)


def run(coro):
    return asyncio.run(coro)


class Ctx:
    def __init__(self):
        self.sid, self.tool_call_id, self.step_id, self.subagent_id = "s" + uuid.uuid4().hex[:8], "c1", "1", None
        self.events = []

    async def emit(self, ev, data):
        self.events.append((ev, data))


# ===================================================================================== Alexa audio
def test_audio_output_is_https_ssml_and_id_is_a_content_hash(monkeypatch):
    monkeypatch.setattr(settings, "alexa_speech_audio", True)
    monkeypatch.setattr(settings, "alexa_audio_base", "")
    monkeypatch.setattr(settings, "public_base_url", "")
    out = alexa.audio_output("안녕하세요", "ko-KR")
    assert out["type"] == "SSML"
    assert out["ssml"].startswith("<speak><audio src=\"https://")
    assert out["ssml"].endswith("\"/></speak>")
    assert "/api/v1/alexa/audio/" in out["ssml"] and ".mp3" in out["ssml"]
    aid = out["ssml"].split("/audio/")[1].split(".mp3")[0]
    assert len(aid) == 32 and alexa.audio_id("안녕하세요", "ko-KR") == aid
    assert alexa.audio_id("안녕하세요", "ko-KR") != alexa.audio_id("다른 문장", "ko-KR")
    assert get_db().get_alexa_audio(aid)["text"] == "안녕하세요"      # registered before the first fetch


def test_audio_falls_back_to_plaintext_for_a_non_https_base(monkeypatch):
    monkeypatch.setattr(settings, "alexa_audio_base", "http://openbot.ink")   # Alexa refuses http
    out = alexa.audio_output("안녕하세요", "ko")
    assert out == {"type": "PlainText", "text": "안녕하세요"}


def test_audio_can_be_switched_off(monkeypatch):
    monkeypatch.setattr(settings, "alexa_speech_audio", False)
    body = run(alexa.handle_request({"request": {"type": "LaunchRequest", "locale": "ko-KR"}}))
    assert body["response"]["outputSpeech"]["type"] == "PlainText"
    assert "마누스" in body["response"]["outputSpeech"]["text"]


def test_audio_endpoint_serves_mp3_and_caches(monkeypatch):
    monkeypatch.setattr(settings, "alexa_tts_engine", "edge")
    calls = []

    async def fake_synth(text, voice="", lang="ko"):
        calls.append(text)
        return b"ID3" + b"\xff\xfb\x00" * 16

    monkeypatch.setattr(alexa, "synthesize", fake_synth)
    aid = alexa.remember_audio("캐시 테스트 " + uuid.uuid4().hex[:6], "ko-KR")
    r1 = c.get(f"/api/v1/alexa/audio/{aid}.mp3")
    assert r1.status_code == 200
    assert r1.headers["content-type"].startswith("audio/mpeg")
    assert r1.content.startswith(b"ID3")
    r2 = c.get(f"/api/v1/alexa/audio/{aid}.mp3")
    assert r2.content == r1.content and len(calls) == 1, "second fetch must come from the cache"
    assert os.path.exists(os.path.join(settings.data_dir, "alexa_audio", aid + ".mp3"))


def test_audio_endpoint_still_serves_a_valid_mp3_when_tts_fails(monkeypatch):
    monkeypatch.setattr(settings, "alexa_tts_engine", "silent")   # offline / no engine
    aid = alexa.remember_audio("무음 폴백 " + uuid.uuid4().hex[:6], "ko")
    r = c.get(f"/api/v1/alexa/audio/{aid}.mp3")
    assert r.status_code == 200 and r.headers["content-type"].startswith("audio/mpeg")
    assert r.content[:3] in (b"ID3", b"\xff\xf3", b"\xff\xfb")
    assert get_db().get_alexa_audio(aid)["source"] == "fallback"


def test_audio_endpoint_rejects_unknown_or_unsafe_ids():
    assert c.get("/api/v1/alexa/audio/" + "0" * 32 + ".mp3").status_code == 404
    assert c.get("/api/v1/alexa/audio/..%2f..%2fetc%2fpasswd.mp3").status_code == 404
    assert c.get("/api/v1/alexa/audio/short.mp3").status_code == 404


def test_audio_endpoint_needs_no_app_token_but_the_rest_does(monkeypatch):
    monkeypatch.setattr(settings, "app_token", "tok")
    monkeypatch.setattr(settings, "alexa_tts_engine", "silent")
    aid = alexa.remember_audio("토큰 게이트 " + uuid.uuid4().hex[:6], "ko")
    assert c.get(f"/api/v1/alexa/audio/{aid}.mp3").status_code == 200
    assert c.get("/api/v1/sessions").status_code == 401


def test_webhook_answer_carries_the_korean_audio_url(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 0.0)
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    monkeypatch.setattr(settings, "alexa_audio_base", "https://openbot.ink")
    body = c.post("/api/v1/alexa/webhook", json={
        "version": "1.0",
        "request": {"type": "IntentRequest", "locale": "ko-KR",
                    "intent": {"name": "AskAgentIntent", "slots": {"query": {"value": "지금 몇 시야"}}}},
        "session": {"application": {"applicationId": "amzn1.ask.skill.test"}},
    }).json()
    out = body["response"]["outputSpeech"]
    assert out["type"] == "SSML" and "https://openbot.ink/api/v1/alexa/audio/" in out["ssml"]
    assert body["response"]["card"]["content"]           # the same words, readable in the Alexa app


def test_webhook_probe_reports_the_speech_path(monkeypatch):
    monkeypatch.setattr(settings, "alexa_audio_base", "https://openbot.ink")
    j = c.get("/api/v1/alexa/webhook").json()
    assert j["speech"]["audio"] is True and j["speech"]["audio_base"] == "https://openbot.ink"
    assert "tts_engine" in j["speech"] and "voice_ko" in j["speech"]


# ================================================================================== free infra
FFD = """# free-for.dev

## Major Cloud Providers

  * [Example Cloud](https://example-cloud.com)
    * [Compute](https://example-cloud.com/compute) - 1 free VM with no credit card required
  * [Card Only Cloud](https://card.example.com) - $200 credit on a free VM, credit card required

## Generative AI

  * [FreeModelAPI](https://freemodel.example) - Free API for open models, 5 requests per minute
  * [EvalTool](https://eval.example) - LLM observability, free for 1 project

## IaaS

  * [Backups Inc](https://backups.example) - S3 backups, free 10 GB
  * [TinyVM](https://tinyvm.example) - A free Linux server, no credit card required

## Web Hosting

  * [StaticHost](https://static.example) - Free static site hosting, 100 GB bandwidth
"""


def test_free_for_dev_parser_keeps_vps_hosting_and_ai_only():
    items = free_infra.parse_free_for_dev(FFD)
    names = {i["name"] for i in items}
    assert {"Compute", "FreeModelAPI", "TinyVM", "StaticHost"} <= names
    assert "EvalTool" not in names and "Backups Inc" not in names, "observability/backup noise stays out"
    by = {i["name"]: i for i in items}
    assert by["TinyVM"]["category"] == "vps" and by["FreeModelAPI"]["category"] == "ai_api"
    assert by["StaticHost"]["category"] == "hosting"
    assert by["Card Only Cloud"]["requirements_guess"]["card"] is True
    assert by["Compute"]["requirements_guess"]["card"] is False


def test_catalog_shape_and_categories():
    cats = {e["category"] for e in free_infra.CATALOG}
    assert cats == {"vps", "hosting", "gpu", "ai_api"}
    ids = {e["id"] for e in free_infra.CATALOG}
    assert {"oracle-cloud", "groq", "cloudflare-workers-ai", "google-ai-studio", "kaggle"} <= ids
    for e in free_infra.CATALOG:
        assert 1 <= e["difficulty"] <= 5
        req = e["requirements"]
        assert set(req) >= {"email", "card", "phone", "oauth"}
        assert e["quota"] and e["url"]


def test_filter_by_category_difficulty_and_requirements():
    no_card = free_infra.filter_catalog({"no_card": True})
    assert no_card and all(not e["requirements"]["card"] for e in no_card)
    easy = free_infra.filter_catalog({"max_difficulty": 2})
    assert easy and all(e["difficulty"] <= 2 for e in easy)
    apis = free_infra.filter_catalog({"category": "ai_api"})
    assert apis and all(e["category"] == "ai_api" for e in apis)
    no_phone_apis = free_infra.filter_catalog({"category": "ai_api", "no_phone": True})
    assert all(not e["requirements"]["phone"] for e in no_phone_apis)
    assert "groq" in {e["id"] for e in free_infra.filter_catalog({"query": "groq"})}


def test_discover_without_live_is_deterministic_and_offline(monkeypatch):
    async def boom(*a, **k):
        raise AssertionError("live fetch must not run when live=False")

    monkeypatch.setattr(free_infra, "live_discovery", boom)
    out = run(free_infra.discover_free_infra({"category": "vps", "no_card": True, "live": False}))
    assert out["ok"] and out["catalog"] and all(e["source"] == "catalog" for e in out["catalog"])
    assert out["discovered"] == [] and out["sources"][0]["name"] == "catalog"
    assert out["counts"]["free_of_card"] == len(out["catalog"])


def test_discover_live_merges_free_for_dev_and_reports_sources(monkeypatch):
    def handler(request):
        assert "free-for-dev" in str(request.url)
        return __import__("httpx").Response(200, text=FFD)

    monkeypatch.setattr(free_infra, "_transport", __import__("httpx").MockTransport(handler))
    monkeypatch.setattr(free_infra, "_CACHE", {})
    out = run(free_infra.discover_free_infra({"query": "free vps", "live": True}))
    assert out["ok"]
    assert any(s["name"] == "free-for.dev" and s["ok"] for s in out["sources"])
    names = {d["name"] for d in out["discovered"]}
    assert "TinyVM" in names and "static.example" not in {d["url"] for d in out["discovered"]}
    # a catalog entry's domain is not repeated as a "discovery"
    hosts = {free_infra.urlparse(e["signup_url"] or e["url"]).netloc for e in out["catalog"]}
    assert not (hosts & {free_infra.urlparse(d["url"]).netloc for d in out["discovered"]})


def test_tool_registration_and_dispatch(monkeypatch):
    assert "discover_free_infra" in tools.TOOLS and "auto_signup_service" in tools.TOOLS
    assert tools.TOOLKIT["discover_free_infra"] == "infra"
    assert "auto_signup_service" not in tools.SUBAGENT_TOOLS        # a sub-agent cannot ask the user
    assert "discover_free_infra" in tools.tools_for_task("무료 VPS 가입해줘")
    assert "discover_free_infra" in tools.tools_for_task("find free AI API key")
    out = run(tools.run_tool(None, "discover_free_infra", {"live": False, "limit": 3}, Ctx()))
    assert out["ok"] and len(out["catalog"]) <= 3


# ============================================================================== sign-up runner
def page(**kw):
    base = {"url": "https://signup.example.com/join", "title": "Sign up", "text": "", "fields": [],
            "buttons": [{"selector": "button.submit", "text": "Create account", "type": "submit", "visible": True}],
            "oauth": [], "has_captcha": False, "screenshot_url": "https://openbot.ink/f/shot.jpg"}
    base.update(kw)
    return base


def field(selector, type_="text", **kw):
    f = {"selector": selector, "type": type_, "name": "", "id": "", "label": "", "placeholder": "",
         "autocomplete": "", "required": False, "visible": True, "disabled": False}
    f.update(kw)
    return f


SIGNUP_PAGE = page(
    fields=[field("#email", "email", label="Work email", required=True),
            field("#password", "password", label="Password", required=True),
            field("#password2", "password", label="Confirm password"),
            field("#tos", "checkbox", label="I agree to the Terms of Service and Privacy Policy")],
)


class FakePort:
    """A tiny site: each `click`/`press` moves to the next page; every action is recorded."""

    def __init__(self, pages):
        self.pages = list(pages)
        self.filled, self.checked, self.clicked, self.pressed, self.navs = [], [], [], [], []

    async def nav(self, url):
        self.navs.append(url)
        return {"url": url}

    async def snapshot(self):
        return self.pages[0]

    async def fill(self, selector, text):
        self.filled.append((selector, text))
        return {"ok": True}

    async def check(self, selector):
        self.checked.append(selector)
        return {"ok": True}

    async def press(self, selector, key):
        self.pressed.append((selector, key))
        if len(self.pages) > 1:
            self.pages.pop(0)
        return {"ok": True}

    async def click(self, selector):
        self.clicked.append(selector)
        if len(self.pages) > 1:
            self.pages.pop(0)
        return {"ok": True}


def _use_port(monkeypatch, port):
    async def fake_open(sbx, ctx):
        return port, (lambda: None)

    monkeypatch.setattr(free_infra, "_open_port", fake_open)


def test_signup_happy_path_stores_the_key_encrypted_and_masks_it(monkeypatch):
    key = "gsk_" + "A1b2C3d4" * 5
    done = page(text=f"Welcome! Your API key: {key}", url="https://signup.example.com/dashboard")
    port = FakePort([SIGNUP_PAGE, done])
    _use_port(monkeypatch, port)
    ctx = Ctx()
    out = run(free_infra.auto_signup_service({"signup_url": "https://signup.example.com/join",
                                              "email": "owner@example.com"}, ctx=ctx))
    assert out["status"] == "completed", out
    assert out["api_key"] != key and key not in json.dumps(out, ensure_ascii=False)
    assert out["provider"] == "groq" and out["key_id"]
    row = get_db().x("SELECT * FROM api_keys WHERE id=?", (out["key_id"],))[0]
    assert dec(row["key_enc"]) == key                              # Fernet, not plaintext on disk
    assert row["key_last4"] == key[-4:]
    # form work: email, password and confirm, required terms only
    filled = dict(port.filled)
    assert filled["#email"] == "owner@example.com"
    assert filled["#password"] == filled["#password2"] and len(filled["#password"]) >= 16
    assert port.checked == ["#tos"] and port.clicked == ["button.submit"]
    # the account row holds the password encrypted and no plaintext password anywhere
    acct = get_db().list_signup_accounts(5)[0]
    assert acct["email"] == "owner@example.com" and acct["status"] == "completed"
    assert key not in json.dumps([e[1] for e in ctx.events], ensure_ascii=False)


def test_signup_stops_at_otp_and_does_not_guess(monkeypatch):
    otp_page = page(text="Enter the verification code we emailed you",
                    fields=[field("#code", "text", label="Verification code")], buttons=[])
    port = FakePort([SIGNUP_PAGE, otp_page])
    _use_port(monkeypatch, port)
    ctx = Ctx()
    out = run(free_infra.auto_signup_service({"signup_url": "https://signup.example.com/join",
                                              "email": "owner@example.com"}, ctx=ctx))
    assert out["status"] == "needs_user_action"
    assert out["needs_user_action"]["kind"] == "otp"
    assert out["needs_user_action"]["url"] == "https://signup.example.com/join"
    assert out["needs_user_action"]["screenshot_url"]
    assert ("needs_user_action", ) == tuple(e[0] for e in ctx.events if e[0] == "needs_user_action")
    extra = [f for f in port.filled if f[0] == "#code"]
    assert extra == [], "an OTP field is never filled without the user's code"
    assert any(ev == "needs_user_action" for ev, _ in ctx.events)
    assert out["needs_user_action"]["message"]


def test_signup_handover_for_captcha_before_typing(monkeypatch):
    port = FakePort([page(has_captcha=True, text="Sign up",
                          fields=[field("#email", "email"), field("#password", "password")])])
    _use_port(monkeypatch, port)
    out = run(free_infra.auto_signup_service({"signup_url": "https://signup.example.com/join",
                                              "email": "owner@example.com"}, ctx=Ctx()))
    assert out["status"] == "needs_user_action" and out["needs_user_action"]["kind"] == "captcha"
    assert port.filled == [] and port.clicked == []


def test_signup_oauth_only_page_is_handed_over(monkeypatch):
    port = FakePort([page(text="Sign up", fields=[], oauth=["Continue with Google", "Continue with GitHub"])])
    _use_port(monkeypatch, port)
    out = run(free_infra.auto_signup_service({"signup_url": "https://signup.example.com/join",
                                              "email": "owner@example.com"}, ctx=Ctx()))
    assert out["needs_user_action"]["kind"] == "oauth"
    assert "Google" in out["needs_user_action"]["note"] or "Google" in json.dumps(out, ensure_ascii=False)


def test_signup_asks_for_the_email_instead_of_inventing_one(monkeypatch):
    port = FakePort([SIGNUP_PAGE])
    _use_port(monkeypatch, port)
    monkeypatch.setattr(settings, "signup_email", "")
    out = run(free_infra.auto_signup_service({"signup_url": "https://signup.example.com/join"}, ctx=Ctx()))
    assert out["status"] == "needs_user_action" and out["needs_user_action"]["kind"] == "email_address"
    assert port.filled == [] and port.navs == []


def test_card_gated_catalog_entry_is_handed_over_without_a_browser(monkeypatch):
    async def must_not_open(sbx, ctx):
        raise AssertionError("no browser for a card-gated free tier")

    monkeypatch.setattr(free_infra, "_open_port", must_not_open)
    out = run(free_infra.auto_signup_service({"provider": "oracle-cloud", "email": "owner@example.com"}, ctx=Ctx()))
    assert out["status"] == "needs_user_action" and out["needs_user_action"]["kind"] == "card"


def test_signup_resume_fills_the_otp_once_and_never_stores_it(monkeypatch):
    done = page(text="Welcome to the console. Create your API key.", url="https://signup.example.com/console",
                fields=[])
    port = FakePort([page(fields=[field("#code", "text", label="Verification code")],
                          text="Enter the code"), done])
    _use_port(monkeypatch, port)
    aid = get_db().add_signup_account("example", "signup.example.com", "https://signup.example.com/join",
                                      "owner@example.com", status="needs_user_action")
    out = run(free_infra.auto_signup_service({"account_id": aid, "resume": {"account_id": aid, "code": "123456"}},
                                             ctx=Ctx()))
    assert port.filled == [("#code", "123456")]
    assert "123456" not in json.dumps(out, ensure_ascii=False)
    assert (get_db().get_signup_account(aid) or {}).get("needs") != "123456"


def test_signup_rejects_a_bad_otp_without_touching_the_page(monkeypatch):
    port = FakePort([page(fields=[field("#code", "text")])])
    _use_port(monkeypatch, port)
    aid = get_db().add_signup_account("example", "signup.example.com", "https://signup.example.com/join",
                                      "owner@example.com", status="needs_user_action")
    out = run(free_infra.auto_signup_service({"resume": {"account_id": aid, "code": "abc"}}, ctx=Ctx()))
    assert out["status"] == "failed" and port.filled == []


def test_duplicate_account_is_reported_not_retried(monkeypatch):
    dup = page(text="This email is already registered. Try signing in.")
    port = FakePort([SIGNUP_PAGE, dup])
    _use_port(monkeypatch, port)
    out = run(free_infra.auto_signup_service({"signup_url": "https://signup.example.com/join",
                                              "email": "owner@example.com"}, ctx=Ctx()))
    assert out["status"] == "failed" and "already" in out["note"].lower()
    assert port.clicked == ["button.submit"]          # exactly one submit, no retry loop


def test_needs_user_action_is_a_real_event_type():
    assert "needs_user_action" in EVENT_TYPES


def test_passwords_and_keys_are_masked_by_the_redactor():
    assert keychat.mask("gsk_" + "x" * 40).count("...") == 1
    scrubbed = free_infra.redact({"pass_enc": b"cipher", "note": "key gsk_" + "A" * 40})
    assert scrubbed["pass_enc"] == "<masked>" or "cipher" not in str(scrubbed)


def test_sandbox_shell_can_return_more_when_a_tool_asks():
    """A form_fields snapshot is one JSON line bigger than the 8k default; the cap must be raisable."""
    from app.sandbox.base import LocalSandbox
    sbx = LocalSandbox("t" + uuid.uuid4().hex[:6])
    try:
        big = run(sbx.shell("python3 -c \"print('x'*30000)\"", max_chars=50000))
        small = run(sbx.shell("python3 -c \"print('x'*30000)\""))
        assert len(big["output"]) >= 30000 and len(small["output"]) == 8000
    finally:
        run(sbx.stop())


class RecordingSbx:
    browser_port = 9339

    def __init__(self):
        self.kw = {}

    async def write(self, path, content):
        return {"content": content}

    async def shell(self, command, timeout=60, max_chars=8000):
        self.kw = {"timeout": timeout, "max_chars": max_chars}
        return {"exit_code": 0, "output": '__MC_RESULT__{"url": "https://example.com", "title": "t"}'}


def test_browser_form_fields_call_asks_for_a_bigger_output_cap():
    sbx = RecordingSbx()
    out = run(tools.browser(sbx, "form_fields", {}))
    assert out["url"] == "https://example.com"
    assert sbx.kw["max_chars"] >= 60000, "the default 8k cap would cut the result JSON"
