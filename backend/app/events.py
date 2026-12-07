"""Event log + live fan-out.

Wire shape follows ai-manus protocol v2 (MIT): server frames
  {"type":"event","session_id":..,"event":<name>,"data":{...,"event_id":"<ms>-<seq>","timestamp":<unix s>}}
`seq` is monotonic per session; event_id "<ms>-<seq>" lets clients resume with last_event_id.
Every event except EPHEMERAL ones is persisted (append-only) and replayed on join.
"""
from __future__ import annotations
import asyncio
import time
from typing import Any, Optional

from .db import get_db

EVENT_TYPES = {
    # ai-manus compatible
    "title", "message", "plan", "step", "tool", "wait", "done", "error", "status_update",
    "terminal_update", "file_update",
    # extensions
    "thinking",        # per-step one-line status text ("Checking installed packages")
    "agent_activity",
    "intent",          # intent expansion result
    "subagent",        # parallel worker lifecycle
    "sandbox",         # sandbox lifecycle (+ vnc_url)
    "browser_frame",   # screenshot stream while browser tools run (ephemeral)
    "model_selected",
    "model_choices",   # a key was registered: {model_id, provider, key_last4, models, recommended, tiers, default_model}
    "key_request",     # the chat asked to register a key: {provider|null, url|null, max, pool?}; the UI shows a key form
    "model_tiers",     # placement saved for a key: {model_id, provider, key_last4, tiers:{fast,balanced,deep}}
    "artifact",       # slides/doc the agent made: {tool_call_id, kind, title, url, slides, preview}
    "image_generated",  # generate_image result: {tool_call_id, url, width, height, kind, title, prompt}
    "preview",         # preview_port result: {port, mode: route|proxy, url, proxy_url?, route_error?}
    "worker",          # distributed worker dispatch: {status, worker_id, kind, job_id, ...}
    "needs_user_action",  # the agent stopped for a decision only the user can make: {kind: payment|destructive|credentials|verification, text, step_id}
}
EPHEMERAL = {"browser_frame"}
AGENT_STATUS = {"pending", "running", "waiting", "completed", "error"}


def parse_event_id(eid: Optional[str]) -> int:
    """'1764900000000-12' -> 12. Anything unparsable -> 0 (full replay)."""
    if not eid:
        return 0
    try:
        return int(str(eid).rsplit("-", 1)[1].split(".")[0])
    except (IndexError, ValueError):
        return 0


class SessionStream:
    def __init__(self, session_id: str):
        self.session_id = session_id
        self.seq = get_db().max_seq(session_id)
        self._subs: set[asyncio.Queue] = set()
        self._lock = asyncio.Lock()

    async def emit(self, event: str, data: Optional[dict] = None) -> dict:
        assert event in EVENT_TYPES, event
        data = dict(data or {})
        async with self._lock:
            now = time.time()
            if event in EPHEMERAL:
                data["event_id"] = f"{int(now * 1000)}-{self.seq}.e"
            else:
                self.seq += 1
                data["event_id"] = f"{int(now * 1000)}-{self.seq}"
            data["timestamp"] = int(now)
            data.setdefault("ts_ms", int(now * 1000))
            if event not in EPHEMERAL:
                await asyncio.to_thread(get_db().append_event, self.session_id, self.seq, data["event_id"], event, data, now)
            frame = {"event": event, "data": data}
            for q in list(self._subs):
                try:
                    q.put_nowait(frame)
                except asyncio.QueueFull:
                    pass
        return frame

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=5000)
        self._subs.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self._subs.discard(q)


class StreamRegistry:
    def __init__(self) -> None:
        self._streams: dict[str, SessionStream] = {}

    def get(self, sid: str) -> SessionStream:
        if sid not in self._streams:
            self._streams[sid] = SessionStream(sid)
        return self._streams[sid]

    def drop(self, sid: str) -> None:
        self._streams.pop(sid, None)


streams = StreamRegistry()


def envelope(session_id: str, frame: dict[str, Any]) -> dict:
    return {"type": "event", "session_id": session_id, "event": frame["event"], "data": frame["data"]}
