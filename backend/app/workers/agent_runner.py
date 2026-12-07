"""Run one natural-language task on a remote worker, without events or a database.

This is the worker-side counterpart of `agent.loop.Runner._act`: same JSON tool protocol and tool
palette, but no session stream, no steering, no sub-agent nesting. Used by
`app.workers.entrypoint` (GitHub Actions / ssh) and by `app.workers.vps_server`.

The LLM credential comes from the worker's own environment (`MC_WORKER_LLM_*`), never from the
payload that the backend sends.
"""
from __future__ import annotations

import json
import os
import time
import uuid
from typing import Any

from ..config import settings
from ..llm import get_llm
from ..sandbox.base import LocalSandbox
from ..agent.tools import TOOLS, SUBAGENT_TOOLS, observation, run_tool

SYS = ("You are a remote worker for a task agent. You operate a Linux computer. Task: {task}\n"
       "Tools:\n{tools}\nCall exactly ONE tool per turn. Reply JSON "
       '{{"thought": "<=12 words", "tool": name, "args": {{...}}}}. '
       "Never claim an action happened unless a tool result shows it. "
       "When the task is done, call step_complete with the result.")


def llm_from_env() -> tuple[str, dict]:
    """Worker-local model config. Kept out of the dispatch payload on purpose."""
    model = os.environ.get("MC_WORKER_LLM_MODEL", "") or settings.default_model
    kw: dict = {}
    key = os.environ.get("MC_WORKER_LLM_API_KEY", "")
    base = os.environ.get("MC_WORKER_LLM_API_BASE", "")
    if key:
        kw["api_key"] = key
    if base:
        kw["api_base"] = base
    return model, kw


async def run_agent_task(task: str, *, model: str | None = None, model_kw: dict | None = None,
                         max_turns: int | None = None, timeout_seconds: int | None = None,
                         context: str = "") -> dict:
    t0 = time.monotonic()
    deadline = t0 + (timeout_seconds or 900)
    env_model, env_kw = llm_from_env()
    pinned = os.environ.get("MC_WORKER_LLM_MODEL", "")
    if pinned:
        # The worker's operator pinned a model it actually has credentials for; that wins.
        model, model_kw = pinned, env_kw
    elif not model or model == "mock":  # "mock" only exists inside the test backend
        model, model_kw = env_model, env_kw
    else:
        model_kw = model_kw if model_kw is not None else env_kw
    sbx = LocalSandbox("wk" + uuid.uuid4().hex[:8])
    steps: list[dict] = []
    tool_names = [t for t in SUBAGENT_TOOLS if t in TOOLS]
    user = (f"Project context:\n{context[:6000]}\n\nYour sub-task: {task}" if context else task)
    msgs = [{"role": "system", "content": SYS.format(task=task, tools="\n".join(f"- {t}: {TOOLS[t]}" for t in tool_names))},
            {"role": "user", "content": user}]
    try:
        llm = get_llm(model, **(model_kw or {}))
        for turn in range(max_turns or settings.worker_max_turns):
            if time.monotonic() > deadline:
                return {"status": "failed", "error": "worker task timeout", "steps": steps,
                        "elapsed_ms": int((time.monotonic() - t0) * 1000)}
            d = await llm.json(msgs)
            tool, args = d.get("tool", ""), d.get("args") or {}
            if not isinstance(args, dict):
                args = {}
            if tool == "step_complete":
                ok = bool(args.get("success", True))
                return {"status": "completed" if ok else "failed", "result": str(args.get("result", "")),
                        "error": "" if ok else str(args.get("result", "")), "steps": steps, "turns": turn + 1,
                        "elapsed_ms": int((time.monotonic() - t0) * 1000)}
            if tool not in tool_names:
                msgs.append({"role": "assistant", "content": json.dumps(d, ensure_ascii=False)})
                msgs.append({"role": "user", "content": f"Unknown tool {tool!r}. Use one of: {', '.join(tool_names)}."})
                continue
            msgs.append({"role": "assistant", "content": json.dumps(d, ensure_ascii=False)})
            try:
                content = await run_tool(sbx, tool, args, None)
                obs = observation(content)
                steps.append({"tool": tool, "ok": True})
            except Exception as e:
                content, obs = {"error": str(e)}, f"ERROR: {e}"
                steps.append({"tool": tool, "ok": False, "error": str(e)[:300]})
            msgs.append({"role": "user", "content": f"Tool result: {obs}"})
        return {"status": "failed", "error": "turn limit reached", "steps": steps,
                "elapsed_ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:
        return {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}", "steps": steps,
                "elapsed_ms": int((time.monotonic() - t0) * 1000)}
    finally:
        try:
            await sbx.stop()
        except Exception:
            pass


