import asyncio
import json

import pytest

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
