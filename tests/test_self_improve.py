import asyncio
import json
import os
from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace
import sys

import httpx
import pytest
from fastapi.testclient import TestClient
from starlette.requests import ClientDisconnect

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
        assert response.json()["bugs"][0]["trusted"] == 1


def test_untrusted_frontend_reports_are_bounded_and_not_selected(db, monkeypatch):
    monkeypatch.setattr(settings, "app_token", "")
    monkeypatch.setattr(bugs, "UNTRUSTED_REPORTS_PER_MINUTE", 2)
    monkeypatch.setattr(bugs, "_untrusted_reports", bugs.deque())
    with TestClient(app) as client:
        path = "/api/v1/frontend-errors"
        assert client.post(path, content=b"x" * (bugs.MAX_REPORT_BYTES + 1)).status_code == 413
        assert client.post(path, json={"kind": "TypeError"}).status_code == 202
        assert client.post(path, json={"kind": "TypeError"}).status_code == 429
    row, = bugs.list_bugs()["bugs"]
    assert row["trusted"] == 0
    monkeypatch.setenv("SELF_IMPROVE_ENABLED", "1")
    monkeypatch.setenv("SELF_IMPROVE_REPOSITORY", "fixture/repo")
    monkeypatch.setenv("SELF_IMPROVE_BASE", "main")
    monkeypatch.setenv("SELF_IMPROVE_SANDBOX_IMAGE", "fixture")
    monkeypatch.setattr(improve, "get_llm", lambda: None)
    selected = []

    async def attempt(*args, bug, **kwargs):
        selected.append(bug)
        return "healthy", None

    monkeypatch.setattr(improve, "attempt", attempt)
    asyncio.run(improve.tick())
    assert selected == [None]


@pytest.mark.parametrize("authorized", [False, True])
def test_disconnected_frontend_request_does_not_record_bug(db, monkeypatch, authorized):
    monkeypatch.setattr(settings, "app_token", "test-app-auth")
    monkeypatch.setattr(bugs, "_untrusted_reports", bugs.deque())
    headers = [(b"authorization", b"Bearer test-app-auth")] if authorized else []

    async def receive():
        return {"type": "http.disconnect"}

    async def send(_):
        pass

    scope = {"type": "http", "method": "POST", "path": "/api/v1/frontend-errors",
             "query_string": b"", "headers": headers}
    with pytest.raises(ClientDisconnect):
        asyncio.run(app(scope, receive, send))
    assert bugs.list_bugs()["bugs"] == []


@pytest.mark.parametrize("authorized", [False, True])
def test_unhandled_frontend_failure_requires_authentication_to_record_backend_bug(db, monkeypatch, authorized):
    monkeypatch.setattr(settings, "app_token", "test-app-auth")
    monkeypatch.setattr(bugs, "_untrusted_reports", bugs.deque())

    def broken_validation(_):
        raise RuntimeError("unexpected validation failure")

    monkeypatch.setattr(bugs.FrontendError, "model_validate_json", broken_validation)
    headers = {"Authorization": "Bearer test-app-auth"} if authorized else {}
    client = TestClient(app, raise_server_exceptions=False, headers=headers)
    assert client.post("/api/v1/frontend-errors", json={"kind": "Error"}).status_code == 500
    rows = bugs.list_bugs()["bugs"]
    if authorized:
        row, = rows
        assert (row["source"], row["kind"], row["trusted"]) == ("backend", "RuntimeError", 1)
    else:
        assert rows == []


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


