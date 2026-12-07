from __future__ import annotations

import asyncio
import base64
from dataclasses import dataclass, field
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import subprocess
import tempfile
import time
import uuid
from xml.etree import ElementTree

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field, SecretStr, ValidationError

from .. import crypto
from ..config import settings
from ..db import get_db
from ..llm import get_llm
from ..personal import read_setting, write_setting
from ..workers.security import redact_text
from .bugs import MAX_REPRODUCTION_MISSES

router = APIRouter(prefix="/api/v1/settings/self-improve")
MAX_FILES = 5
MAX_LINES = 200
DAILY_LIMIT = 2
FAILURE_LIMIT = 3
MAX_FIX_PRS = 3
INTERVAL = 3600
DENIED = re.compile(r"secret|security|auth|credential|crypto|keychat|api.?key|\bkeys?\b|token|password|worker|sandbox|self.improv|^\.", re.I)
SKIP = re.compile(r"\b(?:skip\w*|xfail|filterwarnings|pytest_collection_modifyitems|pytest_ignore_collect)\b")
REPO = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
BRANCH = re.compile(r"[A-Za-z0-9_-]+(?:/[A-Za-z0-9_.-]+)*")
EVAL_CRITERIA = tuple(f"task_{i}_{metric}" for i in range(1, 11) for metric in ("completed", "first_tool_ok"))


class Reject(Exception):
    pass


class GuardReject(Reject):
    pass


class ChecksTimeout(Reject):
    pass


class GitHubKey(BaseModel):
    token: SecretStr = Field(max_length=300)


def enabled(name="SELF_IMPROVE_ENABLED"):
    return os.environ.get(name) == "1"


@router.get("")
def history():
    return {"enabled": enabled(), "automerge": enabled("SELF_IMPROVE_AUTOMERGE"),
            "github_configured": bool(read_setting("self_improve_github")),
            "attempts": [dict(r) for r in get_db().x("SELECT * FROM improvement_attempts ORDER BY started DESC LIMIT 100")]}


@router.put("/github-key")
async def save_key(request: Request):
    if not settings.app_token:
        raise HTTPException(403, "Configure APP_TOKEN before registering a GitHub credential")
    try:
        body = GitHubKey.model_validate(await request.json())
    except (ValueError, ValidationError):
        raise HTTPException(400, "Invalid GitHub credential") from None
    token = body.token.get_secret_value().strip()
    write_setting("self_improve_github", crypto.enc(token) if token else b"")
    return {"configured": bool(token)}


def github_token():
    value = read_setting("self_improve_github")
    return crypto.dec(value) if value else ""


def command(args, cwd, *, timeout=120, extra_env=None):
    env = {k: os.environ[k] for k in ("PATH",) if k in os.environ}
    env.update({"GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull,
                "GIT_TERMINAL_PROMPT": "0", **(extra_env or {})})
    return subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=timeout, check=False)


def git(cwd, *args, extra_env=None):
    result = command(["git", "-c", "core.hooksPath=/dev/null", *args], cwd, extra_env=extra_env)
    if result.returncode:
        raise Reject("git_failed")
    return result.stdout


def allowed(relative, *, new_test=False):
    if not isinstance(relative, str) or not re.fullmatch(r"[A-Za-z0-9_./-]{1,220}", relative):
        return False
    path = PurePosixPath(relative)
    if path.as_posix() != relative or path.is_absolute() or any(DENIED.search(p) or p == ".." for p in path.parts):
        return False
    if relative.startswith("tests/"):
        return new_test and path.parent == PurePosixPath("tests") and path.name.startswith("test_self_fix_") and path.suffix == ".py"
    if relative in {"backend/app/main.py", "backend/app/config.py", "backend/app/db.py", "backend/app/personal.py",
                    "backend/app/agent/tools.py", "frontend/src/main.js"}:
        return False
    return (relative.startswith("backend/app/") and path.suffix == ".py"
            or relative.startswith("frontend/src/") and path.suffix in {".vue", ".js", ".css"})


