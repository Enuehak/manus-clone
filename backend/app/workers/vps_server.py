"""VPS worker server: turns any small box (VPS, Raspberry Pi, a spare container) into a worker.

  WORKER_TOKEN=... WORKER_NAME=vps-seoul uvicorn app.workers.vps_server:app --port 8088

Endpoints
  GET  /health              open, no secrets: {"ok", "name", "inflight", "max_concurrent"}
  POST /run                 Bearer; body = the job payload; 202 {"job_id","status":"accepted"}
                            409-safe: a repeated job_id returns the existing job instead of running twice
  GET  /jobs/{job_id}       Bearer; {"job_id","status","result","error","elapsed_ms"}
Everything the job runs happens in this process (agent loop in a LocalSandbox, or a shell command).
"""
from __future__ import annotations

import asyncio
import os
import time
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse

from .agent_runner import run_payload
from .security import mask_secret

app = FastAPI(title="manus-clone worker")
JOBS: dict[str, dict] = {}
_STARTED = time.time()
_JOBS_TTL = float(os.environ.get("WORKER_JOB_TTL", "3600"))
_MAX_CONCURRENT = max(1, int(os.environ.get("WORKER_MAX_CONCURRENT", "2")))
_inflight = 0  # reserved in the request handler, released when the job finishes (no race window)


def _token() -> str:
    return os.environ.get("WORKER_TOKEN", "")


def _auth(header: str = "") -> None:
    want = _token()
    if not want:
        raise HTTPException(503, "WORKER_TOKEN is not configured; refusing to run jobs")
    got = header[7:] if header.lower().startswith("bearer ") else ""
    if not got or not _secret_eq(got, want):
        raise HTTPException(401, "unauthorized")


def _secret_eq(a: str, b: str) -> bool:
    import hmac
    return hmac.compare_digest(a, b)


def _prune() -> None:
    now = time.time()
    for jid, job in list(JOBS.items()):
        if job["status"] in ("completed", "failed") and now - job["updated"] > _JOBS_TTL:
            JOBS.pop(jid, None)


@app.get("/health")
async def health():
    return {"ok": True, "name": os.environ.get("WORKER_NAME") or "vps-worker",
            "inflight": _inflight, "max_concurrent": _MAX_CONCURRENT, "uptime_s": int(time.time() - _STARTED)}


@app.get("/jobs/{job_id}")
async def get_job(job_id: str, authorization: str = Header(default="")):
    _auth(authorization)
    job = JOBS.get(job_id)
    if not job:
        raise HTTPException(404, "no such job")
    return _public(job)


@app.post("/run")
async def run(request: Request, authorization: str = Header(default=""), idempotency_key: str = Header(default="")):
    global _inflight
    _auth(authorization)
    try:
        payload = await request.json()
    except Exception:
        raise HTTPException(400, "body must be JSON")
    if not isinstance(payload, dict) or not payload.get("job_id"):
        raise HTTPException(400, "payload needs job_id")
    job_id = str(payload["job_id"])
    if len(job_id) > 128:
        raise HTTPException(400, "job_id too long")
    existing = JOBS.get(job_id)
    if existing:
        return JSONResponse(_public(existing), status_code=200)
    _prune()
    if _inflight >= _MAX_CONCURRENT:
        raise HTTPException(429, "worker at capacity; retry or use another worker")
    _inflight += 1
    JOBS[job_id] = {"job_id": job_id, "status": "running", "result": "", "error": "",
                    "started": time.time(), "updated": time.time(), "elapsed_ms": None}
    asyncio.create_task(_execute(job_id, payload))
    return JSONResponse({"job_id": job_id, "status": "accepted"}, status_code=202)


async def _execute(job_id: str, payload: dict) -> None:
    global _inflight
    job = JOBS[job_id]
    t0 = time.monotonic()
    try:
        if str(payload.get("mode") or "agent").lower() == "shell":
            # shell jobs block on subprocess: keep the loop (health, polling, other jobs) responsive.
            from .agent_runner import run_shell_task
            out: dict[str, Any] = await asyncio.to_thread(
                run_shell_task, str(payload.get("command") or payload.get("task") or ""),
                timeout_seconds=int(payload.get("timeout_seconds") or 900))
        else:
            out = await run_payload(payload)
    except Exception as e:  # never leave a job hanging in "running"
        out = {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}", "result": ""}
    finally:
        _inflight = max(0, _inflight - 1)
    job.update(status="completed" if out.get("status") == "completed" else "failed",
               result=out.get("result", ""), error=str(out.get("error", ""))[:2000],
               elapsed_ms=int((time.monotonic() - t0) * 1000), updated=time.time())
    await _callback(payload, job)


async def _callback(payload: dict, job: dict) -> None:
    url = payload.get("callback_url") or ""
    secret = os.environ.get("WORKER_CALLBACK_SECRET", "")
    if not url or not secret:
        return
    from .entrypoint import _callback as post_callback
    envelope = {"job_id": job["job_id"], "session_id": payload.get("session_id", ""),
                "subagent_id": payload.get("subagent_id", ""), "status": job["status"],
                "result": job["result"], "error": job["error"], "elapsed_ms": job["elapsed_ms"],
                "worker": os.environ.get("WORKER_NAME") or "vps-worker"}
    await asyncio.to_thread(post_callback, payload, envelope)


def _public(job: dict) -> dict:
    return {"job_id": job["job_id"], "status": job["status"], "result": job.get("result", ""),
            "error": job.get("error", ""), "elapsed_ms": job.get("elapsed_ms")}


def describe() -> dict:
    """For a status line: never includes the token."""
    return {"name": os.environ.get("WORKER_NAME") or "vps-worker", "token": mask_secret(_token()) if _token() else "",
            "max_concurrent": _MAX_CONCURRENT, "jobs": len(JOBS)}
