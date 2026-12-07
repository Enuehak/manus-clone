"""Tool tests: happy paths + failure paths (timeouts, bad input, network down, sandbox crash, oversized output,
path traversal, command injection) + WebSocket integration runs driven by the mock model (MOCK_SCRIPT)."""
import asyncio, json, os, shutil, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import httpx, pytest
from fastapi.testclient import TestClient
from app.main import app
from app.agent import tools, web, loop as loopmod
from app.agent.tools import run_tool, observation
from app.sandbox import base
from app.sandbox.base import LocalSandbox, PREVIEWS, preview_service_manifest, preview_route_manifest
from app import scheduler
from app.config import settings
from app.db import get_db

try:
    import playwright  # noqa
    HAVE_PW = True
except ImportError:
    HAVE_PW = False


def _chromium_starts() -> bool:
    """Playwright being importable is not enough: the bundled Chromium may be missing or unable to start
    (no user namespaces, no /dev/shm, a minimal container). Probed in a child process so a failed launch
    cannot leave Playwright's sync loop running in this one."""
    if not HAVE_PW:
        return False
    code = ("from playwright.sync_api import sync_playwright\n"
            "pw = sync_playwright().start()\n"
            "b = pw.chromium.launch(headless=True, args=['--no-sandbox', '--disable-dev-shm-usage'])\n"
            "b.close(); pw.stop(); print('ok')\n")
    try:
        r = subprocess.run([sys.executable, "-c", code], capture_output=True, timeout=90)
        return b"ok" in r.stdout
    except Exception:
        return False


HAVE_CHROMIUM = _chromium_starts()
needs_pw = pytest.mark.skipif(not HAVE_PW, reason="playwright not installed")
needs_chromium = pytest.mark.skipif(not HAVE_CHROMIUM, reason="Playwright's Chromium cannot start in this environment")
HAVE_NODE = shutil.which("node") is not None
needs_node = pytest.mark.skipif(not HAVE_NODE, reason="node is not installed in this environment")


def run(coro):
    return asyncio.run(coro)


class Ctx:
    def __init__(self, sid="t"):
        self.sid, self.tool_call_id, self.step_id, self.subagent_id, self.events = sid, "c1", "1", None, []

    async def emit(self, ev, data):
        self.events.append((ev, data))


@pytest.fixture
def sbx():
    s = LocalSandbox("t" + os.urandom(3).hex())
    yield s
    run(s.stop())


# ---------------------------------------------------------------- local http fixture server
PAGE = b"""<html><head><title>Fixture</title><style>.x{}</style><script>var secret=1</script></head>
<body><h1>Hello fixture</h1><p>para one</p><a id="lnk" href="/two">next</a>
<form action="/echo"><input id="q" name="q"><button type="submit">go</button></form></body></html>"""


class _H(BaseHTTPRequestHandler):
    def log_message(self, *a): pass

    def _send(self, code, body, ctype="text/html", extra=None):
        self.send_response(code); self.send_header("content-type", ctype)
        for k, v in (extra or {}).items(): self.send_header(k, v)
        self.send_header("content-length", str(len(body))); self.end_headers()
        if self.command != "HEAD": self.wfile.write(body)

    def do_GET(self):
        if self.path == "/delayed-heading":
            return self._send(200, b"<html><body><script>setTimeout(() => {"
                              b"document.body.insertAdjacentHTML('beforeend', '<h1>Late heading</h1>')"
                              b"}, 700)</script></body></html>")
        if self.path.startswith("/two"):
            return self._send(200, b"<html><title>Two</title><body>page two</body></html>")
        if self.path.startswith("/echo"):
            return self._send(200, f"<html><title>Echo</title><body>echo {self.path}</body></html>".encode())
        if self.path.startswith("/json"):
            return self._send(200, b'{"a": 1}', "application/json")
        return self._send(200, PAGE)

    def do_POST(self):
        n = int(self.headers.get("content-length", 0))
        return self._send(201, b"posted:" + self.rfile.read(n), "text/plain")


@pytest.fixture(scope="module")
def site():
    srv = ThreadingHTTPServer(("127.0.0.1", 0), _H)
    t = threading.Thread(target=srv.serve_forever, daemon=True); t.start()
    yield f"http://127.0.0.1:{srv.server_address[1]}", srv.server_address[1]
    srv.shutdown()


# ================================================================ code_exec
def test_code_exec_python(sbx):
    r = run(run_tool(sbx, "code_exec", {"language": "python", "code": "print(6*7)"}))
    assert r["exit_code"] == 0 and r["console"][0]["output"].strip() == "42" and not r["timed_out"]


@needs_node
def test_code_exec_node(sbx):
    r = run(run_tool(sbx, "code_exec", {"language": "node", "code": "console.log([1,2].length)"}))
    assert r["language"] == "node" and r["console"][0]["output"].strip() == "2"


def test_code_exec_error_exit_code(sbx):
    r = run(run_tool(sbx, "code_exec", {"code": "raise SystemExit(3)"}))
    assert r["exit_code"] == 3
    r = run(run_tool(sbx, "code_exec", {"code": "def ("}))
    assert r["exit_code"] != 0 and "SyntaxError" in r["console"][0]["output"]


def test_code_exec_timeout_is_enforced(sbx):
    t0 = time.time()
    r = run(run_tool(sbx, "code_exec", {"code": "import time; time.sleep(30)", "timeout": 1}))
    assert r["timed_out"] and time.time() - t0 < 8


def test_code_exec_oversized_output_is_capped(sbx):
    r = run(run_tool(sbx, "code_exec", {"code": "print('x'*2_000_000)"}))
    assert len(r["console"][0]["output"]) <= 8000
    assert len(observation(r)) <= 4000


@pytest.mark.parametrize("lang", ["ruby", "python; touch PWNED", "$(touch PWNED)", ""])
def test_code_exec_rejects_bad_language(sbx, lang):
    with pytest.raises(ValueError):
        run(run_tool(sbx, "code_exec", {"language": lang, "code": "1"}))
    assert not os.path.exists(os.path.join(sbx.workdir, "PWNED"))


def test_code_exec_code_is_not_shell_interpreted(sbx):
    r = run(run_tool(sbx, "code_exec", {"code": "print('$(touch PWNED)`touch PWNED2`')"}))
    assert "$(touch PWNED)" in r["console"][0]["output"]
    assert not os.path.exists(os.path.join(sbx.workdir, "PWNED")) and not os.path.exists(os.path.join(sbx.workdir, "PWNED2"))


def test_code_exec_timeout_clamped_and_validated():
    seen = {}

    class Fake:
        async def write(self, p, c): return {}
        async def shell(self, cmd, timeout=60):
            seen["cmd"], seen["t"] = cmd, timeout; return {"exit_code": 0, "output": ""}
    run(run_tool(Fake(), "code_exec", {"code": "1", "timeout": 99999}))
    if os.name == "nt":
        assert ".mc\\code_" in seen["cmd"] and "timeout " not in seen["cmd"]
    else:
        assert "timeout -k 2 120 " in seen["cmd"]
    assert seen["t"] == 122
    run(run_tool(Fake(), "code_exec", {"code": "1", "timeout": -5}))
    if os.name == "nt":
        assert ".mc\\code_" in seen["cmd"] and "timeout " not in seen["cmd"]
    else:
        assert "timeout -k 2 1 " in seen["cmd"]
    assert seen["t"] == 3
    with pytest.raises(ValueError):
        run(run_tool(Fake(), "code_exec", {"code": "1", "timeout": "abc"}))


