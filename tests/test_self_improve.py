import asyncio
from pathlib import Path
import shutil
import sys

import pytest
from fastapi.testclient import TestClient

from app.config import settings
from app.db import DB
from app.main import app
from app.ops import bugs, self_improve as improve


@pytest.fixture
def db(monkeypatch):
    db = DB(":memory:")
    monkeypatch.setattr(improve, "get_db", lambda: db)
    monkeypatch.setattr(bugs, "get_db", lambda: db)
    monkeypatch.setattr("app.personal.get_db", lambda: db)
    return db


def test_encrypted_credential_and_frontend_intake(db, monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "data_dir", str(tmp_path))
    monkeypatch.setattr(settings, "app_token", "test-app-auth")
    secret = "synthetic-value-do-not-store-plaintext"
    with TestClient(app, headers={"Authorization": "Bearer test-app-auth"}) as client:
        path = "/api/v1/settings/self-improve"
        assert client.put(path + "/github-key", json={"token": secret}).json() == {"configured": True}
        assert secret.encode() not in db.x("SELECT value FROM personal_settings")[0]["value"]
        assert improve.github_token() == secret
        assert secret not in client.get(path).text
        for _ in range(2):
            assert client.post("/api/v1/frontend-errors", json={"kind": "TypeError", "message": secret}).status_code == 202
        response = client.get("/api/v1/settings/bugs")
        assert secret not in response.text
        assert response.json()["bugs"][0]["occurrences"] == 2


@pytest.mark.parametrize("mode", ["pr", "patch", "unreproducible"])
def test_collected_functional_bug_reproduced_then_fixed(db, tmp_path, mode):
    remote = tmp_path / "remote.git"
    local = tmp_path / "seed"
    improve.git(tmp_path, "init", "--bare", "-b", "main", str(remote))
    improve.git(tmp_path, "clone", str(remote), str(local))
    planted = "def total(n):\n    return n - 1\n"
    for name, content in {
        "backend/app/math_demo.py": planted,
        "tests/test_existing.py": "def test_existing():\n    assert True\n",
        "frontend/index.html": "<p>demo</p>",
    }.items():
        file = local / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(content)
    improve.git(local, "add", "--", "backend", "frontend", "tests")
    improve.git(local, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "-m", "Seed")
    improve.git(local, "push", "origin", "main")
    calls = []

    class MockModel:
        async def json(self, messages):
            if "new tests" in messages[0]["content"]:
                calls.append("reproduce")
                expect = 1 if mode == "unreproducible" else 3
                return {"files": {"tests/test_self_fix_math.py":
                                  "from backend.app.math_demo import total\n\n"
                                  f"def test_total():\n    assert total(2) == {expect}\n"}}
            calls.append("edit")
            return {"files": {"backend/app/math_demo.py": "def total(n):\n    return n + 1\n"}}

    class FixtureChecks:
        def run(self, repo, test=None):
            proc = improve.command([sys.executable, "-m", "pytest", test or "tests", "-q",
                                    "--junitxml=report.xml"], repo, extra_env={"PYTHONDONTWRITEBYTECODE": "1"})
            build = 0
            if not test:
                vite = Path(__file__).resolve().parents[1] / "frontend/node_modules/vite/bin/vite.js"
                if shutil.which("node") and vite.is_file():
                    build = improve.command(["node", str(vite), "build"], repo / "frontend").returncode
            packet = type("Packet", (), {"returncode": 0, "stdout": (
                f"{proc.returncode} {build}\n".encode() + (repo / "report.xml").read_bytes())})
            return improve.parse_score(packet)

    class FakeGitHub:
        def publish(self, repo, remote, base, branch, before, after, automerge):
            assert before.failed == 1 and after.failed == 0
            assert base == "main" and branch.startswith("manus-improve/") and not automerge
            improve.git(repo, "push", remote, f"HEAD:refs/heads/{branch}")
            return "https://github.com/fixture/repo/pull/1", "pr"

    bugs.record("task", "step_failed", "backend/app/math_demo.py", impact=True)
    bugs.record("task", "step_failed", "backend/app/math_demo.py", impact=True)
    bug, = bugs.list_bugs()["bugs"]
    assert bug["occurrences"] == 2 and bug["status"] == "new"
    db.x("INSERT INTO improvement_attempts(id,started,status) VALUES('id',0,'running')")
    status, proposal = asyncio.run(improve.attempt(
        "id", str(remote), "main", improve.Editor(MockModel()), FixtureChecks(),
        FakeGitHub() if mode == "pr" else None, patch_dir=tmp_path / "patches", bug=bug))
    assert status == mode
    assert (local / "backend/app/math_demo.py").read_text() == planted
    assert improve.git(remote, "show", "main:backend/app/math_demo.py").decode() == planted
    if mode == "pr":
        assert bugs.list_bugs()["bugs"][0]["status"] == "fix_pr"
        assert b"return n + 1" in improve.git(remote, "show", "manus-improve/id:backend/app/math_demo.py")
    elif mode == "patch":
        assert b"return n + 1" in (tmp_path / "patches" / proposal).read_bytes()
    else:
        assert calls == ["reproduce"]
        assert bugs.list_bugs()["bugs"][0]["status"] == "unreproducible"


def test_guard_disallows_security_paths_and_existing_test_changes():
    for path in (".github/workflows/nightly.yml", "deploy/probe.py", "backend/app/auth.py",
                 "backend/app/manus_v2/keys.py",
                 "backend/app/main.py", "backend/app/../app/config.py", "tests/test_existing.py"):
        assert not improve.allowed(path, new_test=True)
    assert improve.allowed("tests/test_self_fix_fixture.py", new_test=True)


def test_scheduler_is_disabled_by_default_and_respects_daily_cap_and_breaker(db, monkeypatch):
    monkeypatch.delenv("SELF_IMPROVE_ENABLED", raising=False)
    asyncio.run(improve.tick())
    assert improve.history()["attempts"] == []
    monkeypatch.setenv("SELF_IMPROVE_ENABLED", "1")
    monkeypatch.delenv("SELF_IMPROVE_REPOSITORY", raising=False)
    now = 86400 * 100 + 7200
    monkeypatch.setattr(improve.time, "time", lambda: now)
    asyncio.run(improve.tick())
    asyncio.run(improve.tick())
    assert len(improve.history()["attempts"]) == 1
    now += 3601
    asyncio.run(improve.tick())
    now += 3601
    asyncio.run(improve.tick())
    assert len(improve.history()["attempts"]) == 2
    now += 86400
    asyncio.run(improve.tick())
    now += 3601
    asyncio.run(improve.tick())
    assert [r["status"] for r in improve.history()["attempts"]] == ["repository_configuration_required"] * 3
