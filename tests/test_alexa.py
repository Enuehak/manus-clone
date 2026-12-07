"""Alexa custom-skill webhook (`backend/app/alexa.py`).

Covers the three request types, the skill-id gate, the empty-question loop, the quick-answer path
(fake model), the background-run fallback, and the speech cleaner. The default model is `mock`
(tests/conftest.py) and its JSON tool call must never be read out loud.
"""
import asyncio
import sys, os, tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.update(DEFAULT_MODEL="mock", SANDBOX_MODE="local", SCHEDULER_ENABLED="0")

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app import alexa
from app.config import settings
from app.db import get_db

URL = "/api/v1/alexa/webhook"
SKILL = "amzn1.ask.skill.0000-1111-2222"
c = TestClient(app)


def payload(kind="IntentRequest", name="AskAgentIntent", slots=None, locale="ko-KR",
            app_id=SKILL, session_id="amzn1.echo-api.session.test"):
    req = {"type": kind, "requestId": "amzn1.echo-api.request.test",
           "timestamp": "2026-12-07T00:00:00Z", "locale": locale}
    if kind == "IntentRequest":
        req["intent"] = {"name": name,
                         "slots": {"query": {"name": "query", "value": "오늘 날씨 어때"}} if slots is None else slots}
    body = {"version": "1.0", "request": req, "context": {"System": {"application": {"applicationId": app_id}}}}
    if kind != "SessionEndedRequest" or session_id:
        body["session"] = {"new": True, "sessionId": session_id, "application": {"applicationId": app_id},
                           "user": {"userId": "amzn1.ask.account.test"}}
    return body


class FakeLLM:
    def __init__(self, text):
        self.text, self.calls = text, []

    async def complete(self, messages):
        self.calls.append(messages)
        return self.text


def _speech(resp):
    return resp.json()["response"]["outputSpeech"]["text"]


def _sessions_titled(fragment):
    return [s for s in get_db().list_sessions(limit=1000) if fragment in (s.get("title") or "")]


# ------------------------------------------------------------------ request types
def test_launch_keeps_the_session_open():
    r = c.post(URL, json=payload("LaunchRequest"))
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "1.0"
    assert body["response"]["outputSpeech"]["type"] == "PlainText"
    assert "마누스" in body["response"]["outputSpeech"]["text"]
    assert body["response"]["shouldEndSession"] is False
    assert body["response"]["reprompt"]["outputSpeech"]["type"] == "PlainText"


def test_launch_in_english_for_en_locale():
    body = c.post(URL, json=payload("LaunchRequest", locale="en-US")).json()
    assert "Manus" in body["response"]["outputSpeech"]["text"]
    assert body["response"]["shouldEndSession"] is False


def test_session_ended_is_a_clean_200():
    r = c.post(URL, json=payload("SessionEndedRequest"))
    assert r.status_code == 200
    assert r.json()["response"]["shouldEndSession"] is True


def test_unknown_request_type_gets_200():
    body = dict(payload("System.ExceptionEncountered"))
    r = c.post(URL, json=body)
    assert r.status_code == 200 and r.json()["version"] == "1.0"


def test_stop_intent_says_goodbye():
    body = c.post(URL, json=payload(name="AMAZON.StopIntent", slots={})).json()
    assert body["response"]["shouldEndSession"] is True
    assert "불러" in body["response"]["outputSpeech"]["text"]


def test_help_intent_stays_open():
    body = c.post(URL, json=payload(name="AMAZON.HelpIntent", slots={})).json()
    assert body["response"]["shouldEndSession"] is False
    assert "날씨" in body["response"]["outputSpeech"]["text"]


def test_empty_question_asks_again():
    body = c.post(URL, json=payload(slots={})).json()
    resp = body["response"]
    assert resp["shouldEndSession"] is False
    assert "무엇을" in resp["outputSpeech"]["text"]
    assert resp["reprompt"]["outputSpeech"]["text"]


