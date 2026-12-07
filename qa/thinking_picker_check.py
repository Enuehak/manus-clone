"""Visual QA for the five-level thinking picker (home + task composer) and the polished composer.

Starts the mock backend and vite dev server, then captures:
  qa/screens/thinking-picker-home.png   home composer, picker open
  qa/screens/thinking-picker-task.png   task composer, picker open
  qa/screens/thinking-max-task.png      task running in Max mode (metacognition lines)
Exits non-zero if the popover does not list five depths.
"""
import json, os, shutil, signal, socket, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
NODE = os.environ.get("MC_NODE") or shutil.which("node") or "/workspace/.local/lib/python3.12/site-packages/playwright/driver/node"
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
    env = {**os.environ, "MOCK_DELAY": "1.6", "DATA_DIR": tempfile.mkdtemp(), "DEFAULT_MODEL": "mock",
           "SANDBOX_MODE": "local", "SCHEDULER_ENABLED": "0"}
    procs = []
    shots = os.path.join(HERE, "screens")
    os.makedirs(shots, exist_ok=True)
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
            assert ctx.request.post("http://127.0.0.1:5173/api/session").ok
            page.goto("http://127.0.0.1:5173/#/")
            page.wait_for_selector("textarea")
            page.wait_for_timeout(600)
            page.screenshot(path=os.path.join(shots, "thinking-picker-home.png"))
            page.click("[data-test=thinking] .tp__btn")
            page.wait_for_selector("[data-test=thinking-pop]")
            page.wait_for_timeout(350)
            opts = page.eval_on_selector_all("[data-test=thinking-pop] .tp__opt", "els => els.map(e => e.dataset.thinking)")
            print("depths:", opts)
            page.locator("[data-test=thinking-pop]").screenshot(path=os.path.join(shots, "thinking-popover.png"))
            page.screenshot(path=os.path.join(shots, "thinking-picker-home.png"))
            # select Max, start a task, and capture the running task with metacognition lines
            page.click("[data-thinking=max]")
            page.fill("textarea", "보고서 파일을 만들고 내용을 확인해줘")
            page.keyboard.press("Enter")
            page.wait_for_url(lambda u: "#/task/" in u, timeout=20000)
            page.wait_for_selector(".step", timeout=30000)
            page.wait_for_timeout(7000)
            page.click("[data-test=thinking] .tp__btn") if page.locator("[data-test=thinking] .tp__btn").count() else None
            page.wait_for_timeout(400)
            if page.locator("[data-test=thinking-pop]").count():
                page.locator("[data-test=thinking-pop]").screenshot(path=os.path.join(shots, "thinking-popover-task.png"))
                page.keyboard.press("Escape")
            page.wait_for_timeout(5000)
            page.screenshot(path=os.path.join(shots, "thinking-max-task.png"))
            meta = page.eval_on_selector_all(".thoughts__item.is-meta", "els => els.length")
            print("meta lines:", meta)
            print("thinking_mode sent:", page.evaluate("() => (window.__lastFrame || null)"))
            b.close()
            assert opts == ["instant", "fast", "balanced", "deep", "max"], f"unexpected depths {opts}"
    finally:
        for pr in procs:
            try:
                pr.send_signal(signal.SIGTERM)
            except Exception:
                pass
    print("shots:", shots)


if __name__ == "__main__":
    main()
