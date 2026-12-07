"""Files the user attaches in the composer (home, task and phone composers).

POST /api/v1/uploads?name=<file name>[&session_id=<sid>]  body = the raw file, Content-Type = its type.
The file is kept under DATA_DIR/files/uploads/<id>/ as a `files` row of kind 'upload' and served by the
existing GET /api/v1/files/{id}. A chat frame then names it in `attachments: [{id}]`; the backend binds
the row to that session, copies the file into the task's computer at upload/<name> before the agent
starts (or, mid-task, before the steering note reaches it), and tells the agent where it is.
"""
from __future__ import annotations

import mimetypes
import os
import re
import time
import uuid
from pathlib import PurePosixPath

from fastapi import APIRouter, HTTPException, Request

from .config import settings
from .db import get_db

router = APIRouter(prefix="/api/v1/uploads")
MAX_BYTES = 50_000_000            # one attachment
MAX_FILES = 10                    # per message
SANDBOX_DIR = "upload"            # where the agent finds them, relative to its working folder
TEXT_PREVIEW = 1500               # characters of a small text file quoted to the agent
_TEXTY = re.compile(r"^(text/|application/(json|xml|x-yaml|yaml|csv|javascript|x-python|sql|toml))")


def safe_name(name: str) -> str:
    base = PurePosixPath(str(name or "").replace("\\", "/")).name.strip()
    base = re.sub(r"[\x00-\x1f\x7f/]", "", base)[:180].strip(" .")
    return base or "file"


def describe(row: dict) -> dict:
    """The attachment as the chat shows it (same shape as the agent's own file cards)."""
    mime = row.get("mime") or "application/octet-stream"
    return {"id": row["id"], "filename": row["name"], "bytes": row["size"], "content_type": mime,
            "type": "image" if mime.startswith("image/") else "file",
            "asset": f"/api/v1/files/{row['id']}", "path": f"{SANDBOX_DIR}/{row['name']}"}


@router.post("", status_code=201)
async def upload(request: Request, name: str, session_id: str | None = None):
    fname = safe_name(name)
    declared = int(request.headers.get("content-length") or 0)
    if declared > MAX_BYTES:
        raise HTTPException(413, f"file is larger than {MAX_BYTES // 1_000_000} MB")
    fid = uuid.uuid4().hex
    folder = os.path.join(settings.files_dir, "uploads", fid)
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, fname)
    size = 0
    with open(path, "wb") as out:
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BYTES:
                out.close()
                os.remove(path)
                raise HTTPException(413, f"file is larger than {MAX_BYTES // 1_000_000} MB")
            out.write(chunk)
    mime = (request.headers.get("content-type") or "").split(";")[0].strip()
    if not mime or mime == "application/octet-stream":
        mime = mimetypes.guess_type(fname)[0] or "application/octet-stream"
    db = get_db()
    sid = session_id if session_id and db.get_session(session_id) else ""
    db.x("INSERT INTO files(id,session_id,name,mime,path,size,created,kind) VALUES(?,?,?,?,?,?,?,'upload')",
         (fid, sid, fname, mime, path, size, time.time()))
    return describe({"id": fid, "name": fname, "mime": mime, "size": size})


def resolve(sid: str, items) -> list[dict]:
    """The uploads a chat frame names, bound to this session. Unknown ids, other sessions' files and
    anything that is not an upload are ignored."""
    db = get_db()
    out, seen = [], set()
    for it in (items or [])[:MAX_FILES]:
        fid = it.get("id") if isinstance(it, dict) else it
        if not isinstance(fid, str) or fid in seen:
            continue
        rows = db.x("SELECT * FROM files WHERE id=? AND kind='upload'", (fid,))
        if not rows:
            continue
        row = dict(rows[0])
        if row["session_id"] not in ("", sid):
            continue
        if row["session_id"] == "":
            db.x("UPDATE files SET session_id=? WHERE id=?", (sid, fid))
        seen.add(fid)
        out.append(row)
    names: dict[str, int] = {}
    for row in out:  # two uploads with one name keep both: report.pdf, report (2).pdf
        n = names.get(row["name"], 0) + 1
        names[row["name"]] = n
        if n > 1:
            stem, ext = os.path.splitext(row["name"])
            row["name"] = f"{stem} ({n}){ext}"
    return out


async def stage(sbx, rows: list[dict]) -> None:
    """Copy the attachments into the task's computer (local folder or the sandbox pod)."""
    from .manus_v2.messages import stage_file
    for row in rows:
        with open(row["path"], "rb") as stream:
            await stage_file(sbx, f"{SANDBOX_DIR}/{row['name']}", stream)


def agent_note(rows: list[dict]) -> str:
    """What the agent is told about the attachments: where they are, and the start of small text files."""
    if not rows:
        return ""
    lines = ["The user attached these files. They are already in your working folder:"]
    for row in rows:
        kb = max(1, round(row["size"] / 1024))
        lines.append(f"- {SANDBOX_DIR}/{row['name']} ({row['mime']}, {kb} KB)")
    lines.append("Read them with file_read or shell_exec (e.g. python for PDFs, spreadsheets or images) "
                 "before answering, and base your work on their content.")
    for row in rows:
        if _TEXTY.match(row["mime"] or "") and row["size"] <= 200_000:
            try:
                with open(row["path"], encoding="utf-8", errors="replace") as f:
                    head = f.read(TEXT_PREVIEW)
            except OSError:
                continue
            lines.append(f"\nStart of {SANDBOX_DIR}/{row['name']}:\n```\n{head}\n```")
    return "\n".join(lines)