def test_empty_slot_value_is_an_empty_question():
    body = c.post(URL, json=payload(slots={"query": {"name": "query", "value": "   "}})).json()
    assert body["response"]["shouldEndSession"] is False


# ------------------------------------------------------------------ question -> answer
def test_intent_is_answered_in_time(monkeypatch):
    fake = FakeLLM("서울은 지금 맑고 기온은 영상 3도입니다.")
    monkeypatch.setattr(alexa, "get_llm", lambda *a, **k: fake)
    monkeypatch.setattr(settings, "alexa_answer_timeout", 6.0)
    monkeypatch.setattr(settings, "alexa_background_run", "auto")
    r = c.post(URL, json=payload())
    assert r.status_code == 200
    resp = r.json()["response"]
    assert resp["outputSpeech"]["type"] == "PlainText"
    assert resp["outputSpeech"]["text"] == "서울은 지금 맑고 기온은 영상 3도입니다."
    assert resp["shouldEndSession"] is True
    # the question reached the model, with a speakable-answer system prompt in the right language
    assert "오늘 날씨 어때" in fake.calls[0][1]["content"]
    assert "Korean" in fake.calls[0][0]["content"]
    assert "no markdown" in fake.calls[0][0]["content"]
    # the exchange is kept in the app's history as a finished session
    kept = _sessions_titled("오늘 날씨")
    assert kept and kept[0]["status"] == "completed"


def test_other_slot_names_are_read(monkeypatch):
    fake = FakeLLM("네, 알겠습니다.")
    monkeypatch.setattr(alexa, "get_llm", lambda *a, **k: fake)
    monkeypatch.setattr(settings, "alexa_background_run", "auto")
    body = c.post(URL, json=payload(name="CatchAllIntent",
                                    slots={"utterance": {"name": "utterance", "value": "내일 비 와?"}})).json()
    assert body["response"]["outputSpeech"]["text"] == "네, 알겠습니다."
    assert "내일 비 와?" in fake.calls[0][1]["content"]


def test_answer_without_a_query_slot_uses_any_filled_slot(monkeypatch):
    fake = FakeLLM("좋아요.")
    monkeypatch.setattr(alexa, "get_llm", lambda *a, **k: fake)
    body = c.post(URL, json=payload(slots={"somethingElse": {"name": "somethingElse", "value": "안녕"}})).json()
    assert body["response"]["outputSpeech"]["text"] == "좋아요."


def test_mock_model_json_is_never_spoken(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 6.0)
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    resp = c.post(URL, json=payload()).json()["response"]
    spoken = resp["outputSpeech"]["text"]
    assert "{" not in spoken and "step_complete" not in spoken
    assert resp["shouldEndSession"] is True


def test_slow_or_failing_model_falls_back(monkeypatch):
    class SlowLLM:
        async def complete(self, messages):
            await asyncio.sleep(5)
            return "너무 늦은 답"

    monkeypatch.setattr(alexa, "get_llm", lambda *a, **k: SlowLLM())
    monkeypatch.setattr(settings, "alexa_answer_timeout", 0.05)
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    resp = c.post(URL, json=payload()).json()["response"]
    assert "다시 시도" in resp["outputSpeech"]["text"]


# ------------------------------------------------------------------ background run
def test_no_quick_answer_starts_a_background_run(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 0.0)   # no quick answer at all
    monkeypatch.setattr(settings, "alexa_background_run", "auto")
    calls = []
    res = asyncio.run(alexa.handle_request(payload(), start_run=lambda *a: calls.append(a)))
    assert len(calls) == 1
    sid, question, model_id, mode = calls[0]
    assert question == "오늘 날씨 어때" and model_id is None and mode == "fast"
    assert get_db().get_session(sid)["title"].startswith("🎤")
    assert "백그라운드" in res["response"]["outputSpeech"]["text"]
    assert res["response"]["shouldEndSession"] is True