class Editor:
    def __init__(self, model):
        self.model = model

    async def edit(self, repo, target, *, reproduce=False):
        paths = git(repo, "ls-files", "-z").decode().split("\0")
        readable = [p for p in paths if allowed(p) and (repo / p).is_file() and not (repo / p).is_symlink()]
        if "eval_criterion" in target and "qa/eval_model.py" in paths:
            readable.insert(0, "qa/eval_model.py")
        messages = [{"role": "system", "content": (
            "You are the app maintenance agent. Return JSON only. Read relevant files first with "
            '{"read":["path"]}, or propose edits as {"files":{"path":"full replacement text"}}. '
            "Only address ordinary functional defects. Do not reproduce vulnerabilities, make network requests, "
            "edit security code, or disable tests. "
            + ("Write only one new tests/test_self_fix_*.py pytest regression test that asserts the expected behavior."
               if reproduce else "Make a narrow functional fix; do not edit tests."))},
            {"role": "user", "content": json.dumps({"target": target, "files": readable[:350]})}]
        for _ in range(5):
            answer = await self.model.json(messages)
            if not isinstance(answer, dict):
                break
            if isinstance(answer.get("files"), dict):
                return answer["files"]
            reads = answer.get("read")
            if not isinstance(reads, list):
                break
            sources = {}
            for p in reads[:5]:
                if isinstance(p, str) and p in readable:
                    with (repo / p).open(encoding="utf-8") as f:
                        sources[p] = redact_text(f.read(12000))
            messages += [{"role": "assistant", "content": json.dumps(answer)},
                         {"role": "user", "content": json.dumps(sources)}]
        raise Reject("no_candidate")


def apply_edits(repo, edits, *, reproduce=False):
    if not 0 < len(edits) <= (1 if reproduce else MAX_FILES):
        raise GuardReject("change_limit")
    for relative, content in edits.items():
        if not allowed(relative, new_test=reproduce) or (reproduce and not relative.startswith("tests/")):
            raise GuardReject("protected_path")
        path = repo / relative
        if path.resolve() != path or not path.parent.is_dir() or (path.exists() if reproduce else not path.is_file()):
            raise GuardReject("protected_path")
        if (not isinstance(content, str) or len(content) > 100000 or "\0" in content
                or redact_text(content) != content):
            raise GuardReject("unsafe_content")
        if reproduce and SKIP.search(content):
            raise GuardReject("test_suppression")
        path.write_text(content, encoding="utf-8")
    git(repo, "add", "--", *edits)
    stats = git(repo, "diff", "--cached", "--numstat").decode().splitlines()
    lines = 0
    for row in stats:
        added, removed, path = row.split("\t", 2)
        if added == "-" or removed == "-" or not allowed(path, new_test=True):
            raise GuardReject("protected_path")
        lines += int(added) + int(removed)
    diff = git(repo, "diff", "--cached", "--no-ext-diff").decode()
    if any(SKIP.search(line[1:]) for line in diff.splitlines() if line.startswith("+") and not line.startswith("+++")):
        raise GuardReject("test_suppression")
    if len(stats) > MAX_FILES or not 0 < lines <= MAX_LINES:
        raise GuardReject("change_limit")


@dataclass
class Score:
    pytest: int
    build: int
    passed: int
    failed: int
    failures: list[str]
    skipped: int = 0
    eval_scores: dict[str, int] = field(default_factory=dict)

    @property
    def ok(self):
        return self.pytest == self.build == 0 and self.failed == 0 and self.passed > 0

    def summary(self):
        return json.dumps({"pytest_exit": self.pytest, "vite_exit": self.build,
                           "pytest_passed": self.passed, "pytest_failed": self.failed, "pytest_skipped": self.skipped,
                           "eval_passed": sum(self.eval_scores.values()), "eval_total": len(self.eval_scores),
                           "eval_scores": self.eval_scores})


def proposal_body(before, after):
    rows = ["| Mock evaluation | Before | After |", "|---|---:|---:|",
            f"| Total passed | {sum(before.eval_scores.values())}/{len(before.eval_scores)} | "
            f"{sum(after.eval_scores.values())}/{len(after.eval_scores)} |"]
    rows.extend(f"| {name} | {before.eval_scores[name]} | {after.eval_scores[name]} |"
                for name in EVAL_CRITERIA if before.eval_scores.get(name) != after.eval_scores.get(name))
    return f"Sandbox checks before: `{before.summary()}`\n\nAfter: `{after.summary()}`\n\n" + "\n".join(rows)


