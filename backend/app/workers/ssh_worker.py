"""SSH worker: run the worker entrypoint on a VPS that has no HTTP service, over ssh.

Safety: the host, user and port come from operator config and are validated against a strict
pattern (no leading '-', so nothing can be smuggled in as an ssh option); the remote command is a
fixed argv built from settings.worker_script; the payload travels on stdin, never in argv (visible
in `ps` on the remote host) and never in the command line of the local process.

Requires key-based auth on the remote side (`BatchMode=yes` fails instead of prompting) and
`StrictHostKeyChecking=accept-new` so the first connection pins the host key.
"""
from __future__ import annotations

import asyncio
import json
import re
from typing import Optional

from ..config import settings
from .errors import WorkerConfigError, WorkerError, WorkerTimeout

# Test seam: tests monkeypatch this with a coroutine (argv, stdin, timeout) -> (exit_code, stdout, stderr).
_run: Optional[object] = None

_HOST_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9._:-]{0,253})$")
_USER_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9_.-]{0,31}$")
_SCRIPT_RE = re.compile(r"^[A-Za-z0-9_./-]{1,200}$")


def _target(node) -> tuple[str, str, int]:
    host = (node.options or {}).get("host") or node.endpoint
    user = (node.options or {}).get("user") or ""
    port = int((node.options or {}).get("port") or 22)
    host = str(host or "").strip()
    if not _HOST_RE.match(host) or host.startswith("-"):
        raise WorkerConfigError(f"ssh worker {node.id}: invalid host")
    if not _USER_RE.match(user or ""):
        raise WorkerConfigError(f"ssh worker {node.id}: invalid or missing user")
    if not (0 < port < 65536):
        raise WorkerConfigError(f"ssh worker {node.id}: invalid port")
    return user, host, port


def _argv(node, remote_cmd: str) -> list[str]:
    user, host, port = _target(node)
    return ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new",
            "-o", "ConnectTimeout=10", "-o", "ServerAliveInterval=15", "-p", str(port),
            f"{user}@{host}", remote_cmd]


def script_path() -> str:
    p = settings.worker_script
    if not _SCRIPT_RE.match(p or ""):
        raise WorkerConfigError("WORKER_SCRIPT must be an absolute path without shell metacharacters")
    return p


async def _default_run(argv: list[str], stdin: bytes, timeout: float) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(*argv, stdin=asyncio.subprocess.PIPE,
                                                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    try:
        out, err = await asyncio.wait_for(proc.communicate(stdin), timeout)
    except asyncio.TimeoutError:
        proc.kill()
        raise WorkerTimeout("ssh: remote command timed out") from None
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


async def _exec(argv: list[str], stdin: bytes, timeout: float) -> tuple[int, str, str]:
    fn = _run or _default_run
    return await fn(argv, stdin, timeout)  # type: ignore[operator]


async def health(node, timeout: float | None = None) -> dict:
    argv = _argv(node, "true")
    code, out, err = await _exec(argv, b"", timeout or settings.worker_ssh_timeout)
    if code != 0:
        raise WorkerError(f"ssh health: exit {code} {err.strip()[:160]}")
    return {"ok": True}


async def submit(node, payload: dict, *, wait: bool = True, timeout: float | None = None) -> dict:
    if not wait:
        raise WorkerConfigError("ssh workers are synchronous; dispatch with wait=True")
    cmd = f"python3 {script_path()} --stdin --result-stdout"
    argv = _argv(node, cmd)
    body = json.dumps(payload, ensure_ascii=False).encode()
    code, out, err = await _exec(argv, body, timeout or settings.worker_dispatch_timeout)
    result = _parse(out)
    if result is None:
        raise WorkerError(f"ssh worker {node.id}: no result marker (exit {code}) {err.strip()[-300:]}".strip())
    result.setdefault("job_id", payload["job_id"])
    result["worker"] = node.id
    if code != 0 and result.get("status") == "completed":
        result = {"status": "failed", "error": f"ssh exit {code}: {err.strip()[-300:]}", "job_id": payload["job_id"]}
    return result


def _parse(stdout: str) -> Optional[dict]:
    line = next((l for l in reversed(stdout.splitlines()) if l.startswith("__MC_RESULT__")), None)
    if not line:
        return None
    try:
        data = json.loads(line[len("__MC_RESULT__"):])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    st = str(data.get("status", "completed")).lower()
    if st not in ("completed", "failed", "error"):
        return None
    return {"status": "completed" if st == "completed" else "failed", "result": data.get("result", ""),
            "error": str(data.get("error", ""))[:800], "elapsed_ms": data.get("elapsed_ms")}
