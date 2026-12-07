"""Which model a stored key uses at each thinking depth: `fast` | `balanced` | `deep`.

A provider's /models list mixes chat models with embeddings, speech, image and legacy endpoints, and the
names say which one is the small / everyday / strongest model. This module
  * drops what cannot hold a chat (`chat_models`),
  * sorts the rest into the three depths by name (`classify`) and picks the newest stable one of each
    (`recommend`); a depth with no model of its own takes the nearest depth's pick,
  * stores the user's placement on the key row (`api_keys.tiers`, JSON) and resolves it for a run
    (`model_for`). No placement -> the row's `default_model`, exactly as before this module existed.

Nothing here reads or returns a key: only model ids, the provider name and the last four characters.
"""
from __future__ import annotations

import json
import re

from ..db import DB, get_db
from . import catalog

TIERS = ("fast", "balanced", "deep")
# a thinking depth without its own placement uses the tier beside it
MODE_TIER = {"instant": "fast", "fast": "fast", "balanced": "balanced", "deep": "deep", "max": "deep"}
# nearest depth first, when a depth has no model of its own
NEAREST = {"fast": ("balanced", "deep"), "balanced": ("fast", "deep"), "deep": ("balanced", "fast")}

NOT_CHAT = re.compile(
    r"(?i)(embed|tts|whisper|speech|audio|transcri|dall-?e|imagen|image|veo|sora|video|moderation|rerank|"
    r"guard|aqa|realtime|\blive\b|robotics|computer-use|deep-research|search-preview|babbage|davinci|"
    r"gpt-3\.5-turbo-instruct|text-bison|chat-bison|orpheus|playai|lyria|learnlm|safety)")
UNSTABLE = re.compile(r"(?i)(preview|exp\b|experimental|beta|alpha|\brc\d*\b)")
DATES = re.compile(r"\d{4}-\d{2}-\d{2}|\d{2}-\d{4}\b|\b\d{6,8}\b|-\d{4}\b")
SIZE = re.compile(r"(?i)(?<![\w.])(\d+(?:\.\d+)?)b\b")

FAST_WORDS = re.compile(r"(?i)(flash-?lite|\blite\b|nano|haiku|instant|tiny|\bsmall\b|\bfast\b|gpt-3\.5|ministral)")
DEEP_WORDS = re.compile(r"(?i)(opus|\bpro\b|ultra|\bmax\b|reason|\bo[134]\b|\br1\b|qwq|thinking|\blarge\b)")
MID_WORDS = re.compile(r"(?i)(flash|sonnet|medium|versatile|\bplus\b)")
OPENAI_FLAGSHIP = re.compile(r"(?i)^(chatgpt-|gpt-\d)")
# the provider's own model family: preferred over third-party models served on the same key
FAMILY = {"gemini": "gemini", "openai": "gpt", "anthropic": "claude"}


def _base(model: str) -> str:
    """`anthropic/claude-opus-4.1:free` -> `claude-opus-4.1` (what the name rules look at)."""
    return str(model).rsplit("/", 1)[-1].split(":", 1)[0]


def _vendor(provider: str | None, model: str) -> str:
    m = str(model)
    return m.split("/", 1)[0].lower() if "/" in m else str(provider or "").lower()


def is_chat_model(model: str) -> bool:
    return bool(model) and not NOT_CHAT.search(str(model))


def chat_models(models: list[str] | None) -> list[str]:
    """The ids that can hold a chat, in the provider's order, de-duplicated."""
    out: list[str] = []
    for m in models or []:
        m = str(m or "")
        if m and m not in out and is_chat_model(m):
            out.append(m)
    return out


def _classify(provider: str | None, model: str) -> tuple[str, int]:
    """(depth, how sure): 0 = the name says so (flash-lite, sonnet, opus…), 1 = inferred from size or a default."""
    name, vendor = _base(model), _vendor(provider, model)
    if FAST_WORDS.search(name):
        return "fast", 0
    if re.search(r"(?i)\bmini\b", name):
        # OpenAI's ladder is nano < mini < flagship; elsewhere "mini" is the smallest model on offer
        return ("balanced" if vendor == "openai" else "fast"), 0
    if DEEP_WORDS.search(name):
        return "deep", 0
    if MID_WORDS.search(name):
        return "balanced", 0
    size = SIZE.search(name)
    if size:
        b = float(size.group(1))
        return ("fast" if b <= 12 else "balanced" if b < 100 else "deep"), 1
    if vendor == "openai" and OPENAI_FLAGSHIP.search(name):
        return "deep", 0
    return "balanced", 1


