"""Persistence for the distributed worker layer.

`worker_nodes` holds operator-registered remote workers; the token column is Fernet ciphertext
(`app.crypto`), never plaintext. `worker_jobs` is the dispatch ledger: it survives a process restart
so an asynchronous GitHub Actions result delivered by callback can still be folded back into the
session that asked for it.
"""
from __future__ import annotations

import json
import time
from typing import Any, Optional

from ..db import get_db


def _mask_token(token: str) -> str:
    from .security import mask_secret
    return mask_secret(token)


def save_node(node: dict) -> None:
    """Insert/replace a worker node. `node['token']` is plaintext in memory only; it is encrypted here."""
    from .. import crypto
    token = node.get("token") or ""
    enc = crypto.enc(token) if token else None
    now = time.time()
    get_db().x(
        "INSERT INTO worker_nodes(id,kind,endpoint,token_enc,max_concurrency,tags,enabled,options,insecure,created,updated)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, endpoint=excluded.endpoint, token_enc=excluded.token_enc,"
        " max_concurrency=excluded.max_concurrency, tags=excluded.tags, enabled=excluded.enabled,"
        " options=excluded.options, insecure=excluded.insecure, updated=excluded.updated",
        (node["id"], node.get("kind", "http"), node.get("endpoint", ""), enc, int(node.get("max_concurrency", 1)),
         json.dumps(list(node.get("tags") or [])), 1 if node.get("enabled", True) else 0,
         json.dumps(node.get("options") or {}), 1 if node.get("insecure") else 0, now, now))


def list_nodes(include_tokens: bool = True) -> list[dict]:
    """Rows as node dicts. With include_tokens=False the token is replaced by its mask, for status APIs."""
    from .. import crypto
    rows = get_db().x("SELECT * FROM worker_nodes ORDER BY id")
    out = []
    for r in rows:
        token = ""
        if r["token_enc"]:
            try:
                token = crypto.dec(r["token_enc"])
            except Exception:
                token = ""  # unreadable key (rotated SECRET_KEY): node unusable, but do not crash status
        out.append({"id": r["id"], "kind": r["kind"], "endpoint": r["endpoint"] or "",
                    "token": token if include_tokens else (_mask_token(token) if token else ""),
                    "max_concurrency": int(r["max_concurrency"] or 1),
                    "tags": json.loads(r["tags"] or "[]"), "enabled": bool(r["enabled"]),
                    "options": json.loads(r["options"] or "{}"), "insecure": bool(r["insecure"])})
    return out


def delete_node(node_id: str) -> None:
    get_db().x("DELETE FROM worker_nodes WHERE id=?", (node_id,))


def save_job(job: dict) -> None:
    now = time.time()
    get_db().x(
        "INSERT INTO worker_jobs(id,session_id,subagent_id,task,mode,worker_id,kind,status,result,error,attempts,created,updated)"
        " VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)"
        " ON CONFLICT(id) DO UPDATE SET session_id=excluded.session_id, subagent_id=excluded.subagent_id,"
        " task=excluded.task, mode=excluded.mode, worker_id=excluded.worker_id, kind=excluded.kind,"
        " status=excluded.status, result=excluded.result, error=excluded.error, attempts=excluded.attempts,"
        " updated=excluded.updated",
        (job["id"], job.get("session_id", ""), job.get("subagent_id", ""), job.get("task", ""),
         job.get("mode", "agent"), job.get("worker_id", ""), job.get("kind", ""), job.get("status", "dispatching"),
         _as_text(job.get("result")), _as_text(job.get("error")), json.dumps(job.get("attempts") or []),
         job.get("created") or now, now))


def update_job(job_id: str, **kw: Any) -> None:
    cols = {k: (_as_text(v) if k in ("result", "error") else v) for k, v in kw.items()}
    if "attempts" in cols:
        cols["attempts"] = json.dumps(cols["attempts"])
    cols["updated"] = time.time()
    sets = ", ".join(f"{k}=?" for k in cols)
    get_db().x(f"UPDATE worker_jobs SET {sets} WHERE id=?", (*cols.values(), job_id))


def get_job(job_id: str) -> Optional[dict]:
    r = get_db().x("SELECT * FROM worker_jobs WHERE id=?", (job_id,))
    return _row(r[0]) if r else None


def list_jobs(session_id: str = "", limit: int = 50) -> list[dict]:
    if session_id:
        rows = get_db().x("SELECT * FROM worker_jobs WHERE session_id=? ORDER BY created DESC LIMIT ?",
                          (session_id, limit))
    else:
        rows = get_db().x("SELECT * FROM worker_jobs ORDER BY created DESC LIMIT ?", (limit,))
    return [_row(r) for r in rows]


def pending_jobs(older_than: float = 0.0) -> list[dict]:
    rows = get_db().x("SELECT * FROM worker_jobs WHERE status='pending' AND created<?", (time.time() - older_than,))
    return [_row(r) for r in rows]


def _row(r) -> dict:
    attempts = []
    try:
        attempts = json.loads(r["attempts"] or "[]")
    except ValueError:
        pass
    return {"id": r["id"], "session_id": r["session_id"], "subagent_id": r["subagent_id"], "task": r["task"],
            "mode": r["mode"], "worker_id": r["worker_id"], "kind": r["kind"], "status": r["status"],
            "result": r["result"], "error": r["error"], "attempts": attempts,
            "created": r["created"], "updated": r["updated"]}


def _as_text(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, str):
        return v
    try:
        return json.dumps(v, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(v)
