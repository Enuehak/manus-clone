"""GitHub Actions worker: dispatch a `workflow_dispatch` run, follow it, collect the result artifact.

Protocol with `.github/workflows/worker-dispatch.yml`:
  inputs: job_id, session_id, payload (JSON string), callback_url
  the run sets `run-name: worker-<job_id>` so the dispatch can be matched without extra API scopes;
  the job uploads `worker-result-<job_id>` (result.json) and, when a callback URL is configured,
  POSTs the same envelope back to the backend.

Credentials: the token is passed only in the Authorization header; it never appears in the payload,
in an exception message or in a status dict (`security.redact` covers the last two).
"""
from __future__ import annotations

import asyncio
import io
import json
import time
import zipfile
from typing import Any, Optional

import httpx

from ..config import settings
from .errors import WorkerConfigError, WorkerError, WorkerTimeout
from .security import mask_secret

API = "https://api.github.com"
# Test seam: tests monkeypatch this with httpx.MockTransport.
_transport: Optional[httpx.AsyncBaseTransport] = None
_DOWNLOAD_HOSTS = ("api.github.com", "github.com", "objects.githubusercontent.com", "githubusercontent.com")


def _token(node) -> str:
    return node.token or settings.github_token


def _repo(node) -> str:
    return node.endpoint or settings.github_repo


def _wf(node) -> str:
    return (node.options or {}).get("workflow") or settings.github_workflow


def _ref(node) -> str:
    return (node.options or {}).get("ref") or settings.github_ref


def _poll(node) -> float:
    return float((node.options or {}).get("poll_interval") or settings.worker_poll_interval)


def _client(token: str, timeout: float) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=_transport, timeout=timeout, trust_env=False, follow_redirects=False,
                             headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                      "X-GitHub-Api-Version": "2022-11-28",
                                      "User-Agent": "manus-clone-worker/1"})


def _body(resp: httpx.Response, limit: int = 200) -> str:
    try:
        return resp.text[:limit]
    except Exception:
        return ""


def _raise_for(resp: httpx.Response, what: str) -> None:
    if resp.status_code in (200, 201, 202, 204):
        return
    hint = {401: "token rejected", 403: "token lacks actions:write (or rate limited)",
            404: "repo/workflow not found or token cannot write", 422: "workflow input rejected"}.get(resp.status_code, "")
    body = _body(resp)
    raise WorkerError(f"{what}: HTTP {resp.status_code}{(' ' + hint) if hint else ''} {body}".strip()[:400])


async def health(node, timeout: float | None = None) -> dict:
    """Cheap authenticated probe: does this token see this workflow?"""
    repo, wf, token = _repo(node), _wf(node), _token(node)
    if not (repo and wf and token):
        raise WorkerConfigError("github worker needs a repo (owner/repo) and a token")
    async with _client(token, timeout or settings.worker_health_timeout) as c:
        r = await c.get(f"{API}/repos/{repo}/actions/workflows/{wf}")
    if r.status_code != 200:
        raise WorkerError(f"github health: HTTP {r.status_code} {_body(r, 120)}".strip())
    d = r.json()
    return {"ok": True, "workflow": d.get("name") or wf, "state": d.get("state", "")}


def _inputs(payload: dict) -> dict:
    """workflow_dispatch inputs must all be strings; keep the JSON compact for the 65 535-char cap."""
    return {"job_id": str(payload["job_id"]), "session_id": str(payload.get("session_id", "")),
            "payload": json.dumps(payload, ensure_ascii=False, separators=(",", ":")),
            "callback_url": str(payload.get("callback_url", "")),
            "runner_os": str(payload.get("runner_os", ""))}


def _with_runner_os(node, payload: dict) -> dict:
    """runs-on label: node option > payload > GITHUB_WORKER_RUNNER_OS (default windows-latest)."""
    p = dict(payload)
    if not p.get("runner_os"):
        p["runner_os"] = (node.options or {}).get("runner_os") or settings.github_runner_os or "windows-latest"
    return p