def classify(provider: str | None, model: str) -> str:
    """fast | balanced | deep for one chat model id, from its name alone."""
    return _classify(provider, model)[0]


def _version(name: str) -> tuple:
    """(4, 5, 0) for claude-sonnet-4-5-20250929; dates, parameter sizes and preview tails are not versions."""
    head = UNSTABLE.split(name, 1)[0]
    head = SIZE.sub(" ", DATES.sub(" ", head))
    nums = [int(n) for n in re.findall(r"\d+", head) if len(n) <= 3]
    return tuple((nums + [0, 0, 0])[:3])


def _rank(provider: str | None, model: str) -> tuple:
    """Sort key, best first: the provider's own family, a name that states its depth, stable before
    preview, the higher version, then the shorter (undated) id."""
    name = _base(model)
    family = FAMILY.get(str(provider or "").lower())
    return (bool(family) and family not in name.lower(), _classify(provider, model)[1],
            bool(UNSTABLE.search(name)), tuple(-n for n in _version(name)),
            bool(DATES.search(name)), len(name), name)


def recommend(provider: str | None, models: list[str] | None) -> dict[str, str | None]:
    """{fast, balanced, deep} -> a model id from `models` (None for every depth when no chat model exists)."""
    usable = chat_models(models)
    best: dict[str, str | None] = {t: None for t in TIERS}
    for t in TIERS:
        own = sorted((m for m in usable if classify(provider, m) == t), key=lambda m: _rank(provider, m))
        best[t] = own[0] if own else None
    out: dict[str, str | None] = {}
    for t in TIERS:
        out[t] = best[t] or next((best[n] for n in NEAREST[t] if best[n]), None)
    return out


# ---------------------------------------------------------------- storage + routing
def _loads(raw, default):
    try:
        v = json.loads(raw) if raw else default
    except (TypeError, ValueError):
        return default
    return v if isinstance(v, type(default)) else default


def row_tiers(row) -> dict[str, str]:
    """The saved placement on an api_keys row ({} when none was saved)."""
    keys = row.keys() if hasattr(row, "keys") else row
    saved = _loads(row["tiers"] if "tiers" in keys else None, {})
    # a model the key no longer lists (re-registered with another catalogue) is not routed to
    listed = set(_loads(row["models"] if "models" in keys else None, []))
    return {t: str(saved[t]) for t in TIERS if saved.get(t) and (not listed or saved[t] in listed)}


def model_for(row, thinking_mode: str | None) -> str | None:
    """The model id this key runs at `thinking_mode`: its placed model, else the row's default_model.

    The five depths share three placements: `instant` uses the fast model and `max` uses the deep one,
    so a key placed before the five depths existed keeps answering exactly as it did.
    """
    mode = str(thinking_mode or "").strip().lower()
    tiers = row_tiers(row)
    return tiers.get(mode) or tiers.get(MODE_TIER.get(mode, ""), "") or row["default_model"]


def describe(row, db: DB | None = None) -> dict:
    """Everything the picker shows for one stored key. Carries no key material beyond the last four."""
    from . import pool
    models = chat_models(_loads(row["models"], []))
    return {"pool": pool.summary(row["provider"], row["base_url"], db),
            "info": {m: catalog.info(row["provider"], m) for m in models},
            "model_id": row["id"], "provider": row["provider"], "key_last4": row["key_last4"],
            "models": models, "recommended": recommend(row["provider"], models),
            "tiers": row_tiers(row) or None, "default_model": row["default_model"]}


def get(model_id: str, db: DB | None = None) -> dict | None:
    rows = (db or get_db()).x("SELECT * FROM api_keys WHERE id=?", (model_id,))
    return describe(rows[0], db) if rows else None


def save(model_id: str, tiers: dict, db: DB | None = None) -> dict | None:
    """Store a placement. A depth left out or null falls back to default_model; an id the key cannot use
    raises ValueError. Returns the new `describe()` (None when the key row does not exist)."""
    db = db or get_db()
    rows = db.x("SELECT * FROM api_keys WHERE id=?", (model_id,))
    if not rows:
        return None
    allowed = set(_loads(rows[0]["models"], []))
    clean: dict[str, str] = {}
    for t in TIERS:
        m = (tiers or {}).get(t)
        if m in (None, ""):
            continue
        if not isinstance(m, str) or m not in allowed or not is_chat_model(m):
            raise ValueError(f"{t}: not a chat model this key can use")
        clean[t] = m
    from . import pool
    pool.share_tiers(rows[0]["provider"], rows[0]["base_url"], json.dumps(clean) if clean else None, db)
    return get(model_id, db)
