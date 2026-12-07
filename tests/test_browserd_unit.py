"""browserd.py units: the daemon's action table, screenshot ring and client-side auto-start.

This box cannot launch Playwright's Chromium, so the playwright module is replaced by a fake page that
records what the daemon asked it to do. The daemon code itself (serve/act/_post/call) runs for real,
including the HTTP server on loopback.
"""
import importlib.util
import os
import socket
import sys
import threading
import time
import types
from types import SimpleNamespace

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "backend"))
import pytest
from qa.patterns.checks import browser_controls

BROWSERD = os.path.join(os.path.dirname(__file__), "..", "backend", "app", "sandbox", "browserd.py")


class PlaywrightError(RuntimeError):
    pass


class FakePage:
    def __init__(self):
        self.url = "about:blank"
        self.calls = []
        self.timeout = None
        self.captcha = False
        self.closed = False
        self.context = SimpleNamespace(pages=[self])
        self.code_field = False
        self.code_typed = False
        self.elements = []
        self.frames = [self]
        self.mouse = SimpleNamespace(
            click=lambda x, y: self.calls.append(("mouse.click", x, y)),
            move=lambda x, y: self.calls.append(("mouse.move", x, y)),
            wheel=lambda dx, dy: self.calls.append(("mouse.wheel", dx, dy)),
        )
        self.keyboard = SimpleNamespace(type=lambda _: setattr(self, "code_typed", True), press=self.submit_code)

    def submit_code(self, key):
        if key == "Enter" and self.code_typed:
            self.code_field = False

    def evaluate(self, js, selector):
        return self.captcha

    def is_closed(self):
        return self.closed

    def locator(self, selector):
        def wait_for(state, **_):
            self.calls.append(("wait_for", selector, state))
            if selector == "#missing":
                raise TimeoutError("selector #missing not found")
        fields = [SimpleNamespace(is_visible=lambda: self.code_field)] if "one-time-code" in selector else []
        def select(value):
            self.calls.append(("select", selector, value))
            return [value]
        return SimpleNamespace(selector=selector, all=lambda: fields, element_handles=lambda: self.elements,
                               select_option=select, set_input_files=lambda path: self.calls.append(("upload", selector, path)),
                               first=SimpleNamespace(wait_for=wait_for, click=lambda: self.click(selector),
                               fill=lambda text: self.fill(selector, text), press=lambda key: self.press(selector, key)))

    def set_default_timeout(self, ms):
        self.timeout = ms

    def goto(self, url, wait_until="load"):
        self.calls.append(("goto", url, wait_until))
        if "127.0.0.1:1/" in url:
            raise RuntimeError("net::ERR_CONNECTION_REFUSED")
        self.url = url
        return SimpleNamespace(status=200)

    def click(self, selector):
        self.calls.append(("click", selector))
        if selector == "#missing":
            raise TimeoutError("selector #missing not found")
        if selector == "#close-popup":
            parent = FakePage()
            parent.url = "https://fixture.test/parent"
            self.closed = True
            self.context.pages = [parent]
            raise PlaywrightError("Target page has been closed")

    def is_closed(self):
        return self.closed

    def fill(self, selector, text):
        self.calls.append(("fill", selector, text))

    def press(self, selector, key):
        self.calls.append(("press", selector, key))
        if key == "Enter":
            self.url = "https://example.com/echo?q=abc"

    def wait_for_load_state(self, state):
        self.calls.append(("wait_for_load_state", state))

    def inner_text(self, selector, timeout=None):
        self.calls.append(("inner_text", selector))
        return "  Hello fixture\npara one and more"

    def title(self):
        return "Fake title"

    def screenshot(self, path=None, type=None, quality=None, mask=None):
        self.masked = [loc.selector for loc in mask or []]
        self.calls.append(("screenshot", type, quality))
        with open(path, "wb") as f:
            f.write(b"\xff\xd8fake-jpeg")


def load_browserd(monkeypatch):
    """Import browserd.py as a module with a fake playwright behind `sync_playwright`."""
    page = FakePage()
    launched = {}
    fake = types.ModuleType("playwright.sync_api")
    fake.TimeoutError = TimeoutError
    fake.Error = PlaywrightError

    class Chromium:
        def launch(self, **kw):
            launched.update(kw)
            context = SimpleNamespace(pages=[page], new_page=lambda: page, set_default_timeout=page.set_default_timeout)
            page.context = context
            return SimpleNamespace(new_context=lambda **kw2: context)

    fake.sync_playwright = lambda: SimpleNamespace(start=lambda: SimpleNamespace(chromium=Chromium()))
    monkeypatch.setitem(sys.modules, "playwright.sync_api", fake)

    spec = importlib.util.spec_from_file_location("browserd_unit", BROWSERD)
    bd = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(bd)
    return bd, page, launched


