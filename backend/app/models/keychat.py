"""API keys pasted into the chat box: find them, work out the provider, verify, store encrypted.

Two rules hold on every path in this module:
  * the plaintext key is never returned to a caller that emits or persists events — only `mask()`
    ("sk-a...x9ZZ": first four and last four characters);
  * verification is the same path as `POST /api/models` (prefix `detect()` then the provider's own
    /models endpoint through `providers.verify()`), so a key accepted here is accepted there.

Provider choice is prefix/pattern first (providers.RULES). When the prefix is weak or missing, the
built-in model is asked only for a *guess* and only sees the first 8 characters and the length, so a
real key is never handed to a model.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field

from ..crypto import dec, enc
from ..db import get_db, DB
from .providers import VERIFY, BadKey, detect, verify

# Tokens are split on whitespace and the punctuation that normally surrounds a pasted key.
KEY_SEP = re.compile(r"[\s,;:'\"`<>()\[\]{}=]+")
KEY_SHAPE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-\.]{19,}$")
# A provider prefix we can name without help. Bare 32+-char tokens (mistral/cohere, or a hash) are not.
STRONG = re.compile(r"^(sk-|AIza|AQ\.|gsk_|xai-|pplx-|hf_|fw_|csk-|nvapi-|r8_|tgp_v1_|[0-9a-f]{32}\.)")
RUN = re.compile(r"[A-Za-z0-9]+")
# Wording that asks for a key to be registered (also lets weak-shaped tokens count as keys).
REGISTER_CUES = re.compile(
    r"(?i)(api[\s_-]?key|apikey|키|key|token|토큰|등록|register|add\s+model|save|저장|모델|연결|인증)")
# Words that carry no task once the key itself is gone; used to decide whether anything is left to do.
FILLER = re.compile(
    r"(?i)\b(register|save|add|this|that|the|my|new|api|key|token|please|for|me|and|then|use|it|"
    r"model|now|here|is|with|to|of|in|on)\b|등록|키|토큰|이거|이걸|이걸로|추가|저장|모델|해줘|해주세요|"
    r"해줘요|좀|그리고|연결|인증|으로|로|좀|주세요")

KNOWN_PROVIDERS = {
    "anthropic", "openai", "openai_compatible", "gemini", "groq", "openrouter", "deepseek", "mistral",
    "huggingface", "fireworks_ai", "cerebras", "nvidia_nim", "together_ai", "cohere", "xai",
    "perplexity", "zai", "replicate", "ollama",
}
ALIASES = {"google": "gemini", "google_ai": "gemini", "hugging_face": "huggingface", "hf": "huggingface",
           "together": "together_ai", "fireworks": "fireworks_ai", "nvidia": "nvidia_nim",
           "open_router": "openrouter", "openai_compatible": "openai_compatible"}

HINT_SYS = (
    "APIKEY_HINT. You are given the first characters and the length of an API key, never the key itself. "
    "Guess which AI provider issued it. Providers: " + ", ".join(sorted(KNOWN_PROVIDERS)) + ". "
    'Reply JSON {"provider": str} and nothing else.')


# ---------------------------------------------------------------- finding, masking, cleaning
def mask(key: str) -> str:
    """`sk-ant-api03-...x9ZZ` -> `sk-a...x9ZZ` (what may be shown, logged or replayed)."""
    k = str(key)
    return (k[:4] + "..." + k[-4:]) if len(k) >= 12 else "..." + k[-4:]


def wants_registration(text: str) -> bool:
    return bool(REGISTER_CUES.search(text or ""))


def _is_key(tok: str, explicit: bool) -> bool:
    if len(tok) < 20 or not KEY_SHAPE.match(tok):
        return False
    if re.fullmatch(r"(?:[0-9a-fA-F]{40}|[0-9a-fA-F]{64}|[0-9a-fA-F]{128})", tok):
        return False  # a SHA-1/256/512 digest, not a credential (no provider here issues one)
    # Long unbroken alphanumeric run: real keys have one; UUIDs/hashes with dashes every few chars do not.
    if max((len(r) for r in RUN.findall(tok)), default=0) < 16:
        return False
    if STRONG.match(tok):
        return True
    if not explicit:
        return False
    classes = sum(bool(re.search(p, tok)) for p in (r"[a-z]", r"[A-Z]", r"\d"))
    return classes >= 2 and any(c.isdigit() for c in tok)


def find_keys(text: str, explicit: bool | None = None, limit: int = 5) -> list[str]:
    """Keys pasted into free text, in order, de-duplicated. `explicit` = the message asks for a key."""
    if not text:
        return []
    if explicit is None:
        explicit = wants_registration(text)
    out: list[str] = []
    for tok in KEY_SEP.split(text):
        tok = tok.strip(".!?,;:\"'`<>[](){}")
        if tok and tok not in out and _is_key(tok, explicit):
            out.append(tok)
            if len(out) >= limit:
                break
    return out


def sanitize(text: str) -> str:
    """Text with every key replaced by its mask. This is what events, logs and models may see."""
    if not text:
        return ""
    for k in find_keys(text, explicit=True):
        text = text.replace(k, mask(k))
    return text


def residual(text: str) -> str:
    """What the user asked for besides registering the key — '' when the message was only the key."""
    left = text or ""
    for k in find_keys(left, explicit=True):
        left = left.replace(k, " ")
    left = FILLER.sub(" ", left)
    left = re.sub(r"\s+", " ", left).strip(" .,;:!?-—·'\"")
    words = [w for w in left.split() if len(w) >= 2]
    return left if len(re.sub(r"\s+", "", left)) >= 8 and len(words) >= 2 else ""


# ---------------------------------------------------------------- provider hint + storage
def llm_model_name(provider: str, model: str | None) -> str | None:
    """The LiteLLM model string for a stored key row (same prefix rule as POST /api/models)."""
    if not model:
        return None
    prefix = "openai" if provider == "openai_compatible" else provider
    return f"{prefix}/{model}"


def llm_for(model_id: str | None):
    if not model_id or model_id == "builtin":
        return None, {}
    rows = get_db().x("SELECT * FROM api_keys WHERE id=?", (model_id,))
    if not rows:
        return None, {}
    row = rows[0]
    return llm_model_name(row["provider"], row["default_model"]), {
        "api_key": dec(row["key_enc"]), "api_base": row["base_url"]}


async def llm_provider_hint(key: str, llm=None) -> str | None:
    """Ask the built-in model for a provider guess. Prefix + length only; any failure -> None."""
    try:
        if llm is None:
            from ..llm import get_llm
            llm = get_llm(allow_failover=False)
        ans = await llm.json([{"role": "system", "content": HINT_SYS},
                              {"role": "user", "content": f'Key prefix: "{key[:8]}", total length {len(key)}. '
                                                           "Which provider issued it?"}])
        prov = str(ans.get("provider") or "").strip().lower().replace("-", "_").replace(" ", "_")
        prov = ALIASES.get(prov, prov)
        return prov if prov in KNOWN_PROVIDERS else None
    except Exception:
        return None


async def provider_candidates(key: str, base_url: str | None = None, hint_llm=None,
                              use_llm: bool = True) -> list[tuple[str, float]]:
    cands = detect(key, base_url)  # may raise BadKey(reason="admin")
    if base_url or not use_llm or (cands and cands[0][1] >= 0.9):
        return cands
    guess = await llm_provider_hint(key, hint_llm)
    if guess and all(g != guess for g, _ in cands):
        cands = cands + [(guess, 0.5)]
    return cands


def store_key(key: str, provider: str, models: list[str] | None = None, base_url: str | None = None,
              model: str | None = None, db: DB | None = None) -> dict:
    """Fernet-encrypt and save a verified key. Re-pasting the same key updates its row instead of adding one."""
    db = db or get_db()
    models = [str(m) for m in (models or []) if m][:200]
    last4, now = key[-4:], time.time()
    dm = model or (models[0] if models else None)
    for row in db.x("SELECT id,provider,key_enc FROM api_keys WHERE provider=? AND key_last4=?", (provider, last4)):
        try:
            same = dec(row["key_enc"]) == key
        except Exception:
            same = False
        if same:
            db.x("UPDATE api_keys SET models=?, default_model=?, base_url=?, verified_at=? WHERE id=?",
                 (json.dumps(models), dm, base_url, now, row["id"]))
            return {"id": row["id"], "provider": provider, "key_last4": last4, "default_model": dm,
                    "models": models, "reused": True}
    mid = uuid.uuid4().hex[:12]
    db.x("INSERT INTO api_keys(id,provider,base_url,key_enc,key_last4,models,default_model,verified_at,created) "
         "VALUES(?,?,?,?,?,?,?,?,?)",
         (mid, provider, base_url, enc(key), last4, json.dumps(models), dm, now, now))
    return {"id": mid, "provider": provider, "key_last4": last4, "default_model": dm, "models": models,
            "reused": False}


# ---------------------------------------------------------------- register (the chat-facing part)
def _article(word: str) -> str:
    return "an" if word[:1].lower() in "aeiou" else "a"


@dataclass
class KeyResult:
    ok: bool
    masked: str
    message: str
    provider: str | None = None
    reason: str = ""
    model_id: str | None = None
    model: str | None = None          # LiteLLM string, e.g. "anthropic/claude-..."
    models: list[str] = field(default_factory=list)


async def register(key: str, base_url: str | None = None, model: str | None = None, db: DB | None = None,
                   verifier=None, hint_llm=None, use_llm: bool = True) -> KeyResult:
    """detect -> verify -> encrypt+store for one key. Always returns a result; never raises, never echoes the key."""
    masked = mask(key)
    verifier = verifier or verify
    cands: list[tuple[str, float]] = []
    try:
        cands = await provider_candidates(key, base_url, hint_llm=hint_llm, use_llm=use_llm)
        prov, models = await verifier(key, cands, base_url)
    except BadKey as e:
        reason = getattr(e, "reason", "unknown") or "unknown"
        named = getattr(e, "provider", None)
        if reason == "admin":
            msg = f"I didn't save that key ({masked}): {e}"
        elif reason == "rejected":
            # Only name the provider when the prefix actually pointed at it with some confidence.
            sure = bool(cands) and cands[0][1] >= 0.6
            who = named if (named and sure) else None
            if who:
                msg = (f"I didn't save that key ({masked}): This looks like {_article(who)} {who} key, "
                       "but the provider rejected it.")
            else:
                msg = f"I didn't save that key ({masked}): The provider rejected it."
        elif reason == "unreachable":
            msg = f"I didn't save that key ({masked}): I couldn't reach the provider to check it. Try again in a moment."
        else:
            msg = f"I didn't save that key ({masked}): I couldn't tell which provider it belongs to."
        return KeyResult(False, masked, msg, provider=named if getattr(e, "reason", "") == "rejected" else None,
                         reason=reason)
    except Exception as e:  # provider hint / verify crash must not kill the socket or the task
        return KeyResult(False, masked, f"I didn't save that key ({masked}): check failed ({type(e).__name__}).",
                         reason="error")
    try:
        rec = store_key(key, prov, models, base_url=base_url, model=model, db=db)
    except Exception as e:
        return KeyResult(False, masked, f"I didn't save that key ({masked}): could not store it ({type(e).__name__}).",
                         provider=prov, reason="store_error")
    models = rec["models"]
    dm = rec["default_model"]
    line = f"Saved your {prov} key ({masked})."
    if dm:
        line += f" I'll use {llm_model_name(prov, dm)} for this chat from now on."
        if len(models) > 1:
            line += f" {len(models)} models are available with it."
    return KeyResult(True, masked, line, provider=prov, model_id=rec["id"], model=llm_model_name(prov, dm),
                     models=models)


async def maybe_register(text: str, **kw) -> list[KeyResult] | None:
    """Registration results for every key in a message, or None when the message holds no key."""
    keys = find_keys(text)
    if not keys:
        return None
    return [await register(k, **kw) for k in keys[:3]]
