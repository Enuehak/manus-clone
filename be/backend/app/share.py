"""Public, read-only share links for a task.

A share link is a capability: whoever holds the token can read the whole recorded task, so the
payload is built from the persisted event log only (never live state, never other sessions) and
every string is scrubbed of credentials first (`workers.security.redact`: values under token /
api_key / password style keys, and credential-shaped strings such as `sk-...` anywhere in text).

File URLs inside the events (`/api/v1/files/<id>`) point at an authenticated route, so they are
rewritten to `/api/v1/share/<token>/files/<id>`, which serves ONLY files belonging to the shared
session. Revoking (DELETE share) clears the token, and every old link stops resolving.
"""
from __future__ import annotations

import secrets
import time

from .db import get_db
from .workers.security import redact

TOKEN_BYTES = 18          # 24 url-safe characters: unguessable, still short enough to paste
MAX_TOKEN_LEN = 200


def new_token() -> str:
    return secrets.token_urlsafe(TOKEN_BYTES)


def share_path(token: str) -> str:
    return f"/#/share/{token}"


def _rewrite(value, token: str):
    if isinstance(value, dict):
        return {k: _rewrite(v, token) for k, v in value.items()}
    if isinstance(value, list):
        return [_rewrite(v, token) for v in value]
    if isinstance(value, str) and value.startswith("/api/v1/files/"):
        fid = value[len("/api/v1/files/"):].split("?", 1)[0].split("/", 1)[0]
        return f"/api/v1/share/{token}/files/{fid}"
    return value


def payload(session: dict, token: str) -> dict:
    """Everything a read-only viewer needs: the task, its events (masked) and its files."""
    sid = session["id"]
    events = get_db().events_after(sid, 0)
    safe = [_rewrite(redact(e), token) for e in events]
    files = [{"id": f["id"], "name": f["name"], "mime": f["mime"], "size": f["size"],
              "url": f"/api/v1/share/{token}/files/{f['id']}"} for f in get_db().list_files(sid)]
    return {"shared": True, "token": token, "created": int(time.time()),
            "session": {"id": sid, "title": session.get("title"), "status": session.get("status"),
                        "created": session.get("created"), "updated": session.get("updated")},
            "events": safe, "files": files, "count": len(safe)}
