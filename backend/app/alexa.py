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

**Korean speech.** Alexa's built-in TTS has no ko-KR voice, so a Korean `PlainText` answer comes out
as an English speaker reading Hangul (i.e. nothing usable). Every spoken answer is therefore an SSML
`<speak><audio src="https://…/api/v1/alexa/audio/<id>.mp3"/></speak>` pointing at an MP3 this backend
synthesises (edge-tts, else gTTS when installed) and caches by content hash:

  * `POST /api/v1/alexa/webhook` only records the text for the id and answers immediately;
  * `GET /api/v1/alexa/audio/<id>.mp3` synthesises on first fetch and serves `audio/mpeg`;
  * if synthesis fails (offline, no engine, provider down) the endpoint still serves a short chime MP3,
    so Alexa never gets a 404 and the skill never errors, and `GET /api/v1/alexa/webhook` reports it;
  * with `ALEXA_SPEECH_AUDIO=0`, or a non-HTTPS base URL (Alexa refuses http), the response falls back
    to `PlainText` and a `card` carries the Korean text into the Alexa app.
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import re
import time
from typing import Any, Callable

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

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


# ------------------------------------------------------------------ Korean speech (MP3 + SSML)
AUDIO_PATH = "/api/v1/alexa/audio"
DEFAULT_AUDIO_BASE = "https://openbot.ink"     # PUBLIC_BASE_URL / ALEXA_AUDIO_BASE_URL win when set
_AUDIO_ID = re.compile(r"^[0-9a-f]{16,64}$")
_EDGE_DOWN_UNTIL = 0.0                          # a failed edge-tts is retried after this time
_EDGE_COOLDOWN = 600.0

# A 0.5 s 660 Hz chime (24 kHz mono 48 kbps MP3, made with ffmpeg). Served when synthesis fails: a valid
# MP3 keeps Alexa happy, and the sound tells the user the answer could not be spoken this time.
FALLBACK_MP3_B64 = (
    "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"
    "o76yL8zb+wam/RddaV/6/an3sf3/82TEvRBAYi5eFnpGH//r0f9/2//+cpF7lAaYmAGHmBAymIVBgHYI6YDwETGCCjEZiZ3leZQ2"
    "QSmDgBOhgswIoYUqDImCHAMpgbwAALASY8AYDwAWmYut25Rd/fsl/5dFonvSqaaxe+50Rk364K/p/rsV6fTbZLb0p09j9Pv9+mq+"
    "yaJrFrp8y/S7ppZVZQb/82TEsw24XlZ+CPZC/QxF7m65p89YpClqTEFNRTQuMSAoYWxwaGEgMCmqqqqqqqqqqqqqqqqqqqqqqqqq"
    "qqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqqrwgAGf/8f/bZ5S2B+oBczLmsJB1qOwmXHQTZNbvHV7vVv9"
    "///f/93Qz///82TE/yHbYeAA38Rw/+j/2//11UxBTUU0LjEgKGFscGhhIDApVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
    "VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV1AABG3+2+u2GTzVgtM/qGRnWgB0ZqMkQ4wXaBb7Pfa/2mP3J+3/s/t6f"
    "d///82TErQwIVl5eC/Zi/3f/6//9qv/e8JerwiEjFAMxAzIWYxGtMA+BIjAgwjEwSgY6Mch9+DEcyE4wZMJ9MFlBCzCoABgwSEB8"
    "AQOGNASBEAZjwAQl2xB2JXU7vVb+li3VbLdbbpZ1uqk3pWtNtkyW+39On+9m2S9exOnsb/dk/90v3TOmiC+/yJ91drV1SwP/82TE"
    "rwyYWlZeCPZCdW+9KXdKg7XMY9NMQU1FNC4xIChhbHBoYSAwKVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
    "VVVVVVVVVVVVVVVVVVVVgwAAAf29221r11rcguKOOXYNr6j0AgMA1ziiFzU+G7enjNPjyS/7vV/9nTV/oO//0Ub/82TE/yG7ZdwA"
    "38RwWr1/+3/+pf/XewCX2MEFzISQ0NENaXTg4YwMoDhMFpByDDLBZs0AGuHOtGFqzDiwJAwC8GbMG1GWjBHwfgwMYCDMA/AMDAFA"
    "BEwAEAAUFh6li073Xu9/XXVXJlRO6LZLbFvsNQrbdc7fXT7a2291Zt1XXVnS662ddNdk9ul0S2y7o+z/82TEtQ4gXkb+FvBmM1k+"
    "KVvRbK1NEcoN6FIpjkuehUCjUHyh8chhqtVMQU1FNC4xIChhbHBoYSAwKVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
    "VVVVVVVVVfiAAJ////9tlg3jMjedgG8wlBzGALcCHHGpbz69Pp9PXZFdtLPb/2r/urR5j///82TE/yYTYcwA38Rw//d/1//7Vf/X"
    "4vQQg44OAgZMwCQVnnXFhgj4DCYP4BVGI6gaZs81g2bUiLVmJHBOxg1QTYYNyJnmGrBVJgFwEwYAOAchQAUEYAKjYsO48CUfP3Nf"
    "9zLW5kpvuZfeh1vWZZly78E7+uumXKF7+6zZUtVq1WxvZ+vy7b/oml+ZNYrcvVn/82TEsQ0QWkZeC/hG1f0VmXXrKDe1ZFpaLubQ"
    "qG1X2Da0XsoYZxCFplt0ywSEgOIEwaE0wvJQyeE0wxSwy2r09x9YyZNryNzTJ0jEvgDgwP0FGMJ0EbzD1gL8wMUBsN5BGu5ADGQg"
    "KEJ5sMSEbR913v3EHIgeYfyWV43L6ksl+FJY3Xt6sW9YYbzz1hn+GH//82TE/yR7YbgA38Rwb/mShgDoaxb0/y18O8r++2v//yuJ"
    "auR1u63E+/t+oOysNUxBTUU0LjEgKGFscGhhIDApVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVXk"
    "AAOW7jITNGAKGkjjAwgjQpYYK8CJwqIneVOiWeEs6IlnSt//82TE8CO5HawA7/SE86vw0WeGlUxBTUU0LjEgKGFscGhhIDApVVVV"
    "VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
    "VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVX/82TEpwqQWgm4C9hmVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
    "VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVVV"
    "VVVVVVVVVVVVVVVVVVVVVVVVVVVVVVU="
)


