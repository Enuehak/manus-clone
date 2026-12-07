"""Alexa Custom Skill webhook — the agent answers through a speaker (NUGU candle -> Alexa -> here).

`POST /api/v1/alexa/webhook` takes the Alexa Skills Kit request JSON and must answer within ~8 s
(Alexa speaks an error at 10 s), so one request is handled in two layers:

  1. **quick answer** — one plain chat completion (no tools, no sandbox), capped by
     `ALEXA_ANSWER_TIMEOUT`, cleaned into something a speaker can read (`to_speech`).
  2. **background run** — when no quick answer arrives (or `ALEXA_BACKGROUND_RUN=always`), the same
     question is started as a normal agent task in its own session, so the work goes on in the app
     and the user can follow it there.

Only the skill named by `ALEXA_SKILL_ID` may call the endpoint (403 otherwise; empty accepts any
skill). The Alexa request signature (`SignatureCertChainUrl` / `Signature`) is NOT verified — see
README «Alexa 커스텀 스킬» for what that means and where the endpoint gets plugged in.
"""
from __future__ import annotations

import asyncio
import re
import time
import xml.etree.ElementTree as ET
from typing import Callable
from xml.sax.saxutils import quoteattr

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse

from . import tts

from .config import settings
from .db import get_db
from .events import streams
from .llm import get_llm

router = APIRouter()

MAX_QUESTION = 1000   # a spoken utterance is short; anything longer is clipped, not trusted
MAX_SPEECH = 500      # ~30 s of speech: a speaker answer is 1-3 sentences, never a report
ROUND_TRIP = 3        # memory rows folded into the quick-answer prompt

# ko is the default because the candle is Korean; an en locale gets the English strings.
STRINGS: dict[str, dict[str, str]] = {
    "ko": {
        "welcome": "마누스입니다. 무엇이든 물어보세요.",
        "reprompt": "질문을 말씀해 주세요.",
        "help": "하고 싶은 말을 그대로 하시면 됩니다. 예를 들어 '마누스, 오늘 날씨 알려줘'처럼 말씀하세요.",
        "empty": "무엇을 물어보시겠어요?",
        "started": "네, 백그라운드에서 시작했어요. 앱에서 진행 상황을 확인하실 수 있어요.",
        "noanswer": "지금은 바로 답하기 어려워요. 잠시 뒤에 앱에서 다시 시도해 주세요.",
        "bye": "네, 나중에 또 불러 주세요.",
    },
    "en": {
        "welcome": "This is Manus. What can I do for you?",
        "reprompt": "What would you like to ask?",
        "help": "Just say what you want, for example: ask Manus for today's weather.",
        "empty": "What would you like to ask?",
        "started": "Okay, I started it in the background. You can follow the progress in the app.",
        "noanswer": "I can't answer that right now. Please try again from the app in a moment.",
        "bye": "Okay. Call me again anytime.",
    },
}

ANSWER_SYS = (
    "You are the voice of a personal agent on a smart speaker. Answer the question directly in {lang}, "
    "in one or two short sentences (about 40 words at most), as someone would say it out loud: no markdown, "
    "no lists, no links, no code, no file paths. If the request needs real work in a computer (files, "
    "browsing, buying, sending), say in one sentence what you will do and that it is starting in the app. "
    "If you do not know, say so in one short sentence. Never claim work was done that you did not do."
)

_INTENT_QUERY_SLOTS = ("query", "utterance", "text", "question", "q", "phrase", "content", "message",
                       "searchterm", "search_query")
_END_INTENTS = {"AMAZON.StopIntent", "AMAZON.CancelIntent", "AMAZON.NavigateHomeIntent"}

