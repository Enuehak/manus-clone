from __future__ import annotations

import asyncio
import logging
import time

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..agent.loop import runners
from ..config import settings
from ..db import get_db
from ..events import streams
from ..sandbox.base import LIVE_SANDBOXES, PREVIEWS
from ..workers.distributed import get_dispatcher
from . import sqlite, workspaces
from .providers import ProviderHealth

log = logging.getLogger(__name__)
router = APIRouter()
_RECENT_EVENT = """NOT EXISTS (
    SELECT 1 FROM events WHERE session_id=sessions.id AND ts>=?
)"""


@router.get("/healthz")
def health():
    return {"ok": True}


@router.get("/readyz")
@router.get("/api/readyz", include_in_schema=False)
async def ready(request: Request):
    provider = getattr(request.app.state, "provider_health", None)
    if provider is None:
        provider = request.app.state.provider_health = ProviderHealth()
    db_ok, disk_ok, model_ok = await asyncio.gather(
        asyncio.to_thread(sqlite.writable, settings.db_path),
        asyncio.to_thread(sqlite.disk_ok, settings.db_path, settings.data_dir),
        provider.ready(),
    )
    checks = {"db": db_ok, "disk": disk_ok, "model": model_ok}
    ok = all(checks.values())
    return JSONResponse({"ok": ok, "checks": checks}, status_code=200 if ok else 503)


async def recover_stale(now: float, *, startup: bool = False) -> None:
    db = get_db()
    cutoff = now - settings.ops_stale_seconds
    stale = db.x(f"SELECT id, updated FROM sessions WHERE status='running' "
                 f"AND updated<? AND {_RECENT_EVENT}", (cutoff, cutoff))
    expired = {row["id"] for row in stale}
    candidates = db.x("SELECT id,updated FROM sessions WHERE status='running'") if startup else stale
    for row in candidates:
        sid = row["id"]
        runner = runners.get(sid)
        task = runner.task if runner else None
        if task is not None and not task.done():
            if sid in expired and not task.cancelling():
                task.cancel()
            continue
        changed = db.x("UPDATE sessions SET status='error', updated=? WHERE id=? AND status='running' "
                       "AND updated=? RETURNING id", (now, sid, row["updated"]))
        if changed:
            from .bugs import record
            record("task", "interrupted", impact=True)
            stream = streams.get(sid)
            await stream.emit("error", {"error": "Task lost its heartbeat and was stopped; submit it again to retry."})
            await stream.emit("status_update", {"agent_status": "error"})
            log.warning("Marked interrupted task as failed")


async def cleanup(now: float) -> None:
    from ..sandbox.base import K8sSandbox

    for sid in PREVIEWS.keys() - LIVE_SANDBOXES.keys():
        PREVIEWS.pop(sid, None)
    active = {box.workdir for box in LIVE_SANDBOXES.values() if not isinstance(box, K8sSandbox)}
    await asyncio.to_thread(workspaces.reap_directories, active, now - settings.ops_sandbox_seconds)
    if settings.sandbox_mode == "kubernetes":
        await asyncio.to_thread(workspaces.reap_pods)


async def loop() -> None:
    startup = True
    last_integrity = None
    while True:
        now = time.time()
        try:
            await recover_stale(now, startup=startup)
            startup = False
            get_dispatcher().sweep_pending()
        except Exception as exc:
            log.warning("Task recovery failed (%s)", type(exc).__name__)
        try:
            await cleanup(now)
        except Exception as exc:
            log.warning("Sandbox cleanup failed (%s)", type(exc).__name__)
        path = settings.db_path
        if settings.ops_integrity_seconds and (last_integrity is None or now - last_integrity >= settings.ops_integrity_seconds):
            last_integrity = now
            try:
                await asyncio.to_thread(sqlite.integrity, path)
            except Exception as exc:
                log.error("SQLite integrity check failed (%s)", type(exc).__name__)
        if settings.ops_backup_seconds:
            try:
                result = await asyncio.to_thread(sqlite.create_backup, path, sqlite.backup_dir(path), now,
                                                 interval=settings.ops_backup_seconds)
                if result is not None:
                    log.info("SQLite backup created: %s", result.name)
            except Exception as exc:
                log.error("SQLite backup failed (%s)", type(exc).__name__)
        if settings.ops_vacuum_seconds and not any(r.task and not r.task.done() for r in runners.values()):
            try:
                await asyncio.to_thread(sqlite.vacuum_if_due, path, now)
            except Exception as exc:
                log.warning("SQLite vacuum failed (%s)", type(exc).__name__)
        await asyncio.sleep(settings.ops_interval)