def audio_voice(lang: str) -> str:
    return settings.alexa_tts_voice_ko if _lang(lang) == "ko" else settings.alexa_tts_voice_en


def audio_id(text: str, lang: str, voice: str = "") -> str:
    """Content hash: the same answer always maps to the same file (cache hit across requests/restarts)."""
    seed = f"{_lang(lang)}|{voice or audio_voice(lang)}|{text}".encode("utf-8")
    return hashlib.sha256(seed).hexdigest()[:32]


def audio_base() -> str:
    """HTTPS origin Alexa can fetch from, or '' when the configured base cannot be used by Alexa."""
    base = (settings.alexa_audio_base or settings.public_base_url or DEFAULT_AUDIO_BASE).strip().rstrip("/")
    return base if base.startswith("https://") else ""


def audio_url(aid: str) -> str:
    return f"{audio_base()}{AUDIO_PATH}/{aid}.mp3"


def _audio_dir() -> str:
    d = os.path.join(settings.data_dir, "alexa_audio")
    os.makedirs(d, exist_ok=True)
    return d


def _audio_file(aid: str) -> str:
    return os.path.join(_audio_dir(), f"{aid}.mp3")


def fallback_audio() -> bytes:
    try:
        return base64.b64decode(FALLBACK_MP3_B64, validate=False)
    except Exception:  # a broken constant must still not 500 the endpoint
        return b""


async def _edge_tts(text: str, voice: str) -> bytes:
    import edge_tts  # imported lazily: the backend runs fine without it
    comm = edge_tts.Communicate(text, voice)
    buf = bytearray()
    async for chunk in comm.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            buf += chunk["data"]
    if not buf:
        raise RuntimeError("edge-tts returned no audio")
    return bytes(buf)


def _gtts(text: str, lang: str) -> bytes:
    from gtts import gTTS  # optional: only when the package is installed
    import io
    out = io.BytesIO()
    gTTS(text=text, lang=_lang(lang)).write_to_fp(out)
    data = out.getvalue()
    if not data:
        raise RuntimeError("gTTS returned no audio")
    return data


async def synthesize(text: str, voice: str = "", lang: str = "ko") -> bytes | None:
    """MP3 for `text`, or None when no engine could produce one (caller falls back to the chime)."""
    global _EDGE_DOWN_UNTIL
    text = str(text or "").strip()
    if not text:
        return None
    engine = str(settings.alexa_tts_engine or "auto").strip().lower()
    if engine in ("off", "none", "silent"):
        return None
    budget = max(1.0, float(settings.alexa_tts_timeout or 8))
    voice = voice or audio_voice(lang)
    if engine in ("auto", "edge", "edge-tts") and time.time() >= _EDGE_DOWN_UNTIL:
        try:
            return await asyncio.wait_for(_edge_tts(text, voice), timeout=budget)
        except Exception:
            _EDGE_DOWN_UNTIL = time.time() + _EDGE_COOLDOWN
    if engine in ("auto", "gtts"):
        try:
            return await asyncio.wait_for(asyncio.to_thread(_gtts, text, lang), timeout=budget)
        except Exception:
            return None
    return None


async def audio_bytes(aid: str) -> bytes:
    """The MP3 for an id, synthesising (once) if needed; the chime when synthesis fails."""
    path = _audio_file(aid)
    if os.path.exists(path):
        with open(path, "rb") as f:
            return f.read()
    rec = get_db().get_alexa_audio(aid)
    if not rec:
        return b""
    data = await synthesize(rec["text"], rec.get("voice") or "", rec.get("lang") or "ko")
    source = "tts" if data else "fallback"
    data = data or fallback_audio()
    if data:
        try:
            tmp = path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(data)
            os.replace(tmp, path)  # atomic: a concurrent fetch either sees no file or a complete one
            get_db().put_alexa_audio(aid, rec["text"], rec.get("lang") or "ko",
                                     rec.get("voice") or "", source, len(data))
        except OSError:  # read-only data dir: serve from memory this time
            pass
    return data