def test_quick_answer_does_not_start_a_background_run(monkeypatch):
    monkeypatch.setattr(alexa, "quick_answer", _async_return("답입니다."))
    monkeypatch.setattr(settings, "alexa_background_run", "auto")
    calls = []
    res = asyncio.run(alexa.handle_request(payload(), start_run=lambda *a: calls.append(a)))
    assert calls == []
    assert res["response"]["outputSpeech"]["text"] == "답입니다."


def test_always_mode_starts_the_run_even_with_an_answer(monkeypatch):
    monkeypatch.setattr(alexa, "quick_answer", _async_return("답입니다."))
    monkeypatch.setattr(settings, "alexa_background_run", "always")
    calls = []
    res = asyncio.run(alexa.handle_request(payload(), start_run=lambda *a: calls.append(a)))
    assert len(calls) == 1 and res["response"]["outputSpeech"]["text"] == "답입니다."


def test_off_mode_never_starts_a_run(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 0.0)
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    calls = []
    res = asyncio.run(alexa.handle_request(payload(), start_run=lambda *a: calls.append(a)))
    assert calls == []
    assert "다시 시도" in res["response"]["outputSpeech"]["text"]


def test_a_failing_runner_start_still_answers(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 0.0)
    monkeypatch.setattr(settings, "alexa_background_run", "auto")

    def boom(*a):
        raise RuntimeError("no sandbox")

    res = asyncio.run(alexa.handle_request(payload(), start_run=boom))
    assert res["response"]["shouldEndSession"] is True
    assert "다시 시도" in res["response"]["outputSpeech"]["text"]


# ------------------------------------------------------------------ skill id gate
def test_other_skill_is_rejected_and_ours_accepted(monkeypatch):
    monkeypatch.setattr(settings, "alexa_skill_id", "amzn1.ask.skill.expected")
    assert c.post(URL, json=payload("LaunchRequest", app_id="amzn1.ask.skill.other")).status_code == 403
    assert c.post(URL, json=payload("LaunchRequest", app_id="amzn1.ask.skill.expected")).status_code == 200


def test_request_without_application_id_is_rejected_when_gated(monkeypatch):
    monkeypatch.setattr(settings, "alexa_skill_id", "amzn1.ask.skill.expected")
    body = payload("LaunchRequest")
    body.pop("context")
    body.pop("session")
    assert c.post(URL, json=body).status_code == 403


def test_ungated_by_default():
    body = c.post(URL, json=payload("LaunchRequest", app_id="amzn1.ask.skill.anything")).json()
    assert body["response"]["shouldEndSession"] is False


# ------------------------------------------------------------------ transport
def test_webhook_needs_no_app_token(monkeypatch):
    monkeypatch.setattr(settings, "app_token", "secret-token")
    assert c.post("/api/v1/sessions").status_code == 401          # the rest of /api stays gated
    assert c.post(URL, json=payload("LaunchRequest")).status_code == 200


def test_broken_body_is_400():
    r = c.post(URL, content=b"not json", headers={"content-type": "application/json"})
    assert r.status_code == 400
    assert c.post(URL, json=["not", "an", "object"]).status_code == 400


def test_get_is_a_route_probe_without_secrets(monkeypatch):
    monkeypatch.setattr(settings, "alexa_skill_id", "amzn1.ask.skill.secret-value")
    body = c.get(URL).json()
    assert body["ok"] is True and body["skill_id_required"] is True
    assert "secret-value" not in str(body)
    assert "post" in str(body["method"]).lower()


# ------------------------------------------------------------------ speech cleaner
def test_to_speech_cleans_markdown_links_and_lists():
    out = alexa.to_speech("**서울**은 맑습니다. 자세한 내용은 [기상청](https://kma.go.kr)에서 보세요.\n\n"
                          "- 우산은 필요 없어요.\n- 미세먼지는 보통입니다.")
    assert "*" not in out and "http" not in out and "](" not in out
    assert out.startswith("서울은 맑습니다") and "기상청" in out and "우산은 필요 없어요" in out


