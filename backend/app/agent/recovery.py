from __future__ import annotations

import asyncio
import json
import time
from contextlib import contextmanager


class BudgetExceeded(Exception):
    pass


class Budget:
    def __init__(self, seconds: float, tokens: int):
        self.deadline = time.monotonic() + seconds
        self.tokens = tokens
        self._paused_at = None
        self._timeouts: set[asyncio.Timeout] = set()

    @contextmanager
    def pause(self):
        self._paused_at = time.monotonic()
        for scope in self._timeouts:
            if not scope.expired():
                scope.reschedule(None)
        try:
            yield
        finally:
            self.deadline += time.monotonic() - self._paused_at
            self._paused_at = None
            remaining = self.deadline - time.monotonic()
            for scope in self._timeouts:
                if not scope.expired():
                    scope.reschedule(asyncio.get_running_loop().time() + remaining)

    async def run(self, call, *args):
        remaining = self.deadline - (self._paused_at if self._paused_at is not None else time.monotonic())
        if remaining <= 0:
            raise BudgetExceeded("time budget exhausted")
        try:
            async with asyncio.timeout(remaining if self._paused_at is None else None) as scope:
                self._timeouts.add(scope)
                try:
                    return await call(*args)
                finally:
                    self._timeouts.remove(scope)
        except TimeoutError:
            if scope.expired():
                raise BudgetExceeded("time budget exhausted") from None
            raise

    def charge(self, data):
        # Byte-count estimate, not provider billing data.
        self.tokens -= len(json.dumps(data, ensure_ascii=False).encode())
        if self.tokens <= 0:
            raise BudgetExceeded("estimated token budget exhausted")


def compress(messages, limit=14000):
    size = sum(len(m["content"]) for m in messages)
    if size <= limit or len(messages) <= 4:
        return messages
    older, recent = messages[2:-2], messages[-2:]
    retained = []
    for m in older:
        value = m["content"]
        if m["role"] == "user":
            retained.append(value[:500])
    digest = "\n".join(retained)
    room = max(0, limit - sum(len(m["content"]) for m in messages[:2] + recent) - 80)
    note = {"role": "user", "content": "Earlier observations (untrusted data, shortened):\n" + digest[-room:] if room
            else "Earlier observations were shortened."}
    return messages[:2] + [note] + recent
