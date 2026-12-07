#!/usr/bin/env python3
"""In-sandbox browser driver (runs INSIDE the sandbox, never in the backend process).

  python3 browserd.py call '<json action>'   -> prints one JSON line result (auto-starts the daemon)
  python3 browserd.py serve                  -> daemon: one headless Chromium page kept across calls

Actions: {"action":"navigate","url":..} | {"action":"click","selector":..} | {"action":"type","selector":..,"text":..,"submit":bool}
         {"action":"screenshot"} | {"action":"extract","selector":"body"} | {"action":"close"}
         {"action":"form_fields"} | {"action":"check","selector":..} | {"action":"press","selector":..,"key":..}
         {"action":"html","max_chars":..}
         take-control (no selector): {"action":"type_text","text":..} | {"action":"key","key":"Enter"}
         {"action":"scroll","dy":400,"x":640,"y":400} | {"action":"back"} | {"action":"reload"}
Every result carries url, title and screenshot_path (JPEG under .mc/shots/) so the backend can stream it to the computer panel.
No root needed: Chromium runs with --no-sandbox in an unprivileged container (arbitrary UID ok; HOME must be writable).
Listens on 127.0.0.1 only.
"""
import json, os, re, subprocess, sys, time, urllib.request

PORT = int(os.environ.get("MC_BROWSER_PORT", "9339"))

# The DOM reader behind `{"action":"form_fields"}`. Mirrored by FREE_INFRA.FORM_JS for the local
# Playwright port, so both browsers hand the sign-up runner the same shape.
FORM_JS = r"""
() => {
  const css = el => {
    if (el.id && !/^\d/.test(el.id)) return '#' + CSS.escape(el.id);
    const n = el.getAttribute('name');
    if (n) return el.tagName.toLowerCase() + '[name="' + n.replace(/"/g, '\\"') + '"]';
    const path = []; let cur = el;
    while (cur && cur.nodeType === 1 && path.length < 6) {
      let i = 1, s = cur;
      while ((s = s.previousElementSibling)) if (s.tagName === cur.tagName) i++;
      path.unshift(cur.tagName.toLowerCase() + ':nth-of-type(' + i + ')');
      cur = cur.parentElement;
    }
    return path.join(' > ');
  };
  const label = el => {
    if (el.labels && el.labels.length) return [...el.labels].map(l => l.innerText.trim()).join(' ').slice(0, 140);
    const a = el.getAttribute('aria-label'); if (a) return a.slice(0, 140);
    return (el.getAttribute('placeholder') || el.getAttribute('title') || '').slice(0, 140);
  };
  const fields = [...document.querySelectorAll('input,textarea,select')]
    .filter(el => (el.type || '').toLowerCase() !== 'hidden')
    .map(el => ({selector: css(el), tag: el.tagName.toLowerCase(), type: (el.type || '').toLowerCase(),
                 name: el.name || '', id: el.id || '', label: label(el),
                 placeholder: el.placeholder || '', autocomplete: (el.autocomplete || '').toLowerCase(),
                 required: !!el.required, value: (el.type === 'password' ? '' : String(el.value || '').slice(0, 80)),
                 visible: !!(el.offsetWidth || el.offsetHeight || el.getClientRects().length),
                 disabled: !!el.disabled}))
    .slice(0, 80);
  const buttons = [...document.querySelectorAll('button,input[type=submit],a[role=button]')]
    .map(b => ({selector: css(b), text: (b.innerText || b.value || '').trim().slice(0, 80),
                type: (b.type || '').toLowerCase(), visible: !!(b.offsetWidth || b.offsetHeight)}))
    .slice(0, 60);
  const oauth = [...document.querySelectorAll('a,button')]
    .map(b => (b.innerText || '').trim())
    .filter(t => /continue with|sign in with|sign up with|log in with/i.test(t)).slice(0, 10);
  return {url: location.href, title: document.title,
          text: (document.body ? document.body.innerText : '').slice(0, 6000),
          html_hint: (document.documentElement ? document.documentElement.innerHTML : '').slice(0, 12000),
          fields, buttons, oauth,
          has_captcha: !!document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], .g-recaptcha, .cf-turnstile, [data-sitekey], [class*="captcha" i]')};
}
"""


def serve():
    from http.server import BaseHTTPRequestHandler, HTTPServer
    from playwright.sync_api import sync_playwright
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage"])
    page = browser.new_page(viewport={"width": 1280, "height": 800})
    state = {"n": 0}
    page.set_default_timeout(int(os.environ.get("MC_BROWSER_TIMEOUT_MS", "15000")))

    def act(a: dict) -> dict:
        kind = a.get("action", "screenshot")
        out = {}
        if kind == "navigate":
            u = str(a.get("url", ""))
            if not re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", u):
                u = "https://" + u
            r = page.goto(u, wait_until="domcontentloaded")
            out["status"] = r.status if r else None
        elif kind == "click":
            if a.get("selector"):
                page.click(a["selector"])
            else:
                page.mouse.click(float(a["x"]), float(a["y"]))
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
            page.mouse.move(float(a.get("x", 640)), float(a.get("y", 400)))
            page.mouse.wheel(0, float(a.get("dy", 400)))
        elif kind == "back":
            page.go_back()
            page.wait_for_load_state("domcontentloaded")
        elif kind == "reload":
            page.reload(wait_until="domcontentloaded")
        elif kind == "extract":
            out["text"] = page.inner_text(a.get("selector") or "body")[: int(a.get("max_chars", 8000))]
        elif kind == "form_fields":
            # structured DOM read for the sign-up runner: fields (with a usable selector), buttons, OAuth links
            out.update(page.evaluate(FORM_JS))
        elif kind == "check":
            page.check(a["selector"])
        elif kind == "press":
            page.press(a["selector"], str(a.get("key") or "Enter"))
            if a.get("wait"):
                page.wait_for_load_state("domcontentloaded")
        elif kind == "html":
            out["html"] = page.content()[: int(a.get("max_chars", 200000))]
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