def test_to_speech_rejects_tool_json_and_ssml_noise():
    assert alexa.to_speech('{"tool": "shell_exec", "args": {}}') == ""
    assert alexa.to_speech('```json\n{"tool": "x"}\n```') == ""
    assert alexa.to_speech("   ") == ""
    assert alexa.to_speech("~~~ !!!") == ""
    assert "<speak>" not in alexa.to_speech("<speak>안녕하세요</speak>")


def test_to_speech_caps_length_on_a_sentence_boundary():
    long = ("첫 번째 문장입니다. " * 60).strip()
    out = alexa.to_speech(long)
    assert len(out) <= alexa.MAX_SPEECH
    assert out.endswith(".")
    no_space = "가" * 900
    assert len(alexa.to_speech(no_space)) <= alexa.MAX_SPEECH


def test_extract_query_prefers_named_slots():
    assert alexa.extract_query({"slots": {"text": {"value": "본문"}, "query": {"value": "질문"}}}) == "질문"
    assert alexa.extract_query({"slots": {"other": {"value": "값"}}}) == "값"
    assert alexa.extract_query({}) == ""
    assert alexa.extract_query({"slots": {"query": {"value": " "}}}) == ""


def test_application_id_reads_both_places():
    assert alexa.application_id({"session": {"application": {"applicationId": "a"}}}) == "a"
    assert alexa.application_id({"context": {"System": {"application": {"applicationId": "b"}}}}) == "b"
    assert alexa.application_id({}) == ""


def _async_return(value):
    async def _f(*a, **k):
        return value
    return _f


# ------------------------------------------------------------------ MP3 <audio> answers
from app import tts  # noqa: E402


def _mp3(ver_bits=0b10, br_index=6, sr_index=1, frames=40) -> bytes:
    """Synthetic MPEG Layer III stream: default MPEG-2, 48 kbps, 24 kHz mono (what Alexa accepts)."""
    head = bytes([0xFF, 0xE0 | (ver_bits << 3) | (0b01 << 1) | 1, (br_index << 4) | (sr_index << 2), 0xC0])
    return (head + b"\x00" * 140) * frames


def test_mp3_header_is_parsed_and_checked_against_alexa_limits():
    info = tts.mp3_info(_mp3())
    assert (info["mpeg"], info["kbps"], info["rate"], info["channels"]) == (2, 48, 24000, 1)
    assert tts.alexa_mp3_problems(_mp3()) == []
    assert any("MPEG version 1" in p for p in tts.alexa_mp3_problems(_mp3(ver_bits=0b11, br_index=9, sr_index=0)))
    assert any("bit rate" in p for p in tts.alexa_mp3_problems(_mp3(br_index=8)))
    assert tts.alexa_mp3_problems(b"not audio at all") == ["no MPEG audio frame found"]
    assert tts.mp3_info(b"ID3\x04\x00\x00\x00\x00\x00\x05abcde" + _mp3())["kbps"] == 48


def test_response_validator_accepts_what_the_skill_emits():
    assert alexa.response_problems(alexa.speech("안녕하세요")) == []
    assert alexa.response_problems(alexa.speech("hi", end_session=False, reprompt="again?")) == []
    assert alexa.response_problems(alexa.empty_response()) == []
    ok = {"version": "1.0", "response": {"outputSpeech": alexa.audio_speech("https://h.example/a/b.mp3"),
                                         "shouldEndSession": True}}
    assert alexa.response_problems(ok) == []


