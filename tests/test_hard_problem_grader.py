import asyncio
import json
from types import SimpleNamespace

import pytest

from qa.hard_problems import run as benchmark
from qa.hard_problems.run import grade
from qa.hard_problems.tasks import code


@pytest.mark.parametrize("returncode", [0, 125])
def test_hidden_cases_only_execute_in_isolated_container(monkeypatch, returncode):
    source = "def solve(n): return n + 1"
    problem = code("example", "Add one", [((41,), 42)])

    class Sandbox:
        async def read(self, path):
            assert path == "solution.py"
            return {"content": source}

    class Process:
        async def communicate(self, payload):
            assert json.loads(payload) == [source, [[41]]]
            return b"[42]", None

    async def start(*argv, **kwargs):
        assert argv[:2] == ("docker", "run")
        assert {"--network=none", "--read-only", "--pull=never", "--cap-drop=ALL"} <= set(argv)
        assert argv[argv.index("--user") + 1] == "65534:65534"
        assert argv[argv.index("--env") + 1] == "HOME=/tmp"
        assert not {"-v", "--volume", "--mount", "--env-file"}.intersection(argv)
        assert source not in argv and kwargs["stdin"] == asyncio.subprocess.PIPE
        proc = Process()
        proc.returncode = returncode
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    if returncode:
        with pytest.raises(OSError, match="isolated grader unavailable"):
            asyncio.run(grade(problem, Sandbox()))
    else:
        assert asyncio.run(grade(problem, Sandbox()))


@pytest.mark.parametrize("not_started", [125, FileNotFoundError])
def test_grader_unavailability_checkpoints_unmeasured_and_retries(monkeypatch, tmp_path, not_started):
    from app import db
    from app.sandbox import base

    problem = code("example", "Add one", [((41,), 42)])
    launches = []

    class Sandbox:
        async def read(self, path):
            assert path == "solution.py"
            return {"content": "def solve(n): return n + 1"}

        async def stop(self):
            pass

    class Runner:
        def __init__(self, *args, **kwargs):
            pass

        async def run(self, *args, **kwargs):
            await loop.make_sandbox().stop()

    async def start(*argv, **kwargs):
        launches.append(argv[:2])
        if len(launches) == 1 and not_started is FileNotFoundError:
            raise FileNotFoundError

        async def communicate(payload):
            return b"", None

        return SimpleNamespace(returncode=not_started if len(launches) == 1 else 1, communicate=communicate)

    loop = SimpleNamespace(Runner=Runner)
    monkeypatch.setattr(benchmark, "PROBLEMS", [problem])
    monkeypatch.setattr(benchmark, "provider", lambda _: ("mock", {}))
    monkeypatch.setattr(benchmark, "load_runner", lambda _: loop)
    monkeypatch.setattr(benchmark, "Quota", lambda _: SimpleNamespace(calls=0, blocked=""))
    monkeypatch.setattr(base, "LocalSandbox", Sandbox)
    monkeypatch.setattr(db, "_db", db._db)
    monkeypatch.setattr(asyncio, "create_subprocess_exec", start)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    args = SimpleNamespace(model="local", mode="deep", output=tmp_path / "checkpoint.jsonl",
                           target=tmp_path, only=None, timeout=1)

    for _ in range(3):
        asyncio.run(benchmark.run(args, str(tmp_path)))

    first, second = [json.loads(line) for line in args.output.read_text().splitlines()]
    assert first["success"] is None
    assert first["unmeasured"] == first["reason"] and "Docker" in first["reason"]
    assert second["success"] is False and not second.get("unmeasured")
    assert launches == [("docker", "run")] * 2
