"""Real check of the Alexa MP3 path (real TTS engine, no mocks). Run from the repo root:
  python qa/alexa_audio_probe.py
Posts Skill requests to the app in-process with a public HTTPS base set, then fetches each clip,
validates the response format and the MP3, and prints measured numbers only.
"""
import json, os, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())
os.environ.setdefault("DEFAULT_MODEL", "mock")
os.environ["PUBLIC_BASE_URL"] = "https://agent.example"
os.environ.setdefault("ALEXA_AUDIO", "fixed")
from fastapi.testclient import TestClient  # noqa: E402
from app.main import app  # noqa: E402
from app import alexa, tts  # noqa: E402

c = TestClient(app)


def req(kind, name="", query=""):
    r = {"type": kind, "requestId": "r", "timestamp": "2026-12-07T00:00:00Z", "locale": "ko-KR"}
    if kind == "IntentRequest":
        r["intent"] = {"name": name, "slots": {"query": {"name": "query", "value": query}} if query else {}}
    return {"version": "1.0", "request": r, "context": {"System": {"application": {"applicationId": "x"}}},
            "session": {"new": True, "sessionId": "s", "application": {"applicationId": "x"}}}


rows, ok = [], True
for label, body in [("launch", req("LaunchRequest")), ("help", req("IntentRequest", "AMAZON.HelpIntent")),
                    ("stop", req("IntentRequest", "AMAZON.StopIntent")),
                    ("empty", req("IntentRequest", "AskAgentIntent")),
                    ("launch (cached)", req("LaunchRequest"))]:
    t = time.time()
    resp = c.post("/api/v1/alexa/webhook", json=body).json()
    ms = int((time.time() - t) * 1000)
    sp = resp["response"]["outputSpeech"]
    row = {"case": label, "ms": ms, "type": sp["type"], "format_problems": alexa.response_problems(resp)}
    if sp["type"] == "SSML":
        url = sp["ssml"].split('src="', 1)[1].split('"', 1)[0]
        got = c.get(url.replace("https://agent.example", ""))
        row.update(status=got.status_code, bytes=len(got.content), mp3=tts.mp3_info(got.content),
                   mp3_problems=tts.alexa_mp3_problems(got.content))
        with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as f:
            f.write(got.content)
        probe = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "stream=codec_name,sample_rate,channels,bit_rate:format=duration",
                                "-of", "json", f.name], capture_output=True, text=True).stdout
        row["ffprobe"] = json.loads(probe or "{}")
        ok = ok and got.status_code == 200 and not row["mp3_problems"]
    else:
        ok = False
    ok = ok and not row["format_problems"]
    rows.append(row)
    print(json.dumps(row, ensure_ascii=False))
print("RESULT", "ok" if ok else "FAILED")
sys.exit(0 if ok else 1)