def test_response_validator_rejects_bad_ssml_and_shapes():
    def with_ssml(s):
        return {"version": "1.0", "response": {"outputSpeech": {"type": "SSML", "ssml": s}, "shouldEndSession": True}}
    assert any("HTTPS" in p for p in alexa.response_problems(with_ssml('<speak><audio src="http://h/a.mp3"/></speak>')))
    assert any(".mp3" in p for p in alexa.response_problems(with_ssml('<speak><audio src="https://h/a.wav"/></speak>')))
    assert any("well-formed" in p for p in alexa.response_problems(with_ssml("<speak><audio src='https://h/a.mp3'></speak>")))
    assert any("<speak>" in p for p in alexa.response_problems(with_ssml("<p>hi</p>")))
    six = "<speak>" + '<audio src="https://h/a.mp3"/>' * 6 + "</speak>"
    assert any("more than 5" in p for p in alexa.response_problems(with_ssml(six)))
    assert any("version" in p for p in alexa.response_problems({"version": "2", "response": {}}))
    assert alexa.response_problems({"version": "1.0", "response": {"outputSpeech": {"type": "Text"}}})
    assert alexa.response_problems("nope") == ["response must be a JSON object"]


def test_audio_url_is_xml_escaped():
    sp = alexa.audio_speech('https://h.example/a.mp3?x=1&y="2"')
    assert alexa.ssml_problems(sp["ssml"]) == []
    assert "&amp;" in sp["ssml"]


@pytest.fixture
def fake_tts(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    calls = []

    async def fake(text, lang="ko"):
        calls.append((text, lang))
        aid = tts.audio_id(text, "fake")
        with open(os.path.join(tts.audio_dir(), aid + ".mp3"), "wb") as f:
            f.write(_mp3())
        return aid
    monkeypatch.setattr(tts, "synthesize", fake)
    return calls


def test_korean_answer_is_returned_as_an_mp3_audio_tag(monkeypatch, fake_tts):
    monkeypatch.setattr(settings, "public_base_url", "https://agent.example")
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest"))
    body = r.json()
    assert alexa.response_problems(body) == []
    sp = body["response"]["outputSpeech"]
    assert sp["type"] == "SSML" and sp["ssml"].startswith('<speak><audio src="https://agent.example/api/v1/alexa/audio/')
    assert body["response"]["reprompt"]["outputSpeech"]["type"] == "PlainText"
    assert fake_tts == [(alexa.STRINGS["ko"]["welcome"], "ko")]
    url = sp["ssml"].split('src="', 1)[1].split('"', 1)[0]
    got = TestClient(app).get(url.replace("https://agent.example", ""))
    assert got.status_code == 200 and got.headers["content-type"] == "audio/mpeg"
    assert tts.alexa_mp3_problems(got.content) == []


def test_forwarded_https_host_is_used_when_no_public_base_url(monkeypatch, fake_tts):
    monkeypatch.setattr(settings, "public_base_url", "")
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest"),
                             headers={"x-forwarded-proto": "https", "x-forwarded-host": "route.example"})
    assert 'src="https://route.example/api/v1/alexa/audio/' in r.json()["response"]["outputSpeech"]["ssml"]


def test_plain_text_stays_without_https_base_or_for_english_or_when_off(monkeypatch, fake_tts):
    monkeypatch.setattr(settings, "public_base_url", "")
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest"))
    assert r.json()["response"]["outputSpeech"]["type"] == "PlainText"      # plain http test host
    monkeypatch.setattr(settings, "public_base_url", "https://agent.example")
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest", locale="en-US"))
    assert r.json()["response"]["outputSpeech"]["type"] == "PlainText"      # auto = Korean only
    monkeypatch.setattr(settings, "alexa_audio", "always")
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest", locale="en-US"))
    assert r.json()["response"]["outputSpeech"]["type"] == "SSML"
    monkeypatch.setattr(settings, "alexa_audio", "off")
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest"))
    assert r.json()["response"]["outputSpeech"]["type"] == "PlainText"
    assert fake_tts == [(alexa.STRINGS["en"]["welcome"], "en")]


