"""Measure real Ollama tasks submitted through the Vue composer.

Start Ollama with lfm3:1.7b, the local sandbox backend on :8000, and Vite on
:5173. Run: python qa/real_frontend_requests.py --out PATH
For the retry case, run this script with --ollama-proxy in a separate shell and
set the backend's OLLAMA_BASE_URL to http://127.0.0.1:11435.
"""
import argparse
import asyncio
import http.client
import json
import re
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urljoin, urlsplit

from playwright.async_api import TimeoutError as PlaywrightTimeout, async_playwright, expect


ACK = "네~ 바로 확인해서 진행해 볼게요!"
STEERING = "변경 요청: 조개 대신 QA-NEW만 출력해 주세요."
SERVER_CODE = (
    "import subprocess, sys\n"
    "open('index.html','w').write('QA-PREVIEW')\n"
    "subprocess.Popen([sys.executable,'-m','http.server','8788','--bind','127.0.0.1'],"
    "stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,"
    "start_new_session=True)\n"
    "print('started')"
)
CASES = {
    "shell": ("shell_exec 도구로 `printf QA-SHELL`을 실행하고 실제 출력을 알려 주세요.",
              ("shell_exec",)),
    "file": ("file_write 도구로 qa.txt에 QA-FILE을 적고 file_read로 다시 읽어서 알려 주세요.",
             ("file_write", "file_read")),
    "search": ("web_search 도구로 Python 공식 문서를 검색하고 실제 검색 결과 링크 하나를 알려 주세요.",
               ("web_search",)),
    "browser": ("browser_navigate로 https://example.com 을 열고 browser_extract로 h1 제목을 읽어 주세요.",
                ("browser_navigate", "browser_extract")),
    "browser-paragraph": ("browser_navigate로 https://example.com 을 열고 browser_extract로 p 문단을 읽어 주세요.",
                          ("browser_navigate", "browser_extract")),
    "code": ("code_exec 도구로 Python 코드 `print(17*23)`를 실행해서 결과를 알려 주세요.",
             ("code_exec",)),
    "preview": (f"code_exec으로 다음 Python을 실행해 서버를 시작한 뒤 preview_port 도구로 8788 포트를 "
                f"열어 주세요.\n```python\n{SERVER_CODE}\n```",
                ("preview_port",)),
    "image": ("generate_image 도구로 제목이 QA-IMAGE이고 단계가 시작, 끝인 흐름도를 생성해 주세요.",
              ("generate_image",)),
    "slides": ("create_slides_doc 도구의 kind를 slides로 지정해서 QA-SLIDES 제목의 두 장짜리 "
               "고양이 소개 슬라이드를 만들어 주세요.", ("create_slides_doc",)),
    "document": ("create_slides_doc 도구의 kind를 doc으로 지정해서 QA-DOC 제목의 "
                 "고양이 돌봄 문서를 만들어 주세요.", ("create_slides_doc",)),
    "timeout": ("타임아웃을 검증해 주세요. 먼저 code_exec 도구로 timeout=1, language=python, "
                "code='import time; time.sleep(5)'를 실행하세요. 실패하면 code_exec에서 "
                "`print('QA-RECOVERED')`를 실행하고 결과를 알려 주세요.", ("code_exec",)),
    "timeout-ko": ("code_exec으로 `import time; time.sleep(5)`를 1초 안에 실행해 주세요. "
                   "실패하면 code_exec으로 `print('QA-RECOVERED')`를 실행하고 결과를 알려 주세요.",
                   ("code_exec",)),
    "timeout-json": ('아래 code_exec 인자에서 timeout 값을 그대로 넣어서 실제로 1초 타임아웃을 '
                     '확인한 뒤, code_exec으로 print("QA-RECOVERED")를 실행해 주세요. '
                     '{"language":"python","timeout":1,"code":"import time; time.sleep(5)"}', ("code_exec",)),
    "refresh": ("shell_exec에서 `sleep 5; printf QA-REFRESH`를 실행해 출력을 알려 주세요.",
                ("shell_exec",)),
    "steering": ("먼저 shell_exec으로 `sleep 5`를 실행한 다음 두 번째 shell_exec 호출에서 "
                 "조개를 출력해 주세요.", ("shell_exec",)),
    "stop": ("shell_exec으로 `sleep 30; printf QA-STOP`을 실행해 주세요.", ()),
    "retry": ("shell_exec 도구로 `printf QA-RETRY`를 실행하고 실제 출력을 알려 주세요.",
              ("shell_exec",)),
}
RAW = re.compile(r'\{\s*"(?:tool|args|thought|steps|function|command|console|error|results)"\s*:')