def test_check_snapshot_readable_under_service_umask(tmp_path, monkeypatch):
    improve.git(tmp_path, "init")
    source = tmp_path / "src"
    source.mkdir()
    (source / "fixture.py").write_text("pass\n")
    (source / "run.sh").write_text("#!/bin/sh\n")
    (source / "run.sh").chmod(0o755)
    improve.git(tmp_path, "add", "--", str(source))
    real_command = improve.command

    def command(args, cwd, **kwargs):
        if args[0] != "docker":
            return real_command(args, cwd, **kwargs)
        mount = args[args.index("--mount") + 1]
        snapshot = Path(mount.split(",")[1].removeprefix("source="))
        assert snapshot.parent.stat().st_mode & 0o777 == 0o700
        assert (snapshot / "src").stat().st_mode & 0o777 == 0o755
        assert (snapshot / "src/fixture.py").stat().st_mode & 0o777 == 0o644
        assert (snapshot / "src/run.sh").stat().st_mode & 0o777 == 0o755
        return SimpleNamespace(returncode=0, stdout=b'0 0 0\n-\n<testsuite><testcase name="ok"/></testsuite>')

    monkeypatch.setattr(improve, "command", command)
    old_umask = os.umask(0o077)
    try:
        assert improve.Checks("fixture").run(tmp_path, "tests/test_fixture.py").ok
    finally:
        os.umask(old_umask)