# ================================================================ shell / file safety
def test_execution_tools_have_distinct_defaults_and_shell_respects_explicit_timeout():
    seen = []

    class Fake:
        async def write(self, path, content):
            return {}

        async def shell(self, cmd, timeout=60):
            seen.append((cmd, timeout))
            return {"exit_code": 0, "output": ""}

    sbx = Fake()
    run(run_tool(sbx, "shell_exec", {"command": "true"}))
    run(run_tool(sbx, "code_exec", {"code": "pass"}))
    run(run_tool(sbx, "shell_exec", {"command": "true", "timeout": 1}))
    assert seen[0] == ("true", 60)
    assert seen[1][0].startswith("timeout -k 2 30 ") and seen[1][1] == 32
    assert seen[2] == ("true", 1)


def test_shell_timeout_kills_process_group(sbx):
    run(sbx.write(".mc/timeout_parent.py",
                  "import subprocess, sys, time\n"
                  "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                  "open('.mc/timeout-child.pid', 'w').write(str(child.pid))\n"
                  "time.sleep(30)\n"))
    t0 = time.time()
    r = run(sbx.shell(f'"{sys.executable}" .mc/timeout_parent.py', timeout=1))
    assert r["exit_code"] == -1 and time.time() - t0 < 5
    with open(os.path.join(sbx.workdir, ".mc", "timeout-child.pid"), encoding="ascii") as f:
        child_pid = int(f.read())
    deadline = time.time() + 5
    while base._alive(child_pid) and time.time() < deadline:
        time.sleep(0.05)
    assert not base._alive(child_pid), "timed-out child process survived"


@pytest.mark.parametrize("path", ["../escape.txt", "/etc/passwd", "a/../../escape.txt", "/tmp/x"])
def test_file_path_traversal_blocked(sbx, path):
    with pytest.raises(PermissionError):
        run(run_tool(sbx, "file_write", {"path": path, "content": "x"}))
    with pytest.raises(PermissionError):
        run(run_tool(sbx, "file_read", {"path": path}))


def test_file_symlink_escape_blocked(sbx):
    os.symlink("/etc", os.path.join(sbx.workdir, "lnk"))
    with pytest.raises(PermissionError):
        run(run_tool(sbx, "file_read", {"path": "lnk/hostname"}))


def test_unknown_tool_raises(sbx):
    for name in ("nope", "browser_hack", "browser_"):
        with pytest.raises(ValueError):
            run(run_tool(sbx, name, {}))


# ================================================================ web_search
DDG_HTML = """<div class="results">
<div class="result results_links results_links_deep web-result"><div class="links_main links_deep result__body">
<h2 class="result__title"><a rel="nofollow" class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fdocs.openshift.com%2Froutes&amp;rut=abc">OpenShift <b>Routes</b></a></h2>
<a class="result__snippet" href="x">Routes expose <b>services</b> &amp; more.</a></div></div>
<div class="result results_links web-result result--ad"><h2><a class="result__a" href="https://duckduckgo.com/y.js?ad=1">AD</a></h2></div>
<div class="result results_links web-result"><h2><a class="result__a" href="https://example.org/b">Second</a></h2>
<a class="result__snippet" href="x">snippet two</a></div></div>"""
DDG_LITE = """<table><tr><td><a rel="nofollow" href="https://lite.example/1" class='result-link'>Lite One</a></td></tr>
<tr><td class='result-snippet'>first <b>snip</b></td></tr>
<tr><td><a rel="nofollow" href="https://lite.example/2" class='result-link'>Lite Two</a></td></tr>
<tr><td class='result-snippet'>second</td></tr></table>"""


