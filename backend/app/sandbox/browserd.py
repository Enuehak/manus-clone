#!/usr/bin/env python3
"""In-sandbox browser driver (runs INSIDE the sandbox, never in the backend process).

  python3 browserd.py call '<json action>'   -> prints one JSON line result (auto-starts the daemon)
  python3 browserd.py serve                  -> daemon: one headless Chromium page kept across calls

Actions: {"action":"navigate","url":..} | {"action":"click","selector":..} | {"action":"type","selector":..,"text":..,"submit":bool}
         {"action":"screenshot"} | {"action":"extract","selector":"body"} | {"action":"close"}
         take-control (no selector): {"action":"type_text","text":..} | {"action":"key","key":"Enter"}
         {"action":"scroll","dy":400,"x":640,"y":400} | {"action":"back"} | {"action":"reload"}
Every result carries url, title and screenshot_path (JPEG under .mc/shots/) so the backend can stream it to the computer panel.
No root needed: Chromium runs with --no-sandbox in an unprivileged container (arbitrary UID ok; HOME must be writable).
Listens on 127.0.0.1 only.
"""
import json, os, re, subprocess, sys, time, urllib.request

PORT = int(os.environ.get("MC_BROWSER_PORT", "9339"))


def serve():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from playwright.sync_api import Error as PlaywrightError, sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    state = {"n": 0}
    page.set_default_timeout(int(os.environ.get("MC_BROWSER_TIMEOUT_MS", "15000")))

    def act(a: dict) -> dict:
        nonlocal page
        kind = a.get("action", "screenshot")
        out = {}
        if kind == "navigate":
            u = str(a.get("url", ""))
            if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", u):
                u = "https://" + u
            r = page.goto(u, wait_until="domcontentloaded")
            out["status"] = r.status if r else None
        elif kind == "click":
            context = page.context
            try:
                if a.get("selector"):
                    page.click(a["selector"])
                else:
                    page.mouse.click(float(a["x"]), float(a["y"]))
            except PlaywrightError:
                if not page.is_closed() or not context.pages:
                    raise
            if page.is_closed() and context.pages:
                page = context.pages[0]
                out["tab_closed"] = True
            page.wait_for_load_state("domcontentloaded")
        elif kind == "type":
            page.fill(a["selector"], a.get("text", ""))
            if a.get("submit"):
                page.press(a["selector"], "Enter"); page.wait_for_load_state("domcontentloaded")
        elif kind == "type_text":  # take-control typing: no selector, the page has focus
            page.keyboard.type(str(a.get("text", "")))
        elif kind == "key":
            page.keyboard.press(str(a.get("key") or "Enter"))
        elif kind == "scroll":
            if a.get("selector"):
                locator = page.locator(a["selector"])
                locator.scroll_into_view_if_needed()
                box = locator.bounding_box()
                if not box:
                    raise ValueError("scroll target is not visible")
                viewport = page.viewport_size
                left, top = max(0, box["x"]), max(0, box["y"])
                right = min(viewport["width"], box["x"] + box["width"])
                bottom = min(viewport["height"], box["y"] + box["height"])
                if right <= left or bottom <= top:
                    raise ValueError("scroll target is outside the viewport")
                page.mouse.move((left + right) / 2, (top + bottom) / 2)
            else:
                page.mouse.move(float(a.get("x", 640)), float(a.get("y", 400)))
            page.mouse.wheel(0, float(a.get("dy", 400)))
        elif kind == "inspect":
            out["controls"] = page.locator(a.get("selector") or "body").evaluate("""root =>
                Array.from(root.querySelectorAll('button,a,input,select,textarea,[role],[tabindex]'))
                .filter(el => el.checkVisibility())
                .slice(0, 30).map(el => ({
                    tag: el.tagName.toLowerCase(), type: el.getAttribute('type'),
                    label: (el.getAttribute('aria-label') || el.labels?.[0]?.innerText ||
                            el.innerText || el.placeholder || '').trim().slice(0,80),
                    selector: el.id ? '#' + CSS.escape(el.id) : null,
                    disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true'),
                    options: el.tagName === 'SELECT' ? Array.from(el.options).slice(0,15).map(
                        option => ({label:option.label,value:option.value})) : undefined
                }))""")
        elif kind in ("tabs", "tab"):
            pages = page.context.pages
            if kind == "tab":
                index = int(a["index"])
                if not 0 <= index < len(pages):
                    raise ValueError("tab index is out of range; list tabs first")
                page = pages[index]
                page.bring_to_front()
            out["tabs"] = [{"index": i, "url": p.url, "active": p == page} for i, p in enumerate(pages)]
        elif kind == "select":
            out["selected"] = page.locator(a["selector"]).select_option(str(a["value"]))
        elif kind == "upload":
            path = os.path.realpath(a["path"])
            if not os.path.isfile(path) or os.path.commonpath([os.getcwd(), path]) != os.getcwd():
                raise ValueError("upload requires an existing workspace file")
            page.locator(a["selector"]).set_input_files(path)
        elif kind == "wait":
            page.locator(a["selector"]).first.wait_for(state="visible")
        elif kind == "back":
            page.go_back()
            page.wait_for_load_state("domcontentloaded")
        elif kind == "reload":
            page.reload(wait_until="domcontentloaded")
        elif kind == "extract":
            out["text"] = page.inner_text(a.get("selector") or "body")[: int(a.get("max_chars", 8000))]
        elif kind == "close":
            return {"closed": True}
        elif kind != "screenshot":
            raise ValueError(f"unknown action {kind}")
        # screenshot goes to a file: stdout from the sandbox is size-capped, the backend reads the file binary-safe
        shots = os.path.join(os.getcwd(), ".mc", "shots"); os.makedirs(shots, exist_ok=True)
        state["n"] += 1
        path = os.path.join(shots, f"{state['n'] % 20}.jpg")  # ring of 20 files
        page.screenshot(path=path, type="jpeg", quality=60)
        out.update(url=page.url, title=page.title(), screenshot_path=os.path.relpath(path, os.getcwd()))
        return out

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("content-length", 0))) or b"{}")
            try:
                res, code = act(body), 200
            except Exception as e:
                res, code = {"error": f"{type(e).__name__}: {e}"[:600], "url": page.url}, 200
            data = json.dumps(res).encode()
            self.send_response(code); self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data))); self.end_headers(); self.wfile.write(data)
            if body.get("action") == "close":
                os._exit(0)

    HTTPServer(("127.0.0.1", PORT), H).serve_forever()


