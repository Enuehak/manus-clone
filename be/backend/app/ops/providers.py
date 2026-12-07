from __future__ import annotations

import asyncio
import logging
import time

import httpx

from ..config import settings

log = logging.getLogger(__name__)


def model_order(primary: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys([primary, *(m.strip() for m in settings.llm_fallback_models.split(",")
                                          if m.strip() and m.strip() != "mock")]))


async def complete_with_fallback(primary, messages):
    from ..llm import LLM, ModelRequestError

    # _complete_once hides provider errors behind ModelRequestError (they can embed keys); only its
    # exception class name and HTTP status survive, so "provider unavailable" is decided from those.
    kinds = {"TimeoutError", "Timeout", "APIConnectionError", "RateLimitError", "InternalServerError",
             "ServiceUnavailableError", "AuthenticationError", "PermissionDeniedError", "NotFoundError"}
    order = model_order(primary.model)
    for idx, model in enumerate(order):
        client = primary if idx == 0 else LLM(model)
        try:
            return await client._complete_once(messages)
        except (TimeoutError, ModelRequestError) as exc:
            unavailable = isinstance(exc, TimeoutError) or exc.kind in kinds
            if not unavailable or idx == len(order) - 1:
                raise
            log.warning("Model attempt failed (%s); trying configured fallback",
                        getattr(exc, "kind", type(exc).__name__))


def ollama_model_name(name: str) -> str:
    name = name.removeprefix("registry.ollama.ai/").removeprefix("library/")
    return name if ":" in name.rsplit("/", 1)[-1] else f"{name}:latest"


async def check_model(model: str) -> bool:
    if model == "mock":
        return True
    provider, _, name = model.partition("/")
    if provider in ("ollama", "ollama_chat"):
        async with httpx.AsyncClient(trust_env=False, timeout=settings.ops_provider_timeout) as client:
            res = await client.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags")
            res.raise_for_status()
        name = ollama_model_name(name)
        return any(ollama_model_name(listed) == name for entry in res.json()["models"]
                   if (listed := entry.get("name")))

    import litellm

    res = await litellm.acompletion(model=model, messages=[{"role": "user", "content": "ping"}],
                                   max_tokens=1, timeout=settings.ops_provider_timeout, num_retries=0)
    return bool(res.choices)


class ProviderHealth:
    def __init__(self):
        self._lock = asyncio.Lock()
        self._expiry = 0.0
        self._ok = False

    async def ready(self) -> bool:
        if time.monotonic() >= self._expiry and not self._lock.locked():
            async with self._lock:
                if time.monotonic() >= self._expiry:
                    self._ok = await self._probe()
                    self._expiry = time.monotonic() + settings.ops_provider_ttl
        return self._ok

    @staticmethod
    async def _probe() -> bool:
        order = model_order(settings.default_model)
        for model in order:
            try:
                async with asyncio.timeout(settings.ops_provider_timeout / len(order)):
                    if await check_model(model):
                        return True
            except Exception:
                continue
        return False
