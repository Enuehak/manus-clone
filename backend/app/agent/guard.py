"""Deterministic guards around tool use.

Three questions, answered without a model so a small or hurried model cannot talk its way past them:

  risk()          — would this action spend something of the user's (money, an account, their identity)?
                    Then it stops and asks. Nothing here decides for them.
  effect_problem()— did the effect really happen? A file that was written is read back; a command's exit
                    code is checked; a page's status is read. A claim is not evidence.
  retry_decision()— how a failure should be retried: a transient error (timeout, 429/503) may repeat the
                    same call once after a short backoff; anything else must change approach.
  syntax_problem()— a code file that does not compile is reported back to the model before it is claimed
                    as a finished step.

Everything fails open: a guard that cannot check says nothing rather than stopping the task.
"""
from __future__ import annotations

import asyncio
import json
import re

# ---------------------------------------------------------------- what needs the user
RISK_RULES: tuple[tuple[str, re.Pattern], ...] = (
    ("payment", re.compile(r"결제\s*(하기|진행|완료)|구매\s*하기|주문\s*하기|바로\s*구매|pay\s*now|place\s*(the\s*)?order|"
                           r"complete\s*(the\s*)?(purchase|payment)|checkout|/payment\b|/checkout\b|결제하기", re.I)),
    ("destructive", re.compile(r"계정\s*삭제|회원\s*탈퇴|delete\s*(my\s*)?account|close\s*(my\s*)?account|"
                               r"drop\s+table|truncate\s+table|mkfs|rm\s+-rf\s+/(?:\s|$)|shutdown\s+-h", re.I)),
    ("credentials", re.compile(r"비밀번호\s*(변경|재설정|찾기)|change\s*(the\s*)?password|reset\s*(the\s*)?password|"
                               r"new\s*password|새\s*비밀번호", re.I)),
    ("verification", re.compile(r"인증번호|인증\s*코드|one[-_ ]?time[-_ ]?code|\botp\b|캡차|captcha|"
                                r"pass\s*인증|본인\s*인증|주민등록번호", re.I)),
)
# a click/typing target that spends money or closes an account, even when the page is an iframe
TARGET_TOOLS = ("browser_click", "browser_type", "browser_control", "browser_upload")
_URL_HINT = re.compile(r"/(?:checkout|payment|pay|billing)(?:[/?#]|$)", re.I)

_FILLERS = {"selector", "text", "value", "command", "url", "query", "path", "content", "label", "name", "title"}


def _signals(tool: str, args: dict) -> str:
    bits = [str(tool)]
    for k, v in (args or {}).items():
        if k in _FILLERS:
            bits.append(str(v)[:400])
        elif k in ("alternatives", "steps", "tasks") and isinstance(v, (list, tuple)):
            bits.extend(str(x)[:200] for x in v)
    return " \n".join(bits)


def risk(tool: str, args: dict) -> str:
    """The kind of user decision this call needs, or "" when it may run on its own."""
    if tool not in TARGET_TOOLS and tool not in ("shell_exec", "code_exec", "web_fetch", "browser_navigate"):
        return ""
    signal = _signals(tool, args or {})
    for kind, pattern in RISK_RULES:
        if pattern.search(signal):
            # typing a password is normal; only *changing* one asks
            if kind == "credentials" and tool == "browser_type" and not re.search(
                    r"변경|재설정|change|reset|new|새", signal, re.I):
                continue
            return kind
    if tool in ("web_fetch", "browser_navigate") and _URL_HINT.search(str((args or {}).get("url", ""))):
        return "payment"
    return ""


def risk_question(kind: str, korean: bool = True) -> str:
    if korean:
        return {"payment": "결제로 이어지는 동작이에요. 금액과 내용을 확인하신 뒤 진행 여부를 알려주세요.",
                "destructive": "계정이나 데이터를 지우는 동작이에요. 정말 진행할지 알려주세요.",
                "credentials": "비밀번호를 바꾸는 동작이에요. 직접 하시거나, 진행해도 된다고 알려주세요.",
                "verification": "본인 인증(OTP·캡차·PASS)이 필요해요. 화면에서 직접 인증해 주세요."}.get(
                    kind, "사용자 확인이 필요한 동작이에요.")
    return {"payment": "This would pay. Confirm the amount and whether to go ahead.",
            "destructive": "This would delete an account or data. Confirm before I continue.",
            "credentials": "This would change a password. Do it yourself, or tell me to go ahead.",
            "verification": "Identity verification (OTP/CAPTCHA/PASS) is required. Please do it here."}.get(
                kind, "This needs your confirmation.")


# ---------------------------------------------------------------- did it really happen
def _text_problem(written: str, back: str) -> str | None:
    w, b = str(written or ""), str(back or "")
    if not w:
        return None
    probe = w[:200]
    if probe and probe not in b:
        return "file_write reported success but reading the file back did not return what was written"
    return None