@pytest.fixture
def mock_http(monkeypatch):
    routes = {}

    def handler(req: httpx.Request):
        key = f"{req.method} {req.url.host}{req.url.path}"
        fn = routes.get(key) or routes.get(f"* {req.url.host}{req.url.path}")
        if fn is None:
            raise httpx.ConnectError("no route", request=req)
        return fn(req)
    monkeypatch.setattr(web, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(web, "_resolve", lambda host, port: [(0, 0, 0, "", ("10.0.0.9" if "internal" in host else "93.184.216.34", port))])
    return routes


def test_parse_ddg_html_fixture():
    res = web.parse_ddg(DDG_HTML, 10)
    assert res[0] == {"title": "OpenShift Routes", "url": "https://docs.openshift.com/routes", "snippet": "Routes expose services & more."}
    assert len(res) == 2 and all("y.js" not in r["url"] for r in res)
    assert len(web.parse_ddg(DDG_HTML, 1)) == 1


def test_web_search_primary(mock_http):
    mock_http["POST html.duckduckgo.com/html/"] = lambda r: httpx.Response(200, text=DDG_HTML)
    r = run(run_tool(None, "web_search", {"query": "openshift routes", "max_results": 5}))
    assert r["engine"] == "duckduckgo-html" and r["results"][1]["url"] == "https://example.org/b"


def test_web_search_empty_html_falls_back_to_lite(mock_http):
    mock_http["POST html.duckduckgo.com/html/"] = lambda r: httpx.Response(200, text="<html>no results</html>")
    mock_http["POST lite.duckduckgo.com/lite/"] = lambda r: httpx.Response(200, text=DDG_LITE)
    r = run(web.web_search("q", 10))
    assert r["engine"] == "duckduckgo-lite"
    assert r["results"] == [{"title": "Lite One", "url": "https://lite.example/1", "snippet": "first snip"},
                            {"title": "Lite Two", "url": "https://lite.example/2", "snippet": "second"}]


def test_web_search_challenge_switches_to_bing_without_retrying_duckduckgo(mock_http):
    mock_http["POST html.duckduckgo.com/html/"] = lambda r: httpx.Response(202, text="anomaly detected")
    mock_http["POST lite.duckduckgo.com/lite/"] = lambda r: pytest.fail("challenged provider was retried")
    mock_http["GET www.bing.com/search"] = lambda r: httpx.Response(200, text=(
        '<li class="b_algo"><h2><a href="https://www.bing.com/ck/a?u=a1aHR0cHM6Ly9kb2NzLnB5dGhvbi5vcmcv">'
        'Python <b>Docs</b></a></h2><p>Official documentation</p></li>'))
    assert run(web.web_search("Python documentation"))["results"] == [
        {"title": "Python Docs", "url": "https://docs.python.org/", "snippet": "Official documentation"}]


def test_web_search_times_out_and_uses_wikipedia(monkeypatch):
    async def handler(req):
        if req.url.host == "html.duckduckgo.com":
            await asyncio.sleep(1)
        if req.url.host == "en.wikipedia.org":
            return httpx.Response(200, json={"pages": [{"key": "Python_(programming_language)", "title": "Python",
                                                       "excerpt": "<b>Python</b> is a language."}]})
        return httpx.Response(200, text="<html>no results</html>")

    monkeypatch.setattr(web, "_SEARCH_TIMEOUT", 0.05)
    monkeypatch.setattr(web, "_transport", httpx.MockTransport(handler))
    r = run(web.web_search("Python"))
    assert r["engine"] == "wikipedia"
    assert r["results"] == [{"title": "Python", "url": "https://en.wikipedia.org/wiki/Python_%28programming_language%29",
                             "snippet": "Python is a language."}]


def test_web_search_searxng_fallback(mock_http, monkeypatch):
    mock_http["POST html.duckduckgo.com/html/"] = lambda r: httpx.Response(403, text="no")
    mock_http["POST lite.duckduckgo.com/lite/"] = lambda r: httpx.Response(429, text="slow down")
    mock_http["GET searx.local/search"] = lambda r: httpx.Response(200, json={"results": [{"title": "S", "url": "https://s", "content": "c"}]})
    monkeypatch.setenv("SEARXNG_URL", "http://searx.local/")
    r = run(web.web_search("q"))
    assert r["engine"] == "searxng" and r["results"] == [{"title": "S", "url": "https://s", "snippet": "c"}]


def test_web_search_network_down(mock_http, monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)  # no routes -> every request raises ConnectError
    with pytest.raises(web.SearchBlocked) as e:
        run(web.web_search("q"))
    assert "ConnectError" in str(e.value)
    assert "웹 검색에 실패했어요." in str(e.value)
    assert "bing: 연결 오류" in str(e.value) and "wikipedia: 연결 오류" in str(e.value)


@pytest.mark.parametrize("q", ["", "   "])
def test_web_search_empty_query(q):
    with pytest.raises(ValueError):
        run(web.web_search(q))


def test_web_search_live_or_documented_block():
    """Live call. From this build host DuckDuckGo answers with a bot challenge; accept either outcome but never a crash."""
    try:
        r = run(web.web_search("python programming language", 3))
    except web.SearchBlocked as e:
        pytest.skip(f"live search blocked from this IP: {e}")
    except httpx.HTTPError as e:
        pytest.skip(f"no network: {e}")
    assert isinstance(r["results"], list)


# ================================================================ web_fetch
def test_web_fetch_html_to_text(mock_http):
    mock_http["GET pub.example/a"] = lambda r: httpx.Response(200, html=PAGE.decode())
    r = run(web.web_fetch("pub.example/a"))
    assert r["title"] == "Fixture" and "Hello fixture" in r["text"] and "secret" not in r["text"] and ".x{}" not in r["text"]


def test_web_fetch_truncates(mock_http):
    mock_http["GET pub.example/big"] = lambda r: httpx.Response(200, text="y" * 100000, headers={"content-type": "text/plain"})
    r = run(web.web_fetch("https://pub.example/big", max_chars=1000))
    assert len(r["text"]) == 1000 and r["truncated"]
    r = run(web.web_fetch("https://pub.example/big", max_chars=10**9))
    assert len(r["text"]) == 50000


@pytest.mark.parametrize("url", ["http://127.0.0.1:8000/api/health", "http://169.254.169.254/latest/meta-data",
                                 "http://[::1]/", "http://10.0.0.5/", "http://0.0.0.0/"])
def test_web_fetch_ssrf_blocked(url):
    with pytest.raises(PermissionError):
        run(web.web_fetch(url))


def test_web_fetch_localhost_name_is_refused():
    """A loopback name must never be fetched. If the box cannot resolve `localhost` at all, the refusal is
    the resolver error; if it can, it is the non-public address guard. Both mean: no request is made."""
    try:
        socket.getaddrinfo("localhost", 80)
    except OSError:
        with pytest.raises(OSError):
            run(web.web_fetch("http://localhost/"))
    else:
        with pytest.raises(PermissionError):
            run(web.web_fetch("http://localhost/"))


@pytest.mark.parametrize("url", ["file:///etc/passwd", "ftp://x/y", "gopher://x", "http://"])
def test_web_fetch_bad_scheme(url):
    with pytest.raises((ValueError, PermissionError)):
        run(web.web_fetch(url))


def test_web_fetch_redirect_to_internal_blocked(mock_http):
    mock_http["GET pub.example/r"] = lambda r: httpx.Response(302, headers={"location": "http://internal.svc/secret"})
    mock_http["GET internal.svc/secret"] = lambda r: httpx.Response(200, text="SECRET")
    with pytest.raises(PermissionError):
        run(web.web_fetch("https://pub.example/r"))


def test_web_fetch_redirect_loop_capped(mock_http):
    mock_http["GET pub.example/loop"] = lambda r: httpx.Response(302, headers={"location": "/loop"})
    with pytest.raises(httpx.HTTPStatusError):
        run(web.web_fetch("https://pub.example/loop"))


def test_web_fetch_binary_rejected_and_http_errors(mock_http):
    mock_http["GET pub.example/img"] = lambda r: httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"})
    mock_http["GET pub.example/404"] = lambda r: httpx.Response(404, text="nope")
    with pytest.raises(ValueError):
        run(web.web_fetch("https://pub.example/img"))
    with pytest.raises(httpx.HTTPStatusError):
        run(web.web_fetch("https://pub.example/404"))
    with pytest.raises(httpx.ConnectError):  # network down
        run(web.web_fetch("https://pub.example/unrouted"))


def test_web_fetch_json_passthrough(mock_http):
    mock_http["GET pub.example/j"] = lambda r: httpx.Response(200, json={"k": [1, 2]})
    assert json.loads(run(web.web_fetch("https://pub.example/j"))["text"]) == {"k": [1, 2]}


# ================================================================ browser (real headless Chromium via in-sandbox daemon)
@needs_chromium
def test_browser_navigate_extract_type_click_screenshot(sbx, site):
    url, _ = site
    ctx = Ctx(sbx.sid)
    r = run(run_tool(sbx, "browser_navigate", {"url": url + "/"}, ctx))
    assert r["title"] == "Fixture" and r["status"] == 200 and r["screenshot_url"].startswith("/api/v1/files/")
    assert "screenshot" not in r  # base64 never stored in the tool event
    frames = [d for e, d in ctx.events if e == "browser_frame"]
    assert frames and frames[0]["image"].startswith("data:image/jpeg;base64,") and frames[0]["tool_call_id"] == "c1"
    assert "Hello fixture" in run(run_tool(sbx, "browser_extract", {"selector": "h1"}, ctx))["text"]
    r = run(run_tool(sbx, "browser_type", {"selector": "#q", "text": "abc", "submit": True}, ctx))
    assert "/echo?q=abc" in r["url"]
    run(run_tool(sbx, "browser_navigate", {"url": url + "/"}, ctx))
    assert run(run_tool(sbx, "browser_click", {"selector": "#lnk"}, ctx))["title"] == "Two"
    shot = run(run_tool(sbx, "browser_screenshot", {}, ctx))
    fid = shot["screenshot_url"].rsplit("/", 1)[1]
    resp = TestClient(app).get(f"/api/v1/files/{fid}")
    assert resp.status_code == 200 and resp.content[:2] == b"\xff\xd8"  # JPEG magic


@needs_chromium
def test_browser_extract_waits_briefly_for_a_client_rendered_heading(sbx, site):
    url, _ = site
    run(run_tool(sbx, "browser_navigate", {"url": url + "/delayed-heading"}))
    result = run(run_tool(sbx, "browser_extract", {"selector": "h1"}))
    assert result["text"] == "Late heading"


@needs_chromium
def test_browser_bad_selector_and_bad_url_fail_cleanly(sbx, site):
    url, _ = site
    run(run_tool(sbx, "browser_navigate", {"url": url}, Ctx()))
    with pytest.raises(RuntimeError, match="Timeout|timeout"):
        run(run_tool(sbx, "browser_click", {"selector": "#does-not-exist"}, Ctx()))
    with pytest.raises(RuntimeError):
        run(run_tool(sbx, "browser_navigate", {"url": "http://127.0.0.1:1/"}, Ctx()))
    with pytest.raises(RuntimeError, match="unknown action|KeyError"):
        run(tools.browser(sbx, "teleport", {}, Ctx()))
    # failed navigation leaves Chromium on its error page (empty text), but the daemon survives all errors
    assert run(run_tool(sbx, "browser_extract", {}, Ctx()))["text"] == ""
    run(run_tool(sbx, "browser_navigate", {"url": url}, Ctx()))
    assert "Hello fixture" in run(run_tool(sbx, "browser_extract", {}, Ctx()))["text"]


@needs_chromium
def test_browser_command_injection_not_executed(sbx, site):
    url, _ = site
    evil = ["x'; touch PWNED; echo '", "$(touch PWNED)", "`touch PWNED`", "a\"; touch PWNED; \""]
    for e in evil:
        try:
            run(run_tool(sbx, "browser_navigate", {"url": e}, Ctx()))
        except RuntimeError:
            pass
        try:
            run(run_tool(sbx, "browser_type", {"selector": e, "text": e}, Ctx()))
        except RuntimeError:
            pass
    assert not os.path.exists(os.path.join(sbx.workdir, "PWNED"))


@needs_chromium
def test_browser_daemon_crash_recovers(sbx, site):
    url, _ = site
    run(run_tool(sbx, "browser_navigate", {"url": url}, Ctx()))
    run(sbx.shell(f"pkill -9 -f 'browserd.py serve' ; sleep 0.5", timeout=10))  # simulate sandbox-side crash
    r = run(run_tool(sbx, "browser_navigate", {"url": url + "/two"}, Ctx()))  # auto-restarts the daemon
    assert r["title"] == "Two"


def test_browser_driver_garbage_output_raises():
    class Fake:
        browser_port, _browserd_ok = 1, True
        async def shell(self, cmd, timeout=60): return {"exit_code": 139, "output": "Segmentation fault"}
    with pytest.raises(RuntimeError, match="browser driver failed.*139"):
        run(tools.browser(Fake(), "navigate", {"url": "x"}, Ctx()))


def test_browser_args_are_single_quoted_json():
    seen = {}

    class Fake:
        browser_port, _browserd_ok = 4242, True
        async def shell(self, cmd, timeout=60):
            seen["cmd"] = cmd
            return {"exit_code": 0, "output": 'DeprecationWarning: x\n__MC_RESULT__{"url":"u","title":"t"}\nCoverage.py warning: noise'}
    assert run(tools.browser(Fake(), "navigate", {"url": "it's $(x)"}, None)) == {"url": "u", "title": "t"}  # noise ignored
    assert seen["cmd"].startswith("MC_BROWSER_PORT=4242 python3 .mc/browserd.py call '")
    import shlex
    argv = shlex.split(seen["cmd"].split(" ", 1)[1])
    assert json.loads(argv[3]) == {"action": "navigate", "url": "it's $(x)"}


# ================================================================ preview_port
@pytest.mark.parametrize("port", [0, 80, 1023, 65536, -1])
def test_preview_bad_ports(sbx, port):
    with pytest.raises(ValueError):
        run(run_tool(sbx, "preview_port", {"port": port}, Ctx()))
    with pytest.raises(ValueError):
        run(run_tool(sbx, "preview_port", {"port": "abc"}, Ctx()))


def test_preview_local_proxy_roundtrip(sbx, site):
    _, port = site
    ctx = Ctx(sbx.sid)
    r = run(run_tool(sbx, "preview_port", {"port": port}, ctx))
    assert r["mode"] == "proxy" and r["url"].endswith(f"/api/v1/preview/{sbx.sid}/{port}/")
    assert ctx.events[0][0] == "preview" and ctx.events[0][1]["port"] == port
    c = TestClient(app)
    g = c.get(f"/api/v1/preview/{sbx.sid}/{port}/two?x=1")
    assert g.status_code == 200 and "page two" in g.text
    p = c.post(f"/api/v1/preview/{sbx.sid}/{port}/any", content=b"body!")
    assert p.status_code == 201 and p.text == "posted:body!"
    assert c.get(f"/api/v1/preview/{sbx.sid}/{port + 1 if port < 65535 else 1}/").status_code == 404  # not exposed
    assert c.get(f"/api/v1/preview/other-session/{port}/").status_code == 404                      # other session
    run(sbx.stop())
    assert c.get(f"/api/v1/preview/{sbx.sid}/{port}/").status_code == 404                           # gone after stop


def test_ws_final_message_warns_that_preview_is_temporary(site):
    _, port = site
    sid = "preview-expiry-report"
    evs = _ws_run(_script([["preview_port", {"port": port}]]), sid)
    url = f"/api/v1/preview/{sid}/{port}/"
    for _ in range(50):
        if sid not in PREVIEWS:
            break
        time.sleep(0.02)
    assert TestClient(app).get(url).status_code == 404
    report = [f["data"]["content"] for f in evs if f["event"] == "message" and f["data"]["role"] == "assistant"][-1]
    assert url in report and "only while the sandbox is running" in report


def test_preview_upstream_down_502(sbx):
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); dead = s.getsockname()[1]
    run(sbx.expose(dead))
    assert TestClient(app).get(f"/api/v1/preview/{sbx.sid}/{dead}/").status_code == 502


