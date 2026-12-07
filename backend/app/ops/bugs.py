from __future__ import annotations

import hashlib
from pathlib import Path
import sqlite3
import time
import traceback
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from ..db import get_db
from ..workers.security import redact

router = APIRouter(prefix="/api/v1")
APP = Path(__file__).resolve().parents[1]
TOOL_ERRORS = {"tool_error", "exit_nonzero", "unknown_tool", "search_exhausted", "missing_selector"}
JS_TYPES = Literal["Error", "TypeError", "RangeError", "ReferenceError", "SyntaxError", "unhandledrejection", "resource"]


def record(source: str, kind: str, location: str = "", *, impact: bool = False, increment: bool = True) -> None:
    safe = redact({"source": source, "kind": kind, "location": location})
    fingerprint = hashlib.sha256("\0".join(safe.values()).encode()).hexdigest()[:24]
    try:
        get_db().x("INSERT INTO bug_records(fingerprint,source,kind,location,impact,updated) VALUES(?,?,?,?,?,?) "
                   "ON CONFLICT(fingerprint) DO UPDATE SET occurrences=occurrences+?,"
                   "impact=max(impact,excluded.impact),updated=excluded.updated",
                   (fingerprint, *safe.values(), int(impact), time.time(), int(increment)))
    except sqlite3.Error:
        pass


def exception(source: str, error: Exception) -> None:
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
def frontend_error(body: FrontendError):
    # Only structural metadata; never accept messages, URLs, stacks or user text.
    location = f"frontend bundled asset:{body.line}:{body.column}" if body.asset and (
        0 < body.line < 100000 and 0 < body.column < 1000000) else "frontend"
    record("frontend", body.kind, location)


@router.get("/settings/bugs")
def list_bugs():
    return {"bugs": [dict(row) for row in get_db().x(
        "SELECT * FROM bug_records ORDER BY impact DESC,occurrences DESC,updated DESC LIMIT 100")]}
