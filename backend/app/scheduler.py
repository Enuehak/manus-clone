"""Scheduled tasks on the existing `schedules` table. A tick starts a fresh session (Runner) for every due row.
interval_seconds=0 -> one-shot (disabled after it fires). Loop runs inside the single backend replica
(SCHEDULER_ENABLED=1, default); with >1 replica, enable it on one only."""
from __future__ import annotations
import asyncio, os, time, uuid
from cryptography.fernet import InvalidToken

from .db import get_db
from .models.keychat import llm_for, sanitize

MIN_INTERVAL = 60


class ScheduleCompleted(ValueError):
    pass


def add_schedule(prompt: str, interval_seconds: int = 0, delay_seconds: int = 0, origin_session: str = "",
                 *, model_id: str | None = None) -> dict:
    prompt = sanitize(prompt)
    if not prompt.strip():
        raise ValueError("prompt required")
    if interval_seconds and interval_seconds < MIN_INTERVAL:
        raise ValueError(f"interval_seconds must be >= {MIN_INTERVAL}")
    sid = uuid.uuid4().hex[:12]
    nxt = time.time() + max(0, delay_seconds)
    db = get_db()
    if model_id is None and origin_session:
        model_id = (db.get_session(origin_session) or {}).get("model_id")
    db.x("INSERT INTO schedules(id,prompt,interval_seconds,next_run,enabled,created,model_id) VALUES(?,?,?,?,1,?,?)",
         (sid, prompt, int(interval_seconds), nxt, time.time(), model_id))
    return {"schedule_id": sid, "prompt": prompt, "interval_seconds": int(interval_seconds), "next_run": int(nxt)}


def list_schedules() -> list[dict]:
    return [dict(r) for r in get_db().x("SELECT * FROM schedules ORDER BY created DESC")]


def delete_schedule(sid: str) -> None:
    get_db().x("DELETE FROM schedules WHERE id=?", (sid,))


def toggle_schedule(sid: str, enabled: bool) -> dict | None:
    now = time.time()
    db = get_db()
    rows = db.x("UPDATE schedules SET enabled=?, next_run=CASE "
                "WHEN ?=1 AND enabled=0 AND next_run<? THEN ?+interval_seconds ELSE next_run END "
                "WHERE id=? AND (?=0 OR interval_seconds>0 OR last_session_id IS NULL) RETURNING *",
                (int(enabled), int(enabled), now, now, sid, int(enabled)))
    if enabled and not rows and db.x("SELECT id FROM schedules WHERE id=?", (sid,)):
        raise ScheduleCompleted("one-time schedule has already run")
    return dict(rows[0]) if rows else None


async def tick(now: float | None = None) -> list[str]:
    """Start every due schedule. Returns the new session ids (tasks run in the background)."""
    from .agent.loop import Runner, runners
    now = now or time.time()
    started = []
    db = get_db()
    for r in db.x("SELECT id,prompt,model_id FROM schedules WHERE enabled=1 AND next_run<=?", (now,)):
        sess = uuid.uuid4().hex[:16]
        prompt, model_id = r["prompt"], r["model_id"]
        try:
            model, kwargs = llm_for(model_id)
        except InvalidToken:
            continue
        run = Runner(sess, model, kwargs)
        rows = db.x("UPDATE schedules SET last_session_id=?, "
                    "next_run=CASE WHEN interval_seconds>0 THEN ?+interval_seconds ELSE next_run END, "
                    "enabled=CASE WHEN interval_seconds>0 THEN enabled ELSE 0 END "
                    "WHERE id=? AND enabled=1 AND next_run<=? RETURNING id", (sess, now, r["id"], now))
        if not rows:
            continue
        db.create_session(title=f"Scheduled: {prompt[:30]}", model_id=model_id, sid=sess)
        run.task = asyncio.create_task(run.run(prompt))
        runners[sess] = run
        started.append(sess)
    return started


async def loop(period: float = 15.0):
    from .ops import self_improve

    improvement = None
    try:
        while True:
            try:
                await tick()
                if self_improve.enabled() and (improvement is None or improvement.done()):
                    if improvement:
                        await asyncio.gather(improvement, return_exceptions=True)
                    improvement = asyncio.create_task(self_improve.tick())
            except Exception:
                pass
            await asyncio.sleep(period)
    finally:
        if improvement:
            improvement.cancel()
            await asyncio.gather(improvement, return_exceptions=True)


def enabled() -> bool:
    return os.environ.get("SCHEDULER_ENABLED", "1") == "1"
