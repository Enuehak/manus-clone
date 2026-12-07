"""Distributed worker dispatcher.

Purpose: when a task (a sub-agent job or a long-running command) can run better somewhere else, put it
on a pool of remote workers and keep the session moving.

Pools
  * github  — GitHub Actions: `workflow_dispatch` + REST polling + result artifact (github.py)
  * http    — a VPS/container running app.workers.vps_server (http_worker.py)
  * ssh     — a VPS with only sshd, runs app.workers.entrypoint (ssh_worker.py)
  * local   — the caller's own sandbox (LocalSandbox or K8sSandbox), used as the last resort

Selection is round-robin or least-busy over nodes that are enabled, healthy and whose circuit breaker
is closed; a node that fails `WORKER_MAX_FAILURES` times in a row is skipped for
`WORKER_CIRCUIT_SECONDS`. If every candidate fails, the job runs through the local executor so the
task still completes. With WORKER_MODE=off nothing here is touched and the sandbox path is byte-for-byte
the previous behaviour.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Optional

from ..config import settings
from . import github, http_worker, ssh_worker, store
from .errors import WorkerConfigError, WorkerError
from .security import (callback_url_for, endpoint_allowed, mask_secret, public_endpoint, redact,
                       register_secret)

KINDS = ("github", "http", "ssh", "local")
_ALIASES = {"actions": "github", "github_actions": "github", "gha": "github", "workflow": "github",
            "vps": "http", "url": "http", "remote": "http", "api": "http",
            "kubernetes": "local", "k8s": "local", "sandbox": "local", "local": "local"}
CLIENTS = {"github": github, "http": http_worker, "ssh": ssh_worker}


@dataclass
class WorkerNode:
    id: str
    kind: str = "http"
    endpoint: str = ""
    token: str = ""
    max_concurrency: int = 2
    tags: tuple[str, ...] = ()
    enabled: bool = True
    insecure: bool = False
    options: dict = field(default_factory=dict)
    # runtime (never persisted)
    inflight: int = 0
    healthy: Optional[bool] = None
    last_check: float = 0.0
    last_error: str = ""
    latency_ms: float = 0.0
    consecutive_failures: int = 0
    circuit_open_until: float = 0.0
    total_jobs: int = 0
    total_failures: int = 0

    @classmethod
    def from_config(cls, raw: dict, index: int = 0) -> "WorkerNode":
        if not isinstance(raw, dict):
            raise WorkerConfigError(f"worker node #{index} is not an object")
        kind_raw = str(raw.get("kind") or raw.get("type") or "").strip().lower()
        endpoint = str(raw.get("endpoint") or raw.get("url") or raw.get("base") or raw.get("host") or "").strip()
        kind = _ALIASES.get(kind_raw, kind_raw)
        if not kind:
            kind = "ssh" if (raw.get("host") and raw.get("user") and "://" not in str(raw.get("host"))) else "http"
        if kind not in KINDS:
            raise WorkerConfigError(f"unknown worker kind {kind_raw!r}")
        if kind in ("http",) and endpoint and "://" not in endpoint:
            endpoint = "https://" + endpoint
        if kind == "http" and endpoint:
            endpoint = endpoint.rstrip("/")
        if kind == "http" and endpoint and not endpoint_allowed(endpoint, bool(raw.get("insecure")),
                                                              bool(raw.get("allow_private"))):
            raise WorkerConfigError(f"worker {raw.get('id') or index}: endpoint must be https "
                                    "(mark the node insecure/allow_private only for a trusted LAN)")
        node_id = str(raw.get("id") or raw.get("name") or "").strip() or f"{kind}-{index + 1}"
        opts = dict(raw.get("options") or {})
        for k in ("user", "port", "workflow", "ref", "host", "poll_interval", "wait"):
            if raw.get(k) is not None and k not in opts:
                opts[k] = raw[k]
        maxc = raw.get("max_concurrency", raw.get("max", 2))
        try:
            maxc = max(1, int(maxc))
        except (TypeError, ValueError):
            maxc = 2
        tags = raw.get("tags") or ()
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(",") if t.strip()]
        node = cls(id=node_id, kind=kind, endpoint=endpoint, token=str(raw.get("token") or ""),
                   max_concurrency=maxc, tags=tuple(str(t) for t in tags),
                   enabled=bool(raw.get("enabled", True)), insecure=bool(raw.get("insecure", False)),
                   options=opts)
        register_secret(node.token)
        return node

    # ------------------------------------------------------------------ state
    def circuit_open(self, now: float | None = None) -> bool:
        return self.circuit_open_until > (now or time.time())

    def available(self, now: float | None = None) -> bool:
        return self.enabled and self.healthy is not False and not self.circuit_open(now)

    def record_success(self, latency_ms: float, worker_inflight: int | None = None) -> None:
        self.healthy = True
        self.last_check = time.time()
        self.last_error = ""
        self.consecutive_failures = 0
        self.circuit_open_until = 0.0
        self.latency_ms = round(latency_ms if not self.latency_ms else self.latency_ms * 0.7 + latency_ms * 0.3, 1)
        self.total_jobs += 1

    def record_failure(self, error: str) -> None:
        self.last_error = redact(str(error))[:300]
        self.last_check = time.time()
        self.consecutive_failures += 1
        self.total_failures += 1
        self.total_jobs += 1
        if self.consecutive_failures >= max(1, settings.worker_max_failures):
            self.circuit_open_until = time.time() + max(1.0, settings.worker_circuit_seconds)
            self.healthy = False  # a health check is what puts the node back in rotation

    def public(self) -> dict:
        return redact({
            "id": self.id, "kind": self.kind, "endpoint": public_endpoint(self.endpoint) if self.endpoint else "",
            "max_concurrency": self.max_concurrency, "tags": list(self.tags), "enabled": self.enabled,
            "healthy": self.healthy, "inflight": self.inflight, "circuit_open": self.circuit_open(),
            "consecutive_failures": self.consecutive_failures, "latency_ms": self.latency_ms,
            "total_jobs": self.total_jobs, "total_failures": self.total_failures,
            "last_error": self.last_error, "token": mask_secret(self.token) if self.token else "",
        })

    def wire_config(self) -> dict:
        """What a build/status consumer needs, with the token masked."""
        return {"id": self.id, "kind": self.kind, "endpoint": self.endpoint,
                "token": mask_secret(self.token) if self.token else "", "max_concurrency": self.max_concurrency,
                "tags": list(self.tags), "options": redact(self.options)}


def parse_pool(raw: str) -> tuple[list[WorkerNode], list[str]]:
    """WORKER_POOL / VPS_WORKERS: a JSON array, {"nodes": [...]} or a comma-separated URL list."""
    nodes: list[WorkerNode] = []
    errors: list[str] = []
    raw = (raw or "").strip()
    if not raw:
        return nodes, errors
    items: list[Any] = []
    if raw.startswith("[") or raw.startswith("{"):
        try:
            data = json.loads(raw)
        except ValueError as e:
            return [], [f"WORKER_POOL is not valid JSON: {e}"]
        if isinstance(data, dict):
            items = data.get("nodes") if isinstance(data.get("nodes"), list) else [data]
        elif isinstance(data, list):
            items = data
        else:
            return [], ["WORKER_POOL must be a JSON array or object"]
    else:
        items = [{"url": u.strip()} for u in raw.split(",") if u.strip()]
    for i, item in enumerate(items):
        if isinstance(item, str):
            item = {"url": item}
        try:
            node = WorkerNode.from_config(item, i)
        except WorkerConfigError as e:
            errors.append(str(e))
            continue
        if any(n.id == node.id for n in nodes):
            errors.append(f"duplicate worker id {node.id!r} ignored")
            continue
        nodes.append(node)
    return nodes, errors


class WorkerPool:
    def __init__(self, nodes: list[WorkerNode] | None = None, errors: list[str] | None = None):
        self.nodes: list[WorkerNode] = list(nodes or [])
        self.errors: list[str] = list(errors or [])
        self._rr = 0
        self._lock = asyncio.Lock()

    # ------------------------------------------------------------------ config
    def add(self, node: WorkerNode) -> None:
        self.nodes = [n for n in self.nodes if n.id != node.id] + [node]

    def remove(self, node_id: str) -> bool:
        before = len(self.nodes)
        self.nodes = [n for n in self.nodes if n.id != node_id]
        return len(self.nodes) != before

    def get(self, node_id: str) -> Optional[WorkerNode]:
        return next((n for n in self.nodes if n.id == node_id), None)

    # ------------------------------------------------------------------ selection
    def candidates(self, strategy: str | None = None, prefer: list[str] | None = None) -> list[WorkerNode]:
        strategy = (strategy or settings.worker_strategy or "least_busy").lower()
        live = [n for n in self.nodes if n.available()]
        if strategy == "round_robin":
            if live:
                self._rr %= len(live)
            live = live[self._rr:] + live[:self._rr]
            self._rr = (self._rr + 1) % max(1, len(live))
        else:
            live.sort(key=lambda n: (n.inflight / max(1, n.max_concurrency), n.inflight, n.latency_ms, n.id))
        if prefer:
            lowered = [p.lower() for p in prefer]
            def rank(n: WorkerNode) -> int:
                for i, p in enumerate(lowered):
                    if n.id.lower() == p or n.kind == p:
                        return i
                return len(lowered)
            live.sort(key=rank)
        return live

    def status(self) -> dict:
        return {"mode": settings.worker_mode, "strategy": settings.worker_strategy,
                "nodes": [n.public() for n in self.nodes], "errors": [redact(e) for e in self.errors],
                "dispatch_subagents": settings.worker_dispatch_subagents,
                "callback_configured": bool(settings.worker_callback_secret and callback_url_for("x"))}

    # ------------------------------------------------------------------ health
    async def health_check(self, force: bool = False, timeout: float | None = None) -> dict:
        now = time.time()
        todo = [n for n in self.nodes if n.kind in CLIENTS and (force or n.healthy is None
                                                               or now - n.last_check > settings.worker_health_ttl)]
        t = timeout or settings.worker_health_timeout

        async def probe(n: WorkerNode) -> None:
            try:
                info = await asyncio.wait_for(CLIENTS[n.kind].health(n, t), t + 1)
                n.healthy = True
                n.last_check = time.time()
                n.last_error = ""
                if info.get("inflight") is not None and n.kind == "http":
                    try:
                        n.inflight = max(0, int(info["inflight"]))  # the worker's own view includes our job
                    except (TypeError, ValueError):
                        pass
            except Exception as e:
                n.healthy = False
                n.last_check = time.time()
                n.last_error = redact(f"{type(e).__name__}: {str(e)[:200]}")

        if todo:
            await asyncio.gather(*(probe(n) for n in todo))
        return self.status()


# ---------------------------------------------------------------------- jobs
@dataclass
class DispatchResult:
    ok: bool
    status: str  # completed | pending | failed
    worker_id: str = ""
    kind: str = ""
    job_id: str = ""
    result: Any = ""
    error: str = ""
    attempts: list = field(default_factory=list)
    fallback: bool = False
    elapsed_ms: int = 0
    mode: str = ""

    def to_dict(self) -> dict:
        return redact({"ok": self.ok, "status": self.status, "worker_id": self.worker_id, "kind": self.kind,
                       "job_id": self.job_id, "result": self.result, "error": self.error,
                       "attempts": self.attempts, "fallback": self.fallback, "elapsed_ms": self.elapsed_ms,
                       "mode": self.mode})

    def summary(self) -> str:
        if self.status == "completed":
            head = f"[{self.kind}:{self.worker_id}]"
            body = self.result if isinstance(self.result, str) else json.dumps(self.result, ensure_ascii=False)
            return f"{head} {body}"
        if self.status == "pending":
            return f"[{self.kind}:{self.worker_id}] queued as job {self.job_id}; the result arrives by callback."
        return f"dispatch failed: {self.error}"


def build_payload(task: str, *, job_id: str = "", session_id: str = "", subagent_id: str = "",
                  mode: str = "agent", command: str = "", model: str = "", max_turns: int = 0,
                  timeout_seconds: int = 0, callback: bool = True, context: str = "",
                  runner_os: str = "", wait: bool | None = None) -> dict:
    """The wire payload. Deliberately contains no credentials: a worker gets its own env/secrets."""
    job_id = job_id or uuid.uuid4().hex[:16]
    p = {"job_id": job_id, "session_id": session_id, "subagent_id": subagent_id, "task": task[:8000],
         "mode": mode, "command": command[:8000] if command else "", "model": model,
         "max_turns": int(max_turns or settings.worker_max_turns),
         "timeout_seconds": int(timeout_seconds or 900), "created": int(time.time())}
    if runner_os:
        p["runner_os"] = runner_os  # the GitHub transport fills its own default when this is absent
    if wait is not None:
        p["wait"] = bool(wait)
    if context:
        p["context"] = context[:6000]
    if callback:
        url = callback_url_for(job_id)
        if url:
            p["callback_url"] = url
    return p


class Dispatcher:
    def __init__(self, pool: Optional[WorkerPool] = None):
        self.pool = pool or WorkerPool()

    # ------------------------------------------------------------------ helpers
    @staticmethod
    async def _emit(emit, data: dict) -> None:
        if not emit:
            return
        try:
            res = emit(redact(data))
            if asyncio.iscoroutine(res):
                await res
        except Exception:
            pass  # telemetry must never break a dispatch

    def _timeout(self, node: WorkerNode, timeout: float | None) -> float:
        if timeout:
            return timeout
        if node.kind == "github":
            return settings.worker_github_timeout
        return settings.worker_dispatch_timeout

    def _wait(self, node: WorkerNode, payload: dict, wait: Optional[bool]) -> bool:
        if wait is not None:
            return wait
        if payload.get("wait") is not None:
            return bool(payload["wait"])
        forced = (node.options or {}).get("wait")
        if forced is not None:
            return bool(forced)
        # GitHub Actions queues runs for minutes; waiting inside a step would stall the session, so an
        # async dispatch is used when a callback path exists. Without a callback, wait for the artifact.
        return not (node.kind == "github" and payload.get("callback_url"))

    async def _run_local(self, executor, payload: dict) -> tuple[bool, Any]:
        if executor is None:
            raise WorkerConfigError("no local executor available")
        out = await executor(payload)
        if isinstance(out, dict):
            if "success" in out:
                return bool(out["success"]), out.get("result", "")
            if "ok" in out:
                return bool(out["ok"]), out.get("result", "")
            if out.get("error"):
                return False, out["error"]
        return True, out

    # ------------------------------------------------------------------ dispatch
    async def dispatch(self, task: str = "", *, payload: dict | None = None, session_id: str = "",
                       subagent_id: str = "", strategy: str | None = None, prefer: list[str] | None = None,
                       wait: bool | None = None, timeout: float | None = None,
                       local_executor: Optional[Callable[[dict], Awaitable[Any]]] = None,
                       emit=None, allow_local_fallback: bool = True) -> DispatchResult:
        t0 = time.monotonic()
        payload = dict(payload or build_payload(task, session_id=session_id, subagent_id=subagent_id))
        job_id = payload["job_id"]
        mode = settings.worker_mode
        store.save_job({"id": job_id, "session_id": session_id or payload.get("session_id", ""),
                        "subagent_id": subagent_id or payload.get("subagent_id", ""), "task": task or payload.get("task", ""),
                        "mode": payload.get("mode", "agent"), "status": "dispatching", "attempts": []})

        if mode == "off":
            return await self._fallback(payload, [], t0, local_executor, emit, allow_local_fallback,
                                        reason="worker mode off")

        cands = self.pool.candidates(strategy, prefer)
        if mode == "dry_run":
            await self._emit(emit, {"status": "dry_run", "job_id": job_id, "task": (task or payload.get("task", ""))[:200],
                                   "candidates": [c.id for c in cands], "session_id": session_id})
            return await self._fallback(payload, [], t0, local_executor, emit, allow_local_fallback,
                                        reason="dry run")

        if not cands:
            return await self._fallback(payload, [], t0, local_executor, emit, allow_local_fallback,
                                        reason="no available worker" if self.pool.nodes else "empty pool")

        attempts: list[dict] = []
        max_attempts = max(1, min(settings.worker_max_attempts, len(cands)))
        for node in cands[:max_attempts]:
            job_payload = dict(payload, job_id=job_id)
            do_wait = self._wait(node, job_payload, wait)
            node.inflight += 1
            started = time.monotonic()
            await self._emit(emit, {"status": "dispatching", "job_id": job_id, "worker_id": node.id,
                                    "kind": node.kind, "task": (task or payload.get("task", ""))[:200],
                                    "session_id": session_id, "subagent_id": subagent_id, "wait": do_wait})
            try:
                if node.kind == "local":
                    ok, res = await self._run_local(local_executor, job_payload)
                    out = {"status": "completed" if ok else "failed", "result": res,
                           "error": "" if ok else str(res)}
                else:
                    grace = 1.0  # let the transport's own deadline (and its specific error) fire first
                    out = await asyncio.wait_for(
                        CLIENTS[node.kind].submit(node, job_payload, wait=do_wait, timeout=self._timeout(node, timeout)),
                        (self._timeout(node, timeout) + grace) if do_wait else 60)
            except asyncio.TimeoutError:
                out = {"status": "failed", "error": f"{node.kind} worker {node.id} timed out"}
            except (WorkerError, WorkerConfigError, KeyError) as e:
                out = {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}"}
            except Exception as e:  # a transport bug must not take the task down
                out = {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}"}
            finally:
                node.inflight = max(0, node.inflight - 1)
            elapsed = int((time.monotonic() - started) * 1000)
            status = str(out.get("status", "failed"))
            attempt = {"worker_id": node.id, "kind": node.kind, "ok": status in ("completed", "accepted"),
                       "status": status, "error": redact(str(out.get("error", "")))[:300], "ms": elapsed}
            attempts.append(attempt)

            if status == "completed":
                node.record_success(elapsed)
                res = DispatchResult(True, "completed", node.id, node.kind, job_id, out.get("result", ""), "",
                                     attempts, False, int((time.monotonic() - t0) * 1000), mode)
                store.update_job(job_id, status="completed", worker_id=node.id, kind=node.kind,
                                 result=redact(out.get("result", "")), error="", attempts=attempts)
                await self._emit(emit, {"status": "completed", "job_id": job_id, "worker_id": node.id,
                                        "kind": node.kind, "session_id": session_id, "subagent_id": subagent_id,
                                        "elapsed_ms": elapsed, "result": redact(out.get("result", ""))})
                return res

            if status in ("accepted", "pending", "running"):
                node.record_success(elapsed)
                store.update_job(job_id, status="pending", worker_id=node.id, kind=node.kind, attempts=attempts)
                await self._emit(emit, {"status": "pending", "job_id": job_id, "worker_id": node.id,
                                        "kind": node.kind, "session_id": session_id, "subagent_id": subagent_id,
                                        "note": "result will arrive by callback"})
                return DispatchResult(True, "pending", node.id, node.kind, job_id, out.get("result", ""), "",
                                      attempts, False, int((time.monotonic() - t0) * 1000), mode)

            node.record_failure(str(out.get("error", "failed")))
            await self._emit(emit, {"status": "failed", "job_id": job_id, "worker_id": node.id, "kind": node.kind,
                                    "session_id": session_id, "subagent_id": subagent_id,
                                    "error": redact(str(out.get("error", "")))[:300], "elapsed_ms": elapsed})

        return await self._fallback(payload, attempts, t0, local_executor, emit, allow_local_fallback,
                                    reason="all workers failed")

    async def _fallback(self, payload, attempts, t0, local_executor, emit, allow_local_fallback, reason: str):
        job_id = payload["job_id"]
        if not allow_local_fallback or local_executor is None:
            err = reason if not attempts else f"{reason}: " + "; ".join(
                f"{a['worker_id']}={a['error'] or a['status']}" for a in attempts)[:600]
            store.update_job(job_id, status="failed", error=err, attempts=attempts)
            await self._emit(emit, {"status": "fallback", "job_id": job_id, "reason": reason,
                                    "session_id": payload.get("session_id", ""),
                                    "subagent_id": payload.get("subagent_id", "")})
            await self._emit(emit, {"status": "failed", "job_id": job_id, "error": err[:300],
                                    "session_id": payload.get("session_id", ""),
                                    "subagent_id": payload.get("subagent_id", "")})
            return DispatchResult(False, "failed", "", "", job_id, "", err, attempts, False,
                                  int((time.monotonic() - t0) * 1000), settings.worker_mode)
        await self._emit(emit, {"status": "fallback", "job_id": job_id, "reason": reason,
                                "session_id": payload.get("session_id", ""),
                                "subagent_id": payload.get("subagent_id", "")})
        try:
            ok, res = await self._run_local(local_executor, payload)
        except Exception as e:
            ok, res = False, f"{type(e).__name__}: {str(e)[:300]}"
        store.update_job(job_id, status="completed" if ok else "failed", worker_id="local", kind="local",
                         result=redact(res) if ok else "", error="" if ok else redact(res), attempts=attempts)
        await self._emit(emit, {"status": "completed" if ok else "failed", "job_id": job_id, "worker_id": "local",
                                "kind": "local", "session_id": payload.get("session_id", ""),
                                "subagent_id": payload.get("subagent_id", ""), "result": redact(res) if ok else "",
                                "error": "" if ok else redact(res)[:300]})
        return DispatchResult(ok, "completed" if ok else "failed", "local", "local", job_id,
                              res if ok else "", "" if ok else str(res), attempts, True,
                              int((time.monotonic() - t0) * 1000), settings.worker_mode)

    # ------------------------------------------------------------------ async housekeeping
    def sweep_pending(self) -> list[str]:
        """Expire jobs that were accepted asynchronously and never reported back.

        Without this, a workflow that was disabled after dispatch would stay `pending` forever and a
        session would wait for a result that cannot arrive.
        """
        stale = store.pending_jobs(older_than=max(60.0, settings.worker_async_timeout))
        for job in stale:
            store.update_job(job["id"], status="failed",
                             error=f"no worker result within {int(settings.worker_async_timeout)}s")
        return [j["id"] for j in stale]

    # ------------------------------------------------------------------ async collect
    async def collect(self, job_id: str) -> DispatchResult:
        """Fold in a job that was accepted asynchronously (callback already wrote the row, or ask http)."""
        job = store.get_job(job_id)
        if not job:
            return DispatchResult(False, "failed", job_id=job_id, error="unknown job")
        if job["status"] in ("completed", "failed"):
            return DispatchResult(job["status"] == "completed", job["status"], job["worker_id"], job["kind"],
                                  job_id, job["result"], job["error"], job["attempts"])
        node = self.pool.get(job["worker_id"]) if job["worker_id"] else None
        if node and node.kind == "http":
            try:
                out = await http_worker.collect(node, job_id)
            except WorkerError as e:
                return DispatchResult(False, "failed", node.id, node.kind, job_id, error=str(e))
            if out["status"] == "completed":
                store.update_job(job_id, status="completed", result=redact(out.get("result", "")))
                return DispatchResult(True, "completed", node.id, node.kind, job_id, out.get("result", ""))
            store.update_job(job_id, status="failed", error=out.get("error", ""))
            return DispatchResult(False, "failed", node.id, node.kind, job_id, error=out.get("error", ""))
        return DispatchResult(True, "pending", job["worker_id"], job["kind"], job_id)


# ---------------------------------------------------------------------- registry
_pool: Optional[WorkerPool] = None
_dispatcher: Optional[Dispatcher] = None


def build_pool(include_env: bool = True, include_db: bool = True) -> WorkerPool:
    nodes: list[WorkerNode] = []
    errors: list[str] = []
    if include_env:
        env_nodes, env_errors = parse_pool(settings.worker_pool_json)
        nodes.extend(env_nodes)
        errors.extend(env_errors)
    if include_db:
        try:
            for row in store.list_nodes(include_tokens=True):
                if any(n.id == row["id"] for n in nodes):
                    continue  # env wins on id collision
                nodes.append(WorkerNode.from_config(row, len(nodes)))
        except Exception as e:  # a DB without the new table must not break startup on an older PVC
            errors.append(f"worker_nodes unavailable: {type(e).__name__}")
    # zero-config GitHub Actions node
    if settings.github_repo and settings.github_token and not any(n.kind == "github" for n in nodes):
        register_secret(settings.github_token)
        nodes.append(WorkerNode(id="github-actions", kind="github", endpoint=settings.github_repo,
                                token=settings.github_token, max_concurrency=4,
                                options={"workflow": settings.github_workflow, "ref": settings.github_ref}))
    register_secret(settings.worker_callback_secret)
    return WorkerPool(nodes, errors)


def get_pool(refresh: bool = False) -> WorkerPool:
    global _pool
    if _pool is None or refresh:
        _pool = build_pool()
    return _pool


def get_dispatcher(refresh: bool = False) -> Dispatcher:
    global _dispatcher
    if _dispatcher is None or refresh:
        _dispatcher = Dispatcher(get_pool(refresh))
    return _dispatcher


def fanout_limit() -> int:
    """How many sub-tasks one spawn_subagents call may fan out to when remote workers are enabled.

    Remote work is deliberately NOT capped by MAX_SUBAGENTS (that protects local pods). With
    DISTRIBUTED_MAX_WORKERS=0 the limit follows the pool's own capacity, so adding workers raises the
    fan-out without touching the backend; an operator can still pin it explicitly.
    """
    configured = int(settings.distributed_max_workers or 0)
    if configured > 0:
        # A concurrency cap, not a queue cap: more tasks than slots are fine, they wait for a slot.
        return max(10, min(configured, 256))
    capacity = sum(max(1, n.max_concurrency) for n in get_pool().nodes if n.enabled)
    return max(10, min(capacity, 256))


def reset() -> None:
    """Drop cached pool/dispatcher (tests, or after changing WORKER_* settings)."""
    global _pool, _dispatcher
    _pool = None
    _dispatcher = None


def dispatch_enabled() -> bool:
    if settings.worker_mode not in ("auto", "dry_run"):
        return False
    if not settings.worker_dispatch_subagents:
        return False
    return bool(get_pool().nodes)


def remote_semaphore() -> Optional[asyncio.Semaphore]:
    """A cap on simultaneous remote dispatches only when the operator asked for one."""
    n = int(settings.distributed_max_workers or 0)
    return asyncio.Semaphore(n) if n > 0 else None


def pool_status() -> dict:
    disp = get_dispatcher()
    expired = disp.sweep_pending()  # housekeeping only: pending jobs past WORKER_ASYNC_TIMEOUT
    st = disp.pool.status()
    st["enabled"] = dispatch_enabled()
    st["fanout_limit"] = fanout_limit()
    st["expired_jobs"] = expired
    st["recent_jobs"] = [redact(j) for j in store.list_jobs(limit=10)]
    return st


def worker_env_configured() -> bool:
    return bool(settings.worker_pool_json or settings.vps_workers or (settings.github_repo and settings.github_token)
                or os.path.exists(settings.worker_script))
