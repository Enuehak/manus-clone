"""Visual proof of the user-action gate: a task whose tool call would pay, stopped for the user.

The mock model runs whatever `MOCK_SCRIPT: [[tool, args], ...]` the message carries, so this opens a
task that tries `browser_click text=결제하기` and captures the card the agent shows instead of clicking.
Saves qa/screens/needs-user-action.png and prints the events the backend emitted.
"""
import json, os, signal, socket, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
NODE = os.environ.get("MC_NODE") or "/workspace/.local/lib/python3.12/site-packages/playwright/driver/node"
LIB = ":".join(["/workspace/.browserlibs/root/usr/lib/x86_64-linux-gnu", "/workspace/.browserlibs/lib/x86_64-linux-gnu",
                "/workspace/.browserlibs/lib/usr/lib/x86_64-linux-gnu"])


def wait_port(port, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        with socket.socket() as s:
            s.settimeout(0.5)
            try:
                s.connect(("127.0.0.1", port)); return True
            except OSError:
                time.sleep(0.4)
    return False


def main():
    os.environ["LD_LIBRARY_PATH"] = LIB + ":" + os.environ.get("LD_LIBRARY_PATH", "")
    env = {**os.environ, "MOCK_DELAY": "0.6", "DATA_DIR": tempfile.mkdtemp(), "DEFAULT_MODEL": "mock",
           "SANDBOX_MODE": "local", "SCHEDULER_ENABLED": "0"}
    procs = []
    try:
        procs.append(subprocess.Popen([sys.executable, "run_backend_slow.py"], cwd=HERE, env=env,
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        procs.append(subprocess.Popen([NODE, os.path.join(ROOT, "frontend", "node_modules", "vite", "bin", "vite.js"),
                                       "--port", "5173", "--strictPort", "--host", "127.0.0.1"],
                                      cwd=os.path.join(ROOT, "frontend"),
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        assert wait_port(8000) and wait_port(5173), "servers did not start"
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            b = p.chromium.launch()
            ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
            page = ctx.new_page()
            frames = []
            page.on("websocket", lambda ws: ws.on("framereceived", lambda m: frames.append(json.loads(m))))
            assert ctx.request.post("http://127.0.0.1:5173/api/session").ok
            page.goto("http://127.0.0.1:5173/#/")
            page.wait_for_selector("textarea")
            script = 'MOCK_SCRIPT: [["browser_click", {"selector": "text=결제하기"}]]'
            page.fill("textarea", "장바구니에서 결제까지 해줘 " + script)
            page.keyboard.press("Enter")
            page.wait_for_url(lambda u: "#/task/" in u, timeout=20000)
            page.wait_for_selector("[data-test^=needs-user-action]", timeout=40000)
            page.wait_for_timeout(1200)
            page.screenshot(path=os.path.join(HERE, "screens", "needs-user-action.png"))
            card = page.locator("[data-test^=needs-user-action]").first
            print("card text:", card.inner_text().replace("\n", " | "))
            print("actions:", page.eval_on_selector_all("[data-test^=needs-user-action]", "els => els.map(e => e.dataset.test)"))
            kinds = [f["data"].get("kind") for f in frames if f.get("type") == "event" and f.get("event") == "needs_user_action"]
            waits = [f for f in frames if f.get("type") == "event" and f.get("event") == "wait"]
            print("backend needs_user_action kinds:", kinds, "wait events:", len(waits))
            b.close()
    finally:
        for pr in procs:
            try:
                pr.send_signal(signal.SIGTERM)
            except Exception:
                pass


if __name__ == "__main__":
    main()