def test_tts_failure_or_timeout_falls_back_to_plain_text(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "public_base_url", "https://agent.example")

    async def boom(text, lang="ko"):
        raise RuntimeError("engine down")
    monkeypatch.setattr(tts, "synthesize", boom)
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest"))
    assert r.json()["response"]["outputSpeech"] == {"type": "PlainText", "text": alexa.STRINGS["ko"]["welcome"]}

    async def slow(text, lang="ko"):
        await asyncio.sleep(5)
    monkeypatch.setattr(tts, "synthesize", slow)
    monkeypatch.setattr(settings, "alexa_tts_timeout", 0.2)
    r = TestClient(app).post("/api/v1/alexa/webhook", json=payload("LaunchRequest"))
    assert r.json()["response"]["outputSpeech"]["type"] == "PlainText"


def test_audio_route_rejects_unknown_and_malformed_ids(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    c = TestClient(app)
    assert c.get("/api/v1/alexa/audio/" + "a" * 40 + ".mp3").status_code == 404
    assert c.get("/api/v1/alexa/audio/..%2F..%2Fmanus.db.mp3").status_code == 404
    assert c.get("/api/v1/alexa/audio/" + "a" * 40).status_code == 404


def test_synthesize_reencodes_and_caches(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "tts_engine", "edge")
    n = {"edge": 0, "ff": 0}

    async def edge(text, voice):
        n["edge"] += 1
        return _mp3(ver_bits=0b11, br_index=9, sr_index=0)   # MPEG-1 128 kbps: not acceptable as is

    async def ff(data):
        n["ff"] += 1
        return _mp3()
    monkeypatch.setattr(tts, "_edge", edge); monkeypatch.setattr(tts, "to_alexa_mp3", ff)
    aid = asyncio.run(tts.synthesize("안녕하세요", "ko"))
    assert tts.alexa_mp3_problems(open(tts.audio_path(aid), "rb").read()) == []
    assert asyncio.run(tts.synthesize("안녕하세요", "ko")) == aid and n == {"edge": 1, "ff": 1}
    monkeypatch.setattr(settings, "tts_engine", "off")
    with pytest.raises(RuntimeError):
        asyncio.run(tts.synthesize("다른 말", "ko"))


def test_model_answers_are_only_synthesised_when_opted_in(monkeypatch, fake_tts):
    monkeypatch.setattr(settings, "public_base_url", "https://agent.example")
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    monkeypatch.setattr(alexa, "get_llm", lambda *a, **k: FakeLLM("오늘은 맑아요."))
    assert settings.alexa_audio == "fixed"
    r = c.post(URL, json=payload())
    assert r.json()["response"]["outputSpeech"] == {"type": "PlainText", "text": "오늘은 맑아요."} and fake_tts == []
    monkeypatch.setattr(settings, "alexa_audio", "auto")
    r = c.post(URL, json=payload())
    assert r.json()["response"]["outputSpeech"]["type"] == "SSML" and fake_tts == [("오늘은 맑아요.", "ko")]


def test_clip_ids_are_keyed_by_a_per_deployment_secret(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path / "a"))
    a1, a2 = tts.audio_id("안녕", "v"), tts.audio_id("안녕", "v")
    monkeypatch.setattr(settings, "data_dir", str(tmp_path / "b"))
    assert a1 == a2 and tts.audio_id("안녕", "v") != a1


def test_blank_audio_setting_means_fixed_and_a_short_key_is_refused(monkeypatch, fake_tts, tmp_path):
    monkeypatch.setattr(settings, "public_base_url", "https://agent.example")
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    monkeypatch.setattr(settings, "alexa_audio", "")
    monkeypatch.setattr(alexa, "get_llm", lambda *a, **k: FakeLLM("오늘은 맑아요."))
    assert c.post(URL, json=payload()).json()["response"]["outputSpeech"]["type"] == "PlainText" and fake_tts == []
    monkeypatch.setattr(settings, "data_dir", str(tmp_path / "short"))
    open(os.path.join(tts.audio_dir(), ".salt"), "wb").close()
    with pytest.raises(RuntimeError):
        tts.audio_id("안녕", "v")
