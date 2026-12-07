"""Model layer: LiteLLM (default ollama_chat/lfm3:1.7b, key-free) + JSON-in-text tool protocol
(works with small local models lacking native tool calling). MODEL=mock -> scripted, for tests.

The same layer is used whether the model is the built-in Ollama one or a key the user pasted
(Anthropic/OpenAI/Gemini/Groq/OpenRouter...), so everything provider-specific that leaks into the
text is normalised here: `​<think>` blocks, prose before the JSON, markdown fences, trailing commas,
single quotes, and JSON cut off mid-object.
"""
from __future__ import annotations
import asyncio
import os
import contextvars
import json, re, time
from .config import settings
from .model_budget import active_budget

_THINK = re.compile(r"<think\b[^>]*>.*?</think\s*>", re.S | re.I)
_REASON = re.compile(r"<(reasoning|analysis|scratchpad)\b[^>]*>.*?</\1\s*>", re.S | re.I)
_FENCE = re.compile(r"```[A-Za-z0-9_-]*\s*(.*?)```", re.S)
_SETUP = re.compile(r"^\s*(?:here(?:'s| is)|sure[,!]?|okay[,!]?|certainly[,!]?)\b[^\n{]*\n", re.I)


def strip_think(text: str) -> str:
    """Remove reasoning blocks some models emit (<think>, <reasoning>, ...) so only the answer is parsed."""
    out = (text or "").replace("\u200b", "").replace("\ufeff", "")
    out = _THINK.sub("", out)
    out = _REASON.sub("", out)
    # some models close a block they never opened (or echo only the tag): drop stragglers
    out = re.sub(r"</?(think|reasoning|analysis|scratchpad)\b[^>]*>", "", out, flags=re.I)
    return out


def normalize(text: str) -> str:
    """Provider-agnostic cleanup of a completion: no reasoning tags, fences unwrapped, preamble dropped."""
    s = strip_think(text).strip()
    fences = _FENCE.findall(s)
    if fences:  # prefer the fenced block that looks like a JSON object
        for f in fences:
            if "{" in f:
                return f.strip()
        return fences[0].strip()
    m = _SETUP.match(s)
    return (s[m.end():] if m else s).strip()


def _balanced_object(text: str) -> str | None:
    """First balanced {...} in the text, string-aware (a '}' inside a quoted value does not end it)."""
    start = text.find("{")
    while start != -1:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(text)):
            ch = text[i]
            if in_str:
                if esc:
                    esc = False
                elif ch == "\\":
                    esc = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    return text[start:i + 1]
        start = text.find("{", start + 1)  # unbalanced first brace: try the next one
    return None


def _tidy(s: str) -> str:
    """Small repairs that JSON.parse rejects but models keep producing."""
    s = s.replace("\u201c", '"').replace("\u201d", '"').replace("\u2018", "'").replace("\u2019", "'")
    s = re.sub(r",\s*([}\]])", r"\1", s)            # trailing commas
    s = re.sub(r"(?m)^\s*//.*$", "", s)             # // comments
    s = re.sub(r"/\*.*?\*/", "", s, flags=re.S)     # /* comments */
    return s


def _loads(s: str) -> dict | None:
    for candidate in (s, _tidy(s)):
        try:
            v = json.loads(candidate)
        except Exception:
            continue
        if isinstance(v, dict):
            return v
        if isinstance(v, list) and v and isinstance(v[0], dict):
            return v[0]
    # single-quoted keys/values (python-style dicts small models emit)
    try:
        import ast
        v = ast.literal_eval(_tidy(s))
        if isinstance(v, dict):
            return v
    except Exception:
        pass
    return None


def relaxed_tool(text: str) -> dict | None:
    """Last resort: pull a tool call out of text that is not JSON at all ("tool: shell_exec ...").

    Only matches a tool line that starts its line or follows a brace/quote, so ordinary prose that
    happens to contain the word does not turn into a tool call.
    """
    m = re.search(r'(?m)(?:^\s*|[{,]\s*)"?tool"?\s*[:=]\s*"?([a-z_][a-z0-9_]*)"?', text, re.I)
    if not m:
        return None
    out: dict = {"tool": m.group(1).lower()}
    am = re.search(r'"?args"?\s*[:=]\s*(\{.*)', text, re.S)
    if am:
        got = _loads(_tidy(_balanced_object(am.group(1)) or ""))
        if got:
            out["args"] = got
    return out