_LAST_PRUNE = 0.0


def remember_audio(text: str, lang: str = "ko") -> str:
    """Register the id -> text mapping now, so the URL in the SSML is valid before the first fetch."""
    global _LAST_PRUNE
    voice = audio_voice(lang)
    aid = audio_id(text, lang, voice)
    try:
        db = get_db()
        db.put_alexa_audio(aid, text, _lang(lang), voice, "pending", 0)
        if time.time() - _LAST_PRUNE > 3600:   # bound the table + the mp3 cache once an hour
            _LAST_PRUNE = time.time()
            db.prune_alexa_audio(500)
            _prune_files()
    except Exception:  # a response must not fail because the row could not be written
        pass
    return aid


def _prune_files(keep: int = 500) -> None:
    """Keep only the newest `keep` MP3s (by mtime); ids no longer in the table go first."""
    try:
        d = _audio_dir()
        names = [os.path.join(d, n) for n in os.listdir(d) if n.endswith(".mp3")]
        if len(names) <= keep:
            return
        names.sort(key=lambda p: os.path.getmtime(p), reverse=True)
        for p in names[keep:]:
            try:
                os.remove(p)
            except OSError:
                pass
    except OSError:
        pass


def audio_output(text: str, lang: str = "ko") -> dict:
    """One `outputSpeech` object: SSML audio when possible, else PlainText."""
    base = audio_base()
    if settings.alexa_speech_audio and base and str(text or "").strip():
        aid = remember_audio(text, lang)
        return {"type": "SSML", "ssml": f'<speak><audio src="{audio_url(aid)}"/></speak>'}
    return {"type": "PlainText", "text": str(text or "")}


def card_for(text: str, lang: str = "ko") -> dict:
    """The same answer as a card: the Alexa app then shows the Korean text even while audio is silent."""
    title = "마누스" if _lang(lang) == "ko" else "Manus"
    return {"type": "Simple", "title": title, "content": str(text or "")[:6000]}


def respond(text: str, lang: Any = "ko", end_session: bool = True, reprompt: str = "") -> dict:
    """Full response with Korean speech: SSML audio + a card, or PlainText when audio cannot be used."""
    lang = lang if isinstance(lang, str) and lang else "ko"
    body: dict = {"outputSpeech": audio_output(text, lang), "shouldEndSession": bool(end_session)}
    if str(text or "").strip():
        body["card"] = card_for(text, lang)
    if reprompt:
        body["reprompt"] = {"outputSpeech": audio_output(reprompt, lang)}
    return {"version": "1.0", "response": body}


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
    lang = _lang(locale)
    text = STRINGS[lang]

    if typ == "LaunchRequest":
        return respond(text["welcome"], lang, end_session=False, reprompt=text["reprompt"])
    if typ == "SessionEndedRequest":
        return empty_response()
    if typ != "IntentRequest":  # System.ExceptionEncountered and anything newer: 200, nothing to say
        return empty_response()

    intent = req.get("intent") if isinstance(req.get("intent"), dict) else {}
    name = str(intent.get("name") or "")
    if name in _END_INTENTS:
        return respond(text["bye"], lang)
    if name == "AMAZON.HelpIntent":
        return respond(text["help"], lang, end_session=False, reprompt=text["reprompt"])

    question = extract_query(intent)[:MAX_QUESTION].strip()
    if not question:  # empty slot: ask once more instead of burning a model call
        return respond(text["empty"], lang, end_session=False, reprompt=text["reprompt"])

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
        return respond(answer, lang)
    return respond(text["started"] if started else text["noanswer"], lang)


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
            "background_run": _background_mode(),
            "speech": {"audio": bool(settings.alexa_speech_audio and audio_base()),
                       "audio_base": audio_base() or None,
                       "tts_engine": settings.alexa_tts_engine,
                       "edge_tts_available": time.time() >= _EDGE_DOWN_UNTIL,
                       "voice_ko": settings.alexa_tts_voice_ko}}


@router.get(AUDIO_PATH + "/{audio_id}.mp3")
async def get_audio(audio_id: str):
    """The Korean speech MP3 for an answer. Public (Alexa cannot send our token), unguessable-by-hash id,
    `audio/mpeg`, cached on disk and served again without synthesising."""
    if not _AUDIO_ID.match(audio_id or ""):
        raise HTTPException(404, "no such audio")
    path = _audio_file(audio_id)
    headers = {"cache-control": "public, max-age=604800", "access-control-allow-origin": "*"}
    if os.path.exists(path):
        return FileResponse(path, media_type="audio/mpeg", headers=headers)
    data = await audio_bytes(audio_id)
    if not data:
        raise HTTPException(404, "no such audio")
    return Response(content=data, media_type="audio/mpeg", headers=headers)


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
    return await handle_request(payload, start_run=_start_background_run)
