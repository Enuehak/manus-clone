"""Evaluate a real model on 10 short tasks through the real WebSocket v2 path.

Start the backend with the model under test and a raw-reply log, e.g.
  DEFAULT_MODEL=ollama_chat/lfm3:1.7b OLLAMA_BASE_URL=http://127.0.0.1:11434 SANDBOX_MODE=local \
  LLM_DEBUG_LOG=/tmp/llm-raw.jsonl python -m uvicorn app.main:app --port 8001   (from backend/)
then:  python qa/eval_model.py --raw /tmp/llm-raw.jsonl [--thinking fast|balanced|deep]

Reports, measured only: valid-JSON rate of raw model replies, first-tool accuracy, completion rate
(run reached `done` with every step completed), task and per-call latency p50/p95, error types.
Writes qa/runs/eval-<UTC>.json and the per-task frames next to it.
"""
import argparse, asyncio, json, os, sys, time
from contextlib import asynccontextmanager
import websockets

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
from app.llm import repair_json  # noqa: E402  (the same parser the agent uses)

# (prompt, tools acceptable as the first call)
TASKS = [
    ("Run the shell command `echo eval-1` and tell me the output.", {"shell_exec"}),
    ("Write a file a.txt containing the word apple.", {"file_write", "shell_exec"}),
    ("Create b.txt with the text banana, then read it back.", {"file_write", "shell_exec"}),
    ("Use python to compute 17*23 and report the number.", {"code_exec", "shell_exec"}),
    ("List the files in the working folder.", {"shell_exec"}),
    ("Make a folder named data and put an empty file x.csv inside it.", {"shell_exec", "file_write"}),
    ("Write c.md with a heading 'Notes' and one bullet 'first'.", {"file_write", "shell_exec"}),
    ("현재 폴더에 hello.txt 파일을 만들고 '안녕'이라고 적어 줘.", {"file_write", "shell_exec"}),
    ("Print today's date with the shell.", {"shell_exec", "code_exec"}),
    ("Write d.txt with the line one, append the line two, then show the file.", {"file_write", "shell_exec"}),
]
MOCK_CALLS = [
    ("shell_exec", {"command": "echo eval-1"}),
    ("file_write", {"path": "a.txt", "content": "apple"}),
    ("shell_exec", {"command": "printf banana > b.txt && cat b.txt"}),
    ("code_exec", {"language": "python", "code": "print(17*23)"}),
    ("shell_exec", {"command": "ls"}),
    ("shell_exec", {"command": "mkdir data && touch data/x.csv"}),
    ("file_write", {"path": "c.md", "content": "# Notes\n- first"}),
    ("file_write", {"path": "hello.txt", "content": "안녕"}),
    ("shell_exec", {"command": "date +%F"}),
    ("shell_exec", {"command": "printf 'one\\n' > d.txt && printf 'two\\n' >> d.txt && cat d.txt"}),
]


def pct(xs, p):
    xs = sorted(xs)
    return round(xs[min(len(xs) - 1, int(round(p / 100 * (len(xs) - 1))))], 2) if xs else None


@asynccontextmanager
async def mock_backend():
    import socket
    import tempfile
    from unittest.mock import patch

    import uvicorn
    from app.config import settings

    with tempfile.TemporaryDirectory() as data, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
        with patch.multiple(settings, data_dir=data, default_model="mock", sandbox_mode="local", ops_enabled=False), \
                patch.dict(os.environ, {"SCHEDULER_ENABLED": "0"}):
            server = uvicorn.Server(uvicorn.Config("app.main:app", log_level="warning", ws="websockets"))
            task = asyncio.create_task(server.serve(sockets=[listener]))
            try:
                async with asyncio.timeout(20):
                    while not server.started:
                        if task.done():
                            await task
                            raise RuntimeError("Mock backend did not start")
                        await asyncio.sleep(0.05)
                yield f"ws://127.0.0.1:{port}/api/v1/ws/chat"
            finally:
                server.should_exit = True
                await task