@pytest.fixture
def daemon(tmp_path, monkeypatch):
    bd, page, launched = load_browserd(monkeypatch)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        bd.PORT = s.getsockname()[1]
    monkeypatch.chdir(tmp_path)
    threading.Thread(target=bd.serve, daemon=True).start()
    for _ in range(100):  # wait for the HTTP server to answer
        try:
            bd._post({"action": "screenshot"})
            break
        except OSError:
            time.sleep(0.05)
    else:
        pytest.fail("daemon never answered")
    return SimpleNamespace(bd=bd, page=page, launched=launched, dir=tmp_path)


def test_daemon_launches_chromium_headless_without_a_sandbox(daemon):
    assert daemon.launched["headless"] is True
    assert "--no-sandbox" in daemon.launched["args"] and "--disable-dev-shm-usage" in daemon.launched["args"]
    assert daemon.page.timeout == int(os.environ.get("MC_BROWSER_TIMEOUT_MS", "15000"))


def test_navigate_prefixes_a_missing_scheme_only(daemon):
    r = daemon.bd._post({"action": "navigate", "url": "example.com"})
    assert ("goto", "https://example.com", "domcontentloaded") in daemon.page.calls
    assert r["status"] == 200 and r["url"] == "https://example.com" and r["title"] == "Fake title"
    assert r["screenshot_path"].startswith(".mc/shots/") and (daemon.dir / r["screenshot_path"]).exists()

    daemon.bd._post({"action": "navigate", "url": "data:text/html,<b>hi</b>"})
    assert ("goto", "data:text/html,<b>hi</b>", "domcontentloaded") in daemon.page.calls


def test_control_select_and_workspace_upload(daemon):
    assert daemon.bd._post({"action": "select", "selector": "#delivery", "value": "express"})["selected"] == ["express"]
    path = daemon.dir / "dispatch.txt"
    path.write_text("fixture")
    daemon.bd._post({"action": "upload", "selector": "#attachment", "path": path.name})
    assert ("upload", "#attachment", str(path)) in daemon.page.calls
    blocked = daemon.bd._post({"action": "upload", "selector": "#attachment", "path": "/etc/hostname"})
    assert "existing workspace file" in blocked["error"]


def test_click_that_closes_popup_returns_to_parent(daemon):
    out = daemon.bd._post({"action": "click", "selector": "#close-popup"})
    assert out["tab_closed"] and out["url"] == "https://fixture.test/parent"


def test_click_by_selector_and_by_coordinates(daemon):
    daemon.bd._post({"action": "click", "selector": "#go"})
    assert ("click", "#go") in daemon.page.calls
    daemon.bd._post({"action": "click", "x": 12, "y": 34})
    assert ("mouse.click", 12.0, 34.0) in daemon.page.calls
    assert ("wait_for_load_state", "domcontentloaded") in daemon.page.calls


def test_type_fills_and_submits(daemon):
    r = daemon.bd._post({"action": "type", "selector": "#q", "text": "abc", "submit": True})
    assert ("fill", "#q", "abc") in daemon.page.calls and ("press", "#q", "Enter") in daemon.page.calls
    assert r["url"] == "https://example.com/echo?q=abc"


def test_extract_defaults_to_body_and_truncates(daemon):
    r = daemon.bd._post({"action": "extract"})
    assert r["text"].startswith("  Hello fixture") and ("inner_text", "body") in daemon.page.calls
    r = daemon.bd._post({"action": "extract", "selector": "h1", "max_chars": 5})
    assert r["text"] == "  Hel" and ("inner_text", "h1") in daemon.page.calls


def test_bad_actions_come_back_as_errors_with_the_page_url(daemon):
    r = daemon.bd._post({"action": "fly"})
    assert "unknown action fly" in r["error"] and "url" in r
    r = daemon.bd._post({"action": "type"})            # no selector
    assert "KeyError" in r["error"]
    r = daemon.bd._post({"action": "click", "selector": "#missing"})
    assert "TimeoutError" in r["error"]
    r = daemon.bd._post({"action": "navigate", "url": "http://127.0.0.1:1/"})
    assert "ERR_CONNECTION_REFUSED" in r["error"]


def test_screenshot_ring_keeps_twenty_files(daemon):
    for _ in range(25):
        daemon.bd._post({"action": "screenshot"})
    shots = list((daemon.dir / ".mc" / "shots").iterdir())
    assert len(shots) == 20 and (daemon.dir / ".mc" / "shots" / "5.jpg").exists()