def test_preview_requires_auth_when_token_set(sbx, site, monkeypatch):
    _, port = site
    run(sbx.expose(port))
    monkeypatch.setattr(settings, "app_token", "s3cret")
    c = TestClient(app)
    assert c.get(f"/api/v1/preview/{sbx.sid}/{port}/").status_code == 401
    assert c.get(f"/api/v1/preview/{sbx.sid}/{port}/", headers={"authorization": "Bearer s3cret"}).status_code == 200
    assert c.get("/api/v1/files/whatever").status_code == 401


def test_preview_manifests():
    pod = "sbx-" + "a" * 70
    svc = preview_service_manifest(pod, 3000, "uid-1")
    rt = preview_route_manifest(pod, 3000, "uid-1", "apps.example.com")
    assert len(svc["metadata"]["name"]) <= 63 and svc["metadata"]["name"] == rt["metadata"]["name"]
    assert svc["spec"]["selector"] == {"mc-sandbox": pod} and svc["spec"]["ports"][0]["targetPort"] == 3000
    assert svc["metadata"]["ownerReferences"][0] == {"apiVersion": "v1", "kind": "Pod", "name": pod, "uid": "uid-1", "blockOwnerDeletion": False}
    assert rt["spec"]["tls"]["termination"] == "edge" and rt["spec"]["host"].endswith(".apps.example.com")
    assert "host" not in preview_route_manifest("p", 3000)["spec"] and preview_route_manifest("p", 3000)["metadata"]["ownerReferences"] == []
    assert base.pod_manifest("sbx-x")["metadata"]["labels"]["mc-sandbox"] == "sbx-x"


