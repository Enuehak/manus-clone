"""Key pool: up to MAX_KEYS stored keys of one provider act as one model source.

A pool is every `api_keys` row with the same provider and base_url. Its members share one model
placement (models/tiers.py) and calls rotate through them: each call takes the usable key that was
used longest ago (round-robin that survives restarts). A key that answers 429 / "limit exceeded"
cools down for a while, a key the provider no longer accepts is marked disabled, and the call moves
to the next key of the same pool. Keys are never tried against another provider.

Nothing here returns or logs key text; the status rows carry the last four characters only.
"""
from __future__ import annotations

import json
import logging
import threading
import time

from ..config import settings
from ..crypto import dec
from ..db import DB, get_db
from ..llm import LLM, ModelRequestError

log = logging.getLogger(__name__)
_TAKE = threading.Lock()

MAX_KEYS = 10
COOLDOWN_SECONDS = 60.0
CATALOG_CAP = 200  # store_key keeps this many model names per key
RATE_KINDS = {"RateLimitError"}
OK, COOLDOWN, DISABLED = "ok", "cooldown", "disabled"


class PoolExhausted(ModelRequestError):
    def __init__(self, provider: str):
        super().__init__(429, "KeyPoolExhausted")
        self.provider = provider


class PoolFull(ValueError):
    def __init__(self, provider: str):
        self.provider = provider
        super().__init__(f"the {provider} pool already holds {MAX_KEYS} keys; delete one in Settings first")


def members(provider: str, base_url: str | None = None, db: DB | None = None) -> list:
    """Rows of one pool, oldest first."""
    return (db or get_db()).x(
        "SELECT * FROM api_keys WHERE provider=? AND base_url IS ? ORDER BY created, id", (provider, base_url))


def size(provider: str, base_url: str | None = None, db: DB | None = None) -> int:
    return len(members(provider, base_url, db))


def ensure_room(provider: str, base_url: str | None = None, db: DB | None = None) -> None:
    if size(provider, base_url, db) >= MAX_KEYS:
        raise PoolFull(provider)


def key_status(row, now: float | None = None) -> str:
    if (row["state"] or OK) == DISABLED:
        return DISABLED
    return COOLDOWN if (row["cooldown_until"] or 0) > (now or time.time()) else OK


def error_kind(exc: BaseException) -> str | None:
    """'rate_limit' | 'auth' | 'denied' | 'no_model' for an error about this one key, else None (do not rotate)."""
    status, kind = getattr(exc, "status_code", None), getattr(exc, "kind", "")
    if status == 429 or kind in RATE_KINDS:
        return "rate_limit"
    if status == 401 or kind == "AuthenticationError":
        return "auth"
    if status == 403 or kind == "PermissionDeniedError":
        return "denied"  # may be about this one model, so the key is rested rather than switched off
    if status == 404 or kind == "NotFoundError":
        return "no_model"  # this account lacks the model: the next key is tried, the key itself is fine
    return None


def _lists(row, model: str | None) -> bool:
    """Whether this key's account lists the model (keys of one provider can belong to different accounts)."""
    have = json.loads(row["models"] or "[]")
    if not model or not have or len(have) >= CATALOG_CAP:  # no list, or a cut-off one, rules nothing out
        return True
    return model in have or model.split("/", 1)[-1] in have


def _names(row, model: str | None) -> bool:
    have = json.loads(row["models"] or "[]")
    return bool(model) and (model in have or model.split("/", 1)[-1] in have)


def take(provider: str, base_url: str | None = None, skip: set[str] | None = None, db: DB | None = None,
         now: float | None = None, model: str | None = None):
    """The next usable key of the pool (least recently used first), counted as used. None when none is left.
    With `model`, keys whose account lists it go first."""
    db = db or get_db()
    now = now or time.time()
    with _TAKE:  # pick + stamp in one step so two concurrent calls get different keys
        rows = [r for r in members(provider, base_url, db)
                if r["id"] not in (skip or ()) and key_status(r, now) == OK]
        # keys whose account lists the model; a model no stored list names (an override, or past the stored
        # part of a long catalog) is tried on any key
        if any(_names(r, model) for r in members(provider, base_url, db)):
            rows = [r for r in rows if _lists(r, model)]
        if not rows:
            return None
        row = min(rows, key=lambda r: (r["rr"] or 0))
        seq = (db.x("SELECT COALESCE(MAX(rr),0) AS m FROM api_keys")[0]["m"] or 0) + 1
        db.x("UPDATE api_keys SET rr=?, uses=COALESCE(uses,0)+1 WHERE id=?", (seq, row["id"]))
    return row


def soonest(provider: str, base_url: str | None = None, db: DB | None = None):
    """When every key is cooling down: the one that frees up first (disabled keys are never returned)."""
    rows = [r for r in members(provider, base_url, db) if (r["state"] or OK) != DISABLED]
    # a key that was denied is the last resort: waiting on a rate-limited one is what can succeed
    return min(rows, key=lambda r: (r["last_error"] == "denied", r["cooldown_until"] or 0)) if rows else None