_FENCE = re.compile(r"```.*?(?:```|$)", re.S)
_INLINE_CODE = re.compile(r"`([^`]*)`")
_MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
_MD_LINK = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_MD_HEAD = re.compile(r"(?m)^\s{0,3}#{1,6}\s*")
_MD_BULLET = re.compile(r"(?m)^\s*(?:[-*+•]|\d+[.)])\s+")
_MD_EMPH = re.compile(r"[*_]{1,3}")
_URL = re.compile(r"https?://\S+")
_SSML = re.compile(r"</?(?:speak|break|prosody|emphasis|say-as|voice|p|s|sub|lang)\b[^>]*/?>", re.I)
_SPACES = re.compile(r"[ \t\u00a0]+")
_SENTENCE_END = re.compile(r"[.!?。？！][\"'”’)\]]?\s")


# ------------------------------------------------------------------ response shaping
def speech(text: str, end_session: bool = True, reprompt: str = "") -> dict:
    """Alexa response with a plain-text answer (SSML would need escaping the model's output; plain is safe)."""
    body: dict = {"outputSpeech": {"type": "PlainText", "text": text}, "shouldEndSession": bool(end_session)}
    if reprompt:
        body["reprompt"] = {"outputSpeech": {"type": "PlainText", "text": reprompt}}
    return {"version": "1.0", "response": body}


def empty_response() -> dict:
    """For SessionEndedRequest / System.ExceptionEncountered: Alexa ignores the body, only 200 matters."""
    return {"version": "1.0", "response": {"shouldEndSession": True}}


def audio_speech(url: str) -> dict:
    """outputSpeech that plays one MP3 (`url` must be HTTPS; the attribute is XML-escaped)."""
    return {"type": "SSML", "ssml": f"<speak><audio src={quoteattr(url)}/></speak>"}


MAX_SSML = 8000       # Alexa: outputSpeech at most 8000 characters
MAX_AUDIO_TAGS = 5    # Alexa: at most five <audio> tags in one response


def response_problems(resp: object) -> list[str]:
    """Check a response body against the Alexa Skills Kit response format ([] = valid).

    Covers what this skill emits: version, outputSpeech (PlainText | SSML), reprompt, shouldEndSession,
    and for SSML: well-formed XML, a single <speak> root, <audio> with an HTTPS .mp3 src, size limits.
    """
    out: list[str] = []
    if not isinstance(resp, dict):
        return ["response must be a JSON object"]
    if resp.get("version") != "1.0":
        out.append('version must be "1.0"')
    body = resp.get("response")
    if not isinstance(body, dict):
        return out + ["response.response must be an object"]
    if "shouldEndSession" in body and not isinstance(body["shouldEndSession"], bool):
        out.append("shouldEndSession must be a boolean")
    speeches = [("outputSpeech", body.get("outputSpeech"))]
    if "reprompt" in body:
        rp = body["reprompt"]
        speeches.append(("reprompt.outputSpeech", rp.get("outputSpeech") if isinstance(rp, dict) else None))
        if body.get("shouldEndSession") is True:
            out.append("reprompt is ignored when shouldEndSession is true")
    for where, sp in speeches:
        if sp is None and where == "outputSpeech":
            continue  # an empty response is valid (SessionEndedRequest)
        if not isinstance(sp, dict):
            out.append(f"{where} must be an object"); continue
        kind = sp.get("type")
        if kind == "PlainText":
            if not isinstance(sp.get("text"), str) or not sp["text"].strip():
                out.append(f"{where}.text must be a non-empty string")
            elif len(sp["text"]) > MAX_SSML:
                out.append(f"{where}.text longer than {MAX_SSML} characters")
        elif kind == "SSML":
            out += [f"{where}: {p}" for p in ssml_problems(sp.get("ssml"))]
        else:
            out.append(f"{where}.type must be PlainText or SSML")
    return out