class _FakeCore:
    def __init__(self): self.created = []
    def create_namespaced_service(self, ns, body): self.created.append(("svc", ns, body))


def _fake_k8s(monkeypatch, route_result):
    import types, sys
    calls = []

    class CO:
        def create_namespaced_custom_object(self, g, v, ns, plural, body):
            calls.append((g, v, ns, plural, body))
            if isinstance(route_result, Exception): raise route_result
            return route_result
    client = types.SimpleNamespace(CustomObjectsApi=CO)
    monkeypatch.setitem(sys.modules, "kubernetes", types.SimpleNamespace(client=client))
    monkeypatch.setitem(sys.modules, "kubernetes.client", client)
    k = base.K8sSandbox.__new__(base.K8sSandbox)
    k.sid, k.name, k.ns, k.api, k.pod_uid, k.pod_ip = "ks1", "sbx-ks1-0001", "proj", _FakeCore(), "u1", "10.1.2.3"
    return k, calls


def test_k8s_expose_route(monkeypatch):
    k, calls = _fake_k8s(monkeypatch, {"metadata": {"name": "sbx-ks1-0001-p3000"}, "spec": {"host": "h.apps.x"}})
    r = run(k.expose(3000))
    assert r["mode"] == "route" and r["url"] == "https://h.apps.x/" and r["proxy_url"].endswith("/api/v1/preview/ks1/3000/")
    assert k.api.created[0][2]["kind"] == "Service" and calls[0][:4] == ("route.openshift.io", "v1", "proj", "routes")
    assert PREVIEWS["ks1"][3000] == "http://10.1.2.3:3000"
    PREVIEWS.pop("ks1", None)


def test_k8s_expose_route_forbidden_falls_back_to_proxy(monkeypatch):
    k, _ = _fake_k8s(monkeypatch, RuntimeError("403 Forbidden: routes.route.openshift.io"))
    r = run(k.expose(8080))
    assert r["mode"] == "proxy" and "Forbidden" in r["route_error"] and PREVIEWS["ks1"][8080]
    PREVIEWS.pop("ks1", None)


# ================================================================ schedules
@pytest.mark.parametrize("args", [{"prompt": ""}, {"prompt": "x", "interval_seconds": 5}])
def test_schedule_validation(args):
    with pytest.raises(ValueError):
        run(run_tool(None, "schedule_task", args, Ctx()))


def test_schedule_rest_crud():
    c = TestClient(app)
    r = c.post("/api/v1/schedules", json={"prompt": "daily digest", "interval_seconds": 3600, "delay_seconds": 9999})
    assert r.status_code == 200
    sid = r.json()["schedule_id"]
    assert any(s["id"] == sid for s in c.get("/api/v1/schedules").json())
    assert c.post("/api/v1/schedules", json={"prompt": "x", "interval_seconds": 1}).status_code == 400
    assert c.post("/api/v1/schedules", json={"interval_seconds": 100}).status_code == 422
    c.delete(f"/api/v1/schedules/{sid}")
    assert not any(s["id"] == sid for s in c.get("/api/v1/schedules").json())


def test_scheduler_tick_runs_oneshot_and_repeating():
    one = scheduler.add_schedule("make hello file", 0, 0)["schedule_id"]
    rep = scheduler.add_schedule("make hello file", 120, 0)["schedule_id"]
    future = scheduler.add_schedule("later", 0, 10_000)["schedule_id"]

    async def go():
        started = await scheduler.tick()
        await asyncio.gather(*(loopmod.runners[s].task for s in started))
        return started
    started = run(go())
    rows = {r["id"]: r for r in scheduler.list_schedules()}
    assert rows[one]["enabled"] == 0 and rows[rep]["enabled"] == 1 and rows[rep]["next_run"] > time.time() + 60
    assert rows[future]["last_session_id"] is None
    for s in (rows[one]["last_session_id"], rows[rep]["last_session_id"]):
        assert s in started
        st = [r for r in get_db().list_sessions() if r["id"] == s][0]["status"]
        assert st == "completed", st
    for i in (one, rep, future):
        scheduler.delete_schedule(i)


# ================================================================ WebSocket integration runs
def _ws_run(msg, sid, n=600):
    c = TestClient(app)
    with c.websocket_connect("/api/v1/ws/chat") as ws:
        ws.send_json({"id": "r", "version": 2, "type": "chat", "session_id": sid, "message": msg})
        frames = []
        for _ in range(n):
            f = ws.receive_json(); frames.append(f)
            if f["type"] == "stream_end": break
    return [f for f in frames if f["type"] == "event"]


def _script(steps):
    return "do the scripted thing\nMOCK_SCRIPT: " + json.dumps(steps) + "\n"


