"""Bottom-of-screen geometry check (frontend QA).

Starts the slowed mock backend (qa/run_backend_slow.py) and the vite dev server, runs one task, then
reports the boxes of the last message's name row / text / thoughts and of the floating bottom stack,
and saves a screenshot at 1440x900. Used to prove the "openbot [groq]" / plan-row collision is gone.

Usage: python qa/bottom_layout_check.py [--shot PATH]
"""
import asyncio, json, os, shutil, signal, socket, subprocess, sys, tempfile, time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
NODE = os.environ.get("MC_NODE") or shutil.which("node") or "/workspace/.local/lib/python3.12/site-packages/playwright/driver/node"


def wait_port(port, timeout=60):
    t0 = time.time()
    while time.time() - t0 < timeout:
        with socket.socket() as s:
            s.settimeout(0.5)
            try:
                s.connect(("127.0.0.1", port))
                return True
            except OSError:
                time.sleep(0.4)
    return False


def main():
    shot = os.path.join(ROOT, "qa", "screens", "bottom-layout.png")
    if "--shot" in sys.argv:
        shot = sys.argv[sys.argv.index("--shot") + 1]
    os.makedirs(os.path.dirname(shot), exist_ok=True)
    env = {**os.environ, "MOCK_DELAY": os.environ.get("MOCK_DELAY", "2.0"),
           "LD_LIBRARY_PATH": ":".join(["/workspace/.browserlibs/root/usr/lib/x86_64-linux-gnu",
                                          "/workspace/.browserlibs/lib/x86_64-linux-gnu",
                                          "/workspace/.browserlibs/lib/usr/lib/x86_64-linux-gnu",
                                          os.environ.get("LD_LIBRARY_PATH", "")]),
           "DATA_DIR": tempfile.mkdtemp(), "DEFAULT_MODEL": "mock", "SANDBOX_MODE": "local",
           "SCHEDULER_ENABLED": "0", "SEARCH_ENDPOINT": "http://127.0.0.1:8899/ddg.html"}
    os.environ["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH"]
    procs = []
    try:
        fixture = subprocess.Popen([sys.executable, os.path.join(HERE, "fixtures", "serve.py")], cwd=HERE,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(fixture)
        backend = subprocess.Popen([sys.executable, "run_backend_slow.py"], cwd=HERE, env=env,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(backend)
        vite = subprocess.Popen([NODE, os.path.join(ROOT, "frontend", "node_modules", "vite", "bin", "vite.js"),
                                 "--port", "5173", "--strictPort", "--host", "127.0.0.1"], cwd=os.path.join(ROOT, "frontend"),
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        procs.append(vite)
        assert wait_port(8000) and wait_port(5173), "servers did not start"
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            browser = p.chromium.launch()
            ctx = browser.new_context(viewport={"width": 1440, "height": 900})
            page = ctx.new_page()
            assert ctx.request.post("http://127.0.0.1:5173/api/session").ok
            page.goto("http://127.0.0.1:5173/#/")
            page.wait_for_selector("textarea")
            page.fill("textarea", "네이버에서 오늘 날씨를 검색해서 알려줘")
            page.keyboard.press("Enter")
            page.wait_for_url(lambda u: "#/task/" in u, timeout=20000)
            page.wait_for_selector("[data-test=step], .step", timeout=30000)
            page.wait_for_timeout(6000)
            page.screenshot(path=shot)
            boxes = page.evaluate("""() => {
              const pick = (sel) => Array.from(document.querySelectorAll(sel)).map(e => {
                const r = e.getBoundingClientRect();
                return {sel, top: Math.round(r.top), bottom: Math.round(r.bottom), left: Math.round(r.left), h: Math.round(r.height)};
              });
              return {
                vh: window.innerHeight,
                names: pick('.agent__name'),
                md: pick('.row--agent .md'),
                thoughts: pick('.thoughts'),
                steps: pick('.step'),
                bottom: pick('.bottom'),
                planner: pick('.planner'),
                composer: pick('form.inp'),
                chatscroll: pick('.chat__scroll'),
                col: pick('.col'),
              };
            }""")
            print(json.dumps(boxes, ensure_ascii=False, indent=1))
            ctx.close(); browser.close()
    finally:
        for pr in procs:
            try:
                pr.send_signal(signal.SIGTERM)
            except Exception:
                pass
    print("shot:", shot)


if __name__ == "__main__":
    main()
