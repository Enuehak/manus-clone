"""Search through a real browser (Google -> Bing -> Naver -> HTTP engines -> GitHub) and answer a short factual
question straight from the results ("아이브 리즈 나이") instead of opening article sites that answer 403."""
import asyncio, datetime as dt, json
import pytest
from app.agent import answer as quick, loop, tools, web
from app.agent.tools import run_tool

TODAY = dt.datetime.now(dt.timezone(dt.timedelta(hours=9))).date()
LIZ = [{"title": "IVE 리즈 프로필 - 나무위키", "url": "https://namu.wiki/w/%EB%A6%AC%EC%A6%88",
        "snippet": "아이브 멤버 안유진 2003년 9월 1일 출생. 리즈 (김지원) 2004년 11월 21일 출생, 혈액형 B형"},
       {"title": "아이브 리즈 근황", "url": "https://www.famtimes.co.kr/news/1", "snippet": "아이브 리즈가 화보를 공개했다"}]


def run(coro):
    return asyncio.run(coro)


# ------------------------------------------------------------------ question / answer helpers
@pytest.mark.parametrize("text,expected", [
    ("아이브 리즈 나이", True), ("리즈 나이 알려줘", True), ("대한민국 수도는?", True), ("how old is Taylor Swift", True),
    ("who is the CEO of Apple?", True), ("제미나이 키 등록해 줘", False), ("Write hello", False),
    ("파이썬으로 웹사이트 만들어줘", False), ("Say Hi", False), ("기획 검증", False), ("register this api key", False),
])
def test_is_fact_question(text, expected):
    assert quick.is_fact_question(text) is expected


def test_age_answer_uses_the_birth_date_written_next_to_the_name():
    got = quick.age_answer("아이브 리즈 나이", LIZ, dt.date(2026, 12, 8))
    assert got["text"].startswith("아이브 리즈의 나이는 만 22세예요. 2004년 11월 21일생")
    assert got["url"].startswith("https://namu.wiki/")
    # the day before her birthday she is still 21; another member's date is never used
    assert "만 21세" in quick.age_answer("아이브 리즈 나이", LIZ, dt.date(2026, 11, 20))["text"]
    assert quick.age_answer("아이브 리즈 나이", [{"title": "안유진", "snippet": "안유진 2003년 9월 1일 출생"}]) is None
    en = quick.age_answer("how old is Taylor Swift", [{"title": "Taylor Swift", "url": "u",
                          "snippet": "Taylor Swift (born December 13, 1989) is an American singer"}], dt.date(2026, 12, 8))
    assert en["text"].startswith("Taylor Swift is 36 years old")


def test_snippet_answer_must_repeat_a_fact_from_the_cited_result():
    res = [{"title": "Apple", "url": "https://apple.example/ceo", "snippet": "Apple CEO Tim Cook said on Monday"}]
    ok = quick.pick_answer({"answer": "Apple's CEO is Tim Cook.", "source": 1}, "who is the CEO of Apple?", res)
    assert ok and ok["url"] == "https://apple.example/ceo"
    assert quick.pick_answer({"answer": "Satya Nadella", "source": 1}, "who is the CEO of Apple?", res) is None
    assert quick.pick_answer({"answer": "Tim Cook", "source": 3}, "who is the CEO of Apple?", res) is None
    assert quick.pick_answer({"answer": None}, "who is the CEO of Apple?", res) is None
    assert not quick.grounded("리즈는 20살이에요", "아이브 리즈 나이", "리즈 2004년 출생")


def test_curl_to_a_search_engine_is_a_search():
    assert quick.search_from_shell('curl -s "https://www.google.com/search?q=Ibrahim+Liz+age" | head -c 2000') == "Ibrahim Liz age"
    assert quick.search_from_shell("curl -s https://html.duckduckgo.com/html/?q=ive+liz") == "ive liz"
    assert quick.search_from_shell("curl -s https://example.com/api?q=1") is None


# ------------------------------------------------------------------ browser search chain
def _fake_browser(pages, calls):
    async def fake(sbx, action, args, ctx=None):
        calls.append((action, args.get("url")))
        if action == "navigate":
            fake.engine = next((e for e in pages if e in (args.get("url") or "")), None)
            page = pages.get(fake.engine) or {}
            return {"requires_user": "captcha"} if page.get("captcha") else {"url": args.get("url")}
        if action == "serp":
            return pages.get(fake.engine) or {"results": []}
        return {}
    fake.engine = None
    return fake


def test_google_captcha_then_empty_bing_then_naver(monkeypatch):
    calls = []
    monkeypatch.setattr(tools, "browser", _fake_browser({
        "google.com": {"captcha": True},
        "bing.com": {"results": [{"title": "Unrelated", "url": "https://x.example/", "snippet": "nothing here"}]},
        "naver.com": {"results": LIZ, "answer_box": "리즈 가수 출생 2004년 11월 21일"},
    }, calls))
    r = run(run_tool(object(), "web_search", {"query": "아이브 리즈 나이"}))
    assert r["engine"] == "naver (browser)"
    assert r["results"][0]["title"] == "naver answer" and "2004년 11월 21일" in r["answer_box"]
    navs = [u for a, u in calls if a == "navigate"]
    assert "google.com/search?hl=ko&q=%EC%95%84" in navs[0]          # the query stays Korean
    assert "about:blank" in navs[1] and "bing.com" in navs[2] and "search.naver.com" in navs[3]


