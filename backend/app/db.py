"""Persistence: SQLite on a PVC (WAL mode). One file, survives pod restarts / Developer Sandbox idling.

Tables: sessions, events (append-only log = source of truth for stream + replay), files (artifacts),
api_keys (encrypted), memories (FTS5 when available), schedules.
Postgres is NOT implemented (see PROGRESS.md); SQLite is single-replica only.
"""
from __future__ import annotations
import asyncio
import json
import os
import sqlite3
import threading
import time
import uuid
from typing import Any, Optional

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, title TEXT, status TEXT, model_id TEXT, created REAL, updated REAL,
  shared INTEGER DEFAULT 0, share_token TEXT);
CREATE TABLE IF NOT EXISTS events(
  session_id TEXT, seq INTEGER, event_id TEXT, type TEXT, data TEXT, ts REAL,
  PRIMARY KEY(session_id, seq));
CREATE TABLE IF NOT EXISTS files(
  id TEXT PRIMARY KEY, session_id TEXT, name TEXT, mime TEXT, path TEXT, size INTEGER, created REAL);
CREATE TABLE IF NOT EXISTS api_keys(
  id TEXT PRIMARY KEY, provider TEXT, base_url TEXT, key_enc BLOB, key_last4 TEXT,
  models TEXT, default_model TEXT, is_default INTEGER DEFAULT 0, verified_at REAL, created REAL);
CREATE TABLE IF NOT EXISTS memories(
  id TEXT PRIMARY KEY, kind TEXT, content TEXT, session_id TEXT, created REAL);
CREATE TABLE IF NOT EXISTS schedules(
  id TEXT PRIMARY KEY, prompt TEXT, interval_seconds INTEGER, next_run REAL, enabled INTEGER DEFAULT 1,
  last_session_id TEXT, created REAL, model_id TEXT);
CREATE TABLE IF NOT EXISTS personal_settings(
  key TEXT PRIMARY KEY, value BLOB NOT NULL);