async def effect_problem(sbx, tool: str, args: dict, content: dict) -> str | None:
    """A tool that claims an effect but shows none. None means 'no problem found'."""
    try:
        if tool == "file_write":
            path = str((args or {}).get("path") or "")
            written = str((args or {}).get("content") or "")
            if not path:
                return "file_write had no path"
            back = await sbx.read(path)
            return _text_problem(written, back.get("content", "") if isinstance(back, dict) else str(back))
        if tool in ("create_slides_doc", "generate_image"):
            if not (content or {}).get("url"):
                return f"{tool} returned no file URL"
        if tool == "preview_port" and not (content or {}).get("url"):
            return "preview_port returned no URL"
        if tool in ("web_fetch", "browser_navigate"):
            status = (content or {}).get("status")
            if isinstance(status, int) and status >= 400:
                return f"HTTP {status}"
        return None
    except Exception:
        return None


SYNTAX_LANGS = {".py": "python3 -m py_compile {p}", ".js": "node --check {p}", ".mjs": "node --check {p}"}


async def syntax_problem(sbx, path: str, text: str | None = None) -> str | None:
    """A written code file that does not compile. None when it is fine or cannot be checked."""
    p = str(path or "").strip()
    ext = next((e for e in SYNTAX_LANGS if p.lower().endswith(e)), "")
    if not ext or (text is not None and len(text) > 120_000):
        return None
    try:
        r = await sbx.shell(SYNTAX_LANGS[ext].format(p=json.dumps(p).strip('"')), timeout=20)
        if r.get("exit_code") not in (0, None):
            out = " ".join(str(r.get("output", "")).split())
            return f"{ext} syntax check failed: {out[-300:]}"
        return None
    except Exception:
        return None


# ---------------------------------------------------------------- how to retry
_TRANSIENT = re.compile(r"timeout|timed out|temporar|503|502|504|connection (reset|aborted|refused)|"
                        r"econnreset|etimedout|네트워크|잠시 후 다시", re.I)


def classify(error: object) -> str:
    return "transient" if _TRANSIENT.search(str(error or "")) else "deterministic"


def retry_decision(error: object, attempt: int, *, max_same: int = 1) -> tuple[str, float]:
    """('retry', delay) for a transient error within its budget, else ('change', 0)."""
    kind = classify(error)
    if kind == "transient" and attempt <= max_same:
        return "retry", min(4.0, 0.6 * (2 ** max(0, attempt - 1)))
    return "change", 0.0


async def backoff(delay: float) -> None:
    if delay > 0:
        await asyncio.sleep(delay)


# ---------------------------------------------------------------- per-step call budget
class ToolBudget:
    """Caps how many tool calls one step may spend (a runaway loop is a cost, not progress)."""

    def __init__(self, limit: int = 40):
        self.limit = max(1, int(limit))
        self.used = 0

    def spend(self) -> bool:
        self.used += 1
        return self.used <= self.limit

    def left(self) -> int:
        return max(0, self.limit - self.used)


def turn_limit_message(limit: int, korean: bool = True) -> str:
    return (f"이번 단계에서 쓸 수 있는 턴({limit})을 다 썼어요. 지금까지 확인한 것만으로 보고해요."
            if korean else f"Turn limit for this step ({limit}) reached; reporting only what is proven.")


# ---------------------------------------------------------------- completion guard
_FAIL_MARK = re.compile(r"\b(error|failed|실패|못했|없음|not found|denied)\b", re.I)


def completion_issues(steps: list[dict], has_evidence=None) -> list[str]:
    """Why the run is not done. Empty means every completed step carries its own proof."""
    issues: list[str] = []
    for st in steps or []:
        if st.get("status") != "completed":
            continue
        result = str(st.get("result") or "").strip()
        if not result:
            issues.append(f"step {st.get('id')} was marked complete without saying what proved it")
        elif has_evidence is not None and not has_evidence(st):
            issues.append(f"step {st.get('id')} has no tool evidence attached")
        elif _FAIL_MARK.search(result) and not st.get("evidence"):
            issues.append(f"step {st.get('id')} reports a failure inside a completed step")
    return issues


# ---------------------------------------------------------------- call identity (dedupe)
def call_key(tool: str, args: dict, epoch: int = 0, index_epoch: int = 0) -> tuple[str, str]:
    """The identity of one call for duplicate/stuck detection.

    Browser reads shift meaning when the page changes, so their epoch is part of the identity; a
    file_read's identity is only its path, so writing the file and reading it again is a new call.
    """
    key_args = args
    if tool in ("browser_inspect", "browser_extract", "browser_screenshot"):
        key_args = (epoch, args)
    elif tool.startswith("browser_") and isinstance(args, dict) and args.get("index") is not None:
        key_args = (index_epoch, args)
    elif tool == "file_read":
        key_args = {"path": str((args or {}).get("path", ""))}
    try:
        blob = json.dumps(key_args, sort_keys=True, ensure_ascii=False, default=str)
    except Exception:
        blob = str(key_args)
    return tool, blob