def eval_candidate(scores, previous):
    failing = [name for name in EVAL_CRITERIA if scores.get(name) == 0]
    return next((name for name in failing if previous.get(name) == 1), failing[0] if failing else None)


class Checks:
    """Run untrusted generated tests and build scripts only in an offline disposable container."""

    def __init__(self, image):
        if not image:
            raise Reject("sandbox_image_required")
        self.image = image

    def run(self, repo, test=None):
        with tempfile.TemporaryDirectory() as temp:
            snapshot = Path(temp) / "snapshot"
            snapshot.mkdir()
            git(repo, "checkout-index", "--all", "--prefix=" + str(snapshot) + "/")
            snapshot.chmod(0o755)
            for path in snapshot.rglob("*"):
                mode = path.lstat().st_mode
                if stat.S_ISDIR(mode):
                    path.chmod(0o755)
                elif stat.S_ISREG(mode):
                    path.chmod(0o755 if mode & stat.S_IXUSR else 0o644)
            script = (
                'cp -a /source/. /tmp/work && cd /tmp/work || exit 99; '
                'export DATA_DIR=/tmp/data HOME=/tmp; '
                'python -m pytest "$@" -q --junitxml=/tmp/result.xml >&2; py=$?; '
                'build=0; eval_exit=0; eval_scores="-"; if [ "$1" = tests ]; then '
                'ln -s /opt/node_modules frontend/node_modules && (cd frontend && npx --no-install vite build) >&2; build=$?; '
                'python -m qa.eval_model --start-mock --thinking fast --timeout 15 '
                '--out /tmp/eval --raw /tmp/unused-raw.jsonl >&2; eval_exit=$?; '
                'eval_scores=$(python -c \'import json; print(json.dumps(json.load(open("/tmp/eval/scores.json"))["scores"]))\'); fi; '
                'printf "%s %s %s\\n%s\\n" "$py" "$build" "$eval_exit" "$eval_scores"; cat /tmp/result.xml'
            )
            name = f"manus-improve-check-{uuid.uuid4().hex}"
            try:
                result = command(["docker", "run", "--rm", "--name", name, "--pull=never", "--read-only", "--network=none",
                                  "--cap-drop=ALL", "--security-opt=no-new-privileges",
                                  "--user", "65532:65532", "--pids-limit", "256", "--memory", "3g", "--cpus", "2",
                                  "--tmpfs", "/tmp:rw,exec,nosuid,size=2g,mode=1777", "--shm-size=256m",
                                  "--mount", f"type=bind,source={snapshot},target=/source,readonly",
                                  "--entrypoint", "/bin/sh", self.image, "-c", script, "checks", test or "tests"],
                                 repo, timeout=900)
            except subprocess.TimeoutExpired:
                command(["docker", "rm", "-f", name], repo, timeout=30)
                raise ChecksTimeout("checks_timeout") from None
        header, score_line, xml = result.stdout.split(b"\n", 2) if result.stdout.count(b"\n") >= 2 else (b"", b"", b"")
        try:
            pytest, build, eval_exit = map(int, header.split())
            scores = {} if test else json.loads(score_line)
            if not test and (not isinstance(scores, dict) or scores.keys() != set(EVAL_CRITERIA)
                             or any(type(value) is not int or value not in (0, 1) for value in scores.values())
                             or eval_exit != int(not all(scores.values()))):
                raise ValueError
        except ValueError:
            raise Reject("eval_unavailable" if not test else "checks_unavailable") from None
        return parse_score(result, eval_scores=scores, packet=f"{pytest} {build}\n".encode() + xml)


