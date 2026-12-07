"""Sandbox lifecycle and browser concurrency.

1. `LocalSandbox.stop()` removes its temp workdir (`mc-*`) and kills the browserd daemon plus
   Chromium under it, so a test run leaves no directories and no orphan processes behind.
2. `browser_*` tools are serialised per sandbox: parallel sub-agent workers share one daemon and one
   page, so two navigations at once would interleave clicks and screenshots.

The browser daemon here is a stub (this box cannot launch Playwright's Chromium); it records whether two
calls were ever inside it at the same time using `flock`, which is what the real page would suffer from.
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import pytest

from app.agent import tools, loop as loopmod
from app.agent.loop import Runner
from app.db import get_db
from app.sandbox import base
from app.sandbox.base import LocalSandbox, PREVIEWS


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def new_sbx():
    made = []

    def make(sid="life"):
        s = LocalSandbox(sid + os.urandom(2).hex())
        made.append(s)
        return s

    yield make
    for s in made:
        run(s.stop())


# ------------------------------------------------------------------ stubs
# A daemon that behaves like browserd: own session (so it is a process-group leader), a child process
# (standing in for Chromium), a pid file, and a long sleep.
DAEMON = ("import os, subprocess, sys, time\n"
          "os.setsid()\n"
          "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(600)'])\n"
          "open('.mc/pids', 'w').write(f'{os.getpid()} {child.pid}')\n"
          "time.sleep(600)\n")

# A stub browserd: flock is held for the whole call, so a second concurrent call records OVERLAP.
FAKE_BROWSERD = '''import fcntl, json, os, sys, time
LOG, BUSY, DELAY = {log!r}, {busy!r}, {delay!r}
a = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {{}}
f = open(BUSY, "a+")
overlap = False
try:
    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
except OSError:
    overlap = True
open(LOG, "a").write(("OVERLAP " if overlap else "ok ") + json.dumps(a) + "\\n")
time.sleep(DELAY)
print("__MC_RESULT__" + json.dumps({{"url": "about:blank", "title": "fake"}}), flush=True)
'''


def fake_browserd(tmp_path, delay=0.4):
    p = tmp_path / "fake_browserd.py"
    p.write_text(FAKE_BROWSERD.format(log=str(tmp_path / "calls.log"), busy=str(tmp_path / "busy.lock"), delay=delay))
    return p


def start_daemon(sbx):
    run(sbx.write(".mc/fake_daemon.py", DAEMON))
    r = run(sbx.shell("(python3 .mc/fake_daemon.py >/dev/null 2>&1 &) ; "
                      "for i in 1 2 3 4 5 6 7 8 9 10 11 12 13 14 15 16 17 18 19 20; do "
                      "[ -s .mc/pids ] && break; sleep 0.1; done; cat .mc/pids", timeout=30))
    return [int(p) for p in r["output"].split()]


def wait_dead(pids, seconds=5.0):
    deadline = time.time() + seconds
    while time.time() < deadline and any(base._alive(p) for p in pids):
        time.sleep(0.05)
    return [p for p in pids if base._alive(p)]


# ------------------------------------------------------------------ stop(): no dir, no process
def test_stop_removes_workdir_and_previews(new_sbx):
    sbx = new_sbx()
    wd = sbx.workdir
    assert os.path.basename(wd).startswith("mc-") and os.path.isdir(wd)
    run(sbx.write("keep.txt", "x"))
    run(sbx.expose(8000))
    assert PREVIEWS[sbx.sid][8000] == "http://127.0.0.1:8000"

    run(sbx.stop())

    assert not os.path.exists(wd), "temp workdir survived stop()"
    assert sbx.sid not in PREVIEWS
    run(sbx.stop())  # idempotent: a second stop is a no-op, not an error


def test_stop_kills_daemon_and_its_child(new_sbx):
    sbx = new_sbx()
    pids = start_daemon(sbx)
    assert len(pids) == 2 and all(base._alive(p) for p in pids), "stub daemon did not start"

    run(sbx.stop())

    assert wait_dead(pids) == [], "browserd / Chromium survived stop()"


def test_procs_under_posix_uses_cwd_and_command_line(monkeypatch, tmp_path):
    target_pid, child_pid = 12345, 12346

    def fake_run(command, **kwargs):
        if command[0] == "lsof":
            return SimpleNamespace(stdout=f"p{target_pid}\nfcwd\nn{tmp_path}\n")
        return SimpleNamespace(stdout=f"{child_pid} python {tmp_path}/.mc/child.py\n")

    monkeypatch.setattr(base.subprocess, "run", fake_run)
    assert base._procs_under_posix(str(tmp_path), os.getpid()) == [target_pid, child_pid]


def test_stop_does_not_touch_processes_outside_the_sandbox(new_sbx, tmp_path):
    sbx = new_sbx()
    outsider = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(tmp_path))
    try:
        time.sleep(0.3)
        start_daemon(sbx)
        run(sbx.stop())
        assert base._alive(outsider.pid), "stop() killed a process that was not the sandbox's"
    finally:
        outsider.kill()
        outsider.wait()


def test_stop_asks_the_daemon_to_close_first(new_sbx, tmp_path):
    """Graceful path: the close action is sent to the daemon on the sandbox's own port before any kill."""
    sbx = new_sbx()
    seen = tmp_path / "close.json"
    run(sbx.write(".mc/browserd.py",
                  "import json, os, sys\n"
                  f"open({str(seen)!r}, 'w').write(json.dumps({{'argv': sys.argv[2:], "
                  "'port': os.environ.get('MC_BROWSER_PORT')}))\n"
                  "print('__MC_RESULT__' + json.dumps({'closed': True}))\n"))
    sbx._browserd_ok = True

    run(sbx.stop())

    got = json.loads(seen.read_text())
    assert got["port"] == str(sbx.browser_port)
    assert json.loads(got["argv"][0]) == {"action": "close"}
    assert not os.path.exists(sbx.workdir)