def test_ws_all_search_providers_failed_reports_korean_reason_in_final_chat(mock_http, monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    mock_http["POST html.duckduckgo.com/html/"] = lambda r: httpx.Response(202)
    mock_http["GET www.bing.com/search"] = lambda r: httpx.Response(403)
    mock_http["GET en.wikipedia.org/w/rest.php/v1/search/page"] = lambda r: httpx.Response(503)
    evs = _ws_run(_script([["web_search", {"query": "Python"}], ["web_search", {"query": "Python again"}]]),
                  "search-exhausted")
    searches = [f["data"] for f in evs if f["event"] == "tool" and f["data"]["status"] == "called"]
    assert len(searches) == 1
    messages = [f["data"]["content"] for f in evs if f["event"] == "message" and f["data"]["role"] == "assistant"]
    assert "웹 검색에 실패했어요." in messages[-1]
    assert "bing: 요청 제한 또는 챌린지(HTTP 403)" in messages[-1]
    assert "wikipedia: 응답 오류(HTTP 503)" in messages[-1]


def test_ws_empty_search_allows_a_broader_query(mock_http, monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    mock_http["POST html.duckduckgo.com/html/"] = lambda r: httpx.Response(
        200, text=DDG_HTML if r.content == b"q=Routes&kl=wt-wt" else "<html>No results</html>")
    mock_http["GET en.wikipedia.org/w/rest.php/v1/search/page"] = lambda r: httpx.Response(200, json={"pages": []})
    evs = _ws_run(_script([["web_search", {"query": "obscure Python query"}],
                          ["web_search", {"query": "Routes"}]]), "search-broadened")
    results = [f["data"]["content"] for f in evs if f["event"] == "tool" and f["data"]["status"] == "called"]
    assert len(results) == 2
    assert results[0]["results"] == [] and not results[0].get("search_exhausted")
    assert "검색 결과가 없어요." in results[0]["error"]
    assert results[1]["results"]


@needs_chromium
def test_ws_missing_browser_selector_is_terminal_without_waiting_or_substituting_body(site):
    url, _ = site
    evs = _ws_run(_script([
        ["browser_navigate", {"url": url + "/two"}],
        ["browser_extract", {"selector": "h1"}],
        ["browser_extract", {"selector": "body"}],
    ]), "missing-heading")
    extracts = [f["data"] for f in evs if f["event"] == "tool" and f["data"]["status"] == "called"
                and f["data"]["function"] == "browser_extract"]
    assert len(extracts) == 1 and extracts[0]["duration_ms"] < 2500
    assert extracts[0]["content"]["missing_selector"] == "h1" and "text" not in extracts[0]["content"]
    messages = [f["data"]["content"] for f in evs if f["event"] == "message" and f["data"]["role"] == "assistant"]
    assert "페이지에 해당 요소가 없어요. 선택자: h1" in messages[-1]
    assert "page two" not in messages[-1]


@needs_chromium
def test_ws_full_run_all_tools(site, monkeypatch):
    url, port = site
    real_fetch = web.web_fetch

    async def fake_fetch(u, max_chars=12000):  # network-free; SSRF path tested separately
        return {"url": u, "status": 200, "title": "T", "text": "fetched", "truncated": False}
    monkeypatch.setattr(web, "web_fetch", fake_fetch)
    monkeypatch.setattr(settings, "max_turns_per_step", 12)
    evs = _ws_run(_script([
        ["code_exec", {"language": "python", "code": "print(2+2)"}],
        ["web_fetch", {"url": "https://example.com"}],
        ["browser_navigate", {"url": url + "/"}],
        ["browser_extract", {"selector": "h1"}],
        ["preview_port", {"port": port}],
        ["schedule_task", {"prompt": "again tomorrow", "delay_seconds": 86400}],
        ["file_write", {"path": "../escape", "content": "x"}],
        ["no_such_tool", {}],
        ["message_notify", {"text": "halfway"}],
    ]), "ws-full")
    names = [e["event"] for e in evs]
    assert names[0] == "status_update" and evs[-1]["data"]["agent_status"] == "completed" and "done" in names
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    calling = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "calling"]
    assert [c["function"] for c in called] == ["code_exec", "web_fetch", "browser_navigate", "browser_extract",
                                              "preview_port", "schedule_task", "file_write", "no_such_tool"]
    assert [c["tool_call_id"] for c in calling] == [c["tool_call_id"] for c in called]
    assert [c["name"] for c in called] == ["code", "fetch", "browser", "browser", "preview", "schedule", "file", "no_such_tool"]
    assert called[0]["content"]["console"][0]["output"].strip() == "4"
    assert called[2]["content"]["title"] == "Fixture" and called[2]["content"]["screenshot_url"]
    assert "Hello fixture" in called[3]["content"]["text"]
    assert called[5]["content"]["schedule_id"]
    assert "escapes" in called[6]["content"]["error"] and "unknown tool" in called[7]["content"]["error"]
    assert all(isinstance(c["duration_ms"], int) for c in called)
    frames = [e for e in evs if e["event"] == "browser_frame"]
    assert len(frames) == 2 and all(f["data"]["event_id"].endswith(".e") for f in frames)
    pv = [e["data"] for e in evs if e["event"] == "preview"]
    assert pv and pv[0]["port"] == port and pv[0]["mode"] == "proxy"
    assert {"role": "assistant", "content": "halfway"}.items() <= [e["data"] for e in evs if e["event"] == "message"][-2].items()
    # persisted log: ephemeral frames excluded, everything else replayable; seqs strictly increasing
    stored = TestClient(app).get("/api/v1/sessions/ws-full/events").json()
    assert "browser_frame" not in [s["event"] for s in stored]
    assert len(stored) == len(evs) - len(frames)
    seqs = [int(s["data"]["event_id"].rsplit("-", 1)[1]) for s in stored]
    assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
    for _ in range(50):  # released by the runner's finally: sbx.stop(), which runs just after stream_end
        if "ws-full" not in PREVIEWS: break
        time.sleep(0.1)
    assert "ws-full" not in PREVIEWS
    scheduler.delete_schedule(called[5]["content"]["schedule_id"])
    monkeypatch.setattr(web, "web_fetch", real_fetch)


def test_ws_subagents_parallel_and_merged(monkeypatch):
    monkeypatch.setattr(settings, "max_subagents", 2)
    evs = _ws_run(_script([["spawn_subagents", {"tasks": ["alpha", "beta", "gamma"]}],
                           ["spawn_subagents", {"tasks": []}]]), "ws-sub")
    subs = [e["data"] for e in evs if e["event"] == "subagent"]
    assert sorted((s["subagent_id"], s["status"]) for s in subs) == sorted(
        [(f"1.{i}", st) for i in (1, 2, 3) for st in ("running", "completed")])
    # concurrency cap respected: never more than 2 running at once
    live, peak = set(), 0
    for s in subs:
        (live.add if s["status"] == "running" else live.discard)(s["subagent_id"]); peak = max(peak, len(live))
    assert peak <= 2
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    spawn = [c for c in called if c["function"] == "spawn_subagents"]
    assert spawn[0]["content"]["succeeded"] == 3 and "ALPHA" in spawn[0]["content"]["merged"] and "GAMMA" in spawn[0]["content"]["merged"]
    assert "non-empty" in spawn[1]["content"]["error"]
    worker_tools = [c for c in called if c.get("subagent_id")]
    assert len(worker_tools) == 3 and all(c["function"] == "code_exec" for c in worker_tools)
    assert len({c["tool_call_id"] for c in called}) == len(called)  # ids unique across workers
    assert evs[-1]["data"]["agent_status"] == "completed"


def test_subagent_cannot_use_forbidden_tools():
    from app.agent.tools import SUBAGENT_TOOLS
    assert not {"spawn_subagents", "message_ask_user", "schedule_task"} & set(SUBAGENT_TOOLS)
    assert "spawn_subagents" not in loopmod.exec_sys("x", SUBAGENT_TOOLS)


def test_ws_sandbox_start_crash(monkeypatch):
    class Boom(LocalSandbox):
        async def start(self): raise RuntimeError("pod evicted")
    monkeypatch.setattr(loopmod, "make_sandbox", lambda sid: Boom(sid))
    evs = _ws_run("make hello file", "ws-crash")
    err = [e["data"] for e in evs if e["event"] == "error"]
    assert err and "pod evicted" in err[0]["error"] and evs[-1]["data"]["agent_status"] == "error"


def test_ws_sandbox_dies_mid_run(monkeypatch):
    class Dying(LocalSandbox):
        async def shell(self, command, timeout=60): raise ConnectionError("exec channel closed")
    monkeypatch.setattr(loopmod, "make_sandbox", lambda sid: Dying(sid))
    evs = _ws_run(_script([["code_exec", {"code": "print(1)"}], ["shell_exec", {"command": "ls"}]]), "ws-dies")
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    assert len(called) == 2 and all("exec channel closed" in c["content"]["error"] for c in called)
    assert evs[-1]["data"]["agent_status"] == "completed"  # tool failure is reported to the model, not fatal


def test_ws_oversized_tool_output(monkeypatch):
    evs = _ws_run(_script([["shell_exec", {"command": "yes x | head -c 3000000"}]]), "ws-big")
    called = [e["data"] for e in evs if e["event"] == "tool" and e["data"]["status"] == "called"]
    assert len(called[0]["content"]["console"][0]["output"]) <= 8000


def test_ws_turn_limit_fails_step(monkeypatch):
    monkeypatch.setattr(settings, "max_turns_per_step", 2)
    evs = _ws_run(_script([["shell_exec", {"command": f"echo {i}"}] for i in range(5)]), "ws-turns")
    steps = [e["data"] for e in evs if e["event"] == "step" and e["data"]["status"] != "running"]
    assert steps[0]["status"] == "failed" and steps[0]["result"] == "turn limit reached"
    assert evs[-1]["data"]["agent_status"] == "completed"


def test_ws_repeated_successful_call_completes_step(monkeypatch):
    # a small model that re-issues a call that already worked must not burn the turn budget and fail the step
    monkeypatch.setattr(settings, "max_turns_per_step", 4)
    evs = _ws_run(_script([["shell_exec", {"command": "true"}]] * 5), "ws-repeat")
    steps = [e["data"] for e in evs if e["event"] == "step" and e["data"]["status"] != "running"]
    assert steps[0]["status"] == "completed"
    calls = [e for e in evs if e["event"] == "tool" and e["data"]["status"] == "calling"]
    assert len(calls) == 1


def test_ws_repeated_failing_call_is_not_treated_as_done(monkeypatch):
    monkeypatch.setattr(settings, "max_turns_per_step", 2)
    evs = _ws_run(_script([["shell_exec", {"command": "exit 3"}]] * 5), "ws-repeat-fail")
    steps = [e["data"] for e in evs if e["event"] == "step" and e["data"]["status"] != "running"]
    assert steps[0]["status"] == "failed" and steps[0]["result"] == "turn limit reached"


def test_normalize_call_aliases_and_bare_result():
    assert loopmod.normalize_call({"tool": "read_file", "args": {"path": "a"}}) == ("file_read", {"path": "a"})
    assert loopmod.normalize_call({"name": "shell", "arguments": {"command": "ls"}}) == ("shell_exec", {"command": "ls"})
    assert loopmod.normalize_call({"thought": "x", "result": "ok", "success": True}) == (
        "step_complete", {"success": True, "result": "ok"})
    assert loopmod.normalize_call({"tool": "step_complete", "result": "r"}) == ("step_complete", {"result": "r"})
    assert loopmod.normalize_call({"thought": "t", "tool": "step_complete", "args": {"success: true, result": "all ok"}}) == (
        "step_complete", {"success": True, "result": "all ok"})
    assert loopmod.normalize_call({"thought": "t", "tool": "step_complete", "args": {"success: false, result": "no file"}}) == (
        "step_complete", {"success": False, "result": "no file"})
    assert loopmod.normalize_call({"thought": "t", "tool": "step_complete", "args": {"success": False}}) == (
        "step_complete", {"success": False, "result": "t"})
    assert loopmod.normalize_call({"thought": "only"}) == ("", {})


def test_plan_text_drops_results_the_planner_made_up():
    assert loopmod.plan_text("Run `echo hi`. Tool result: command succeeded; file exists.") == "Run `echo hi`."
    assert loopmod.plan_text("Write notes.md") == "Write notes.md"


def test_all_side_channel_events_are_registered():
    from app.events import EVENT_TYPES
    import re as _re
    with open(tools.__file__, encoding="utf-8") as f:
        src = f.read()
    with open(loopmod.__file__, encoding="utf-8") as f:
        src += f.read()
    emitted = set(_re.findall(r'emit\("([a-z_]+)"', src))
    assert emitted and emitted <= EVENT_TYPES, emitted - EVENT_TYPES


# ================================================================ K8sSandbox exec paths (fake API, no cluster)
def _k8s_exec_sbx(outputs):
    k = base.K8sSandbox.__new__(base.K8sSandbox)
    k.sid, k.name, k.ns, k.workdir, k.browser_port = "kx", "sbx-kx", "proj", "/home/agent/work", 9339
    k.cmds = []

    async def fake_exec(cmd):
        k.cmds.append(cmd); return outputs.pop(0)
    k._exec = fake_exec
    return k


def test_k8s_shell_exit_code_and_quoting():
    k = _k8s_exec_sbx(["hello\n__EXIT=3\n", "no marker"])
    r = run(k.shell("echo 'a' $(b)", timeout=7))
    assert r == {"exit_code": 3, "output": "hello\n"}
    assert k.cmds[0][:2] == ["bash", "-lc"] and "timeout 7 bash -c 'echo '\"'\"'a'\"'\"' $(b)'" in k.cmds[0][2]
    assert run(k.shell("x"))["exit_code"] == -1  # exec stream died without the marker


@pytest.mark.skipif(sys.platform != "linux", reason="K8s exec payloads require Linux GNU timeout and base64 tools")
def test_k8s_write_read_b64_are_injection_safe(tmp_path):
    """Run the exact command strings K8sSandbox would exec, in a local bash, with hostile paths/content."""
    import subprocess
    k = base.K8sSandbox.__new__(base.K8sSandbox)
    k.sid, k.name, k.workdir = "kx", "sbx-kx", str(tmp_path)

    async def real_exec(cmd):
        return subprocess.run(cmd, capture_output=True, text=True, timeout=10).stdout
    k._exec = real_exec
    evil = "a'; touch PWNED; '$(touch PWNED2)`touch PWNED3`.txt"
    run(k.write(evil, "content $(touch PWNED4) 'q'"))
    assert (tmp_path / evil).read_text() == "content $(touch PWNED4) 'q'"
    import base64 as b64
    assert b64.b64decode(run(k.read_b64(evil))) == b"content $(touch PWNED4) 'q'"
    assert run(k.read(evil))["content"] == "content $(touch PWNED4) 'q'"
    assert run(k.shell("exit 5"))["exit_code"] == 5
    assert not [p.name for p in tmp_path.iterdir() if p.name.startswith("PWNED")]


def test_k8s_start_timeout_and_stop_swallow(monkeypatch):
    import types
    k = base.K8sSandbox.__new__(base.K8sSandbox)
    k.sid, k.name, k.ns = "ks", "sbx-ks", "proj"
    pod = types.SimpleNamespace(status=types.SimpleNamespace(phase="Pending", pod_ip=None), metadata=types.SimpleNamespace(uid="u"))

    class Api:
        def create_namespaced_pod(self, ns, body): self.body = body
        def read_namespaced_pod(self, n, ns): return pod
        def delete_namespaced_pod(self, *a, **kw): raise RuntimeError("already gone")
    k.api = Api()
    monkeypatch.setattr(settings, "sandbox_ready_timeout", 2)
    with pytest.raises(TimeoutError):
        run(k.start())
    pod.status.phase, pod.status.pod_ip = "Running", "10.0.0.7"
    assert run(k.start())["pod"] == "sbx-ks" and k.pod_ip == "10.0.0.7" and k.pod_uid == "u"
    run(k.stop())  # delete error swallowed


# ================================================================ browserd in-process (coverage of the driver itself)
@needs_pw
@needs_chromium
def test_browserd_inprocess(site, tmp_path, monkeypatch):
    import importlib.util
    spec = importlib.util.spec_from_file_location("browserd_t", tools._BROWSERD)
    bd = importlib.util.module_from_spec(spec); spec.loader.exec_module(bd)
    monkeypatch.chdir(tmp_path)
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0)); bd.PORT = s.getsockname()[1]
    assert bd.call({"action": "close"}) == {"closed": True}  # nothing running: close is a no-op
    threading.Thread(target=bd.serve, daemon=True).start()
    url, _ = site
    for _ in range(60):
        try:
            r = bd._post({"action": "navigate", "url": url}); break
        except OSError:
            time.sleep(0.3)
    assert r["title"] == "Fixture" and (tmp_path / r["screenshot_path"]).exists()
    assert bd.call({"action": "click", "x": 5, "y": 5})["url"].startswith(url)
    assert bd.call({"action": "type", "selector": "#q", "text": "zz"})["title"] == "Fixture"
    assert "para one" in bd.call({"action": "extract", "max_chars": 50})["text"]
    assert "unknown action" in bd.call({"action": "fly"})["error"]
    assert "KeyError" in bd.call({"action": "type"})["error"]
    for _ in range(22):  # screenshot ring never exceeds 20 files
        bd.call({"action": "screenshot"})
    assert len(list((tmp_path / ".mc" / "shots").iterdir())) <= 20