def parse_score(result, *, eval_scores=None, packet=None):
    try:
        header, xml = (result.stdout if packet is None else packet).split(b"\n", 1)
        pytest, build = map(int, header.split())
        cases = list(ElementTree.fromstring(xml).iter("testcase"))
    except (ValueError, ElementTree.ParseError):
        raise Reject("checks_unavailable") from None
    if result.returncode or not cases:
        raise Reject("checks_unavailable")
    failures = [f"{case.attrib.get('classname', '')}::{case.attrib.get('name', '')}" for case in cases
                if case.find("failure") is not None or case.find("error") is not None]
    return Score(pytest, build, len(cases) - len(failures) - sum(case.find("skipped") is not None for case in cases),
                 len(failures), failures, sum(case.find("skipped") is not None for case in cases), eval_scores or {})


class GitHub:
    def __init__(self, repo, token):
        self.repo = repo
        self.token = token

    def publish(self, cwd, remote, base, branch, before, after, automerge):
        basic = base64.b64encode(f"x-access-token:{self.token}".encode()).decode()
        git(cwd, "push", remote, f"HEAD:refs/heads/{branch}", extra_env={
            "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Basic {basic}"})
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/vnd.github+json"}
        with httpx.Client(base_url="https://api.github.com", headers=headers, timeout=30, trust_env=False) as client:
            response = client.post(f"/repos/{self.repo}/pulls", json={
                "title": "Automated maintenance proposal", "head": branch, "base": base,
                "body": proposal_body(before, after)})
            response.raise_for_status()
            pull = response.json()
            if automerge:
                try:
                    protection = client.get(f"/repos/{self.repo}/branches/{base}/protection/required_status_checks")
                    required = protection.json() if protection.is_success else {}
                    if required.get("contexts") or required.get("checks"):
                        merge = client.post("/graphql", json={"query": (
                            "mutation($id:ID!){enablePullRequestAutoMerge(input:"
                            "{pullRequestId:$id,mergeMethod:SQUASH}){pullRequest{id}}}"),
                            "variables": {"id": pull["node_id"]}})
                        merge.raise_for_status()
                        if not merge.json().get("data", {}).get("enablePullRequestAutoMerge"):
                            return pull["html_url"], "pr_automerge_unavailable"
                    else:
                        return pull["html_url"], "pr_automerge_unavailable"
                except httpx.HTTPError:
                    return pull["html_url"], "pr_automerge_unavailable"
            return pull["html_url"], "pr"

    def pull_state(self, url):
        match = re.fullmatch(rf"https://github\.com/{re.escape(self.repo)}/pull/(\d+)", url)
        if not match:
            return None
        try:
            with httpx.Client(timeout=15, trust_env=False) as client:
                result = client.get(f"https://api.github.com/repos/{self.repo}/pulls/{match[1]}",
                                    headers={"Authorization": f"Bearer {self.token}"})
                result.raise_for_status()
                pull = result.json()
        except (httpx.HTTPError, ValueError):
            return None
        if isinstance(pull, dict) and pull.get("state") == "closed":
            if pull.get("merged") is True:
                return "merged"
            if pull.get("merged") is False:
                return "closed"
        return None


async def reconcile_fix_prs(db, publisher, now):
    rows = db.x("UPDATE bug_records SET pr_checked=? WHERE fingerprint IN "
                "(SELECT fingerprint FROM bug_records WHERE status='fix_pr' AND pr_url IS NOT NULL "
                "AND pr_checked<=? ORDER BY pr_checked,updated LIMIT 10) RETURNING fingerprint,pr_url",
                (now, now - INTERVAL))
    for row in rows:
        state = await asyncio.to_thread(publisher.pull_state, row["pr_url"])
        if state == "merged":
            db.x("UPDATE bug_records SET status='resolved' WHERE fingerprint=? AND status='fix_pr' AND pr_url=?",
                 (row["fingerprint"], row["pr_url"]))
        elif state == "closed":
            db.x("UPDATE bug_records SET closed_fix_prs=closed_fix_prs+1,pr_url=NULL,"
                 "status=CASE WHEN closed_fix_prs+1>=? THEN 'blocked' ELSE 'reproduced' END "
                 "WHERE fingerprint=? AND status='fix_pr' AND pr_url=?",
                 (MAX_FIX_PRS, row["fingerprint"], row["pr_url"]))


