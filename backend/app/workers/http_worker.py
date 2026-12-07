"""HTTP worker client: a VPS (or any container) running `app.workers.vps_server`.

Wire protocol (documented in deploy/worker/README.md):
  GET  {base}/health              -> 200 {"ok": true, "name": str, "inflight": int}
  POST {base}/run                 -> 202 {"job_id", "status": "accepted"} | 200 {"status": "completed", ...}
  GET  {base}/jobs/{job_id}       -> {"job_id", "status": running|completed|failed, "result", "error"}
Auth: Authorization: Bearer <node token>. The token is never put in a URL or a payload.
"""
from __future__ import annotations

import asyncio
import time
from typing import Optional

import httpx

from ..config import settings
from .errors import WorkerConfigError, WorkerError, WorkerTimeout

# Test seam: tests monkeypatch this with httpx.MockTransport.
_transport: Optional[httpx.AsyncBaseTransport] = None
TERMINAL = {"completed", "failed", "error", "cancelled", "timeout"}


def _base(node) -> str:
    return (node.endpoint or "").rstrip("/")


def _headers(node) -> dict:
    h = {"Accept": "application/json", "User-Agent": "manus-clone-worker/1"}
    if node.token:
        h["Authorization"] = f"Bearer {node.token}"
    return h


def _client(node, timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=_transport, timeout=timeout, trust_env=False, follow_redirects=False,
                             headers=_headers(node))


def _err(resp: httpx.Response, what: str) -> WorkerError:
    return WorkerError(f"{what}: HTTP {resp.status_code} {resp.text[:200]}".strip()[:400])


async def health(node, timeout: float | None = None) -> dict:
    base = _base(node)
    if not base:
        raise WorkerConfigError("http worker needs an endpoint URL")
    try:
        async with _client(node, timeout or settings.worker_health_timeout) as c:
            r = await c.get(f"{base}/health")
    except httpx.HTTPError as e:
        raise WorkerError(f"health: {type(e).__name__}") from None
    if r.status_code != 200:
        raise _err(r, "health")
    try:
        d = r.json()
    except ValueError:
        raise WorkerError("health: response is not JSON") from None
    if not isinstance(d, dict):
        raise WorkerError("health: unexpected body")
    if d.get("ok") is False:
        raise WorkerError(f"health: worker reports not ok ({str(d.get('error') or '')[:120]})")
    return {"ok": True, "name": str(d.get("name", ""))[:80], "inflight": int(d.get("inflight", 0) or 0)}


def _normalize(data: dict, job_id: str) -> dict:
    st = str(data.get("status") or "").lower()
    if st not in TERMINAL:
        raise WorkerError(f"worker returned unknown status {st!r}")
    out = {"status": "completed" if st == "completed" else "failed", "job_id": job_id,
           "result": data.get("result", ""), "elapsed_ms": data.get("elapsed_ms")}
    if out["status"] == "failed":
        out["error"] = str(data.get("error") or data.get("result") or f"worker status {st}")[:800]
    return out


async def submit(node, payload: dict, *, wait: bool = True, timeout: float | None = None) -> dict:
    base = _base(node)
    if not base:
        raise WorkerConfigError("http worker needs an endpoint URL")
    job_id = payload["job_id"]
    deadline = time.monotonic() + (timeout or settings.worker_dispatch_timeout)
    poll = float((node.options or {}).get("poll_interval") or min(2.0, settings.worker_poll_interval))
    try:
        async with _client(node, max(5.0, min(30.0, deadline - time.monotonic()))) as c:
            r = await c.post(f"{base}/run", json=payload,
                             headers={"Idempotency-Key": job_id, "X-MC-Job": job_id})
            if r.status_code not in (200, 201, 202):
                raise _err(r, "dispatch")
            try:
                data = r.json()
            except ValueError:
                raise WorkerError("dispatch: response is not JSON") from None
            if not isinstance(data, dict):
                raise WorkerError("dispatch: unexpected body")
            if str(data.get("status", "")).lower() in TERMINAL:
                return _normalize(data, job_id)
            if not wait:
                return {"status": "accepted", "job_id": str(data.get("job_id") or job_id), "worker": node.id}
            while time.monotonic() < deadline:
                await asyncio.sleep(poll)
                g = await c.get(f"{base}/jobs/{job_id}")
                if g.status_code == 404:
                    continue
                if g.status_code != 200:
                    raise _err(g, "poll")
                try:
                    jd = g.json()
                except ValueError:
                    raise WorkerError("poll: response is not JSON") from None
                if isinstance(jd, dict) and str(jd.get("status", "")).lower() in TERMINAL:
                    if time.monotonic() > deadline:
                        raise WorkerTimeout(f"http worker {node.id} answered after the timeout "
                                            f"({int(timeout or settings.worker_dispatch_timeout)}s)")
                    return _normalize(jd, job_id)
    except httpx.HTTPError as e:
        raise WorkerError(f"{type(e).__name__}: {str(e)[:160]}") from None
    raise WorkerTimeout(f"http worker {node.id} did not finish {job_id} within the timeout "
                        f"({int(timeout or settings.worker_dispatch_timeout)}s)")


async def collect(node, job_id: str, timeout: float | None = None) -> dict:
    """Fetch a job that was accepted asynchronously."""
    async with _client(node, timeout or settings.worker_dispatch_timeout) as c:
        r = await c.get(f"{_base(node)}/jobs/{job_id}")
    if r.status_code != 200:
        raise _err(r, "collect")
    return _normalize(r.json(), job_id)