def test_final_report_is_plain_and_in_the_users_language():
    from app.agent.reply import final_report
    steps = [{"description": "Write file", "status": "completed", "result": "notes.md written"},
             {"description": "Read file", "status": "completed", "result": ""}]
    en = final_report(steps, "do it")
    assert en.splitlines() == ["Done. Here is what I did:", "- notes.md written", "- Read file"]
    assert final_report(steps, "해줘").startswith("다 끝냈어요!")
    bad = final_report(steps + [{"description": "Deploy", "status": "failed", "result": "turn limit reached"}], "do it")
    assert "did not finish" in bad and "- Deploy: turn limit reached" in bad and "- notes.md written" in bad
    assert "{" not in final_report([{"description": "x", "status": "completed", "result": '{"tool": "a", "args": {}}'}], "x")


def test_relevant_memory_drops_unrelated_task_results():
    rows = [{"kind": "task_result", "content": "Mock task: hello.txt contains 'hello', notes.md contains 'done'; files verified"},
            {"kind": "preference", "content": "Answer in Korean"},
            {"kind": "task_result", "content": "Quarterly sales report: revenue chart saved as sales.png"}]
    assert loopmod.relevant_memory("List the files in the working folder.", rows) == [rows[1]]
    assert loopmod.relevant_memory("Update the quarterly sales report chart", rows) == [rows[1], rows[2]]
    assert loopmod.relevant_memory("anything", None) == []
    acme = [{"kind": "task_result", "content": "Acme report: saved as out.pdf"}]
    assert loopmod.relevant_memory("Update Acme", acme) == acme