class OllamaFaultProxy(BaseHTTPRequestHandler):
    lock = threading.Lock()
    injected = False

    def do_POST(self):
        if self.path not in {"/api/chat", "/api/show"}:
            self.send_error(404)
            return
        body = self.rfile.read(int(self.headers["Content-Length"]))
        messages = json.loads(body).get("messages") or []
        retry_case = (messages and messages[0]["content"].startswith("You are a general-purpose personal assistant:")
                      and any("QA-RETRY" in m.get("content", "") for m in messages))
        with self.lock:
            fault = retry_case and not OllamaFaultProxy.injected
            if fault:
                OllamaFaultProxy.injected = True
        if fault:
            status, response = 400, b'{"error":"QA transient model fault"}'
            print("Injected one HTTP 400 into QA-RETRY execution", flush=True)
        else:
            target = http.client.HTTPConnection("127.0.0.1", 11434, timeout=200)
            try:
                target.request("POST", self.path, body=body, headers={"Content-Type": "application/json"})
                result = target.getresponse()
                status, response = result.status, result.read()
                if retry_case:
                    print(f"Forwarded QA-RETRY execution: HTTP {status}", flush=True)
            finally:
                target.close()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(response)))
        self.end_headers()
        self.wfile.write(response)


async def one(browser, base, key, timeout, shots):
    prompt, expected_tools = CASES[key]
    ctx = await browser.new_context(
        viewport={"width": 1440, "height": 900}, device_scale_factor=1,
        locale="ko-KR", color_scheme="dark",
    )
    page = await ctx.new_page()
    frames, sent, errors, event_ids = [], [], [], set()
    row = dict(case=key, success=False, first_s=None, total_s=None, raw_json=False, korean_ack=False)
    preview_text = ""
    preview_after_done = False
    chat_text = []
    search_error = ""
    artifact_ok = False
    intervened = False
    stopped_status = None

    def receive(raw):
        frame = json.loads(raw)
        eid = (frame.get("data") or {}).get("event_id")
        if eid is not None and eid in event_ids:
            return
        if eid is not None:
            event_ids.add(eid)
        frames.append(frame)

    def socket(ws):
        ws.on("framereceived", receive)
        ws.on("framesent", lambda payload: sent.append(json.loads(payload)))

    page.on("websocket", socket)
    page.on("pageerror", lambda error: errors.append(str(error)))
    await page.goto(base + "/#/")
    await page.locator("textarea").fill(prompt)
    t0 = time.monotonic()
    row["error"] = ""
    sid = ""
    try:
        await page.keyboard.press("Enter")
        await page.wait_for_url(re.compile(r"#/task/"))
        sid = page.url.split("#/task/", 1)[1]
        while time.monotonic() - t0 < timeout:
            rendered = await page.locator(".row--agent .md").all_inner_texts()
            row["raw_json"] |= any(RAW.search(text) for text in rendered)
            if any(rendered) and row["first_s"] is None:
                row["first_s"] = round(time.monotonic() - t0, 3)
            row["korean_ack"] |= ACK in rendered
            tools = [f["data"] for f in frames if f.get("event") == "tool"]
            calling = any(t.get("status") == "calling" and t.get("function") == "shell_exec" for t in tools)
            if calling and not intervened:
                if key == "refresh":
                    await page.reload()
                    await expect(page.locator(".bubble--user")).to_contain_text("QA-REFRESH", timeout=5000)
                    intervened = True
                elif key == "steering":
                    await page.locator(".inp input").fill(STEERING)
                    await page.keyboard.press("Enter")
                    intervened = True
                elif key == "stop":
                    await page.locator("button.stop").click()
                    intervened = True
            if await page.locator(".notice--done, .notice--err").count():
                row["total_s"] = round(time.monotonic() - t0, 3)
                break
            await page.wait_for_timeout(70)
        else:
            row["error"] = f"no terminal UI within {timeout}s"
        chat_text = await page.locator(".row--agent .md").all_inner_texts()
        row["raw_json"] |= any(RAW.search(text) for text in chat_text)
        if key == "preview" and row["total_s"] is not None:
            preview = next((f["data"] for f in reversed(frames) if f.get("event") == "preview"), {})
            active_url = preview.get("url")
            if active_url:
                response = await ctx.request.get(urljoin(base, active_url), timeout=4000)
                preview_after_done = response.ok and "QA-PREVIEW" in await response.text()
                button = page.locator('[data-test="open-preview"]').last
                if not await button.is_visible():
                    step_id = preview["step_id"]
                    step = page.locator(f'button[data-step="{step_id}"][aria-expanded="false"]').last
                    await step.click(timeout=4000)
                await button.click(timeout=4000)
                body = page.frame_locator('[data-test="pc-iframe"]').locator("body")
                await expect(body).to_contain_text("QA-PREVIEW", timeout=4000)
                preview_text = await body.inner_text()
        if key == "search":
            search_error = " ".join(await page.locator('[data-test="web-error"]').all_inner_texts())
        if key in {"image", "slides", "document"}:
            artifact = next((f["data"] for f in frames
                             if f.get("event") in {"image_generated", "artifact"}), {})
            url = artifact.get("url")
            if url:
                response = await ctx.request.get(base + url)
                artifact_ok = response.ok and len(await response.body()) > 0
        if key == "stop":
            response = await ctx.request.get(base + "/api/v1/sessions")
            stopped_status = next((s.get("status") for s in await response.json() if s["id"] == sid), None)
        if shots:
            await page.screenshot(path=shots / f"{key}.png")
    except (PlaywrightTimeout, AssertionError) as exc:
        row["error"] = str(exc).splitlines()[0]
    finally:
        await ctx.close()

    called = [f["data"] for f in frames if f.get("event") == "tool" and f["data"].get("status") == "called"]
    steps = {f["data"]["id"]: f["data"] for f in frames if f.get("event") == "step"}
    events = [f.get("event") for f in frames]
    row["tools"] = [t.get("function") for t in called]
    row["steps"] = [s.get("status") for s in steps.values()]
    row["page_errors"] = errors
    row["models"] = [f["data"]["model"] for f in frames if f.get("event") == "model_selected"]
    success_run = "done" in events and bool(steps) and all(s["status"] == "completed" for s in steps.values())
    marker = {
        "shell": "QA-SHELL", "file": "QA-FILE",
        "browser-paragraph": "This domain is for use in documentation examples",
        "code": "391", "timeout": "QA-RECOVERED", "timeout-ko": "QA-RECOVERED",
        "timeout-json": "QA-RECOVERED", "refresh": "QA-REFRESH",
        "steering": "QA-NEW", "retry": "QA-RETRY",
    }.get(key)
    content = [t.get("content", {}) for t in called]
    outputs = [c.get("content", c.get("text", "")) for c in content]
    outputs += [line.get("output", "") for c in content for line in c.get("console", [])]
    evidence = not marker or any(marker in str(x) for x in outputs)
    if key == "search":
        searches = [c for c in content if c.get("results")]
        cited = next(([c, r["url"]] for c in searches for r in c["results"]
                      if urlsplit(r["url"]).hostname == "docs.python.org"
                      and chat_text and r["url"] in chat_text[-1]), None)
        results = cited[0] if cited else next(iter(searches), {})
        row["search_engine"] = results.get("engine")
        row["search_results"] = len(results.get("results", []))
        row["korean_search_error"] = "웹 검색에 실패했어요" in (search_error + "\n".join(chat_text))
        row["matching_result_link"] = cited[1] if cited else None
        evidence = bool(row["matching_result_link"])
    if key == "browser":
        extracts = [t for t in called if t["function"] == "browser_extract"]
        row["extracts"] = len(extracts)
        row["extract_ms"] = extracts[0].get("duration_ms") if extracts else None
        missing = bool(extracts and extracts[0]["content"].get("missing_selector") == "h1")
        evidence = bool(missing and len(extracts) == 1 and chat_text
                        and "페이지에 해당 요소가 없어요" in chat_text[-1]
                        and "This domain is for use" not in chat_text[-1] and "Example Domain" not in chat_text[-1])
        success_run = "done" in events and "failed" in row["steps"]
    if key == "preview":
        links = {
            linked_sid
            for f in frames
            if f.get("event") == "message" and f["data"].get("role") == "assistant"
            for linked_sid in re.findall(r"/api/v1/preview/([\w-]+)/", f["data"].get("content", ""))
        }
        row["preview_loaded"] = "QA-PREVIEW" in preview_text
        row["preview_after_done"] = preview_after_done
        row["preview_execution_tool"] = next((t for t in row["tools"] if t in {"code_exec", "shell_exec"}), None)
        row["stale_preview_links"] = len(links - {sid})
        row["preview_placeholder"] = bool(chat_text and "[expired preview]" in chat_text[-1])
        active_url = next((c.get("url") for c in content if c.get("port") == 8788 and c.get("url")), None)
        row["current_preview_link"] = bool(active_url and chat_text and active_url in chat_text[-1])
        row["extra_preview_links"] = (chat_text[-1].replace(active_url, "").count("/api/v1/preview/")
                                      if chat_text and active_url else None)
        evidence = (row["preview_loaded"] and row["preview_after_done"] and not row["stale_preview_links"]
                    and not row["preview_placeholder"] and row["current_preview_link"] and row["extra_preview_links"] == 0)
    if key in {"image", "slides", "document"}:
        kind = {"image": {"image", "diagram"}, "slides": {"slides"}, "document": {"doc"}}[key]
        evidence = artifact_ok and any(c.get("kind") in kind for c in content)
    if key in {"timeout", "timeout-ko", "timeout-json"}:
        timeout_tool = next((t for t in called if t["content"].get("timed_out")), {})
        row["timeout_seconds"] = timeout_tool.get("args", {}).get("timeout")
        row["timeout_tool_ms"] = timeout_tool.get("content", {}).get("duration_ms")
        evidence &= row["timeout_seconds"] == 1
    if key in {"refresh", "steering", "stop"}:
        evidence &= intervened
    if key == "steering":
        evidence &= any(f.get("event") == "message" and f["data"].get("content") == STEERING for f in frames)
    if key == "retry":
        evidence &= any(f.get("event") == "thinking" and "Fixing my reply format" in f["data"].get("text", "")
                        for f in frames)
    if key == "stop":
        success_run = any(f.get("type") == "stop_session" for f in sent) and any(
            f.get("type") == "stopped" for f in frames)
        row["persisted_status"] = stopped_status
        evidence &= stopped_status == "completed"
    row["evidence"] = evidence
    row["success"] = bool(row["total_s"] is not None and success_run and evidence and not errors
                          and not row["error"] and set(expected_tools) <= set(row["tools"]))
    return row


