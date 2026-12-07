"""How hard the plan-act loop thinks: `instant` | `fast` | `balanced` | `deep` | `max`.

Five depths, the way a person chooses how hard to think before answering:

  instant  — answer straight away: one short step, no intent pass, no self-check
  fast     — short plan, no self-check
  balanced — plan, act, verify once                (the default)
  deep     — reviews the plan, verifies twice, model thinks before acting
  max      — deep plus metacognition on every turn, a goal check before answering, 3 verifications

The two middle names (`fast`/`balanced`/`deep`) are the original three and stay valid: an old client,
a stored preference or a test that sends `deep` still gets `deep`, and an unknown value still falls
back to balanced instead of failing a chat frame.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThinkingMode:
    name: str
    description: str
    level: int = 3                  # 1 (instant) .. 5 (max): the meter the picker draws
    plan_steps: int | None = None   # cap on plan steps; None -> settings.max_steps
    intent: bool = True             # intent-expansion call before planning
    plan_review: bool = True        # plan review pass (deep)
    think_pass: bool = False        # extra per-step reasoning pass and `detail` on thinking events
    verify_rounds: int = 1          # self-check passes per step (0 = none)
    retries: int = 1                # how many times a failed self-check may send the step back
    metacognition: bool = True      # verified/assumed/unverified line before acting and on failure
    deep_meta: bool = False         # a model pass over that state before changing strategy
    goal_check: bool = False        # goal judgment against the success criteria before answering


INSTANT = ThinkingMode(name="instant", description="One step, answer straight away", level=1,
                       plan_steps=1, intent=False, plan_review=False, think_pass=False,
                       verify_rounds=0, retries=0, metacognition=False)
FAST = ThinkingMode(name="fast", description="Short plan, no self-check", level=2,
                    plan_steps=3, intent=False, plan_review=False, think_pass=False,
                    verify_rounds=0, retries=0, metacognition=True)
BALANCED = ThinkingMode(name="balanced", description="Plan, act, verify once", level=3, plan_steps=None,
                        intent=True, plan_review=False, think_pass=False, verify_rounds=1, retries=1,
                        metacognition=True)
DEEP = ThinkingMode(name="deep", description="Reviews the plan, verifies twice, model thinks", level=4,
                    plan_steps=None, intent=True, plan_review=True, think_pass=True, verify_rounds=2,
                    retries=2, metacognition=True, deep_meta=True, goal_check=True)
MAX = ThinkingMode(name="max", description="Metacognition every turn, goal check, verifies three times", level=5,
                   plan_steps=None, intent=True, plan_review=True, think_pass=True, verify_rounds=3,
                   retries=3, metacognition=True, deep_meta=True, goal_check=True)

MODES: dict[str, ThinkingMode] = {m.name: m for m in (INSTANT, FAST, BALANCED, DEEP, MAX)}
ORDER = (INSTANT, FAST, BALANCED, DEEP, MAX)
DEFAULT_MODE = "balanced"

# what the old three-tier clients sent, and the depth now closest to it
_ALIASES = {"instant": "instant", "즉답": "instant", "fast": "fast", "빠르게": "fast", "quick": "fast",
            "balanced": "balanced", "균형": "balanced", "default": "balanced", "normal": "balanced",
            "deep": "deep", "깊게": "deep", "max": "max", "maximum": "max", "최대": "max"}


def resolve(value: str | None = None) -> ThinkingMode:
    """A mode name (case/space tolerant) -> ThinkingMode; anything else -> balanced.

    An empty value falls back to the configured default, then to balanced, so a chat frame without
    `thinking_mode` behaves the same as before the five depths existed.
    """
    raw = str(value if value is not None else "").strip().lower()
    if not raw:  # no frame value: fall back to the configured default, then balanced
        from ..config import settings
        raw = str(getattr(settings, "thinking_mode", "") or DEFAULT_MODE).strip().lower()
    return MODES.get(_ALIASES.get(raw, raw), MODES[DEFAULT_MODE])


def of_level(level: int) -> ThinkingMode:
    return ORDER[max(0, min(len(ORDER) - 1, int(level) - 1))]


def escalate(mode: ThinkingMode) -> ThinkingMode:
    """One depth deeper (instant -> fast -> balanced -> deep -> max); `max` stays `max`.

    Metacognition uses this when an attempt failed and the current depth has no more levers.
    """
    return of_level(mode.level + 1)


def step_cap(mode: ThinkingMode, max_steps: int) -> int:
    cap = mode.plan_steps or max_steps
    return max(1, min(int(cap), int(max_steps)))


def catalogue() -> list[dict]:
    """The five depths for an API client that asks what it may send."""
    return [{"id": m.name, "level": m.level, "description": m.description,
             "metacognition": m.metacognition, "goal_check": m.goal_check} for m in ORDER]