CREATE TABLE IF NOT EXISTS personal_skills(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, instructions TEXT NOT NULL, enabled INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS referral_invites(
  token TEXT PRIMARY KEY, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS referral_ledger(
  token TEXT PRIMARY KEY, credits INTEGER NOT NULL, created REAL NOT NULL);
CREATE TABLE IF NOT EXISTS worker_nodes(
  id TEXT PRIMARY KEY, kind TEXT, endpoint TEXT, token_enc BLOB, max_concurrency INTEGER,
  tags TEXT, enabled INTEGER, options TEXT, insecure INTEGER, created REAL, updated REAL);
CREATE TABLE IF NOT EXISTS worker_jobs(
  id TEXT PRIMARY KEY, session_id TEXT, subagent_id TEXT, task TEXT, mode TEXT, worker_id TEXT,
  kind TEXT, status TEXT, result TEXT, error TEXT, attempts TEXT, created REAL, updated REAL);
"""


class DB:
    def __init__(self, path: str):
        self.path = path
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA busy_timeout=5000")
        self._conn.executescript(SCHEMA)
        if not any(row["name"] == "model_id" for row in self._conn.execute("PRAGMA table_info(schedules)")):
            self._conn.execute("ALTER TABLE schedules ADD COLUMN model_id TEXT")
        self.fts = True
        try:
            self._conn.execute("CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(content, id UNINDEXED)")
        except sqlite3.OperationalError:
            self.fts = False

    # sync primitives -------------------------------------------------------------------------
    def x(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            cur = self._conn.execute(sql, args)
            return cur.fetchall()

    async def ax(self, sql: str, args: tuple = ()) -> list[sqlite3.Row]:
        return await asyncio.to_thread(self.x, sql, args)

    # sessions --------------------------------------------------------------------------------
    def create_session(self, title: str = "New task", model_id: Optional[str] = None, sid: Optional[str] = None) -> str:
        sid = sid or uuid.uuid4().hex[:16]
        now = time.time()
        self.x("INSERT OR IGNORE INTO sessions(id,title,status,model_id,created,updated) VALUES(?,?,?,?,?,?)",
               (sid, title, "pending", model_id, now, now))
        return sid

    def get_session(self, sid: str) -> Optional[dict]:
        r = self.x("SELECT * FROM sessions WHERE id=?", (sid,))
        return dict(r[0]) if r else None

    def update_session(self, sid: str, **kw: Any) -> None:
        if not kw:
            return
        kw["updated"] = time.time()
        cols = ",".join(f"{k}=?" for k in kw)
        self.x(f"UPDATE sessions SET {cols} WHERE id=?", (*kw.values(), sid))

    def list_sessions(self, limit: int = 100) -> list[dict]:
        return [dict(r) for r in self.x("SELECT * FROM sessions ORDER BY updated DESC LIMIT ?", (limit,))]

    # share links -------------------------------------------------------------------------------
    def set_share_token(self, sid: str, token: str) -> None:
        self.update_session(sid, share_token=token, shared=1)

    def clear_share_token(self, sid: str) -> None:
        self.update_session(sid, share_token=None, shared=0)

    def session_by_share_token(self, token: str) -> Optional[dict]:
        if not token or len(token) > 200:
            return None
        r = self.x("SELECT * FROM sessions WHERE share_token=? AND shared=1", (token,))
        return dict(r[0]) if r else None

    def delete_session(self, sid: str) -> None:
        for t in ("events", "files"):
            self.x(f"DELETE FROM {t} WHERE session_id=?", (sid,))
        self.x("DELETE FROM sessions WHERE id=?", (sid,))

    # events ----------------------------------------------------------------------------------
    def append_event(self, sid: str, seq: int, event_id: str, etype: str, data: dict, ts: float) -> None:
        self.x("INSERT INTO events(session_id,seq,event_id,type,data,ts) VALUES(?,?,?,?,?,?)",
               (sid, seq, event_id, etype, json.dumps(data, ensure_ascii=False), ts))

    def max_seq(self, sid: str) -> int:
        r = self.x("SELECT MAX(seq) m FROM events WHERE session_id=?", (sid,))
        return r[0]["m"] if r and r[0]["m"] is not None else 0

    def events_after(self, sid: str, seq: int) -> list[dict]:
        rows = self.x("SELECT type,data FROM events WHERE session_id=? AND seq>? ORDER BY seq", (sid, seq))
        return [{"event": r["type"], "data": json.loads(r["data"])} for r in rows]

    # files -----------------------------------------------------------------------------------
    def add_file(self, session_id: str, name: str, mime: str, path: str, size: int) -> str:
        fid = uuid.uuid4().hex
        self.x("INSERT INTO files VALUES(?,?,?,?,?,?,?)", (fid, session_id, name, mime, path, size, time.time()))
        return fid

    def get_file(self, fid: str) -> Optional[dict]:
        r = self.x("SELECT * FROM files WHERE id=?", (fid,))
        return dict(r[0]) if r else None

    def list_files(self, sid: str) -> list[dict]:
        return [dict(r) for r in self.x("SELECT id,name,mime,size,created FROM files WHERE session_id=? ORDER BY created", (sid,))]

    # memory ----------------------------------------------------------------------------------
    def add_memory(self, kind: str, content: str, session_id: str = "") -> str:
        mid = uuid.uuid4().hex[:12]
        self.x("INSERT INTO memories VALUES(?,?,?,?,?)", (mid, kind, content, session_id, time.time()))
        if self.fts:
            self.x("INSERT INTO memories_fts(content,id) VALUES(?,?)", (content, mid))
        return mid

    def search_memory(self, query: str, limit: int = 5) -> list[dict]:
        words = [w for w in "".join(c if c.isalnum() else " " for c in query).split() if len(w) > 2][:12]
        if not words:
            return [dict(r) for r in self.x("SELECT * FROM memories WHERE kind='preference' ORDER BY created DESC LIMIT ?", (limit,))]
        if self.fts:
            q = " OR ".join(f'"{w}"' for w in words)
            try:
                rows = self.x("SELECT m.* FROM memories_fts f JOIN memories m ON m.id=f.id WHERE memories_fts MATCH ? "
                              "ORDER BY rank LIMIT ?", (q, limit))
                return [dict(r) for r in rows]
            except sqlite3.OperationalError:
                pass
        like = " OR ".join("content LIKE ?" for _ in words)
        rows = self.x(f"SELECT * FROM memories WHERE {like} ORDER BY created DESC LIMIT ?", (*[f"%{w}%" for w in words], limit))
        return [dict(r) for r in rows]

    def list_memories(self) -> list[dict]:
        return [dict(r) for r in self.x("SELECT * FROM memories ORDER BY created DESC LIMIT 500")]

    def delete_memory(self, mid: str) -> None:
        self.x("DELETE FROM memories WHERE id=?", (mid,))
        if self.fts:
            self.x("DELETE FROM memories_fts WHERE id=?", (mid,))


_db: Optional[DB] = None


def get_db() -> DB:
    global _db
    if _db is None:
        from .config import settings
        _db = DB(settings.db_path)
    return _db


def set_db(db: Optional[DB]) -> None:
    global _db
    _db = db