def test_browser_lock_is_per_sandbox(new_sbx):
    a, b = new_sbx(), new_sbx()

    async def locks():
        return a.browser_lock(), a.browser_lock(), b.browser_lock()

    a1, a2, b1 = run(locks())
    assert a1 is a2 and a1 is not b1


# ------------------------------------------------------------------ browser lock under concurrency
def test_two_concurrent_browser_calls_are_serialized(new_sbx, tmp_path, monkeypatch):
    fake = fake_browserd(tmp_path)
    monkeypatch.setattr(tools, "_BROWSERD", str(fake))
    sbx = new_sbx()

    async def both():
        return await asyncio.gather(tools.browser(sbx, "navigate", {"url": "http://a.invalid/"}),
                                    tools.browser(sbx, "screenshot", {}))

    t0 = time.time()
    r = run(both())
    took = time.time() - t0

    lines = (tmp_path / "calls.log").read_text().strip().splitlines()
    assert len(lines) == 2 and len(r) == 2
    assert not any(l.startswith("OVERLAP") for l in lines), "two browser calls were inside the page at once"
    assert took >= 0.75, f"calls were not serialised ({took:.2f}s for 2 x 0.4s)"


def test_without_the_lock_the_same_scenario_overlaps(new_sbx, tmp_path, monkeypatch):
    """Proves the test above has teeth: with the guard disabled the overlap is recorded."""
    from contextlib import nullcontext
    fake = fake_browserd(tmp_path, delay=0.8)   # a wide window, so a slow box cannot hide the overlap
    monkeypatch.setattr(tools, "_BROWSERD", str(fake))
    monkeypatch.setattr(tools, "_browser_guard", lambda sbx: nullcontext())
    sbx = new_sbx()

    async def both():
        return await asyncio.gather(tools.browser(sbx, "navigate", {"url": "http://a.invalid/"}),
                                    tools.browser(sbx, "screenshot", {}))

    run(both())

    lines = (tmp_path / "calls.log").read_text().strip().splitlines()
    assert any(l.startswith("OVERLAP") for l in lines)


