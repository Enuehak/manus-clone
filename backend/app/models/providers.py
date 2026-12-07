"""API-key provider detection (prefix hint) + cheap verify. Table from agent-internals.md §7.6."""
from __future__ import annotations
import re

RULES = [
    (r"^sk-ant-admin", "REJECT_ADMIN", 1.0), (r"^sk-admin-", "REJECT_ADMIN", 1.0),
    (r"^sk-ant-", "anthropic", .99), (r"^sk-or-", "openrouter", .99),
    (r"^sk-(proj|svcacct)-", "openai", .99), (r"^gsk_", "groq", .99), (r"^xai-", "xai", .99),
    (r"^pplx-", "perplexity", .99), (r"^hf_", "huggingface", .99), (r"^fw_", "fireworks_ai", .95),
    (r"^csk-", "cerebras", .95), (r"^nvapi-", "nvidia_nim", .99), (r"^r8_", "replicate", .99),
    (r"^tgp_v1_", "together_ai", .95), (r"^AIza[0-9A-Za-z_\-]{35}$", "gemini", .9),
    # AI Studio's newer key format (2025+): "AQ.Ab8RN6..." — 53 chars, not the old AIza shape.
    (r"^AQ\.[A-Za-z0-9_\-]{40,}$", "gemini", .9),
    (r"^sk-[0-9a-f]{32}$", "deepseek", .6), (r"^sk-[A-Za-z0-9_\-]{20,}$", "openai", .6),
    (r"^[0-9a-f]{32}\.[A-Za-z0-9]+$", "zai", .7),
    (r"^[A-Za-z0-9]{32}$", "mistral", .4), (r"^[A-Za-z0-9]{40}$", "cohere", .4),
]
VERIFY = {  # provider -> (url, header builder)
    "anthropic": ("https://api.anthropic.com/v1/models", lambda k: {"x-api-key": k, "anthropic-version": "2023-06-01"}),
    "openrouter": ("https://openrouter.ai/api/v1/key", None), "openai": ("https://api.openai.com/v1/models", None),
    "groq": ("https://api.groq.com/openai/v1/models", None), "xai": ("https://api.x.ai/v1/models", None),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai/models", None),
    "deepseek": ("https://api.deepseek.com/models", None), "mistral": ("https://api.mistral.ai/v1/models", None),
    "huggingface": ("https://router.huggingface.co/v1/models", None),
    "fireworks_ai": ("https://api.fireworks.ai/inference/v1/models", None),
    "cerebras": ("https://api.cerebras.ai/v1/models", None),
    "nvidia_nim": ("https://integrate.api.nvidia.com/v1/models", None),
    "together_ai": ("https://api.together.xyz/v1/models", None), "cohere": ("https://api.cohere.com/v1/models", None),
}

OPENROUTER_MODELS = "https://openrouter.ai/api/v1/models"


class BadKey(ValueError):
    """A key we will not store. `reason` lets the chat reporter say *why* without echoing the key.

    reason: admin (refused before any network call) | rejected (provider answered 401/403) |
            unreachable (every candidate endpoint failed on the network) | unknown (no endpoint matched).
    """

    def __init__(self, message: str, reason: str = "unknown", provider: str | None = None):
        super().__init__(message)
        self.reason, self.provider = reason, provider


def detect(key: str, base_url: str | None = None) -> list[tuple[str, float]]:
    key = key.strip()
    if base_url:
        return [("openai_compatible", 1.0)]
    cands = [(p, c) for rx, p, c in RULES if re.match(rx, key)]
    if cands and cands[0][0] == "REJECT_ADMIN":
        raise BadKey("Admin keys can't run models. Paste a regular API key.", reason="admin")
    seen, out = set(), []
    for p, c in sorted(cands, key=lambda x: -x[1]):
        if p not in seen:
            seen.add(p); out.append((p, c))
    return out or [("openai", .1), ("deepseek", .1), ("mistral", .1)]


async def verify(key: str, cands, base_url: str | None = None):
    """Ask each candidate provider's own /models endpoint. First 200 wins.

    Raises BadKey with a reason so the caller can tell a *rejected* key (401/403) from an
    unreachable network or a format nobody recognises. The key never appears in an error message.
    """
    import httpx
    rejected: list[str] = []
    tried = failed = 0
    async with httpx.AsyncClient(timeout=5) as c:
        for prov, _ in cands:
            if prov == "openai_compatible":
                url, hb = (base_url or "").rstrip("/") + "/models", None
            elif prov in VERIFY:
                url, hb = VERIFY[prov]
            else:
                continue
            tried += 1
            try:
                r = await c.get(url, headers=hb(key) if hb else {"Authorization": f"Bearer {key}"})
            except httpx.HTTPError:
                failed += 1
                continue
            if r.status_code == 200:
                try:
                    models = [m.get("id") for m in r.json().get("data", []) if isinstance(m, dict)]
                except Exception:
                    models = []
                if prov == "openrouter":  # /key only says the key is live. /models/user is the list this
                    models = []            # account may use (its privacy/provider limits); else the public one
                    for cat_url, cat_h in ((OPENROUTER_MODELS + "/user", {"Authorization": f"Bearer {key}"}),
                                           (OPENROUTER_MODELS, None)):
                        try:
                            cat = await c.get(cat_url, headers=cat_h)
                            if cat.status_code == 200:
                                models = [m.get("id") for m in cat.json().get("data", []) if isinstance(m, dict)]
                        except Exception:
                            models = []
                        if models:
                            break
                # Gemini's OpenAI-compatible list answers "models/gemini-…"; the id a chat call takes has no prefix
                models = [m[7:] if prov == "gemini" and m.startswith("models/") else m
                          for m in models if isinstance(m, str) and m]
                return prov, models
            if r.status_code in (401, 403):
                rejected.append(prov)
    if rejected:
        raise BadKey(f"{rejected[0]} rejected this key", reason="rejected", provider=rejected[0])
    if tried and failed == tried:
        raise BadKey("Couldn't reach the provider to check this key", reason="unreachable")
    raise BadKey("Couldn't recognise this key")