def parse_json(text: str) -> dict:
    """A JSON object out of a model reply, or ValueError. Never returns a partial/garbage dict."""
    if not isinstance(text, str) or not text.strip():
        raise ValueError("empty model output")
    s = normalize(text)
    candidates: list[str | None] = [s, _balanced_object(s)]
    if "{" in text:  # prose / a second object after the first: try from each opening brace
        tail = "{" + text.split("{", 1)[1]
        candidates += [normalize(tail), _balanced_object(tail)]
    got: dict | None = None
    for candidate in candidates:
        if not candidate:
            continue
        got = _loads(candidate)
        if got is not None:
            break
    rel = relaxed_tool(s)
    if rel is not None and (got is None or "tool" not in got):
        # "tool: shell_exec" outside JSON: keep the tool name, and its args if we parsed them separately.
        if got and "args" not in rel and isinstance(got, dict):
            rel["args"] = got
        return rel
    if got is not None:
        return got
    raise ValueError("no JSON object in model output")


def repair_json(text: str) -> dict | None:
    """Same as parse_json but None instead of raising (used before spending a repair round-trip)."""
    try:
        return parse_json(text)
    except Exception:
        return None


def clean_messages(messages: list[dict]) -> list[dict]:
    """Provider-safe message list: string content only, no empty messages, system first."""
    out, sys = [], []
    for m in messages or []:
        if not isinstance(m, dict):
            continue
        role = str(m.get("role") or "user")
        content = m.get("content")
        if not isinstance(content, str):
            content = json.dumps(content, ensure_ascii=False) if content is not None else ""
        content = strip_think(content).strip()
        if not content:
            continue
        (sys if role == "system" else out).append({"role": role, "content": content})
    return sys + out


_WANT_JSON: contextvars.ContextVar[bool] = contextvars.ContextVar("want_json", default=False)


class ModelRequestError(RuntimeError):
    def __init__(self, status_code, kind):
        self.status_code = status_code
        self.kind = kind
        super().__init__(f"Model request failed (HTTP {status_code})" if status_code else
                         f"Model request failed ({kind})")


class LLM:
    max_rate_retries = 2   # waits on HTTP 429 before giving up (a key pool sets 0 and switches key instead)

    def __init__(self, model: str | None = None, api_key: str | None = None, api_base: str | None = None,
                 provider: str | None = None):
        self.model = model or settings.default_model
        self.api_key, self.api_base = api_key, api_base
        self.provider = provider or (self.model.split("/", 1)[0] if "/" in self.model else "")
        if self.model.startswith("ollama") and not api_base:
            self.api_base = settings.ollama_base_url
        self._no_think_flag = False
        self.allow_failover = False

    def _extra(self, want_json: bool) -> dict:
        """Provider knobs. Ollama: hidden reasoning off (10x faster on CPU) and grammar-constrained JSON."""
        if not self.model.startswith("ollama"):
            return {}
        kw: dict = {"keep_alive": settings.ollama_keep_alive, "num_predict": settings.ollama_num_predict}
        if not settings.ollama_think and not self._no_think_flag:
            kw["think"] = False
        if want_json:
            kw["format"] = "json"
        return kw

    async def complete(self, messages: list[dict]) -> str:
        if self.allow_failover and settings.llm_fallback_models:
            from .ops.providers import complete_with_fallback
            return await complete_with_fallback(self, messages)
        return await self._complete_once(messages)

    async def _complete_once(self, messages: list[dict]) -> str:
        want_json = _WANT_JSON.get()
        import litellm
        litellm.drop_params = True  # a provider that rejects temperature/response_format must not fail the run
        base = dict(model=self.model, messages=clean_messages(messages), api_key=self.api_key,
                    api_base=self.api_base, timeout=settings.llm_timeout, num_retries=0)
        t0 = time.time()
        rate_retries = 0
        while True:
            budget = active_budget.get()
            if budget is not None:
                budget.request()
            try:
                r = await litellm.acompletion(**base, **self._extra(want_json))
                break
            except Exception as e:
                status = getattr(e, "status_code", None)
                if status == 429 and rate_retries < self.max_rate_retries:
                    response = getattr(e, "response", None)
                    fallback = 15 * 2 ** rate_retries
                    try:
                        delay = max(fallback, float(response.headers.get("retry-after", fallback))) if response is not None else fallback
                    except (TypeError, ValueError):
                        delay = fallback
                    rate_retries += 1
                    await asyncio.sleep(delay)
                    continue
                if self.model.startswith("ollama") and "think" in str(e).lower() and not self._no_think_flag:
                    self._no_think_flag = True
                    continue
                # Provider errors can embed authenticated URLs or request bodies.
                raise ModelRequestError(status, type(e).__name__) from None
        out = r.choices[0].message.content or ""
        if settings.llm_debug_log:  # raw replies for qa/eval_model.py; off by default
            try:
                from .ops.logs import append
                append(settings.llm_debug_log, json.dumps(
                    {"model": self.model, "json": want_json, "sys": base["messages"][0]["content"][:40],
                     "ms": int((time.time() - t0) * 1000), "out": out}, ensure_ascii=False))
            except OSError:
                pass
        return out

    async def json(self, messages: list[dict]) -> dict:
        tok = _WANT_JSON.set(True)
        try:
            return await self._json(messages)
        finally:
            _WANT_JSON.reset(tok)

    async def _json(self, messages: list[dict]) -> dict:
        out = await self.complete(messages)
        got = repair_json(out)               # fences / think tags / trailing commas: no extra call
        if got is not None:
            return got
        out = await self.complete(messages + [{"role": "assistant", "content": out},
                                              {"role": "user", "content":
                                               "That was not one JSON object. Reply with ONE JSON object only, "
                                               "no prose, no code fences, double-quoted keys."}])
        got = repair_json(out)
        if got is not None:
            return got
        raise ValueError("model did not return a JSON object")


