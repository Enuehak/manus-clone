import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest


@pytest.fixture
def benchmark(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "qa/capability"))
    import checkpoint
    import run
    return checkpoint, run


def test_checkpoint_resumes_unmeasured_item(benchmark, tmp_path):
    checkpoint, _ = benchmark
    path = tmp_path / "items.jsonl"
    with path.open("a") as out:
        checkpoint.record(out, {"id": 1, "success": False}, SimpleNamespace(blocked=""))
        with pytest.raises(SystemExit) as interrupted:
            checkpoint.record(out, {"id": 2, "success": False},
                              SimpleNamespace(blocked="HTTP 429 (retryable quota)"))
        assert interrupted.value.code == 75
        assert checkpoint.completed(path, "id") == {1}
        checkpoint.record(out, {"id": 2, "success": True}, SimpleNamespace(blocked=""))
    assert checkpoint.completed(path, "id") == {1, 2}


@pytest.mark.parametrize("message, expected, calls", [
    ("Limit reached for requests per day", "HTTP 429 (daily quota)", 1),
    ("Limit reached for tokens per minute", "HTTP 429 (retryable quota)", 3),
])
def test_quota_distinguishes_daily_limit_from_transient_throttling(benchmark, monkeypatch, message, expected, calls):
    _, run = benchmark
    import litellm

    class Limit(RuntimeError):
        status_code = 429
        response = SimpleNamespace(headers={"retry-after": "7"})

    async def complete(**kwargs):
        raise Limit(message)

    sleeps = []

    async def sleep(delay):
        sleeps.append(delay)

    monkeypatch.setattr(litellm, "acompletion", complete)
    monkeypatch.setattr(run.asyncio, "sleep", sleep)
    monkeypatch.setattr(run.time, "monotonic", lambda: 100)
    quota = run.Quota("groq")
    with pytest.raises(RuntimeError, match=r"HTTP 429"):
        asyncio.run(quota.complete())
    assert quota.blocked == expected and quota.calls == calls
    assert sleeps == ([0] if calls == 1 else [0, 7, 7])