def test_timed_out_checks_remove_the_named_container(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(improve, "git", lambda *args: None)

    def command(args, cwd, *, timeout):
        calls.append((args, timeout))
        if args[1] == "run":
            raise subprocess.TimeoutExpired(args, timeout)
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(improve, "command", command)
    with pytest.raises(improve.Reject, match="^checks_timeout$"):
        improve.Checks("fixture").run(tmp_path)
    (run, limit), (cleanup, cleanup_limit) = calls
    assert limit == 900
    assert run[run.index("--name") + 1].startswith("manus-improve-check-")
    assert cleanup == ["docker", "rm", "-f", run[run.index("--name") + 1]]
    assert cleanup_limit == 30


@pytest.mark.parametrize("new_regression", [False, True])
def test_eval_regression_selected_and_measured_in_proposal(db, tmp_path, new_regression):
    local = tmp_path / "base"
    local.mkdir()
    improve.git(local, "init", "-b", "main")
    path = "backend/app/fixture.py"
    (local / path).parent.mkdir(parents=True)
    (local / path).write_text("COMPLETES = False\n")
    improve.git(local, "add", "--", path)
    improve.git(local, "-c", "user.name=Test", "-c", "user.email=test@example.invalid",
                "-c", "commit.gpgsign=false", "commit", "-m", "Seed")
    early, regression, unrelated = improve.EVAL_CRITERIA[:3]
    baseline = dict.fromkeys(improve.EVAL_CRITERIA, 1)
    baseline[early] = 0
    db.x("INSERT INTO improvement_attempts(id,started,status,before_score) VALUES('prev',0,'healthy',?)",
         (json.dumps({"eval_scores": baseline}),))
    db.x("INSERT INTO improvement_attempts(id,started,status) VALUES('eval',1,'running')")

    class Model:
        async def json(self, messages):
            assert json.loads(messages[1]["content"])["target"] == {
                "eval_criterion": regression, "observed": 0, "expected": 1}
            return {"files": {path: "COMPLETES = True\n"}}

    class Checks:
        def run(self, repo, test=None):
            assert repo != local and test is None
            fixed = "True" in (repo / path).read_text()
            scores = {**baseline, regression: int(fixed)}
            if fixed and new_regression:
                scores[unrelated] = 0
            return improve.Score(0, 0, 1, 0, [], eval_scores=scores)

    class Publisher:
        def publish(self, repo, remote, base, branch, before, after, automerge):
            assert not new_regression
            body = improve.proposal_body(before, after)
            assert f"| {regression} | 0 | 1 |" in body
            assert "| Total passed | 18/20 | 19/20 |" in body
            return "https://github.com/fixture/repo/pull/1", "pr"

    coroutine = improve.attempt("eval", str(local), "main", improve.Editor(Model()), Checks(), Publisher(),
                                patch_dir=tmp_path / "patches")
    if new_regression:
        with pytest.raises(improve.Reject, match="eval_failed"):
            asyncio.run(coroutine)
    else:
        assert asyncio.run(coroutine) == ("pr", "https://github.com/fixture/repo/pull/1")
    row, = db.x("SELECT * FROM improvement_attempts WHERE id='eval'")
    assert row["target"] == f"eval:{regression}"
    assert json.loads(row["after_score"])["eval_scores"][regression] == 1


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


def test_guard_rejections_block_bugs_without_tripping_breaker(db, monkeypatch):
    monkeypatch.setenv("SELF_IMPROVE_ENABLED", "1")
    monkeypatch.setenv("SELF_IMPROVE_REPOSITORY", "fixture/repo")
    monkeypatch.setenv("SELF_IMPROVE_BASE", "main")
    monkeypatch.setenv("SELF_IMPROVE_SANDBOX_IMAGE", "fixture")
    monkeypatch.setattr(improve, "get_llm", lambda: None)
    now = 86400 * 100
    monkeypatch.setattr(improve.time, "time", lambda: now)
    for i in range(improve.FAILURE_LIMIT + 1):
        bugs.record("backend", "ValueError", f"backend/app/security.py:{i}")
        asyncio.run(improve.tick())
        now += 86400
    assert {row["status"] for row in bugs.list_bugs()["bugs"]} == {"blocked"}
    attempts = improve.history()["attempts"]
    assert len(attempts) == improve.FAILURE_LIMIT + 1
    assert {row["status"] for row in attempts} == {"protected_target"}
    assert len({row["target"] for row in attempts}) == len(attempts)


def test_fix_pr_reconciliation_and_retry_cap_even_when_breaker_is_open(db, monkeypatch):
    monkeypatch.setenv("SELF_IMPROVE_ENABLED", "1")
    monkeypatch.setenv("SELF_IMPROVE_REPOSITORY", "fixture/repo")
    monkeypatch.setattr(improve, "github_token", lambda: "test-token")
    now = 86400 * 100
    monkeypatch.setattr(improve.time, "time", lambda: now)
    closed = {"state": "closed", "merged": False}
    states = {"1": {"state": "closed", "merged": True}, "2": closed,
              "3": {"state": "open", "merged": False}, "5": closed}
    requests = []

    def respond(request):
        requests.append(request.url.path)
        number = request.url.path.rsplit("/", 1)[1]
        return httpx.Response(200, json=states[number]) if number in states else httpx.Response(503)

    client = httpx.Client
    monkeypatch.setattr(improve.httpx, "Client",
                        lambda **kwargs: client(transport=httpx.MockTransport(respond), **kwargs))
    for number in range(1, 6):
        db.x("INSERT INTO bug_records(fingerprint,source,kind,location,impact,updated,status,pr_url,closed_fix_prs) "
             "VALUES (?,'task','step_failed','none',0,?,'fix_pr',?,?)",
             (str(number), now, f"https://github.com/fixture/repo/pull/{number}",
              improve.MAX_FIX_PRS - 1 if number == 5 else 0))
    for i in range(improve.FAILURE_LIMIT):
        db.x("INSERT INTO improvement_attempts(id,started,status) VALUES(?,?,'checks_failed')",
             (str(i), now - 2 * improve.INTERVAL - i))
    asyncio.run(improve.tick())
    asyncio.run(improve.tick())
    assert len(requests) == 5
    rows = {row["fingerprint"]: row for row in bugs.list_bugs()["bugs"]}
    assert [rows[str(i)]["status"] for i in range(1, 6)] == [
        "resolved", "reproduced", "fix_pr", "fix_pr", "blocked",
    ]
    assert rows["2"]["closed_fix_prs"] == 1 and rows["2"]["pr_url"] is None
    assert rows["5"]["closed_fix_prs"] == improve.MAX_FIX_PRS
    assert len(improve.history()["attempts"]) == improve.FAILURE_LIMIT


@pytest.mark.parametrize("timed_out", [True, False])
def test_reproduction_retry_cap_and_reopening_on_new_occurrence(db, monkeypatch, timed_out):
    monkeypatch.setenv("SELF_IMPROVE_ENABLED", "1")
    monkeypatch.setenv("SELF_IMPROVE_REPOSITORY", "fixture/repo")
    monkeypatch.setenv("SELF_IMPROVE_BASE", "main")
    monkeypatch.setattr(improve, "get_llm", lambda: None)
    monkeypatch.setattr(improve, "git", lambda *args: None)
    monkeypatch.setattr(improve, "apply_edits", lambda *args, **kwargs: None)
    now = 86400 * 100
    monkeypatch.setattr(improve.time, "time", lambda: now)
    test_path = "tests/test_self_fix_fixture.py"
    checks = []

    class Editor:
        def __init__(self, model):
            pass

        async def edit(self, repo, target, *, reproduce=False):
            assert reproduce
            return {test_path: "def test_fixture():\n    assert True\n"}

    class Checks:
        def __init__(self, image):
            pass

        def run(self, repo, test=None):
            checks.append(test)
            if test and timed_out:
                raise improve.ChecksTimeout("checks_timeout")
            return improve.Score(0, 0, 1, 0, [])

    monkeypatch.setattr(improve, "Editor", Editor)
    monkeypatch.setattr(improve, "Checks", Checks)
    event = ("task", "step_failed", "fixture")
    bugs.record(*event)
    for i in range(1, bugs.MAX_REPRODUCTION_MISSES + 1):
        asyncio.run(improve.tick())
        now += 86400
        bug, = bugs.list_bugs()["bugs"]
        last_attempt = improve.history()["attempts"][0]
        assert last_attempt["target"] == bug["fingerprint"]
        assert bug["reproduction_misses"] == i
        capped = i == bugs.MAX_REPRODUCTION_MISSES
        if timed_out:
            assert last_attempt["status"] == "reproduction_timeout"
            assert bug["status"] == ("blocked" if capped else "new")
        else:
            assert last_attempt["status"] == bug["status"] == "unreproducible"
            bugs.record(*event, impact=True, increment=False)
            assert bugs.list_bugs()["bugs"][0]["status"] == "unreproducible"
            if i == 1:
                asyncio.run(improve.tick())
                now += 86400
                assert checks == [test_path, None]
        bugs.record(*event)
        assert bugs.list_bugs()["bugs"][0]["status"] == (bug["status"] if capped else "new")

    asyncio.run(improve.tick())
    assert checks.count(test_path) == bugs.MAX_REPRODUCTION_MISSES
    if timed_out:
        assert checks[-1] is None
        assert improve.history()["attempts"][0]["status"] == "healthy"


@pytest.mark.parametrize("capped_status", ["unreproducible", "new"])
def test_capped_bug_does_not_starve_other_maintenance_candidates(db, monkeypatch, capped_status):
    monkeypatch.setenv("SELF_IMPROVE_ENABLED", "1")
    monkeypatch.setenv("SELF_IMPROVE_REPOSITORY", "fixture/repo")
    monkeypatch.setenv("SELF_IMPROVE_BASE", "main")
    monkeypatch.setenv("SELF_IMPROVE_SANDBOX_IMAGE", "fixture")
    monkeypatch.setattr(improve, "get_llm", lambda: None)
    now = 86400 * 100
    monkeypatch.setattr(improve.time, "time", lambda: now)
    bugs.record("task", "step_failed", "capped", impact=True)
    bugs.record("task", "step_failed", "eligible")
    limit = bugs.MAX_REPRODUCTION_MISSES
    db.x("UPDATE bug_records SET status=?, reproduction_misses=? WHERE location='capped'", (capped_status, limit))
    for i in range(limit):
        db.x("INSERT INTO improvement_attempts(id,started,status,target) "
             "SELECT ?,?,'unreproducible',fingerprint FROM bug_records WHERE location='capped'",
             (str(i), now - 86400 * (i + 1)))
    selected = []

    async def attempt(*args, bug, **kwargs):
        selected.append(bug["location"] if bug else None)
        return "healthy", None

    monkeypatch.setattr(improve, "attempt", attempt)
    asyncio.run(improve.tick())
    assert selected == ["eligible"]
    assert improve.history()["attempts"][0]["status"] == "healthy"

    db.x("UPDATE bug_records SET status='resolved' WHERE location='eligible'")
    now += 86400
    asyncio.run(improve.tick())
    assert selected == ["eligible", None]