async def attempt(attempt_id, remote, base, editor, checks, publisher, *,
                  patch_dir, bug=None, automerge=False):
    db = get_db()
    if bug:
        target = {name: bug[name] for name in ("source", "kind", "location")}
        if any(DENIED.search(value) for value in target.values()):
            raise GuardReject("protected_target")
        db.x("UPDATE improvement_attempts SET target=? WHERE id=?", (bug["fingerprint"], attempt_id))
    with tempfile.TemporaryDirectory(prefix="manus-improve-") as temp:
        repo = Path(temp) / "repo"
        await asyncio.to_thread(git, temp, "clone", "--quiet", "--no-local", "--single-branch",
                                "--branch", base, "--", remote, str(repo))
        if bug:
            try:
                edits = await editor.edit(repo, target, reproduce=True)
                apply_edits(repo, edits, reproduce=True)
                test = next(iter(edits))
                reproduction = await asyncio.to_thread(checks.run, repo, test)
                status = "reproduced" if reproduction.pytest == 1 and reproduction.failed else "unreproducible"
            except GuardReject:
                raise
            except (ChecksTimeout, subprocess.TimeoutExpired):
                status = "reproduction_timeout"
            except Reject:
                status = "unreproducible"
            if status != "reproduced":
                db.x("UPDATE bug_records SET reproduction_misses=reproduction_misses+1, "
                     "status=CASE WHEN ?='unreproducible' THEN 'unreproducible' "
                     "WHEN reproduction_misses+1>=? THEN 'blocked' ELSE status END WHERE fingerprint=?",
                     (status, MAX_REPRODUCTION_MISSES, bug["fingerprint"]))
                return status, None
            db.x("UPDATE bug_records SET status='reproduced' WHERE fingerprint=?", (bug["fingerprint"],))
        else:
            test = None
        before = await asyncio.to_thread(checks.run, repo)
        prior = db.x("SELECT before_score FROM improvement_attempts WHERE id<>? AND before_score IS NOT NULL "
                     "ORDER BY started DESC LIMIT 1", (attempt_id,))
        previous = json.loads(prior[0]["before_score"]).get("eval_scores", {}) if prior else {}
        criterion = eval_candidate(before.eval_scores, previous)
        target_id = bug["fingerprint"] if bug else None
        if not bug:
            if before.failures:
                target, target_id = {"pytest_failure": redact_text(before.failures[0])}, "pytest"
            elif before.build:
                target, target_id = {"vite_build": "failed"}, "vite"
            elif criterion:
                target = {"eval_criterion": criterion, "observed": 0, "expected": 1}
                target_id = f"eval:{criterion}"
            elif not before.ok:
                target, target_id = {"pytest": "failed"}, "pytest"
            else:
                db.x("UPDATE improvement_attempts SET before_score=? WHERE id=?", (before.summary(), attempt_id))
                return "healthy", None
        if not bug and any(DENIED.search(str(value)) for value in target.values()):
            raise GuardReject("protected_target")
        db.x("UPDATE improvement_attempts SET before_score=?,target=? WHERE id=?",
             (before.summary(), target_id, attempt_id))
        apply_edits(repo, await editor.edit(repo, target))
        if test and not (await asyncio.to_thread(checks.run, repo, test)).ok:
            raise Reject("reproduction_still_fails")
        after = await asyncio.to_thread(checks.run, repo)
        db.x("UPDATE improvement_attempts SET after_score=? WHERE id=?", (after.summary(), attempt_id))
        if not after.ok or after.passed < before.passed or after.skipped > before.skipped:
            raise Reject("checks_failed")
        if (any(after.eval_scores.get(name, -1) < score for name, score in before.eval_scores.items())
                or (criterion and target_id == f"eval:{criterion}" and after.eval_scores.get(criterion) != 1)):
            raise Reject("eval_failed")
        if not publisher:
            patch_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            patch = patch_dir / f"{attempt_id}.patch"
            with open(os.open(patch, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
                f.write(git(repo, "diff", "--cached", "--no-ext-diff"))
            return "patch", patch.name
        git(repo, "-c", "user.name=Manus maintenance", "-c", "user.email=manus-maintenance@users.noreply.github.com",
            "-c", "commit.gpgsign=false", "commit", "-m", "Propose sandbox-verified maintenance fix")
        url, status = await asyncio.to_thread(publisher.publish, repo, remote, base,
                                              f"manus-improve/{attempt_id}", before, after, automerge)
        if bug:
            db.x("UPDATE bug_records SET status='fix_pr',pr_url=?,pr_checked=0 WHERE fingerprint=?",
                 (url, bug["fingerprint"]))
        return status, url


async def tick():
    if not enabled():
        return
    now = time.time()
    db = get_db()
    db.x("UPDATE improvement_attempts SET status='interrupted',finished=? WHERE status='running' AND started<?",
         (now, now - 3600))
    repo = os.environ.get("SELF_IMPROVE_REPOSITORY", "")
    if REPO.fullmatch(repo) and db.x("SELECT 1 FROM bug_records WHERE status='fix_pr' AND pr_url IS NOT NULL "
                                   "AND pr_checked<=? LIMIT 1", (now - INTERVAL,)):
        token = github_token()
        if token:
            await reconcile_fix_prs(db, GitHub(repo, token), now)
    aid = uuid.uuid4().hex[:16]
    # Reserve the attempt atomically across scheduler instances; recent adverse outcomes trip the breaker.
    reserved = db.x("INSERT INTO improvement_attempts(id,started,status) SELECT ?,?,'running' "
                    "WHERE NOT EXISTS(SELECT 1 FROM improvement_attempts WHERE status='running' OR started>?) "
                    "AND (SELECT count(*) FROM improvement_attempts WHERE started>=?) < ? "
                    "AND (SELECT count(*) FROM (SELECT status FROM improvement_attempts "
                    "WHERE status NOT IN ('protected_target','protected_path','change_limit','unsafe_content',"
                    "'test_suppression','reproduction_timeout','unreproducible') "
                    "ORDER BY started DESC LIMIT ?) "
                    "WHERE status NOT IN ('healthy','patch','pr','pr_automerge_unavailable')) < ? RETURNING id",
                    (aid, now, now - INTERVAL, now - now % 86400, DAILY_LIMIT, FAILURE_LIMIT, FAILURE_LIMIT))
    if not reserved:
        return
    proposal = None
    status = "interrupted"
    bug = None
    try:
        base = os.environ.get("SELF_IMPROVE_BASE", "")
        if not REPO.fullmatch(repo) or not BRANCH.fullmatch(base) or ".." in base:
            raise Reject("repository_configuration_required")
        token = github_token()
        publisher = GitHub(repo, token) if token else None
        bugs = db.x("SELECT * FROM bug_records WHERE trusted=1 AND status IN ('new','reproduced') "
                    "AND reproduction_misses<? "
                    "AND NOT EXISTS(SELECT 1 FROM improvement_attempts WHERE target=fingerprint AND status='patch') "
                    "ORDER BY impact DESC,occurrences DESC,updated DESC LIMIT 1", (MAX_REPRODUCTION_MISSES,))
        bug = dict(bugs[0]) if bugs else None
        status, proposal = await attempt(
            aid, f"https://github.com/{repo}.git", base, Editor(get_llm()),
            Checks(os.environ.get("SELF_IMPROVE_SANDBOX_IMAGE")), publisher,
            patch_dir=Path(settings.data_dir) / "improvement-patches", bug=bug,
            automerge=enabled("SELF_IMPROVE_AUTOMERGE"))
    except GuardReject as exc:
        status = str(exc)
        if bug:
            db.x("UPDATE bug_records SET status='blocked' WHERE fingerprint=?", (bug["fingerprint"],))
            db.x("UPDATE improvement_attempts SET target=? WHERE id=?", (bug["fingerprint"], aid))
    except Reject as exc:
        status = str(exc)
    except Exception:
        status = "attempt_failed"
    finally:
        db.x("UPDATE improvement_attempts SET status=?,proposal=?,finished=? WHERE id=?",
             (status, proposal, time.time(), aid))