async def submit(node, payload: dict, *, wait: bool = True, timeout: float | None = None) -> dict:
    """Dispatch one run. wait=False returns as soon as GitHub accepted the dispatch (202/204)."""
    repo, wf, token, ref = _repo(node), _wf(node), _token(node), _ref(node)
    if not (repo and wf and token):
        raise WorkerConfigError("github worker needs a repo (owner/repo) and a token")
    payload = _with_runner_os(node, payload)
    deadline = time.monotonic() + (timeout or settings.worker_github_timeout)
    job_id = payload["job_id"]
    async with _client(token, max(15.0, min(60.0, deadline - time.monotonic()))) as c:
        r = await c.post(f"{API}/repos/{repo}/actions/workflows/{wf}/dispatches",
                         json={"ref": ref, "inputs": _inputs(payload)})
        _raise_for(r, "github dispatch")
        if not wait:
            return {"status": "accepted", "job_id": job_id, "worker": node.id,
                    "note": "workflow_dispatch accepted; result arrives by callback/artifact"}

        run_id = await _find_run(c, repo, wf, job_id, deadline, _poll(node))
        run = await _wait_run(c, repo, run_id, deadline, _poll(node))
        if (run.get("conclusion") or "") != "success":
            raise WorkerError(f"github run {run_id} concluded {run.get('conclusion') or run.get('status')}")
        result = await _artifact(c, repo, run_id, job_id)
        result.setdefault("status", "completed")
        result["worker"] = node.id
        result["job_id"] = job_id
        result["run_id"] = run_id
        return result


async def _find_run(c: httpx.AsyncClient, repo: str, wf: str, job_id: str, deadline: float, poll: float) -> int:
    titles = {f"worker-{job_id}", job_id}
    last: list = []
    while time.monotonic() < deadline:
        r = await c.get(f"{API}/repos/{repo}/actions/workflows/{wf}/runs",
                        params={"event": "workflow_dispatch", "per_page": 20})
        _raise_for(r, "github list runs")
        runs = r.json().get("workflow_runs") or []
        last = runs
        for run in runs:
            if str(run.get("display_title", "")) in titles or str(run.get("name", "")) in titles:
                return int(run["id"])
        await asyncio.sleep(poll)
    raise WorkerTimeout(f"github dispatch: run for {job_id} never appeared ({len(last)} recent runs seen)")


async def _wait_run(c: httpx.AsyncClient, repo: str, run_id: int, deadline: float, poll: float) -> dict:
    while time.monotonic() < deadline:
        r = await c.get(f"{API}/repos/{repo}/actions/runs/{run_id}")
        _raise_for(r, "github get run")
        run = r.json()
        if run.get("status") == "completed":
            return run
        await asyncio.sleep(poll)
    raise WorkerTimeout(f"github run {run_id} did not finish before the deadline")


async def _artifact(c: httpx.AsyncClient, repo: str, run_id: int, job_id: str) -> dict:
    r = await c.get(f"{API}/repos/{repo}/actions/runs/{run_id}/artifacts")
    _raise_for(r, "github list artifacts")
    name = f"worker-result-{job_id}"
    art = next((a for a in (r.json().get("artifacts") or []) if a.get("name") == name), None)
    if not art:
        return {"status": "completed", "result": "", "note": f"run succeeded but artifact {name} is missing"}
    url = art.get("archive_download_url") or f"{API}/repos/{repo}/actions/artifacts/{art['id']}/zip"
    resp = await c.get(url)
    if resp.status_code in (301, 302, 303, 307, 308):
        loc = resp.headers.get("location", "")
        host = httpx.URL(loc).host if loc else ""
        if not any(host == h or host.endswith("." + h) for h in _DOWNLOAD_HOSTS):
            raise WorkerError(f"github artifact redirect to unexpected host {host!r}")
        resp = await c.get(loc, headers={"Authorization": ""})
    _raise_for(resp, "github download artifact")
    try:
        with zipfile.ZipFile(io.BytesIO(resp.content)) as z:
            names = [n for n in z.namelist() if n.endswith("result.json")]
            if not names:
                return {"status": "completed", "result": resp.content[:2000].decode(errors="replace")}
            data: Any = json.loads(z.read(names[0]).decode())
    except (zipfile.BadZipFile, ValueError) as e:
        raise WorkerError(f"github artifact is not a readable result bundle: {type(e).__name__}")
    if not isinstance(data, dict):
        data = {"status": "completed", "result": data}
    if data.get("error"):
        raise WorkerError(str(data["error"])[:800])
    data.setdefault("status", "completed")
    return data


def public_token(token: str) -> str:
    return mask_secret(token)
