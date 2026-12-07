"""Run one real (non-mock) task over WebSocket v2 and save every frame.

Usage: python qa/real_model_run.py [--ws ws://127.0.0.1:8001/api/v1/ws/chat] [--prompt ...] [--timeout 900]
Writes qa/runs/real-model-<UTC timestamp>.jsonl and prints a one-line JSON summary.
Exit code 0 only when the run reached `done` without an `error` event.
"""
import argparse, asyncio, json, os, sys, time
import websockets

PROMPT = ("Do exactly these three things in the sandbox: 1) run the shell command `echo hello > hello.txt`, "
          "2) write a file notes.md containing the single line `done`, 3) read notes.md back and report its content.")


async def run(a) -> dict:
    sid = "real-" + time.strftime("%Y%m%d-%H%M%S", time.gmtime())
    out = os.path.join(a.out, f"real-model-{time.strftime('%Y%m%dT%H%M%SZ', time.gmtime())}.jsonl")
    os.makedirs(a.out, exist_ok=True)
    t0, first, tools, events, errors, done = time.time(), None, [], {}, [], False
    f = open(out, "w")
    async with websockets.connect(a.ws, proxy=None, max_size=None) as ws:
        await ws.send(json.dumps({"id": "j", "version": 2, "type": "join_session", "session_id": sid, "last_event_id": None}))
        await ws.send(json.dumps({"id": "c", "version": 2, "type": "chat", "session_id": sid, "message": a.prompt}))
        while time.time() - t0 < a.timeout:
            try:
                fr = json.loads(await asyncio.wait_for(ws.recv(), max(1, a.timeout - (time.time() - t0))))
            except asyncio.TimeoutError:
                break
            fr["_t"] = round(time.time() - t0, 3)
            f.write(json.dumps(fr, ensure_ascii=False) + "\n"); f.flush()
            ev, d = fr.get("event") or fr.get("type"), fr.get("data") or {}
            events[ev] = events.get(ev, 0) + 1
            if ev == "message" and first is None:
                first = fr["_t"]
            if ev == "tool" and d.get("status") in ("calling", "called") and d.get("name"):
                if d.get("status") == "calling":
                    tools.append(d["name"])
            if ev == "error":
                errors.append(str(d.get("error") or d)[:200])
            if ev == "done":
                done = True
            if fr.get("type") == "stream_end" or ev == "done":
                break
    f.close()
    return {"file": out, "done": done, "elapsed_s": round(time.time() - t0, 1), "first_message_s": first,
            "tools": tools, "errors": errors, "events": events}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", default="ws://127.0.0.1:8001/api/v1/ws/chat")
    ap.add_argument("--prompt", default=PROMPT)
    ap.add_argument("--timeout", type=float, default=900)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "runs"))
    r = asyncio.run(run(ap.parse_args()))
    print(json.dumps(r, ensure_ascii=False))
    sys.exit(0 if r["done"] and not r["errors"] else 1)