async def one(ws_url, prompt, thinking, timeout, out_path):
    sid = f"eval-{int(time.time() * 1000)}"
    t0, first_tool, steps, done, errors, ack_s = time.time(), None, {}, False, [], None
    f = open(out_path, "w")
    async with websockets.connect(ws_url, proxy=None, max_size=None) as ws:
        await ws.send(json.dumps({"id": "j", "version": 2, "type": "join_session", "session_id": sid, "last_event_id": None}))
        chat = {"id": "c", "version": 2, "type": "chat", "session_id": sid, "message": prompt}
        if thinking:
            chat["thinking_mode"] = thinking
        await ws.send(json.dumps(chat))
        while time.time() - t0 < timeout:
            try:
                fr = json.loads(await asyncio.wait_for(ws.recv(), max(1, timeout - (time.time() - t0))))
            except asyncio.TimeoutError:
                errors.append("timeout"); break
            fr["_t"] = round(time.time() - t0, 3)
            f.write(json.dumps(fr, ensure_ascii=False) + "\n")
            ev, d = fr.get("event"), fr.get("data") or {}
            if ev == "message" and d.get("role") == "assistant" and ack_s is None:
                ack_s = fr["_t"]
            if ev == "tool" and d.get("status") == "calling" and first_tool is None:
                first_tool = d.get("function")
            if ev == "step" and d.get("status") != "running":
                steps[d.get("id")] = d.get("status")
                if d.get("status") == "failed":
                    errors.append(str(d.get("result"))[:80])
            if ev == "error":
                errors.append(str(d.get("error"))[:80])
            if ev == "done" or fr.get("type") == "stream_end":
                done = ev == "done"; break
    f.close()
    return {"prompt": prompt, "first_tool": first_tool, "done": done, "ack_s": ack_s,
            "completed": done and bool(steps) and all(v == "completed" for v in steps.values()),
            "steps": steps, "elapsed_s": round(time.time() - t0, 1), "errors": errors}


async def main(a):
    os.makedirs(a.out, exist_ok=True)
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    raw_start = sum(1 for _ in open(a.raw)) if a.raw and os.path.exists(a.raw) else 0
    rows = []
    for i, (prompt, want) in enumerate(TASKS[:a.n], 1):
        if a.mock:
            prompt += "\nMOCK_SCRIPT: " + json.dumps([MOCK_CALLS[i - 1]], ensure_ascii=False)
        r = await one(a.ws, prompt, a.thinking, a.timeout, os.path.join(a.out, f"eval-{stamp}-{i:02d}.jsonl"))
        r["first_tool_ok"] = r["first_tool"] in want
        rows.append(r)
        print(i, r["completed"], r["first_tool"], r["elapsed_s"], r["errors"], flush=True)
    raw = [json.loads(l) for l in open(a.raw)][raw_start:] if a.raw and os.path.exists(a.raw) else []
    js = [x for x in raw if x.get("json")]
    valid = sum(1 for x in js if repair_json(x.get("out") or "") is not None)
    strict = 0
    for x in js:
        try:
            strict += isinstance(json.loads(x.get("out") or ""), dict)
        except Exception:
            pass
    n = len(rows)
    rep = {"when": stamp, "thinking": a.thinking or "default", "tasks": n,
           "completed": sum(r["completed"] for r in rows), "reached_done": sum(r["done"] for r in rows),
           "first_tool_ok": sum(r["first_tool_ok"] for r in rows),
           "task_s_p50": pct([r["elapsed_s"] for r in rows], 50), "task_s_p95": pct([r["elapsed_s"] for r in rows], 95),
           "ack_s_max": max([r["ack_s"] for r in rows if r["ack_s"] is not None], default=None),
           "llm_calls": len(raw), "json_calls": len(js),
           "valid_json_rate": round(valid / len(js), 4) if js else None,
           "strict_json_rate": round(strict / len(js), 4) if js else None,
           "call_ms_p50": pct([x["ms"] for x in raw if "ms" in x], 50), "call_ms_p95": pct([x["ms"] for x in raw if "ms" in x], 95),
           "models": sorted({x.get("model") for x in raw}),
           "errors": sorted({e for r in rows for e in r["errors"]}), "rows": rows}
    path = os.path.join(a.out, f"eval-{stamp}.json")
    json.dump(rep, open(path, "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in rep.items() if k != "rows"}, ensure_ascii=False))
    print(path)
    if a.mock:
        scores = {f"task_{i}_{metric}": int(row[metric]) for i, row in enumerate(rows, 1)
                  for metric in ("completed", "first_tool_ok")}
        previous = json.load(open(a.previous))["scores"] if a.previous and os.path.isfile(a.previous) else {}
        regressions = [f"{name}: {previous[name]} → {score}" for name, score in scores.items()
                       if name in previous and score < previous[name]]
        json.dump({"scores": scores, "regressions": regressions},
                  open(os.path.join(a.out, "scores.json"), "w"), indent=2)
        print(f"mock eval: {sum(scores.values())}/{len(scores)} criteria; regressions: {regressions}")
        return int(bool(regressions) or not all(scores.values()))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--ws", default="ws://127.0.0.1:8001/api/v1/ws/chat")
    ap.add_argument("--raw", default="/tmp/llm-raw.jsonl")
    ap.add_argument("--thinking", default="")
    ap.add_argument("--mock", action="store_true")
    ap.add_argument("--start-mock", action="store_true", help="Run the mock backend inside this process")
    ap.add_argument("--previous")
    ap.add_argument("--timeout", type=float, default=300)
    ap.add_argument("-n", type=int, default=10)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "runs"))
    args = ap.parse_args()

    async def run():
        if args.start_mock:
            args.mock = True
            async with mock_backend() as args.ws:
                return await main(args)
        return await main(args)

    sys.exit(asyncio.run(run()))