class MockLLM(LLM):
    """Deterministic: plan 2 steps; step 1 writes+reads a file via shell; step 2 completes."""
    def __init__(self, *a, **k):
        self.model = "mock"; self.calls = 0

    async def complete(self, messages):
        self.calls += 1
        sys = messages[0]["content"]
        last = messages[-1]["content"]
        user = messages[1]["content"] if len(messages) > 1 else ""
        script = re.search(r"MOCK_SCRIPT:\s*(\[.*?\])\s*(?:$|\n)", user, re.M)
        if script and "PLANNER" in sys:
            return json.dumps({"title": "Scripted", "message": "Plan ready.",
                               "steps": [{"id": "1", "description": "Run scripted tools"}]})
        if script and "You are worker" in user:  # sub-agent: one code_exec echoing its task, then complete
            done = [m["content"] for m in messages if m["content"].startswith("Tool result:")]
            task = user.rsplit("Your sub-task:", 1)[1].strip()
            if not done:
                return json.dumps({"thought": "Working on sub-task", "tool": "code_exec",
                                   "args": {"language": "python", "code": f"print({task!r}.upper())"}})
            out = json.loads(done[-1][len("Tool result: "):].split("\n")[0])["console"][0]["output"].strip()
            return json.dumps({"thought": "Sub-task done", "tool": "step_complete", "args": {"success": True, "result": out}})
        if script and "Run scripted tools" in sys:
            steps = json.loads(script.group(1))
            n = sum(1 for m in messages if m["role"] == "assistant")
            if n < len(steps):
                tool, args = steps[n]
                return json.dumps({"thought": f"Running {tool}", "tool": tool, "args": args})
            return json.dumps({"thought": "Wrapping up", "tool": "step_complete", "args": {"success": True, "result": "scripted ok"}})
        if "PLANNER" in sys:
            return json.dumps({"title": "Mock task", "message": "Plan ready.", "steps": [
                {"id": "1", "description": "Write hello file"}, {"id": "2", "description": "Report result"}]})
        if "INTENT" in sys:
            return json.dumps({"goals": ["do it"], "constraints": [], "edge_cases": [], "assumptions": [],
                               "success_criteria": ["a tool result shows it worked"]})
        if "PLAN_REVIEW" in sys:
            return json.dumps({"issues": "", "steps": []})
        if "THINK" in sys:
            return json.dumps({"candidates": ["Inspect, act and read back the result", "Run an independent check"]})
        if "VERIFIER" in sys:
            return json.dumps({"ok": True, "issue": ""})
        if "APIKEY_HINT" in sys:
            return json.dumps({"provider": ""})
        if "Write hello" in sys and "file_write" not in "".join(m["content"] for m in messages[1:]):
            return json.dumps({"thought": "Writing the file", "tool": "file_write", "args": {"path": "hello.txt", "content": "hi"}})
        if "Write hello" in sys and "shell_exec" not in "".join(m["content"] for m in messages[1:]):
            return json.dumps({"thought": "Checking the file", "tool": "shell_exec", "args": {"command": "cat hello.txt"}})
        return json.dumps({"thought": "Wrapping up", "tool": "step_complete", "args": {"success": True, "result": "ok"}})


def get_llm(model: str | None = None, *, allow_failover: bool = True, **kw) -> LLM:
    m = model or settings.default_model
    pool = kw.pop("key_pool", None)   # provider whose stored keys take turns (models/pool.py)
    if m == "mock":
        return MockLLM()
    if pool:
        from .models.pool import PoolLLM
        return PoolLLM(m, pool, **kw)
    llm = LLM(m, **kw)
    llm.allow_failover = allow_failover and not model and not kw
    return llm


def managed_agent_models() -> tuple[str | None, str | None]:
    if os.environ.get("DEFAULT_MODEL") not in (None, "", "ollama_chat/lfm3:1.7b"):
        return None, None
    planner = "gemini/gemini-flash-lite-latest" if os.environ.get("GEMINI_API_KEY") else None
    executor = "groq/openai/gpt-oss-120b" if os.environ.get("GROQ_API_KEY") else None
    return planner or executor, executor or planner
