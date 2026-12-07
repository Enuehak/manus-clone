from __future__ import annotations

import asyncio
import json
import time


class BudgetExceeded(Exception):
    pass


class Budget:
    def __init__(self, seconds: float, tokens: int):
        self.deadline = time.monotonic() + seconds
        self.tokens = tokens

    async def run(self, call, *args):
        remaining = self.deadline - time.monotonic()
        if remaining <= 0:
            raise BudgetExceeded("time budget exhausted")
        try:
            async with asyncio.timeout(remaining) as scope:
                return await call(*args)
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
