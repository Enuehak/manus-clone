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
    """What the user hears: `text` for a PlainText answer, the card for an SSML audio answer (Korean has no
    Alexa voice, so the spoken part is an MP3 and the same words ride along as a card)."""
    body = resp.json()["response"] if hasattr(resp, "json") else resp["response"]
    out = body["outputSpeech"]
    return out.get("text") or body["card"]["content"]


def _reprompt(resp):
    body = resp.json()["response"] if hasattr(resp, "json") else resp["response"]
    out = body["reprompt"]["outputSpeech"]
    return out.get("text") or body["card"]["content"]


def _sessions_titled(fragment):
    return [s for s in get_db().list_sessions(limit=1000) if fragment in (s.get("title") or "")]


# ------------------------------------------------------------------ request types
def test_launch_keeps_the_session_open():
    r = c.post(URL, json=payload("LaunchRequest"))
    assert r.status_code == 200
    body = r.json()
    assert body["version"] == "1.0"
    # Korean has no Alexa TTS voice: the answer is SSML audio, with the words in a card
    assert body["response"]["outputSpeech"]["type"] == "SSML"
    assert "<audio src=\"https://" in body["response"]["outputSpeech"]["ssml"]
    assert "/api/v1/alexa/audio/" in body["response"]["outputSpeech"]["ssml"]
    assert "마누스" in _speech(r)
    assert body["response"]["shouldEndSession"] is False
    assert body["response"]["reprompt"]["outputSpeech"]["type"] == "SSML"


def test_launch_in_english_for_en_locale():
    r = c.post(URL, json=payload("LaunchRequest", locale="en-US"))
    assert "Manus" in _speech(r)
    assert r.json()["response"]["shouldEndSession"] is False


def test_session_ended_is_a_clean_200():
    r = c.post(URL, json=payload("SessionEndedRequest"))
    assert r.status_code == 200
    assert r.json()["response"]["shouldEndSession"] is True


def test_unknown_request_type_gets_200():
    body = dict(payload("System.ExceptionEncountered"))
    r = c.post(URL, json=body)
    assert r.status_code == 200 and r.json()["version"] == "1.0"


def test_stop_intent_says_goodbye():
    r = c.post(URL, json=payload(name="AMAZON.StopIntent", slots={}))
    assert r.json()["response"]["shouldEndSession"] is True
    assert "불러" in _speech(r)


def test_help_intent_stays_open():
    r = c.post(URL, json=payload(name="AMAZON.HelpIntent", slots={}))
    assert r.json()["response"]["shouldEndSession"] is False
    assert "날씨" in _speech(r)


def test_empty_question_asks_again():
    r = c.post(URL, json=payload(slots={}))
    resp = r.json()["response"]
    assert resp["shouldEndSession"] is False
    assert "무엇을" in _speech(r)
    assert _reprompt(r)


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
    assert resp["outputSpeech"]["type"] == "SSML"
    assert _speech(r) == "서울은 지금 맑고 기온은 영상 3도입니다."
    # the audio id in the SSML is a real, registered answer (fetched later by Alexa)
    aid = resp["outputSpeech"]["ssml"].split("/audio/")[1].split(".mp3")[0]
    assert get_db().get_alexa_audio(aid)["text"] == "서울은 지금 맑고 기온은 영상 3도입니다."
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
    r = c.post(URL, json=payload(name="CatchAllIntent",
                                 slots={"utterance": {"name": "utterance", "value": "내일 비 와?"}}))
    assert _speech(r) == "네, 알겠습니다."
    assert "내일 비 와?" in fake.calls[0][1]["content"]


def test_answer_without_a_query_slot_uses_any_filled_slot(monkeypatch):
    fake = FakeLLM("좋아요.")
    monkeypatch.setattr(alexa, "get_llm", lambda *a, **k: fake)
    r = c.post(URL, json=payload(slots={"somethingElse": {"name": "somethingElse", "value": "안녕"}}))
    assert _speech(r) == "좋아요."


def test_mock_model_json_is_never_spoken(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 6.0)
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    r = c.post(URL, json=payload())
    resp = r.json()["response"]
    spoken = _speech(r)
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
    r = c.post(URL, json=payload())
    assert "다시 시도" in _speech(r)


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
    assert "백그라운드" in _speech(res)
    assert res["response"]["shouldEndSession"] is True


def test_quick_answer_does_not_start_a_background_run(monkeypatch):
    monkeypatch.setattr(alexa, "quick_answer", _async_return("답입니다."))
    monkeypatch.setattr(settings, "alexa_background_run", "auto")
    calls = []
    res = asyncio.run(alexa.handle_request(payload(), start_run=lambda *a: calls.append(a)))
    assert calls == []
    assert _speech(res) == "답입니다."


def test_always_mode_starts_the_run_even_with_an_answer(monkeypatch):
    monkeypatch.setattr(alexa, "quick_answer", _async_return("답입니다."))
    monkeypatch.setattr(settings, "alexa_background_run", "always")
    calls = []
    res = asyncio.run(alexa.handle_request(payload(), start_run=lambda *a: calls.append(a)))
    assert len(calls) == 1 and _speech(res) == "답입니다."


def test_off_mode_never_starts_a_run(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 0.0)
    monkeypatch.setattr(settings, "alexa_background_run", "off")
    calls = []
    res = asyncio.run(alexa.handle_request(payload(), start_run=lambda *a: calls.append(a)))
    assert calls == []
    assert "다시 시도" in _speech(res)


def test_a_failing_runner_start_still_answers(monkeypatch):
    monkeypatch.setattr(settings, "alexa_answer_timeout", 0.0)
    monkeypatch.setattr(settings, "alexa_background_run", "auto")

    def boom(*a):
        raise RuntimeError("no sandbox")

    res = asyncio.run(alexa.handle_request(payload(), start_run=boom))
    assert res["response"]["shouldEndSession"] is True
    assert "다시 시도" in _speech(res)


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
