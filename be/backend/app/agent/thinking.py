"""How hard the plan-act loop thinks: `fast` | `balanced` | `deep`.

The three levers the UI names (IMG_6996):
  fast     — short plan, no self-check
  balanced — plan, act, verify once          (the default; the behaviour before this module existed)
  deep     — reviews the plan, verifies twice, model thinks

`resolve()` is lenient on purpose: an unknown or missing value falls back to balanced (and to the
THINKING_MODE setting) instead of failing a chat frame.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ThinkingMode:
    name: str
    description: str
    plan_steps: int | None = None   # cap on plan steps; None -> settings.max_steps
    intent: bool = True             # intent-expansion call before planning
    plan_review: bool = True        # plan review pass (deep)
    think_pass: bool = False        # extra per-step reasoning pass and `detail` on thinking events
    verify_rounds: int = 1          # self-check passes per step (0 = none)
    retries: int = 1                # how many times a failed self-check may send the step back


FAST = ThinkingMode(name="fast", description="Short plan, no self-check", plan_steps=3,
                    intent=False, plan_review=False, think_pass=False, verify_rounds=0, retries=0)
BALANCED = ThinkingMode(name="balanced", description="Plan, act, verify once", plan_steps=None,
                        intent=True, plan_review=False, think_pass=False, verify_rounds=1, retries=1)
DEEP = ThinkingMode(name="deep", description="Reviews the plan, verifies twice, model thinks", plan_steps=None,
                    intent=True, plan_review=True, think_pass=True, verify_rounds=2, retries=2)

MODES: dict[str, ThinkingMode] = {m.name: m for m in (FAST, BALANCED, DEEP)}
DEFAULT_MODE = "balanced"


def resolve(value: str | None = None) -> ThinkingMode:
    """`fast`/`balanced`/`deep` (case/space tolerant) -> ThinkingMode; anything else -> balanced."""
    raw = str(value if value is not None else "").strip().lower()
    if not raw:  # no frame value: fall back to the configured default, then balanced
        from ..config import settings
        raw = str(getattr(settings, "thinking_mode", "") or DEFAULT_MODE).strip().lower()
    return MODES.get(raw, MODES[DEFAULT_MODE])


def step_cap(mode: ThinkingMode, max_steps: int) -> int:
    cap = mode.plan_steps or max_steps
    return max(1, min(int(cap), int(max_steps)))
