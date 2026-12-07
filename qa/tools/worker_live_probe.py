"""Dispatch real jobs through backend/app/workers/github.py and record the evidence.

  GITHUB_WORKER_REPO=owner/repo GITHUB_WORKER_TOKEN=<actions:write> \
    python qa/tools/worker_live_probe.py --n 1 --runner-os windows-latest --out qa/runs/worker-live.json

Uses the same client the Dispatcher uses (dispatch -> run-name match -> artifact download), so a pass
here is a pass for the production path. The token is read from the environment and never printed.
"""
from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import os
import sys
import time
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "backend"))

from app.workers import github  # noqa: E402
from app.workers.distributed import WorkerNode, build_payload  # noqa: E402

CMD = ('python -c "import platform,sys;print(\'mc-worker-ok\',platform.system(),'
       'platform.release(),sys.version.split()[0])"')


async def one(node: WorkerNode, runner_os: str, command: str, ref: str) -> dict:
    job_id = "probe" + uuid.uuid4().hex[:11]
    payload = build_payload("live probe", job_id=job_id, mode="shell", command=command,
                            timeout_seconds=300, callback=False, runner_os=runner_os)
    t0 = time.monotonic()
    try:
        res = await github.submit(node, payload, wait=True, timeout=1500)
        err = ""
    except Exception as e:  # keep the failure as evidence
        res, err = {}, f"{type(e).__name__}: {e}"
    wall = round(time.monotonic() - t0, 1)
    body = json.dumps(res, ensure_ascii=False, sort_keys=True).encode()
    return {"job_id": job_id, "runner_os": runner_os, "ref": ref, "wall_seconds": wall, "error": err,
            "result_sha256_canonical": hashlib.sha256(body).hexdigest() if res else "", "result": res}


async def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=1)
    ap.add_argument("--runner-os", default="windows-latest")
    ap.add_argument("--command", default=CMD)
    ap.add_argument("--ref", default=os.environ.get("GITHUB_WORKER_REF", "main"))
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    node = WorkerNode(id="gha", kind="github", endpoint=os.environ["GITHUB_WORKER_REPO"],
                      token=os.environ["GITHUB_WORKER_TOKEN"], max_concurrency=a.n,
                      options={"ref": a.ref, "poll_interval": 4})
    t0 = time.monotonic()
    rows = await asyncio.gather(*[one(node, a.runner_os, a.command, a.ref) for _ in range(a.n)])
    out = {"n": a.n, "total_wall_seconds": round(time.monotonic() - t0, 1),
           "completed": sum(1 for r in rows if r["result"].get("status") == "completed"), "jobs": rows}
    text = json.dumps(out, ensure_ascii=False, indent=1)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    print(text)
    return 0 if out["completed"] == a.n else 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
