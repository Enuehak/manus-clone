"""Text -> MP3 that an Alexa `<audio>` tag accepts (MPEG-2 Layer III, 48 kbps, 16/22.05/24 kHz, <= 240 s).

Engine (`TTS_ENGINE`): `edge` (edge-tts, neural Korean voices, already 24 kHz/48 kbps; `auto` means
the same) or `off`. It is free, needs no key and sends the text to an external service over verified
TLS; it is imported lazily so the backend runs without it. Output that is not in the Alexa format is
re-encoded with ffmpeg when ffmpeg is installed.

Files are cached under DATA_DIR/alexa_audio by an HMAC of (voice, text) keyed with a random secret
kept in that directory: the fixed prompts are synthesised once, and a clip's URL cannot be derived
from its text.
"""
from __future__ import annotations

import asyncio
import hashlib
import hmac
import secrets
import os
import re
import shutil
import tempfile

from .config import settings

ALLOWED_RATES = (16000, 22050, 24000)
MAX_SECONDS = 240
_ID = re.compile(r"^[0-9a-f]{40}$")
# MPEG-2 Layer III tables (ISO 13818-3)
_BITRATES_V2_L3 = (0, 8, 16, 24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 144, 160, 0)
_RATES = {3: (44100, 48000, 32000), 2: (22050, 24000, 16000), 0: (11025, 12000, 8000)}


def audio_dir() -> str:
    d = os.path.join(settings.data_dir, "alexa_audio")
    os.makedirs(d, exist_ok=True)
    return d


def _salt() -> bytes:
    """Per-deployment random key for clip ids (created on first use, 0600)."""
    p = os.path.join(audio_dir(), ".salt")
    try:
        with open(p, "rb") as f:
            key = f.read()
        if len(key) >= 32:
            return key
    except OSError:
        pass
    key = secrets.token_bytes(32)
    fd, tmp = tempfile.mkstemp(dir=audio_dir(), suffix=".salt.part")  # mkstemp files are 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(key)
        os.link(tmp, p)  # atomic and never overwrites: the file appears complete or not at all
        return key
    except FileExistsError:  # another worker won the race; its file is complete for the same reason
        with open(p, "rb") as f:
            other = f.read()
        if len(other) < 32:
            raise RuntimeError("clip id key file is damaged")
        return other
    finally:
        os.unlink(tmp)


def audio_id(text: str, voice: str) -> str:
    return hmac.new(_salt(), f"{voice}\n{text}".encode("utf-8"), hashlib.sha256).hexdigest()[:40]


def audio_path(aid: str) -> str | None:
    """Path of a cached clip, or None for an id that is malformed or unknown (no path traversal)."""
    if not _ID.match(str(aid or "")):
        return None
    p = os.path.join(audio_dir(), aid + ".mp3")
    return p if os.path.isfile(p) else None


def mp3_info(data: bytes) -> dict:
    """First frame header + duration estimate. Raises ValueError when it is not an MP3 stream."""
    b = bytes(data or b"")
    i = 0
    if b[:3] == b"ID3" and len(b) > 10:  # skip an ID3v2 tag (syncsafe size)
        i = 10 + ((b[6] & 0x7F) << 21 | (b[7] & 0x7F) << 14 | (b[8] & 0x7F) << 7 | (b[9] & 0x7F))
    while i + 4 <= len(b):
        if b[i] == 0xFF and (b[i + 1] & 0xE0) == 0xE0:
            ver, layer = (b[i + 1] >> 3) & 3, (b[i + 1] >> 1) & 3
            br_i, sr_i = (b[i + 2] >> 4) & 0xF, (b[i + 2] >> 2) & 3
            if ver != 1 and layer == 1 and sr_i != 3 and br_i not in (0, 15):
                rate = _RATES[ver][sr_i]
                if ver == 3:
                    kbps = (0, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320, 0)[br_i]
                else:
                    kbps = _BITRATES_V2_L3[br_i]
                return {"mpeg": {3: 1, 2: 2, 0: 2.5}[ver], "layer": 3, "kbps": kbps, "rate": rate,
                        "channels": 1 if (b[i + 3] >> 6) & 3 == 3 else 2,
                        "seconds": round((len(b) - i) * 8 / (kbps * 1000), 2)}
        i += 1
    raise ValueError("no MPEG audio frame found")


def alexa_mp3_problems(data: bytes) -> list[str]:
    """Why Alexa would refuse this clip in an `<audio>` tag ([] = acceptable)."""
    try:
        m = mp3_info(data)
    except ValueError as e:
        return [str(e)]
    out = []
    if m["mpeg"] != 2:
        out.append(f"MPEG version {m['mpeg']} (must be 2)")
    if m["kbps"] != 48:
        out.append(f"bit rate {m['kbps']} kbps (must be 48)")
    if m["rate"] not in ALLOWED_RATES:
        out.append(f"sample rate {m['rate']} Hz (must be one of {ALLOWED_RATES})")
    if m["seconds"] > MAX_SECONDS:
        out.append(f"{m['seconds']} s long (max {MAX_SECONDS})")
    return out


def voice_for(lang: str) -> str:
    return settings.tts_voice_ko if lang == "ko" else settings.tts_voice_en


async def _edge(text: str, voice: str) -> bytes:
    import edge_tts
    out = bytearray()
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk.get("type") == "audio":
            out += chunk["data"]
    return bytes(out)


async def to_alexa_mp3(data: bytes) -> bytes:
    """Re-encode any audio to MPEG-2 L3 / 48 kbps / 24 kHz mono with ffmpeg."""
    ff = shutil.which("ffmpeg")
    if not ff:
        raise RuntimeError("ffmpeg not installed")
    p = await asyncio.create_subprocess_exec(
        ff, "-hide_banner", "-loglevel", "error", "-i", "pipe:0", "-ac", "1", "-ar", "24000",
        "-codec:a", "libmp3lame", "-b:a", "48k", "-write_xing", "0", "-id3v2_version", "0", "-f", "mp3", "pipe:1",
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    out, err = await p.communicate(data)
    if p.returncode != 0 or not out:
        raise RuntimeError("ffmpeg failed: " + err.decode("utf-8", "replace")[-200:])
    return out


async def synthesize(text: str, lang: str = "ko") -> str:
    """Speak `text`, cache it, return the clip id. Raises when no engine produced an acceptable clip."""
    engine = str(settings.tts_engine or "auto").strip().lower()
    if engine not in ("auto", "edge"):
        raise RuntimeError("TTS is off")
    text = str(text or "").strip()
    if not text:
        raise ValueError("nothing to say")
    voice = voice_for(lang)
    aid = audio_id(text, f"{engine}:{voice}")
    if audio_path(aid):
        return aid
    try:
        data = await _edge(text, voice)
        if alexa_mp3_problems(data):
            data = await to_alexa_mp3(data)
        bad = alexa_mp3_problems(data)
        if bad:
            raise RuntimeError("; ".join(bad))
    except Exception as e:
        raise RuntimeError(f"TTS failed ({type(e).__name__}: {str(e)[:120]})") from e
    fd, tmp = tempfile.mkstemp(dir=audio_dir(), suffix=".part")
    with os.fdopen(fd, "wb") as f:
        f.write(data)
    os.replace(tmp, os.path.join(audio_dir(), aid + ".mp3"))
    return aid