def _shell_argv(command: str, shell: str = "") -> list[str] | None:
    """argv for a shell job, or None for the platform default (`sh -c`; cmd.exe on Windows).

    Windows runners default to PowerShell 7: cmd.exe treats `;` as text, so `a; b` ran only `a` there
    (seen on a real windows-latest run). shell="cmd" keeps cmd.exe; "bash"/"pwsh" pick that shell anywhere.
    """
    import shutil
    want = (shell or "").lower()
    if want in ("", "auto"):
        want = "pwsh" if os.name == "nt" else "sh"
    if want in ("pwsh", "powershell"):
        exe = shutil.which("pwsh") or (shutil.which("powershell") if os.name == "nt" else None)
        if exe:
            # native exit codes are not propagated by -Command on their own
            # exit status of the last command: a failed cmdlet sets only `$?`, a native command also $LASTEXITCODE
            script = command + "\nif (-not $?) { if ($LASTEXITCODE) { exit $LASTEXITCODE } else { exit 1 } }"
            return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", script]
    elif want == "bash":
        exe = shutil.which("bash")
        if exe:
            return [exe, "-c", command]
    return None


_WORKER_SECRET_ENV = frozenset({"MC_WORKER_LLM_API_KEY", "WORKER_CALLBACK_SECRET", "WORKER_TOKEN", "MC_WORKER_PAYLOAD"})


def run_shell_task(command: str, *, timeout_seconds: int = 900, cwd: str = "", shell: str = "") -> dict:
    """Deterministic worker mode: run a command in a scratch dir and capture its tail.

    A scratch dir this function made is removed again in the finally block (the path is not part of the
    result, so nothing can use files left behind); a caller-supplied cwd is left alone.
    """
    import shutil
    import subprocess
    import tempfile
    t0 = time.monotonic()
    own_dir = not cwd
    workdir = cwd or tempfile.mkdtemp(prefix="mc-worker-")
    try:
        argv = _shell_argv(command, shell)
        # the command comes from the job payload: it must not see the worker's own credentials
        env = {k: v for k, v in os.environ.items() if k not in _WORKER_SECRET_ENV}
        p = subprocess.run(argv or command, shell=argv is None, cwd=workdir, env=env, capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=max(1, int(timeout_seconds)))
        out = (p.stdout or "")[-20000:]
        err = (p.stderr or "")[-4000:]
        return {"status": "completed" if p.returncode == 0 else "failed", "exit_code": p.returncode,
                "result": out.strip() or (err.strip() if p.returncode else ""), "stderr": err,
                "error": "" if p.returncode == 0 else f"exit {p.returncode}: {err.strip()[-500:]}",
                "elapsed_ms": int((time.monotonic() - t0) * 1000)}
    except subprocess.TimeoutExpired:
        return {"status": "failed", "error": "shell task timeout", "result": "",
                "elapsed_ms": int((time.monotonic() - t0) * 1000)}
    except Exception as e:
        return {"status": "failed", "error": f"{type(e).__name__}: {str(e)[:300]}", "result": "",
                "elapsed_ms": int((time.monotonic() - t0) * 1000)}
    finally:
        if own_dir:
            shutil.rmtree(workdir, ignore_errors=True)


def run_shell_payload(payload: dict) -> dict:
    """Shell job from a worker payload: `command`, `timeout_seconds`, `shell`, and `workdir: "repo"` (run in the checkout)."""
    cwd = (os.environ.get("MC_WORKER_REPO") or os.environ.get("GITHUB_WORKSPACE") or os.getcwd()) \
        if str(payload.get("workdir") or "") == "repo" else ""
    return run_shell_task(str(payload.get("command") or payload.get("task") or ""),
                          timeout_seconds=int(payload.get("timeout_seconds") or 900),
                          cwd=cwd, shell=str(payload.get("shell") or ""))


async def run_payload(payload: dict) -> dict[str, Any]:
    mode = str(payload.get("mode") or "agent").lower()
    timeout = int(payload.get("timeout_seconds") or 900)
    if mode == "shell":
        return run_shell_payload(payload)
    if mode != "agent":
        return {"status": "failed", "error": f"unknown mode {mode!r}"}
    model = str(payload.get("model") or "") or None
    return await run_agent_task(str(payload.get("task") or ""), model=model,
                                max_turns=int(payload.get("max_turns") or 0) or None,
                                timeout_seconds=timeout, context=str(payload.get("context") or ""))