def test_every_browser_engine_blocked_falls_back_to_http_then_github(monkeypatch):
    monkeypatch.setattr(tools, "browser", _fake_browser({
        "google.com": {"captcha": True}, "bing.com": {"blocked": True}, "naver.com": {"results": []}}, []))

    async def no_http(query, limit=8, source="auto"):
        return {"query": query, "results": []}

    async def hub(query, limit=8):
        return {"query": query, "results": [{"title": "repo", "url": "https://github.com/a/b", "snippet": ""}], "engine": "github"}
    monkeypatch.setattr(web, "web_search", no_http)
    monkeypatch.setattr(web, "github_search", hub)
    r = run(run_tool(object(), "web_search", {"query": "openshift router"}))
    assert r["engine"] == "github"


# ------------------------------------------------------------------ the agent loop
def _drive(monkeypatch, message, choices, tool_result):
    """Run a whole task with a scripted model; returns (events, tool calls the agent made)."""
    sid = loop.get_db().create_session()
    runner = loop.Runner(sid, thinking_mode="fast")
    events, made = [], []
    script = iter(choices)

    async def emit(event, data):
        events.append((event, data))
    monkeypatch.setattr(runner.s, "emit", emit)

    async def model(model, messages):
        sys = messages[0]["content"]
        if "PLANNER" in sys:
            return {"title": "리즈 나이", "steps": [{"id": "1", "description": "아이브 리즈 나이 검색"},
                                                {"id": "2", "description": "기사 열어서 확인"},
                                                {"id": "3", "description": "정리해서 답하기"}]}
        if "SNIPPET_ANSWER" in sys:
            return {"answer": None}
        if "VERIFIER" in sys:
            return {"ok": True}
        return next(script, {"tool": "step_complete", "args": {"success": True, "result": "끝"}})
    monkeypatch.setattr(runner, "_model_json", model)

    async def perform(sbx, name, args, ctx=None):
        made.append((name, args))
        return tool_result(name, args)
    monkeypatch.setattr(loop, "run_tool", perform)

    class Box:
        async def start(self): return {"mode": "test"}
        async def stop(self): pass
    monkeypatch.setattr(loop, "make_sandbox", lambda sid: Box())
    run(runner.run(message))
    return events, made


def test_liz_age_is_answered_from_search_without_opening_sites(monkeypatch):
    def result(name, args):
        if name == "web_search":
            return {"query": args["query"], "results": LIZ, "engine": "google (browser)"}
        if name == "browser_navigate":
            return {"error": "HTTP 403 Forbidden", "status": 403}
        return {}
    # the model would wander off to a news site; the search result already answers, so it never gets the chance
    events, made = _drive(monkeypatch, "아이브 리즈 나이",
                          [{"tool": "browser_navigate", "args": {"url": "https://www.famtimes.co.kr/news/1"}}], result)
    assert made == [("web_search", {"query": "아이브 리즈 나이"})]
    final = [d["content"] for e, d in events if e == "message" and d.get("role") == "assistant"][-1]
    age = TODAY.year - 2004 - ((TODAY.month, TODAY.day) < (11, 21))
    assert final.startswith(f"아이브 리즈의 나이는 만 {age}세예요. 2004년 11월 21일생")
    assert "출처: [IVE 리즈 프로필 - 나무위키](https://namu.wiki/" in final
    plan = [d for e, d in events if e == "plan"][-1]
    assert [s["status"] for s in plan["steps"]] == ["completed"]          # the article/summary steps were dropped
    assert any(e == "done" for e, _ in events)
    assert not any(e == "intent" for e, _ in events)                       # no intent pass for a one-line question


def test_curl_search_becomes_web_search_in_the_users_script(monkeypatch):
    def result(name, args):
        if name == "web_search":
            return {"query": args["query"], "results": [{"title": "x", "url": "https://x.example", "snippet": "unrelated"}]}
        return {}
    _, made = _drive(monkeypatch, "아이브 리즈에 대해 정리해서 보고서 작성",
                     [{"tool": "shell_exec", "args": {"command": 'curl -s "https://www.google.com/search?q=Ibrahim+Liz"'}},
                      {"tool": "browser_search", "args": {"q": "Ibrahim Liz"}}], result)
    searches = [a["query"] for n, a in made if n == "web_search"]
    assert searches and all("Ibrahim" not in q for q in searches)
    assert not any(n == "shell_exec" for n, _ in made)


def test_a_site_that_answered_403_is_not_opened_again(monkeypatch):
    def result(name, args):
        if name == "browser_navigate":
            return {"status": 403, "url": args["url"]}
        return {"text": "ok"}
    _, made = _drive(monkeypatch, "famtimes 기사 정리해서 보고서 작성",
                     [{"tool": "browser_navigate", "args": {"url": "https://www.famtimes.co.kr/news/1"}},
                      {"tool": "browser_navigate", "args": {"url": "famtimes.co.kr/news/2"}},
                      {"tool": "web_fetch", "args": {"url": "https://famtimes.co.kr/news/3"}}], result)
    assert [n for n, a in made if "famtimes" in json.dumps(a)] == ["browser_navigate"]
