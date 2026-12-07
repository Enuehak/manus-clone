"""Run the same hard problems against any checkout using the V2 runner."""
import argparse
import asyncio
import json
import os
import sys
import tempfile
import time
import uuid
from pathlib import Path

from .tasks import PROBLEMS

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "qa" / "capability"))
from checkpoint import completed, record
from run import MODELS, Quota, load_runner, provider

HARNESS = """import json, sys
from pathlib import Path
source, inputs = json.load(sys.stdin)
Path("solution.py").write_text(source, encoding="utf-8")
sys.path.insert(0, "/tmp")
from solution import solve
print(json.dumps([solve(*args) for args in inputs]))
"""


class GraderUnavailable(OSError):
    pass


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False)


async def grade(problem, sbx):
    for path, content in problem.inputs.items():
        if path != "solution.py" and (await sbx.read(path))["content"] != content:
            return False
    if not problem.cases:
        return canonical(json.loads((await sbx.read("answer.json"))["content"])) == canonical(problem.expected)
    inputs, expected = zip(*problem.cases)
    source = (await sbx.read("solution.py"))["content"]
    name = f"hard-grader-{uuid.uuid4().hex}"
    try:
        proc = await asyncio.create_subprocess_exec(
            "docker", "run", "--rm", "--pull=never", "--name", name, "-i",
            "--network=none", "--read-only", "--tmpfs", "/tmp:rw,noexec,nosuid,nodev,size=16m",
            "--workdir", "/tmp", "--user", "65534:65534", "--env", "HOME=/tmp",
            "--cap-drop=ALL", "--security-opt", "no-new-privileges", "--pids-limit", "32",
            "--memory", "128m", "--cpus", "1", "python:3.12-slim",
            "timeout", "-k", "1", "8", "python3", "-IB", "-c", HARNESS,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
    except OSError as exc:
        raise GraderUnavailable(f"could not launch Docker ({type(exc).__name__})") from None
    try:
        output, _ = await asyncio.wait_for(proc.communicate(json.dumps([source, inputs]).encode()), 15)
    except (TimeoutError, asyncio.CancelledError) as exc:
        if proc.returncode is None:
            proc.kill()
        await proc.wait()
        cleanup = await asyncio.create_subprocess_exec(
            "docker", "rm", "-f", name, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        await cleanup.wait()
        if isinstance(exc, TimeoutError):
            raise GraderUnavailable("Docker grader exceeded its host timeout") from None
        raise
    if proc.returncode == 125:
        raise GraderUnavailable("isolated grader unavailable; check Docker and python:3.12-slim")
    return proc.returncode == 0 and canonical(json.loads(output)) == canonical(list(expected))


async def run(args, storage):
    model, kw = provider(args.model)
    os.environ["DATA_DIR"] = storage
    loop = load_runner(args.target)
    from app.db import DB, set_db
    from app.events import streams
    from app.sandbox.base import LocalSandbox

    quota = Quota(args.model)
    seen = completed(args.output, "task")
    with args.output.open("a", encoding="utf-8", buffering=1) as output:
        for problem in PROBLEMS:
            if problem.id in seen or (args.only and problem.id not in args.only):
                continue
            db = DB(str(Path(storage) / f"{problem.id}.db"))
            set_db(db)
            sid = db.create_session()
            scored, reason = False, "answer missing or incorrect"
            unmeasured = ""

            class BenchSandbox(LocalSandbox):
                async def stop(self):
                    nonlocal scored, reason, unmeasured
                    try:
                        scored = await grade(problem, self)
                    except GraderUnavailable as exc:
                        unmeasured = str(exc)
                    except (OSError, ValueError, KeyError) as exc:
                        reason = f"grader: {type(exc).__name__}"
                    finally:
                        await super().stop()

            async def prepare(sbx):
                for path, content in problem.inputs.items():
                    await sbx.write(path, content)

            loop.make_sandbox = BenchSandbox
            runner = loop.Runner(sid, model, llm_kw=kw, thinking_mode=args.mode)
            quota.last_error = ""
            before = quota.calls
            started = time.monotonic()
            try:
                await asyncio.wait_for(runner.run(problem.prompt, prepare=prepare), args.timeout)
            except TimeoutError:
                scored, reason = False, "benchmark deadline"
            finally:
                elapsed = round(time.monotonic() - started, 3)
                streams.drop(sid)
            row = dict(task=problem.id, category=problem.category, model=model, mode=args.mode,
                       success=scored, seconds=elapsed, calls=quota.calls - before,
                       reason="" if scored else quota.last_error or reason)
            if unmeasured:
                row.update(success=None, unmeasured=unmeasured, reason=unmeasured)
            record(output, row, quota)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=MODELS, required=True)
    parser.add_argument("--mode", choices=("fast", "balanced", "deep"), default="deep")
    parser.add_argument("--target", type=Path, default=ROOT)
    parser.add_argument("--timeout", type=float, default=300)
    parser.add_argument("--only", nargs="+", choices=[p.id for p in PROBLEMS])
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="hard-problems-") as storage:
        asyncio.run(run(args, storage))


if __name__ == "__main__":
    main()
