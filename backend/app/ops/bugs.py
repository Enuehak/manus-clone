from __future__ import annotations

import asyncio
from collections import deque
import hashlib
from pathlib import Path
import sqlite3
import time
import traceback
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, WebSocketDisconnect
from pydantic import BaseModel, ValidationError
from starlette.requests import ClientDisconnect

from ..db import get_db
from ..workers.security import redact

router = APIRouter(prefix="/api/v1")
APP = Path(__file__).resolve().parents[1]
TOOL_ERRORS = {"tool_error", "exit_nonzero", "unknown_tool", "search_exhausted", "missing_selector"}
JS_TYPES = Literal["Error", "TypeError", "RangeError", "ReferenceError", "SyntaxError", "unhandledrejection", "resource"]
MAX_REPORT_BYTES = 1024
UNTRUSTED_REPORTS_PER_MINUTE = 60
MAX_REPRODUCTION_MISSES = 3
_untrusted_reports = deque()


def record(source: str, kind: str, location: str = "", *, impact: bool = False, increment: bool = True,
           trusted: bool = True) -> None:
    safe = redact({"source": source, "kind": kind, "location": location})
    key = "\0".join(safe.values())
    if source == "frontend":
        key += "\0authenticated" if trusted else "\0untrusted"
    fingerprint = hashlib.sha256(key.encode()).hexdigest()[:24]
    try:
        get_db().x("INSERT INTO bug_records(fingerprint,source,kind,location,impact,updated,trusted) "
                   "VALUES(:fingerprint,:source,:kind,:location,:impact,:updated,:trusted) "
                   "ON CONFLICT(fingerprint) DO UPDATE SET occurrences=occurrences+:increment,"
                   "impact=max(impact,excluded.impact),updated=excluded.updated,"
                   "status=CASE WHEN status='unreproducible' AND trusted=1 AND :increment "
                   "AND reproduction_misses<:limit THEN 'new' ELSE status END",
                   {**safe, "fingerprint": fingerprint, "impact": int(impact), "updated": time.time(),
                    "trusted": int(trusted), "increment": int(increment), "limit": MAX_REPRODUCTION_MISSES})
    except sqlite3.Error:
        pass


def exception(source: str, error: BaseException) -> None:
    if isinstance(error, (ClientDisconnect, WebSocketDisconnect, asyncio.CancelledError)):
        return
    locations = []
    for frame in reversed(traceback.extract_tb(error.__traceback__)):
        try:
            path = Path(frame.filename).resolve().relative_to(APP)
        except ValueError:
            continue
        locations.append(f"backend/app/{path.as_posix()}:{frame.name}:{frame.lineno}")
        if len(locations) == 3:
            break
    record(source, type(error).__name__ if type(error).__module__ == "builtins" else "Exception",
           " | ".join(locations), impact=True)


class FrontendError(BaseModel):
    kind: JS_TYPES
    line: int = 0
    column: int = 0
    asset: bool = False


@router.post("/frontend-errors", status_code=202)
async def frontend_error(request: Request):
    trusted = getattr(request.state, "frontend_report_trusted", False)
    if not trusted:
        now = time.monotonic()
        while _untrusted_reports and _untrusted_reports[0] <= now - 60:
            _untrusted_reports.popleft()
        if len(_untrusted_reports) >= UNTRUSTED_REPORTS_PER_MINUTE:
            raise HTTPException(429, "Too many frontend reports")
        _untrusted_reports.append(now)
    payload = bytearray()
    async for chunk in request.stream():
        if len(payload) + len(chunk) > MAX_REPORT_BYTES:
            raise HTTPException(413, "Frontend report too large")
        payload.extend(chunk)
    try:
        body = FrontendError.model_validate_json(payload)
    except ValidationError:
        raise HTTPException(422, "Invalid frontend report") from None
    # Only structural metadata; never accept messages, URLs, stacks or user text.
    location = f"frontend bundled asset:{body.line}:{body.column}" if body.asset and (
        0 < body.line < 100000 and 0 < body.column < 1000000) else "frontend"
    record("frontend", body.kind, location, trusted=trusted)


@router.get("/settings/bugs")
def list_bugs():
    return {"bugs": [dict(row) for row in get_db().x(
        "SELECT * FROM bug_records ORDER BY impact DESC,occurrences DESC,updated DESC LIMIT 100")]}
