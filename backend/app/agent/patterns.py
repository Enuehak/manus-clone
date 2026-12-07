"""The twenty open-agent projects, and exactly which of their ideas runs here.

PR #20 compared twenty public agent projects and took the patterns that fit this loop. This module is
the index of that work: one entry per project, each pointing at the hook in this codebase that
implements the idea, so "the brains of the twenty are in here" is a fact a test can check instead of a
claim in a document. `verify()` resolves every hook by import and fails for any that went missing.

Only ideas are taken; no external source is copied (see docs/agent-patterns.md for commits and
licences).
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Pattern:
    repo: str
    commit: str
    license: str
    idea: str                      # what the project showed us, in one line
    hooks: tuple[str, ...]         # "module:attr" in this codebase that carries it
    moment: str = ""               # where in a run it fires


PATTERNS: tuple[Pattern, ...] = (
    Pattern("All-Hands-AI/OpenHands", "ac72fb50e0d53d3f45f821bfd9c819b3c7e41161", "MIT",
            "condense old context; judge the goal in a separate session",
            ("app.agent.recovery:compress", "app.agent.metacog:goal_verdict"),
            "context assembly, before the answer"),
    Pattern("FoundationAgents/OpenManus", "3309bf4e416fb1c74b008f3e86494439a31bad53", "MIT",
            "detect a repeated identical response and stop the loop",
            ("app.agent.guard:call_key",),
            "every tool call"),
    Pattern("browser-use/browser-use", "51b3cf3062e88fb3aec5223ef8ec6e47bf58dac9", "MIT",
            "deadline with partial results; act on indexed elements",
            ("app.agent.recovery:Budget", "app.agent.guard:effect_problem"),
            "sandbox tool", ),
    Pattern("huggingface/smolagents", "d70f95ee6f03f670b05db903504b5d4c31d388c2", "Apache-2.0",
            "replan after an observed failure instead of a fixed plan",
            ("app.agent.loop:Runner._replan",),
            "a failed step"),
    Pattern("agent0ai/agent-zero", "a6e41ca5330af21371f15fc62798f09f0393eedb", "MIT",
            "recover long-term memory; compact the chat",
            ("app.agent.metacog:Ledger", "app.agent.recovery:compress"),
            "run start, context assembly"),
    Pattern("cline/cline", "fa6a3452b84b64cf6b04c59aebdb42f1386c540a", "Apache-2.0 (root)",
            "hard context limits that keep the system prompt and the last exchange",
            ("app.agent.context:trim",),
            "every model call"),
    Pattern("Simpleyyt/ai-manus", "23ddf5418f63715650d49c391462aee922b70f39", "MIT",
            "hand the failure itself to the planner so the next plan differs",
            ("app.agent.loop:REPLAN_SYS",),
            "a failed step"),
    Pattern("microsoft/autogen", "8390985108cb1e3881f5f7297765758d8ad2540c", "MIT code",
            "a progress ledger that decides when to change strategy",
            ("app.agent.metacog:decide",),
            "after every failure"),
    Pattern("langchain-ai/langgraph", "c56ad515dfc1d8ebf228aad243cb7c150ada7330", "MIT",
            "a retry policy per error class rather than a blind retry",
            ("app.agent.guard:retry_decision",),
            "a failed tool call"),
    Pattern("block/goose", "fa09753f35bfbfc42686c79b2f7e59268ceb9e56", "Apache-2.0",
            "turn/time budgets with an honest resource-exhausted report",
            ("app.agent.recovery:Budget", "app.agent.guard:turn_limit_message"),
            "whole run, step end"),
    Pattern("SWE-agent/SWE-agent", "3ea751c087f32b16e039a2233dd6eefecef325d5", "MIT",
            "feed the error back into a bounded follow-up attempt",
            ("app.agent.loop:Runner._act",),
            "every turn"),
    Pattern("Aider-AI/aider", "5dc9490bb35f9729ef2c95d00a19ccd30c26339c", "Apache-2.0",
            "a bad edit comes back as an error in the next response",
            ("app.agent.guard:syntax_problem",),
            "after a code file is written"),
    Pattern("crewAIInc/crewAI", "a1628671e92d2983f8636532f59e6c95e4574665", "MIT",
            "validate against the task and re-run with the stated reason, bounded",
            ("app.agent.guard:completion_issues",),
            "before the answer"),
    Pattern("openai/openai-agents-python", "7c8a356e462b141acbf0a1e65804a4dc88188d0b", "MIT",
            "terminate cleanly at the turn limit and say so",
            ("app.agent.guard:turn_limit_message",),
            "step end"),
    Pattern("google/adk-python", "c6e23e1e79444b4d6958646dc655c6af5ad2104c", "Apache-2.0",
            "sliding window with a token cap",
            ("app.agent.context:trim",),
            "every model call"),
    Pattern("OpenInterpreter/open-interpreter", "cc09c2e27612fd23e3247d7e390d53a3a4bcb4d9", "Apache-2.0",
            "a human approval gate before the action it authorises",
            ("app.agent.loop:Runner._take_control", "app.agent.guard:risk"),
            "payment, deletion, verification"),
    Pattern("pydantic/pydantic-ai", "3c33b26bc671a6c4bd9f064cb03fc380eff27394", "MIT",
            "requests and tool calls as a spendable budget",
            ("app.agent.guard:ToolBudget", "app.agent.recovery:Budget.charge"),
            "every turn"),
    Pattern("browserbase/stagehand", "e9c01b35120b944ed9fd92c5b86d1797ec577c87", "MIT",
            "re-select from a fresh snapshot with explicit alternatives",
            ("app.sandbox.browserd:call",),
            "browser actions"),
    Pattern("FoundationAgents/MetaGPT", "11cdf466d042aece04fc6cfd13b28e1a70341b1f", "MIT",
            "bounded think/act rounds per role",
            ("app.agent.loop:Runner._recover",),
            "a failed step"),
    Pattern("continuedev/continue", "5522c6f44ca0ac3528b37244818fbfa39b5af470", "Apache-2.0",
            "count tokens, keep the system prompt and the last interaction",
            ("app.agent.context:trim",),
            "every model call"),
)

BY_REPO = {p.repo: p for p in PATTERNS}


def _resolve(hook: str):
    module, _, attr = hook.partition(":")
    obj = importlib.import_module(module)
    for part in attr.split("."):
        obj = getattr(obj, part)
    return obj


def verify() -> dict:
    """{repo: [missing hooks]} for every entry; empty dict means all twenty are wired."""
    missing: dict[str, list[str]] = {}
    for p in PATTERNS:
        for hook in p.hooks:
            try:
                _resolve(hook)
            except Exception:
                missing.setdefault(p.repo, []).append(hook)
    return missing


def summary() -> list[dict]:
    return [{"repo": p.repo, "idea": p.idea, "hooks": list(p.hooks), "moment": p.moment} for p in PATTERNS]


def count() -> int:
    return len(PATTERNS)


def note(korean: bool = True) -> str:
    """One line the planner prompt carries: the loop's own provenance, in plain words."""
    n = count()
    return (f"이 에이전트는 공개 에이전트 {n}곳의 사고법을 합쳐 만든 것이다: 실패하면 원인을 적어 전략을 바꾸고, "
            "같은 호출을 반복하지 않고, 도구 결과로만 완료를 판정한다."
            if korean else
            f"This agent combines the working habits of {n} open agent projects: diagnose before replanning, "
            "never repeat an identical call, and only accept what a tool result proved.")


__all__ = ["Pattern", "PATTERNS", "BY_REPO", "verify", "summary", "count", "note"]
