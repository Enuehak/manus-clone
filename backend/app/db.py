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
CREATE TABLE IF NOT EXISTS projects(
  id TEXT PRIMARY KEY, name TEXT NOT NULL, created REAL NOT NULL);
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
CREATE TABLE IF NOT EXISTS lessons(
  id INTEGER PRIMARY KEY, task_kind TEXT, tool TEXT, error_kind TEXT, strategy TEXT, lesson TEXT,
  occurrences INTEGER NOT NULL DEFAULT 1, updated REAL NOT NULL, expires REAL NOT NULL,
  UNIQUE(task_kind, tool, error_kind, strategy));
CREATE TABLE IF NOT EXISTS bug_records(
  fingerprint TEXT PRIMARY KEY, source TEXT NOT NULL, kind TEXT NOT NULL, location TEXT NOT NULL,
  impact INTEGER NOT NULL, occurrences INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'new',
  updated REAL NOT NULL, pr_url TEXT, trusted INTEGER NOT NULL DEFAULT 1,
  pr_checked REAL NOT NULL DEFAULT 0, closed_fix_prs INTEGER NOT NULL DEFAULT 0,
  reproduction_misses INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS improvement_attempts(
  id TEXT PRIMARY KEY, started REAL NOT NULL, finished REAL, status TEXT NOT NULL,
  target TEXT, before_score TEXT, after_score TEXT, proposal TEXT);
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
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        # api_keys.tiers: JSON {fast, balanced, deep} -> model id (models/tiers.py); added to older files in place
        if "tiers" not in {r["name"] for r in self._conn.execute("PRAGMA table_info(api_keys)")}:
            self._conn.execute("ALTER TABLE api_keys ADD COLUMN tiers TEXT")
        # key pool (models/pool.py): per-key health and rotation order
        have = {r["name"] for r in self._conn.execute("PRAGMA table_info(api_keys)")}
        for name, ddl in (("state", "TEXT"), ("cooldown_until", "REAL"), ("last_error", "TEXT"),
                          ("uses", "INTEGER NOT NULL DEFAULT 0"), ("rr", "INTEGER NOT NULL DEFAULT 0")):
            if name not in have:
                self._conn.execute(f"ALTER TABLE api_keys ADD COLUMN {name} {ddl}")
        self._conn.execute("BEGIN IMMEDIATE")
        try:
            for table, columns in {
                "sessions": {
                    "project_id": "TEXT REFERENCES projects(id) ON DELETE SET NULL",
                    "pinned": "INTEGER NOT NULL DEFAULT 0",
                    "favorite": "INTEGER NOT NULL DEFAULT 0",
                    "manual_title": "INTEGER NOT NULL DEFAULT 0",
                    "deleted": "INTEGER NOT NULL DEFAULT 0",
                },
                "files": {"kind": "TEXT NOT NULL DEFAULT 'artifact'", "favorite": "INTEGER NOT NULL DEFAULT 0"},
                "bug_records": {"trusted": "INTEGER NOT NULL DEFAULT 1", "pr_checked": "REAL NOT NULL DEFAULT 0",
                                "closed_fix_prs": "INTEGER NOT NULL DEFAULT 0",
                                "reproduction_misses": "INTEGER NOT NULL DEFAULT 0"},
            }.items():
                existing = {r["name"] for r in self._conn.execute(f"PRAGMA table_info({table})")}
                for name, ddl in columns.items():
                    if name not in existing:
                        self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {ddl}")
                        if name == "trusted":
                            self._conn.execute("UPDATE bug_records SET trusted=0 WHERE source='frontend'")
                        if name == "kind":
                            self._conn.execute(
                                "UPDATE files SET kind='screenshot' WHERE mime='image/jpeg' AND name GLOB 'shot_??????????.jpg'"
                            )
            self._conn.execute("COMMIT")
        except Exception:
            self._conn.execute("ROLLBACK")
            raise
        self._conn.create_function("fold", 1, lambda s: str(s or "").casefold(), deterministic=True)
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
    def create_session(self, title: str = "New task", model_id: Optional[str] = None, sid: Optional[str] = None,
                       project_id: Optional[str] = None) -> str:
        sid = sid or uuid.uuid4().hex[:16]
        now = time.time()
        self.x("INSERT OR IGNORE INTO sessions(id,title,status,model_id,created,updated,project_id) VALUES(?,?,?,?,?,?,?)",
               (sid, title, "pending", model_id, now, now, project_id))
        return sid

    def get_session(self, sid: str) -> Optional[dict]:
        r = self.x("SELECT * FROM sessions WHERE id=? AND deleted=0", (sid,))
        return dict(r[0]) if r else None

    def update_session(self, sid: str, **kw: Any) -> None:
        if not kw:
            return
        kw["updated"] = time.time()
        cols = ",".join(f"{k}=?" for k in kw)
        self.x(f"UPDATE sessions SET {cols} WHERE id=? AND deleted=0", (*kw.values(), sid))

    def set_automatic_title(self, sid: str, title: str) -> bool:
        return bool(self.x("UPDATE sessions SET title=?,updated=? WHERE id=? AND deleted=0 AND manual_title=0 RETURNING id",
                           (title, time.time(), sid)))

    def list_sessions(self, limit: int = -1) -> list[dict]:
        return [dict(r) for r in self.x("SELECT * FROM sessions WHERE deleted=0 ORDER BY pinned DESC,updated DESC LIMIT ?", (limit,))]

    def search_sessions(self, query: str) -> list[dict]:
        return [dict(r) for r in self.x("""
            WITH matches AS (
              SELECT e.session_id, MAX(e.seq) AS seq
              FROM events e JOIN sessions s ON s.id=e.session_id
              WHERE s.deleted=0 AND e.type='message'
                AND instr(fold(json_extract(e.data,'$.content')),?)>0
              GROUP BY e.session_id
            )
            SELECT s.id,s.title,s.updated,json_extract(e.data,'$.content') AS snippet
            FROM sessions s LEFT JOIN matches m ON m.session_id=s.id
              LEFT JOIN events e ON e.session_id=m.session_id AND e.seq=m.seq
            WHERE s.deleted=0 AND (m.seq IS NOT NULL OR instr(fold(s.title),?)>0)
            ORDER BY s.updated DESC LIMIT 100
        """, (query.casefold(), query.casefold()))]

    def list_projects(self) -> list[dict]:
        return [dict(r) for r in self.x("SELECT * FROM projects ORDER BY created DESC")]

    def create_project(self, name: str) -> dict:
        return dict(self.x("INSERT INTO projects VALUES(?,?,?) RETURNING *", (uuid.uuid4().hex, name, time.time()))[0])

    def rename_project(self, pid: str, name: str) -> Optional[dict]:
        rows = self.x("UPDATE projects SET name=? WHERE id=? RETURNING *", (name, pid))
        return dict(rows[0]) if rows else None

    def delete_project(self, pid: str) -> bool:
        return bool(self.x("DELETE FROM projects WHERE id=? RETURNING id", (pid,)))

    # share links -------------------------------------------------------------------------------
    def set_share_token(self, sid: str, token: str) -> None:
        self.update_session(sid, share_token=token, shared=1)

    def clear_share_token(self, sid: str) -> None:
        self.update_session(sid, share_token=None, shared=0)

    def session_by_share_token(self, token: str) -> Optional[dict]:
        if not token or len(token) > 200:
            return None
        r = self.x("SELECT * FROM sessions WHERE share_token=? AND shared=1 AND deleted=0", (token,))
        return dict(r[0]) if r else None

    def delete_session(self, sid: str) -> None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute("UPDATE sessions SET deleted=1,project_id=NULL,shared=0,share_token=NULL WHERE id=?", (sid,))
                self._conn.execute("DELETE FROM events WHERE session_id=?", (sid,))
                paths = {row["path"] for row in self._conn.execute(
                    "DELETE FROM files WHERE session_id=? RETURNING path", (sid,)
                )}
                if self.fts:
                    self._conn.execute(
                        "DELETE FROM memories_fts WHERE id IN (SELECT id FROM memories WHERE session_id=?)", (sid,)
                    )
                self._conn.execute("DELETE FROM memories WHERE session_id=?", (sid,))
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise
            for path in paths:
                if self._conn.execute("SELECT 1 FROM files WHERE path=? LIMIT 1", (path,)).fetchone():
                    continue
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass

    # events ----------------------------------------------------------------------------------
    def append_event(self, sid: str, seq: int, event_id: str, etype: str, data: dict, ts: float) -> None:
        self.x("""INSERT INTO events(session_id,seq,event_id,type,data,ts)
                  SELECT ?,?,?,?,?,? WHERE NOT EXISTS(SELECT 1 FROM sessions WHERE id=? AND deleted=1)""",
               (sid, seq, event_id, etype, json.dumps(data, ensure_ascii=False), ts, sid))

    def max_seq(self, sid: str) -> int:
        r = self.x("SELECT MAX(seq) m FROM events WHERE session_id=?", (sid,))
        return r[0]["m"] if r and r[0]["m"] is not None else 0

    def events_after(self, sid: str, seq: int) -> list[dict]:
        rows = self.x("SELECT type,data FROM events WHERE session_id=? AND seq>? ORDER BY seq", (sid, seq))
        return [{"event": r["type"], "data": json.loads(r["data"])} for r in rows]

    # files -----------------------------------------------------------------------------------
    def add_file(self, session_id: str, name: str, mime: str, path: str, size: int, kind: str = "artifact") -> str:
        fid = uuid.uuid4().hex
        self.x("""INSERT INTO files(id,session_id,name,mime,path,size,created,kind)
                  SELECT ?,?,?,?,?,?,?,? WHERE NOT EXISTS(SELECT 1 FROM sessions WHERE id=? AND deleted=1)""",
               (fid, session_id, name, mime, path, size, time.time(), kind, session_id))
        return fid

    def get_file(self, fid: str) -> Optional[dict]:
        r = self.x("SELECT * FROM files WHERE id=?", (fid,))
        return dict(r[0]) if r else None

    def list_files(self, sid: str) -> list[dict]:
        return [dict(r) for r in self.x("SELECT id,name,mime,size,created FROM files WHERE session_id=? ORDER BY created", (sid,))]

    def library_files(self) -> list[dict]:
        return [dict(r) for r in self.x("""
            SELECT f.id,f.session_id,f.name,f.mime,f.size,f.created,f.favorite,s.title AS session_title
            FROM files f JOIN sessions s ON s.id=f.session_id
            WHERE s.deleted=0 AND f.kind='artifact' ORDER BY f.created DESC
        """)]

    def favorite_file(self, fid: str, favorite: bool) -> bool:
        return bool(self.x("UPDATE files SET favorite=? WHERE id=? AND kind='artifact' RETURNING id", (favorite, fid)))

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