def _post(a: dict, timeout: float = 60) -> dict:
    req = urllib.request.Request(f"http://127.0.0.1:{PORT}/", json.dumps(a).encode(), {"content-type": "application/json"})
    # never send loopback traffic through HTTP(S)_PROXY from the environment
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as r:
        return json.loads(r.read())


def _log_path() -> str:
    """Next to the sandbox's own files, so the log is removed with the workdir; TMPDIR only as a fallback."""
    d = os.path.join(os.getcwd(), ".mc")
    try:
        os.makedirs(d, exist_ok=True)
        return os.path.join(d, "browserd.log")
    except OSError:
        return os.path.join(os.environ.get("TMPDIR", "/tmp"), "mc-browserd.log")


def call(a: dict) -> dict:
    try:
        return _post(a)
    except (ConnectionError, OSError):
        if a.get("action") == "close":
            return {"closed": True}
    log = open(_log_path(), "ab")
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "serve"], stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, start_new_session=True)
    for _ in range(60):
        time.sleep(0.5)
        try:
            return _post(a)
        except (ConnectionError, OSError):
            continue
    return {"error": "browser daemon did not start (see .mc/browserd.log next to the workdir)"}


if __name__ == "__main__":
    if sys.argv[1:2] == ["serve"]:
        serve()
    else:
        # marker line: merged stdout/stderr may carry unrelated noise (warnings, coverage, locale) after it
        print("__MC_RESULT__" + json.dumps(call(json.loads(sys.argv[2] if len(sys.argv) > 2 else "{}"))), flush=True)