def test_auto_search_skips_engines_that_answer_with_unrelated_pages(mock_http, monkeypatch):
    monkeypatch.delenv("SEARXNG_URL", raising=False)
    rss = "<rss><channel><item><title>Savings for teens</title><link>https://bank.example/a</link></item></channel></rss>"
    naver = ('<a href="https://search.naver.com/x">네이버 통합검색 바로가기</a>'
             '<a href="https://namu.wiki/w/liz">리즈(IVE) - 나무위키</a>'
             '<a href="https://namu.wiki/w/liz">아이브 리즈는 2004년 11월 21일생이다.</a>')
    mock_http["GET search.naver.com/search.naver"] = lambda r: httpx.Response(200, text=naver)
    mock_http["GET news.google.com/rss/search"] = lambda r: httpx.Response(200, text=rss)
    r = run(run_tool(None, "web_search", {"query": "아이브 리즈 나이"}))
    assert r["engine"] == "naver"
    assert r["results"] == [{"title": "리즈(IVE) - 나무위키", "url": "https://namu.wiki/w/liz",
                             "snippet": "아이브 리즈는 2004년 11월 21일생이다."}]
    assert web.relevant("아이브 리즈 나이", web.parse_rss(rss, 5)) == []


def test_web_search_uses_real_browser_google_first(monkeypatch):
    import app.agent.tools as toolsmod
    calls = []

    async def fake_browser(sbx, action, args, ctx=None):
        calls.append((action, args))
        if action == "serp":
            return {"blocked": False, "results": [
                {"title": "리즈 (IVE) - 나무위키", "url": "https://namu.wiki/w/liz", "snippet": "2004년 11월 21일생"},
                {"title": "Savings for teens", "url": "https://bank.example/a", "snippet": ""}]}
        return {"url": args.get("url")}
    monkeypatch.setattr(toolsmod, "browser", fake_browser)
    r = run(run_tool(object(), "web_search", {"query": "아이브 리즈 나이"}))
    assert r["engine"] == "google (browser)"
    assert r["results"][0] == {"title": "리즈 (IVE) - 나무위키", "url": "https://namu.wiki/w/liz", "snippet": "2004년 11월 21일생"}
    assert calls[0][0] == "navigate" and calls[0][1]["url"].startswith("https://www.google.com/search?hl=ko&q=")


def test_web_search_blocked_browser_falls_back_to_http_then_github(mock_http, monkeypatch):
    import app.agent.tools as toolsmod
    monkeypatch.delenv("SEARXNG_URL", raising=False)

    async def blocked(sbx, action, args, ctx=None):
        return {"blocked": True, "results": []} if action == "serp" else {}
    monkeypatch.setattr(toolsmod, "browser", blocked)
    mock_http["GET api.github.com/search/repositories"] = lambda r: httpx.Response(200, json={"items": [
        {"full_name": "openshift/router", "html_url": "https://github.com/openshift/router", "description": "routes"}]})
    r = run(run_tool(object(), "web_search", {"query": "openshift router"}))
    assert r["engine"] == "github-repositories"
    assert r["results"][0]["url"] == "https://github.com/openshift/router"


def test_browser_search_leaves_captcha_page_and_tries_bing(monkeypatch):
    import app.agent.tools as toolsmod
    calls = []

    async def fake_browser(sbx, action, args, ctx=None):
        calls.append((action, args.get("url")))
        if action == "navigate" and "google.com" in args["url"]:
            return {"requires_user": "captcha", "url": "https://www.google.com/sorry/index"}
        if action == "serp":
            return {"results": [{"title": "Python docs", "url": "https://docs.python.org/", "snippet": "Python"}]}
        return {}
    monkeypatch.setattr(toolsmod, "browser", fake_browser)
    r = run(run_tool(object(), "web_search", {"query": "python docs", "source": "google-news"}))
    assert r["engine"] == "bing (browser)"
    assert ("navigate", "about:blank") in calls and calls.index(("navigate", "about:blank")) < len(calls) - 2
