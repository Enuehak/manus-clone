from __future__ import annotations

import sqlite3
import time

from fastapi import APIRouter

from ..agent.tools import GROUP_TOOLS, TOOL_GROUPS, TOOLS
from ..db import get_db
from ..personal import Enabled, read_setting, write_setting
from ..workers.security import redact

router = APIRouter(prefix="/api/v1/settings/lessons")
CAP = 200
TTL = 30 * 86400
STRATEGIES = {
    "failed": "Check prerequisites and tool arguments before trying an alternative; report unresolved work honestly.",
    "replan_failed": "Build replacement steps around observed results and avoid repeating failed calls unchanged.",
    "recovered_by_replan": "Keep completed work and plan alternative steps around the failed action.",
    "recovered_same_tool": "Correct the failed call and verify its result before claiming completion.",
    "recovered_alternate_tool": "Try another tool suited to the task and verify its result before claiming completion.",
}
ERROR_KINDS = {"tool_error", "exit_nonzero", "unknown_tool", "search_exhausted", "missing_selector",
               "model_format", "verification", "step_failed", "turn_limit", "runtime_exception"}


def task_kind(text: str) -> str:
    folded = text.casefold()
    return next((group for group, words in TOOL_GROUPS.items() if any(w in folded for w in words)), "general")


def enabled() -> bool:
    return bool(read_setting("lessons_enabled", 1))


def record(kind: str, tool: str, error: str, strategy: str) -> None:
    try:
        if not enabled():
            return
        data = redact({"task_kind": kind if kind in GROUP_TOOLS else "general",
                       "tool": tool if tool in TOOLS else "none",
                       "error_kind": error if error in ERROR_KINDS else "step_failed",
                       "strategy": strategy, "lesson": STRATEGIES[strategy]})
        now = time.time()
        db = get_db()
        db.x("DELETE FROM lessons WHERE expires<=?", (now,))
        db.x("INSERT INTO lessons(task_kind,tool,error_kind,strategy,lesson,updated,expires) "
             "VALUES(:task_kind,:tool,:error_kind,:strategy,:lesson,:updated,:expires) "
             "ON CONFLICT(task_kind,tool,error_kind,strategy) DO UPDATE SET "
             "occurrences=occurrences+1,updated=excluded.updated,expires=excluded.expires",
             {**data, "updated": now, "expires": now + TTL})
        db.x("DELETE FROM lessons WHERE id IN (SELECT id FROM lessons ORDER BY updated DESC,id DESC LIMIT -1 OFFSET ?)", (CAP,))
    except sqlite3.Error:
        pass


def planning_note(kind: str) -> str:
    try:
        if not enabled():
            return ""
        rows = get_db().x("SELECT tool,error_kind,lesson FROM lessons WHERE task_kind=? AND expires>? "
                          "ORDER BY occurrences DESC,updated DESC LIMIT 3", (kind, time.time()))
    except sqlite3.Error:
        return ""
    return "\n".join(f"- {r['tool']} ({r['error_kind']}): {r['lesson']}" for r in rows)


@router.get("")
def list_lessons():
    return {"enabled": enabled(), "lessons": [dict(r) for r in get_db().x(
        "SELECT * FROM lessons WHERE expires>? ORDER BY updated DESC,id DESC", (time.time(),))]}


@router.patch("")
def set_enabled(body: Enabled):
    write_setting("lessons_enabled", int(body.enabled))
    return {"enabled": body.enabled}


@router.delete("/{lesson_id}")
def delete_lesson(lesson_id: int):
    return {"deleted": bool(get_db().x("DELETE FROM lessons WHERE id=? RETURNING id", (lesson_id,)))}
