"""Deliverables: the files a task made in its computer, attached to the final answer.

Manus ends a task with the files it produced as cards under its last message (open in the computer
panel, download, "View all files in this task"). Here a marker file is touched once the computer is
ready; at the end every regular file newer than it (outside upload/, hidden folders and caches) is
copied out of the sandbox into the task's files, files the agent wrote with file_write first.
"""
from __future__ import annotations

import base64
import mimetypes
import posixpath

from .tools import save_generated

MARKER = ".mc_task_start"
MAX_FILES = 8
MAX_BYTES = 5_000_000
_SKIP_DIRS = ("upload/", "node_modules/", "__pycache__/", ".git/", "venv/", ".venv/", ".cache/", "dist/assets/")
_SKIP_EXT = {".pyc", ".log", ".lock", ".tmp", ".swp", ".o", ".so"}
_EXTRA_TYPES = {".md": "text/markdown", ".csv": "text/csv", ".json": "application/json", ".py": "text/x-python",
                ".ts": "text/plain", ".vue": "text/plain", ".jsx": "text/plain", ".tsx": "text/plain",
                ".yaml": "text/yaml", ".yml": "text/yaml", ".toml": "text/plain", ".sh": "text/plain"}


async def mark_start(sbx) -> None:
    try:
        await sbx.shell(f": > {MARKER}", timeout=10)
    except Exception:
        pass


def _norm(path: str) -> str:
    p = posixpath.normpath(str(path or "").strip())
    return p[2:] if p.startswith("./") else p


def _wanted(path: str) -> bool:
    p = _norm(path)
    if not p or p.startswith("/") or p.startswith("..") or p == MARKER:
        return False
    if any(part.startswith(".") for part in p.split("/")):
        return False
    if any(p.startswith(d) or f"/{d}" in f"/{p}" for d in _SKIP_DIRS):
        return False
    return posixpath.splitext(p)[1].lower() not in _SKIP_EXT


async def changed_files(sbx) -> list[str]:
    try:
        res = await sbx.shell(f"[ -f {MARKER} ] && find . -type f -newer {MARKER} -size -{MAX_BYTES // 1000}k "
                              "-printf '%T@ %P\\n' 2>/dev/null | sort -rn | head -60", timeout=20)
    except Exception:
        return []
    out = []
    for line in (res.get("output") or "").splitlines():
        _, _, path = line.strip().partition(" ")
        if path and _wanted(path):
            out.append(_norm(path))
    return out


async def collect(sbx, sid: str, written: list[str]) -> list[dict]:
    """Copy the task's new files out of its computer; returns chat attachment cards (may be empty)."""
    changed = await changed_files(sbx)
    order, seen = [], set()
    for p in [*reversed([_norm(w) for w in written]), *changed]:
        if p not in seen and _wanted(p) and (p in changed or p in {_norm(w) for w in written}):
            seen.add(p)
            order.append(p)
    cards = []
    for path in order[:MAX_FILES]:
        try:
            raw = base64.b64decode(await sbx.read_b64(path, MAX_BYTES))
        except Exception:
            continue
        if not raw:
            continue
        ext = posixpath.splitext(path)[1].lower()
        mime = _EXTRA_TYPES.get(ext) or mimetypes.guess_type(path)[0] or "application/octet-stream"
        name = path.replace("/", "_") if "/" in path else path
        saved = save_generated(sid, name, raw, mime)
        cards.append({"filename": posixpath.basename(path), "title": posixpath.basename(path), "path": path,
                      "asset": saved["url"], "bytes": saved["bytes"], "content_type": mime,
                      "type": "image" if mime.startswith("image/") else "file", "file_id": saved["file_id"]})
    return cards