def ssml_problems(ssml: object) -> list[str]:
    if not isinstance(ssml, str) or not ssml.strip():
        return ["ssml must be a non-empty string"]
    out = []
    if len(ssml) > MAX_SSML:
        out.append(f"ssml longer than {MAX_SSML} characters")
    try:
        root = ET.fromstring(ssml)
    except ET.ParseError as e:
        return out + [f"ssml is not well-formed XML ({e})"]
    if root.tag != "speak":
        out.append("ssml root must be <speak>")
    audios = list(root.iter("audio"))
    if len(audios) > MAX_AUDIO_TAGS:
        out.append(f"more than {MAX_AUDIO_TAGS} <audio> tags")
    for a in audios:
        src = a.get("src") or ""
        if not src.startswith("https://") and not src.startswith("soundbank://"):
            out.append("audio src must be HTTPS")
        elif src.startswith("https://") and not src.split("?", 1)[0].lower().endswith(".mp3"):
            out.append("audio src must be an .mp3 file")
    if not audios and not "".join(root.itertext()).strip():
        out.append("ssml says nothing")
    return out


_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_FIXED = {v for table in STRINGS.values() for v in table.values()}


def public_base(request: Request | None) -> str:
    """HTTPS origin Alexa can fetch audio from: PUBLIC_BASE_URL, else the forwarded host of this request."""
    base = str(settings.public_base_url or "").strip().rstrip("/")
    if not base and request is not None:
        h = request.headers
        proto = (h.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip()
        host = (h.get("x-forwarded-host") or h.get("host") or "").split(",")[0].strip()
        if host and re.fullmatch(r"[A-Za-z0-9.\-]+(:\d+)?", host):
            base = f"{proto}://{host}"
    return base if base.startswith("https://") else ""


async def with_audio(resp: dict, base: str, budget: float) -> dict:
    """Swap a PlainText answer for an MP3 `<audio>` answer when that is possible in time.

    Any failure (no HTTPS base, engine down, over budget, invalid result) leaves the PlainText answer
    untouched, so the speaker always says something.
    """
    mode = str(settings.alexa_audio or "fixed").strip().lower()
    body = resp.get("response") if isinstance(resp, dict) else None
    sp = body.get("outputSpeech") if isinstance(body, dict) else None
    if mode in ("off", "0", "no") or not base or not isinstance(sp, dict) or sp.get("type") != "PlainText":
        return resp
    text = str(sp.get("text") or "")
    ko = bool(_HANGUL.search(text))
    if not text or (mode != "always" and not ko) or budget <= 0.2:
        return resp
    if mode not in ("auto", "always") and text not in _FIXED:
        return resp  # default: only the built-in prompts leave this server; a model answer may hold private memory
    try:
        aid = await asyncio.wait_for(tts.synthesize(text, "ko" if ko else "en"),
                                     timeout=min(budget, settings.alexa_tts_timeout))
    except Exception:
        return resp
    candidate = {**resp, "response": {**body, "outputSpeech": audio_speech(f"{base}/api/v1/alexa/audio/{aid}.mp3")}}
    return candidate if not response_problems(candidate) else resp


def to_speech(text: str, limit: int = MAX_SPEECH) -> str:
    """Model output -> one speakable plain-text answer, or '' when there is nothing safe to say.

    A tool-call JSON object (what a small model often returns) is rejected rather than read out loud.
    """
    t = str(text or "").strip()
    if not t or t.lstrip().startswith(("{", "[")):
        return ""
    t = _FENCE.sub(" ", t)
    t = _INLINE_CODE.sub(r"\1", t)
    t = _MD_IMAGE.sub(" ", t)
    t = _MD_LINK.sub(r"\1", t)
    t = _SSML.sub(" ", t)
    t = _MD_HEAD.sub("", t)
    t = _MD_BULLET.sub("", t)
    t = _MD_EMPH.sub("", t)
    t = _URL.sub(" ", t)
    t = _SPACES.sub(" ", t)
    t = re.sub(r"\s*\n+\s*", " ", t)
    t = t.strip().strip('"').strip("'").strip()
    if not any(ch.isalnum() for ch in t):
        return ""
    if t.startswith(("{", "[")):  # leftover structure (a tool call), not speech
        return ""
    if len(t) > limit:
        head = t[:limit]
        ends = list(_SENTENCE_END.finditer(head))
        if ends:
            t = head[:ends[-1].start() + 1]
        else:
            t = head.rsplit(" ", 1)[0] if " " in head else head
    return t.strip()


def _lang(locale: str) -> str:
    return "ko" if str(locale or "").strip().lower().startswith("ko") else "en"


# ------------------------------------------------------------------ request reading
def application_id(payload: dict) -> str:
    p = payload if isinstance(payload, dict) else {}
    sess = p.get("session") if isinstance(p.get("session"), dict) else {}
    ctx = p.get("context") if isinstance(p.get("context"), dict) else {}
    sysd = ctx.get("System") if isinstance(ctx.get("System"), dict) else {}
    for app in (sess.get("application"), sysd.get("application")):
        if isinstance(app, dict) and str(app.get("applicationId") or "").strip():
            return str(app["applicationId"]).strip()
    return ""


def skill_allowed(payload: dict, expected: str) -> bool:
    """Empty `expected` = accept any skill (local dev). Otherwise only that application id."""
    expected = str(expected or "").strip()
    return not expected or application_id(payload) == expected


def extract_query(intent: dict) -> str:
    """The spoken question out of an intent's slots (query/utterance/text/... , else any filled slot)."""
    if not isinstance(intent, dict):
        return ""
    slots = intent.get("slots")
    if not isinstance(slots, dict):
        return ""
    vals: dict[str, str] = {}
    for key, slot in slots.items():
        value = slot.get("value") if isinstance(slot, dict) else slot
        if isinstance(value, str) and value.strip():
            vals[str(key)] = value.strip()
    for wanted in _INTENT_QUERY_SLOTS:
        for key, value in vals.items():
            if key.strip().lower() == wanted:
                return value
    return next(iter(vals.values()), "")


# ------------------------------------------------------------------ answering
async def quick_answer(question: str, locale: str = "") -> str:
    """One chat completion inside the Alexa budget, cleaned for speech. '' when unavailable/slow/garbled."""
    try:
        budget = float(getattr(settings, "alexa_answer_timeout", 6) or 0)
    except (TypeError, ValueError):
        budget = 0.0
    if budget <= 0 or not question.strip():
        return ""
    context = ""
    try:
        mem = [str(m.get("content") or "").strip() for m in get_db().search_memory(question, ROUND_TRIP)]
        mem = [m[:300] for m in mem if m]
        if mem:
            context = "\n\nWhat you already know about this user (use only when relevant):\n" + "\n".join(f"- {m}" for m in mem)
    except Exception:  # memory is a bonus, never a reason to fail the request
        context = ""
    lang = "Korean" if _lang(locale) == "ko" else "English"
    messages = [{"role": "system", "content": ANSWER_SYS.format(lang=lang)},
                {"role": "user", "content": question + context}]
    try:
        llm = get_llm(None)
        out = await asyncio.wait_for(llm.complete(messages), timeout=budget)
    except Exception:  # timeout, provider error, no model: fall through to the background run
        return ""
    return to_speech(out or "")


def _title(question: str) -> str:
    q = " ".join(question.split())
    return "🎤 " + (q[:36] + ("…" if len(q) > 36 else ""))


async def _log_exchange(question: str, answer: str) -> str:
    """Keep a spoken Q&A in the app's history as a finished session (replay, memory, follow-up)."""
    db = get_db()
    sid = db.create_session(title=_title(question))
    s = streams.get(sid)
    try:
        await s.emit("status_update", {"agent_status": "running"})
        await s.emit("message", {"role": "user", "content": question})
        await s.emit("message", {"role": "assistant", "content": answer})
        await s.emit("done", {})
        await s.emit("status_update", {"agent_status": "completed"})
        db.update_session(sid, status="completed")
    except Exception:  # history is nice to have; the answer already exists
        pass
    return sid


def _background_mode() -> str:
    return str(getattr(settings, "alexa_background_run", "auto") or "auto").strip().lower()


async def handle_request(payload: dict, *, start_run: Callable[[str, str, str | None, str | None], object] | None = None) -> dict:
    """One Skill request -> one response body. `start_run` is main._start_run (injected to avoid a cycle)."""
    req = payload.get("request") if isinstance(payload.get("request"), dict) else {}
    typ = str(req.get("type") or "")
    locale = str(req.get("locale") or "")
    text = STRINGS[_lang(locale)]

    if typ == "LaunchRequest":
        return speech(text["welcome"], end_session=False, reprompt=text["reprompt"])
    if typ == "SessionEndedRequest":
        return empty_response()
    if typ != "IntentRequest":  # System.ExceptionEncountered and anything newer: 200, nothing to say
        return empty_response()

    intent = req.get("intent") if isinstance(req.get("intent"), dict) else {}
    name = str(intent.get("name") or "")
    if name in _END_INTENTS:
        return speech(text["bye"])
    if name == "AMAZON.HelpIntent":
        return speech(text["help"], end_session=False, reprompt=text["reprompt"])

    question = extract_query(intent)[:MAX_QUESTION].strip()
    if not question:  # empty slot: ask once more instead of burning a model call
        return speech(text["empty"], end_session=False, reprompt=text["reprompt"])

    answer = await quick_answer(question, locale)
    mode = _background_mode()
    started = False
    if start_run is not None and mode in ("always", "auto", "1", "on", "yes"):
        if mode == "always" or not answer:
            try:
                sid = get_db().create_session(title=_title(question))
                start_run(sid, question, None, "fast")
                started = True
            except Exception:
                started = False

    if answer:
        if not started:  # the background run already records the question in its own session
            await _log_exchange(question, answer)
        return speech(answer)
    return speech(text["started"] if started else text["noanswer"])


def _start_background_run(sid: str, question: str, model_id: str | None, thinking_mode: str | None):
    """Deferred import: main imports this module, so the reference is resolved at call time."""
    from . import main as main_mod
    return main_mod._start_run(sid, question, model_id, thinking_mode)


@router.get("/api/v1/alexa/webhook")
def webhook_info() -> dict:
    """Browser check that the Route reaches this backend (Alexa itself only ever POSTs).

    Never echoes the skill id itself -- only whether one is required.
    """
    return {"ok": True, "endpoint": "alexa-custom-skill", "method": "POST",
            "skill_id_required": bool(str(settings.alexa_skill_id or "").strip()),
            "answer_timeout_s": settings.alexa_answer_timeout,
            "background_run": _background_mode()}


@router.post("/api/v1/alexa/webhook")
async def webhook(request: Request) -> dict:
    """Alexa Skills Kit endpoint. No app token: Alexa authenticates by skill id (and HTTPS)."""
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "body must be JSON")
    if not isinstance(payload, dict):
        raise HTTPException(400, "body must be a JSON object")
    if not skill_allowed(payload, settings.alexa_skill_id):
        raise HTTPException(403, "skill id mismatch")
    t0 = time.monotonic()
    resp = await handle_request(payload, start_run=_start_background_run)
    return await with_audio(resp, public_base(request), ALEXA_DEADLINE - (time.monotonic() - t0))


ALEXA_DEADLINE = 7.5  # Alexa gives up at ~8 s; leave room for the network


@router.get("/api/v1/alexa/audio/{name}")
def audio(name: str):
    """The MP3 an `<audio>` tag points at. Public (Alexa sends no token); ids are unguessable hashes."""
    if not name.endswith(".mp3"):
        raise HTTPException(404, "not found")
    path = tts.audio_path(name[:-4])
    if not path:
        raise HTTPException(404, "not found")
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})
