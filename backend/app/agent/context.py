"""Keeping the half of a long conversation that matters.

A run gets long: intent expansion, a plan, several steps, tool observations of a few KB each, steering
messages that arrive mid-task. Two things must survive all of it:

  * **pinned context** — the request itself, the constraints the user stated (amounts, dates, "not
    this", "only free shipping"), every steering message, and the facts a tool has proved. It is
    re-rendered into every step prompt and is never summarised away.
  * **a summary that only shortens what is safe to shorten** — old observations are cut around it,
    newest first, and the user's own instructions are quoted rather than paraphrased.

`trim()` is the one compaction path used by the loop (`loop._bounded_messages`) and the agent's own
context assembly; `recovery.compress` is the same idea with a hard token budget.
"""
from __future__ import annotations

import re

# a sentence that carries a constraint the agent must not lose: a number, a date, a negation, a "only"
_PIN = re.compile(
    r"(?:하지\s*(?:마|말)|안\s*돼|금지|빼고|제외|만\s|오직|전용|무료|배송형|페이백|선결제|얼굴|성인|질환|"
    r"까지|이내|안에|이전|이후|\d{1,3}(?:,\d{3})*\s*(?:원|만원|개|건|명|매|장|초|분|시간|일|주|개월)|"
    r"\d{4}-\d{1,2}-\d{1,2}|\d{1,2}\s*월\s*\d{1,2}\s*일|"
    r"\bnot\b|\bonly\b|\bwithout\b|\bbefore\b|\bafter\b|\bwithin\b|\bat most\b|\bexactly\b|\bdon'?t\b)",
    re.I)
_SENT = re.compile(r"[^.!?\n。！？]+[.!?\n。！？]?")
_ROOM = 120


def constraints(text: object, limit: int = 6) -> list[str]:
    """The sentences in the user's own words that carry a constraint."""
    out: list[str] = []
    for sentence in _SENT.findall(str(text or "")):
        s = " ".join(sentence.split())
        if len(s) < 4 or len(s) > 220 or not _PIN.search(s):
            continue
        if s not in out:
            out.append(s)
    return out[-limit:]


class Pinned:
    """The part of a run that must never be compressed."""

    def __init__(self, request: str = "", korean: bool = False):
        self.request = str(request or "").strip()[:400]
        self.korean = korean
        self.constraint_lines: list[str] = constraints(request)
        self.steering: list[str] = []
        self.facts: list[str] = []          # proved by a tool result
        self.criteria = ""

    def add_steering(self, text: object) -> None:
        s = " ".join(str(text or "").split())[:300]
        if s and s not in self.steering:
            self.steering = (self.steering + [s])[-8:]
            for c in constraints(s):
                if c not in self.constraint_lines:
                    self.constraint_lines = (self.constraint_lines + [c])[-8:]

    def add_fact(self, text: object) -> None:
        s = " ".join(str(text or "").split())[:200]
        if s and s not in self.facts:
            self.facts = (self.facts + [s])[-6:]

    def empty(self) -> bool:
        return not (self.request or self.constraint_lines or self.steering or self.facts or self.criteria)

    def block(self, limit: int = 1600) -> str:
        """The block a step prompt starts from. Bounded, and the constraints come first."""
        ko = self.korean
        rows: list[str] = []
        if self.request:
            rows.append(("요청: " if ko else "Request: ") + self.request)
        if self.criteria:
            rows.append(("끝난 기준: " if ko else "Done means: ") + self.criteria[:300])
        if self.constraint_lines:
            rows.append(("지켜야 할 조건: " if ko else "Constraints: ")
                        + " / ".join(self.constraint_lines[-6:]))
        if self.steering:
            rows.append(("실행 중 지시(우선): " if ko else "Steering (wins): ")
                        + " / ".join(self.steering[-4:]))
        if self.facts:
            rows.append(("도구로 확인된 것: " if ko else "Proved so far: ")
                        + " / ".join(self.facts[-4:]))
        out = "\n".join(rows)
        return out[:limit]


def _size(messages: list[dict]) -> int:
    return sum(len(str(m.get("content", ""))) for m in messages or [])


def trim(messages: list[dict], budget: int = 12000, pinned: Pinned | None = None,
         keep_recent: int = 4) -> list[dict]:
    """Bound a model call's messages without losing the system prompt, the first instruction or the
    user's latest instruction. Older observations are shortened into one quoted summary."""
    messages = list(messages or [])
    if _size(messages) <= budget or len(messages) < 4:
        return messages
    head = messages[:2]
    tail: list[dict] = []
    left = max(2000, budget - _size(head) - 1600)
    for m in reversed(messages[2:]):
        content = str(m.get("content", ""))
        if len(content) > left and tail:
            break
        tail.append({**m, "content": content[:left]})
        left -= len(tail[-1]["content"])
        if left <= 0:
            break
    old = messages[2:len(messages) - len(tail)] if tail else messages[2:]
    anchors: list[str] = []
    for m in old:
        text = str(m.get("content", ""))
        if text.startswith(("Tool result:", "New instruction from user", "Verifier found", "META", "GOAL_CHECK")):
            anchors.append(text[:260])
        elif _PIN.search(text):                      # a constraint stated along the way
            anchors.append(text[:200])
        if len(anchors) >= 14:
            break
    keep_pinned = bool(pinned and not pinned.empty() and pinned.constraint_lines)
    header = ("Earlier observations were compacted; workspace state is retained. "
              "The user's instructions below are quoted, not paraphrased.")
    if keep_pinned:
        header += "\nPinned: " + " / ".join(pinned.constraint_lines[-4:])
    summary = {"role": "user", "content": header + "\n" + "\n".join(anchors)[-1400:]}
    return [*head, summary, *reversed(tail)] if tail else [*head, summary]