def test_two_sandboxes_do_not_block_each_other(new_sbx, tmp_path, monkeypatch):
    # both sandboxes share one fake daemon *file*, so an overlap line means they really ran together
    monkeypatch.setattr(tools, "_BROWSERD", str(fake_browserd(tmp_path, delay=0.8)))
    a, b = new_sbx(), new_sbx()

    async def both():
        return await asyncio.gather(tools.browser(a, "screenshot", {}), tools.browser(b, "screenshot", {}))

    t0 = time.time()
    run(both())
    lines = (tmp_path / "calls.log").read_text().strip().splitlines()
    assert len(lines) == 2
    assert any(l.startswith("OVERLAP") for l in lines), "one lock was shared by two sandboxes"
    assert time.time() - t0 < 1.6


class TwoBrowserWorkersLLM:
    """Intent/plan/verify replies plus: fan out to two workers, each opens one page in the browser."""
    model = "mock"

    async def json(self, messages):
        sysmsg, user = messages[0]["content"], messages[1]["content"]
        if "INTENT" in sysmsg:
            return {"goals": ["browse"], "success_criteria": "two browser results"}
        if "PLANNER" in sysmsg:
            return {"title": "Browse both", "steps": [{"id": "1", "description": "browse two pages in parallel"}]}
        if "PLAN_REVIEW" in sysmsg:
            return {"issues": "", "steps": []}
        if "THINK" in sysmsg:
            return {"approach": "open both pages"}
        if "VERIFIER" in sysmsg:
            return {"ok": True, "issue": ""}
        done = [m["content"] for m in messages if m["content"].startswith("Tool result:")]
        if "You are worker" in user:
            if not done:
                task = user.rsplit("Your sub-task:", 1)[1].strip()
                return {"thought": "open a page", "tool": "browser_navigate", "args": {"url": f"http://127.0.0.1/{task}"}}
            return {"thought": "done", "tool": "step_complete", "args": {"success": True, "result": "opened one page"}}
        if not done:
            return {"thought": "fan out", "tool": "spawn_subagents",
                    "args": {"tasks": ["browse one page", "browse two page"]}}
        return {"thought": "done", "tool": "step_complete", "args": {"success": True, "result": "both pages opened"}}


def test_two_subagents_browsing_at_once_are_serialized(new_sbx, tmp_path, monkeypatch):
    """End to end through the runner: two worker loops share the sandbox and call browser_navigate together."""
    sbx = new_sbx("sub")
    monkeypatch.setattr(tools, "_BROWSERD", str(fake_browserd(tmp_path)))
    monkeypatch.setattr(loopmod, "make_sandbox", lambda sid: sbx)
    monkeypatch.setattr(loopmod, "get_llm", lambda *a, **k: TwoBrowserWorkersLLM())
    sid = "life-sub" + os.urandom(2).hex()
    get_db().create_session(sid=sid)

    run(Runner(sid, "mock").run("open two pages at the same time"))

    evs = get_db().events_after(sid, 0)
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    browses = [c for c in called if c["function"] == "browser_navigate"]
    assert len(browses) == 2
    assert {c["subagent_id"] for c in browses} == {"1.1", "1.2"}   # two different workers
    assert all("error" not in c["content"] for c in browses)
    subs = [e["data"] for e in evs if e["event"] == "subagent" and e["data"]["status"] == "completed"]
    assert len(subs) == 2 and all(s["result"] == "opened one page" for s in subs)

    lines = (tmp_path / "calls.log").read_text().strip().splitlines()
    assert not any(l.startswith("OVERLAP") for l in lines), "the two workers were inside the page at once"
    actions = [json.loads(l.split(" ", 1)[1])["action"] for l in lines]
    assert actions.count("navigate") == 2
    assert actions[-1] == "close"  # and stop() still shut the daemon down afterwards
