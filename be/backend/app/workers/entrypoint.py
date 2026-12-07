"""Worker entrypoint for GitHub Actions and ssh workers.

  python -m app.workers.entrypoint --stdin --result-stdout          # payload on stdin (ssh)
  python -m app.workers.entrypoint --payload-file payload.json --result-out result.json
  MC_WORKER_PAYLOAD='{...}' python -m app.workers.entrypoint --env

Writes `result.json` (uploaded as the `worker-result-<job_id>` artifact by the workflow), prints one
`__MC_RESULT__{...}` line, and, when the payload carries a callback_url and the runner has
WORKER_CALLBACK_SECRET, POSTs the same envelope back signed with HMAC-SHA256.

The payload never contains credentials. Agent mode reads the model key from MC_WORKER_LLM_API_KEY.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

def _bootstrap() -> None:
    """Allow `python3 /path/to/app/workers/entrypoint.py` (ssh worker, no PYTHONPATH set).

The backend root goes to the FRONT of sys.path so a stray `app` package on PYTHONPATH cannot win.
No `-I`/`-s` on the remote command on purpose: the worker needs its installed dependencies (httpx and
friends), which on a system interpreter live in the user/venv site-packages.
    """
    import sys
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if root in sys.path:
        sys.path.remove(root)
    sys.path.insert(0, root)
    try:
        import app.workers.security  # noqa: F401
    except ImportError as e:  # surface the real reason instead of a confusing "no module app"
        raise SystemExit(f"worker bootstrap failed: {e}")


def _sign(body: bytes, secret: str) -> str:
    _bootstrap()
    from app.workers.security import sign_body
    return sign_body(body, secret)


def _read_payload(args) -> dict:
    raw = ""
    if args.payload_file:
        with open(args.payload_file, encoding="utf-8") as f:
            raw = f.read()
    elif args.stdin:
        raw = sys.stdin.read()
    else:
        raw = os.environ.get("MC_WORKER_PAYLOAD", "")
    if not raw.strip():
        raise SystemExit("no payload (use --payload-file, --stdin or MC_WORKER_PAYLOAD)")
    data = json.loads(raw)
    if not isinstance(data, dict) or not data.get("job_id"):
        raise SystemExit("payload must be a JSON object with job_id")
    return data


def _callback(payload: dict, envelope: dict) -> str:
    url = payload.get("callback_url") or ""
    secret = os.environ.get("WORKER_CALLBACK_SECRET", "")
    if not url or not secret:
        return "skipped (no callback_url or WORKER_CALLBACK_SECRET)"
    u = urllib.parse.urlsplit(url)
    host = (u.hostname or "").lower()
    if u.scheme != "https" and host not in ("localhost", "127.0.0.1"):
        return "skipped (callback must be https)"
    body = json.dumps(envelope, ensure_ascii=False).encode()
    req = urllib.request.Request(url, data=body, method="POST",
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "manus-clone-worker/1",
                                          "X-MC-Signature": _sign(body, secret)})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # no env proxy for our own backend
    try:
        with opener.open(req, timeout=20) as r:
            return f"delivered HTTP {r.status}"
    except urllib.error.HTTPError as e:
        return f"callback HTTP {e.code}"
    except Exception as e:  # the artifact is still the source of truth
        return f"callback failed: {type(e).__name__}"


async def _main_async(args) -> int:
    _bootstrap()
    from app.workers.agent_runner import run_payload
    t0 = time.monotonic()
    payload = _read_payload(args)
    result = await run_payload(payload)
    envelope = {"job_id": payload["job_id"], "session_id": payload.get("session_id", ""),
                "subagent_id": payload.get("subagent_id", ""), "status": result.get("status", "failed"),
                "result": result.get("result", ""), "error": result.get("error", ""),
                "exit_code": result.get("exit_code"), "steps": result.get("steps", []),
                "worker": os.environ.get("MC_WORKER_NAME") or socket.gethostname(),
                "elapsed_ms": result.get("elapsed_ms", int((time.monotonic() - t0) * 1000))}
    line = "__MC_RESULT__" + json.dumps(envelope, ensure_ascii=False)
    if args.result_out:
        with open(args.result_out, "w", encoding="utf-8") as f:
            json.dump(envelope, f, ensure_ascii=False)
    print(json.dumps({"status": envelope["status"], "elapsed_ms": envelope["elapsed_ms"],
                      "callback": _callback(payload, envelope)}, ensure_ascii=False), file=sys.stderr)
    if args.result_stdout or not args.result_out:
        print(line)
    return 0 if envelope["status"] == "completed" else 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="app.workers.entrypoint")
    ap.add_argument("--payload-file", default="")
    ap.add_argument("--stdin", action="store_true")
    ap.add_argument("--env", action="store_true")
    ap.add_argument("--result-out", default="")
    ap.add_argument("--result-stdout", action="store_true")
    return asyncio.run(_main_async(ap.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())