async def main(args):
    if args.shots:
        args.shots.mkdir(parents=True, exist_ok=True)
    async with async_playwright() as pw:
        browser = await pw.chromium.launch()
        slots = asyncio.Semaphore(args.parallel)

        async def run(key):
            async with slots:
                row = await one(browser, args.base, key, args.timeout, args.shots)
                line = json.dumps(row, ensure_ascii=False)
                print(line, flush=True)
                with args.out.open("a", encoding="utf-8") as out:
                    out.write(line + "\n")

        await asyncio.gather(*(run(key) for key in args.cases))
        await browser.close()


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base", default="http://127.0.0.1:5173")
    p.add_argument("--out", type=Path, help="append per-case JSON lines")
    p.add_argument("--ollama-proxy", action="store_true", help="serve the one-shot retry fault on :11435")
    p.add_argument("--shots", type=Path)
    p.add_argument("--timeout", type=int, default=180)
    p.add_argument("--parallel", type=int, default=2, choices=(1, 2, 3, 4))
    p.add_argument("--cases", nargs="+", default=[key for key in CASES if key != "retry"], choices=CASES)
    args = p.parse_args()
    if args.ollama_proxy:
        ThreadingHTTPServer(("127.0.0.1", 11435), OllamaFaultProxy).serve_forever()
    elif not args.out:
        p.error("--out is required unless --ollama-proxy is set")
    else:
        asyncio.run(main(args))