def test_captcha_blocks_agent_only_until_explicit_clearance(daemon):
    daemon.page.captcha = True
    click = {"action": "click", "selector": "#go"}
    assert daemon.bd._post(click)["requires_user"] == "captcha"
    assert ("click", "#go") not in daemon.page.calls
    assert daemon.bd._post({"action": "challenge_status"})["requires_user"] == "captcha"
    daemon.bd._post({**click, "human": True})
    assert ("click", "#go") in daemon.page.calls
    daemon.page.captcha = False
    assert daemon.bd._post(click)["requires_user"] == "captcha"
    assert daemon.bd._post({"action": "challenge_status"})["requires_user"] is None
    assert "requires_user" not in daemon.bd._post(click)


def test_browser_controls(daemon):
    popup = FakePage()
    popup.url = "https://example.invalid/popup"
    browser_controls(daemon.bd._post, daemon.page, popup)


def test_returns_to_open_tab_after_popup_closes(daemon):
    page = daemon.page
    popup = FakePage()
    popup.url = "https://example.invalid/popup"
    popup.context = page.context
    page.elements = [SimpleNamespace(is_visible=lambda: True, evaluate=lambda _: "Open",
                                     click=lambda: page.context.pages.append(popup))]
    post = daemon.bd._post
    post({"action": "inspect"})
    assert post({"action": "click", "index": 1})["url"] == popup.url
    popup.elements = [SimpleNamespace(is_visible=lambda: True, evaluate=lambda _: "Popup control")]
    assert post({"action": "inspect"})["elements"]
    popup.closed = True
    assert "error" in post({"action": "wait", "index": 1})
    assert post({"action": "extract"})["url"] == page.url


def test_code_field_requires_manual_submission(daemon):
    post, page = daemon.bd._post, daemon.page
    page.code_field = True
    fill = {"action": "type", "selector": "#otp", "text": "fixture"}
    assert post(fill)["requires_user"] == "verification_code"
    assert ("fill", "#otp", "fixture") not in page.calls
    assert page.masked == [daemon.bd.CODE_FIELD]
    status = {"action": "challenge_status"}
    assert post(status)["requires_user"] == "verification_code"
    post({"action": "type_text", "text": "fixture", "human": True})
    assert page.code_typed and post(status)["requires_user"] == "verification_code"
    post({"action": "key", "key": "Enter", "human": True})
    assert post({"action": "extract"})["requires_user"] == "verification_code"
    assert post(status)["requires_user"] is None
    assert "text" in post({"action": "extract"})


def test_iframe_code_requires_takeover_and_is_masked(daemon):
    post, page = daemon.bd._post, daemon.page
    frame = FakePage()
    page.frames.append(frame)
    frame.code_field = True
    assert post({"action": "inspect"})["requires_user"] == "verification_code"
    assert page.masked == [daemon.bd.CODE_FIELD, daemon.bd.CODE_FIELD]
    assert post({"action": "challenge_status"})["requires_user"] == "verification_code"
    frame.code_field = False
    assert post({"action": "challenge_status"})["requires_user"] is None


def test_human_browser_action_reports_changed_takeover_reason(daemon):
    post, page = daemon.bd._post, daemon.page
    page.captcha = True
    assert post({"action": "inspect"})["requires_user"] == "captcha"
    page.captcha = False
    page.code_field = True
    assert post({"action": "screenshot", "human": True})["requires_user"] == "verification_code"


def test_close_answers_and_would_end_the_process(daemon, monkeypatch):
    exited = []
    monkeypatch.setattr(daemon.bd.os, "_exit", lambda code=0: exited.append(code))  # keep pytest alive
    assert daemon.bd._post({"action": "close"}) == {"closed": True}
    for _ in range(100):                       # the exit happens right after the response is written
        if exited:
            break
        time.sleep(0.02)
    assert exited == [0]


def test_call_is_a_no_op_close_when_nothing_runs(monkeypatch, tmp_path):
    bd, _, _ = load_browserd(monkeypatch)
    monkeypatch.setattr(bd, "_post", lambda a, timeout=60: (_ for _ in ()).throw(ConnectionError("refused")))
    assert bd.call({"action": "close"}) == {"closed": True}


def test_call_starts_the_daemon_and_reports_when_it_never_answers(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)      # the daemon log is written under ./.mc next to the sandbox's files
    bd, _, _ = load_browserd(monkeypatch)
    spawned = []
    monkeypatch.setattr(bd, "subprocess", SimpleNamespace(Popen=lambda argv, **kw: spawned.append(argv),
                                                          DEVNULL=-3))
    monkeypatch.setattr(bd.time, "sleep", lambda s: None)
    monkeypatch.setattr(bd, "_post", lambda a, timeout=60: (_ for _ in ()).throw(ConnectionError("refused")))

    r = bd.call({"action": "navigate", "url": "example.com"})

    assert "browser daemon did not start" in r["error"]
    assert spawned and spawned[0][0] == sys.executable and spawned[0][1].endswith("browserd.py")
    assert spawned[0][2] == "serve"
    assert (tmp_path / ".mc" / "browserd.log").exists()   # log lives with the sandbox, not in /tmp
