"""Project context seeded into the FTS5 memory once, so a task recalls where it runs and how it must work.

Deliberately small and secret-free: no keys, tokens, hostnames with credentials or user data. The rows
are keyed by their own text, so re-running is a no-op. If FTS5 is unavailable the plain `memories`
table still holds them (search_memory falls back to LIKE).
"""
from __future__ import annotations

from .db import get_db

SEEDS: list[tuple[str, str]] = [
    ("project_seed", "This product is manus-clone, a Manus-style agent. Every task runs on the agent's own "
                     "Linux computer: a bash shell in a working folder, a real file system, Python 3 and Node, "
                     "a headless Chromium browser driven by the browser tools, an exposable port for previews, "
                     "and parallel sub-agents."),
    ("project_seed", "Working rules for this computer: act with tools instead of describing; read each tool result "
                     "before the next call; report only what a tool result shows; when a result is not visible, "
                     "run a tool that proves it."),
    ("project_seed", "Model API keys pasted into the chat are verified against the provider and stored encrypted "
                     "(Fernet) in the api_keys table. Only the masked form (first 4 and last 4 characters) is ever "
                     "shown, logged or replayed."),
]


def ensure_seeded(db=None) -> int:
    """Insert the seed rows that are missing. Returns how many were added (0 on a warm database)."""
    db = db or get_db()
    added = 0
    for kind, text in SEEDS:
        if db.x("SELECT id FROM memories WHERE kind=? AND content=?", (kind, text)):
            continue
        db.add_memory(kind, text)
        added += 1
    return added


def seeded(db=None) -> bool:
    return len(ensure_seeded(db)) == 0
