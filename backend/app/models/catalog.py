"""What the model picker shows next to a model id: maker, readable name, depth, context size.

Everything is derived from the id and the provider the key belongs to. `context` is filled only for
families whose window is published and stable; anything else is None (the UI then shows nothing).
"""
from __future__ import annotations

import re

# id prefix used by relays (OpenRouter, Together, Groq's "openai/gpt-oss") -> the company that made the model
MAKERS = {
    "google": "gemini", "gemini": "gemini", "openai": "openai", "anthropic": "anthropic",
    "meta-llama": "meta", "meta": "meta", "mistralai": "mistral", "mistral": "mistral",
    "deepseek": "deepseek", "x-ai": "xai", "xai": "xai", "qwen": "qwen", "alibaba": "qwen",
    "moonshotai": "moonshot", "cohere": "cohere", "perplexity": "perplexity", "nvidia": "nvidia_nim",
    "microsoft": "microsoft", "amazon": "amazon", "z-ai": "zai", "groq": "groq",
}
RELAYS = {"openrouter", "together_ai", "fireworks_ai", "huggingface", "nvidia_nim", "replicate", "openai_compatible"}

# (pattern on the bare model name, context window in tokens)
CONTEXT = (
    (r"^gemini-(1\.5-pro)", 2_097_152),
    (r"^gemini-(1\.5|2\.0|2\.5|3)", 1_048_576),
    (r"^claude-", 200_000),
    (r"^gpt-4\.1", 1_047_576),
    (r"^gpt-5", 400_000),
    (r"^gpt-4o|^gpt-4-turbo", 128_000),
    (r"^o[134](-|$)", 200_000),
    (r"^gpt-3\.5-turbo", 16_385),
    (r"^llama-3\.[13]-", 131_072),
)
WORDS = {"gpt": "GPT", "oss": "OSS", "glm": "GLM", "qwq": "QwQ", "llama": "Llama", "gemini": "Gemini",
         "claude": "Claude", "deepseek": "DeepSeek", "grok": "Grok", "tts": "TTS", "it": "IT", "lfm3": "LFM3"}


def maker(provider: str | None, model: str) -> tuple[str, str | None]:
    """(company whose icon to show, relay it is reached through or None)."""
    prov = str(provider or "").lower()
    head = model.split("/", 1)[0].lower() if "/" in model else ""
    if head in MAKERS and (prov in RELAYS or MAKERS[head] != prov) and prov != "ollama":
        made = MAKERS[head]
        # Groq/Cerebras/… host other makers' models but are not relays: the key's provider stays the icon
        if prov in RELAYS:
            return made, prov
    return prov or "unknown", None


def label(model: str) -> str:
    """`gemini-2.5-flash-lite` -> `Gemini 2.5 Flash Lite`; ids with a size tag (`lfm3:1.7b`) stay as written."""
    name = model.rsplit("/", 1)[-1]
    if ":" in name or not re.match(r"^(gemini|claude|gpt|grok|deepseek|mistral|o[134])\b", name):
        return name
    out = []
    for w in re.sub(r"-(\d{8}|\d{4}-\d{2}-\d{2})$", "", name).split("-"):
        out.append(WORDS.get(w, w if re.match(r"^[\d.]+[a-z]?$|^o\d", w) else w.capitalize()))
    s = " ".join(out)
    return re.sub(r"\b(\d) (\d)\b", r"\1.\2", s)   # claude-sonnet-4-5 -> Claude Sonnet 4.5


def context(model: str) -> int | None:
    name = model.rsplit("/", 1)[-1].lower()
    for pat, size in CONTEXT:
        if re.search(pat, name):
            return size
    return None


def info(provider: str | None, model: str) -> dict:
    from .tiers import classify
    made, via = maker(provider, model)
    return {"maker": made, "via": via, "label": label(model), "depth": classify(provider, model),
            "context": context(model)}