def mark_error(key_id: str, kind: str, db: DB | None = None, now: float | None = None) -> None:
    db = db or get_db()
    if kind == "auth":
        db.x("UPDATE api_keys SET state=?, last_error=? WHERE id=?", (DISABLED, kind, key_id))
    else:
        db.x("UPDATE api_keys SET cooldown_until=?, last_error=? WHERE id=?",
             ((now or time.time()) + COOLDOWN_SECONDS, kind, key_id))


def revive(key_id: str, db: DB | None = None) -> None:
    """A key that was verified again is usable again."""
    (db or get_db()).x("UPDATE api_keys SET state=?, cooldown_until=NULL, last_error=NULL WHERE id=?", (OK, key_id))


def share_tiers(provider: str, base_url: str | None, tiers_json: str | None, db: DB | None = None) -> None:
    """One placement per pool: written to every member so any of them answers for the pool."""
    (db or get_db()).x("UPDATE api_keys SET tiers=? WHERE provider=? AND base_url IS ?", (tiers_json, provider, base_url))


def adopt(key_id: str, db: DB | None = None) -> None:
    """A key that just joined takes the pool's placement and default model (when it lists that model)."""
    db = db or get_db()
    row = db.x("SELECT * FROM api_keys WHERE id=?", (key_id,))[0]
    mine = set(json.loads(row["models"] or "[]"))
    for other in members(row["provider"], row["base_url"], db):
        if other["id"] == key_id:
            continue
        if other["tiers"]:
            db.x("UPDATE api_keys SET tiers=? WHERE id=?", (other["tiers"], key_id))
        if other["default_model"] and (other["default_model"] in mine or not mine):
            db.x("UPDATE api_keys SET default_model=? WHERE id=?", (other["default_model"], key_id))
        return


def summary(provider: str, base_url: str | None = None, db: DB | None = None, now: float | None = None) -> dict:
    rows = members(provider, base_url, db)
    st = [key_status(r, now) for r in rows]
    return {"provider": provider, "size": len(rows), "max": MAX_KEYS,
            "ok": st.count(OK), "cooldown": st.count(COOLDOWN), "disabled": st.count(DISABLED)}


def describe(db: DB | None = None, now: float | None = None) -> list[dict]:
    """Every stored key with its status. No key text: `key_last4` is all that identifies one."""
    now = now or time.time()
    out = []
    for r in (db or get_db()).x("SELECT * FROM api_keys ORDER BY provider, created, id"):
        status = key_status(r, now)
        out.append({"id": r["id"], "provider": r["provider"], "key_last4": r["key_last4"], "status": status,
                    "last_error": r["last_error"], "uses": r["uses"] or 0,
                    "cooldown_seconds": max(0, int((r["cooldown_until"] or 0) - now)) if status == COOLDOWN else 0,
                    "default_model": r["default_model"], "verified_at": r["verified_at"]})
    return out


def delete(key_id: str, db: DB | None = None) -> dict | None:
    """Remove one key. Chats that pointed at it move to another key of the same pool (or the built-in model)."""
    db = db or get_db()
    rows = db.x("SELECT * FROM api_keys WHERE id=?", (key_id,))
    if not rows:
        return None
    row = rows[0]
    db.x("DELETE FROM api_keys WHERE id=?", (key_id,))
    rest = members(row["provider"], row["base_url"], db)
    heir = rest[0]["id"] if rest else None
    db.x("UPDATE sessions SET model_id=? WHERE model_id=?", (heir, key_id))
    db.x("UPDATE schedules SET model_id=? WHERE model_id=?", (heir, key_id))
    return {"deleted": key_id, "replacement": heir, "pool": summary(row["provider"], row["base_url"], db)}


class PoolLLM(LLM):
    """An LLM whose key is picked per call from one provider's pool."""

    def __init__(self, model: str, pool: str, api_base: str | None = None, api_key: str | None = None, **kw):
        super().__init__(model, api_key=api_key, api_base=api_base, **kw)
        self.pool = pool
        self.pool_base = api_base

    async def complete(self, messages: list[dict]) -> str:
        try:
            return await self._complete_once(messages)
        except PoolExhausted:
            # Every key of the pool is cooling down or disabled. The existing failover path takes over:
            # the configured fallback models with their own credentials (a user's key is never sent to
            # another provider). Without one, wait on the key that frees up first, as a single key always did.
            if settings.llm_fallback_models:
                from ..ops.providers import complete_with_fallback
                return await complete_with_fallback(LLM(settings.default_model), messages)
            row = soonest(self.pool, self.pool_base)
            if row is None:
                raise
            return await LLM(self.model, api_key=dec(row["key_enc"]), api_base=self.api_base)._complete_once(messages)

    async def _complete_once(self, messages: list[dict]) -> str:
        tried: set[str] = set()
        while True:
            row = take(self.pool, self.pool_base, skip=tried, model=self.model)
            if row is None:
                raise PoolExhausted(self.pool)
            tried.add(row["id"])
            one = LLM(self.model, api_key=dec(row["key_enc"]), api_base=self.api_base)
            one.max_rate_retries = 0  # a limited key is not waited on while the pool has others
            try:
                return await one._complete_once(messages)
            except ModelRequestError as e:
                kind = error_kind(e)
                if kind is None:
                    raise
                if kind != "no_model":
                    mark_error(row["id"], kind)
                log.warning("key pool %s: key ...%s %s; trying the next key", self.pool, row["key_last4"], kind)
