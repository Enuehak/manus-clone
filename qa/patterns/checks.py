from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx

from app.agent import recovery, web


def browser_controls(post, page, popup):
    def element(label, visible):
        return SimpleNamespace(
            is_visible=lambda: visible,
            evaluate=lambda _: label,
            wait_for_element_state=lambda state, **_: page.calls.append(("element.wait", label, state)),
            click=lambda: page.context.pages.append(popup),
        )

    page.elements = [element("Hidden control", False), element("Open popup", True)]
    assert post({"action": "inspect"})["elements"] == [{"index": 1, "label": "Open popup"}]
    assert "error" not in post({"action": "wait", "index": 1})
    assert ("element.wait", "Open popup", "visible") in page.calls
    assert "error" not in post({"action": "wait", "selector": "#missing", "alternatives": ["#ready"]})
    assert page.calls[-3:-1] == [("wait_for", "#missing", "visible"), ("wait_for", "#ready", "visible")]
    assert "error" not in post({"action": "scroll", "dy": 320, "x": 20, "y": 30})
    assert page.calls[-3:-1] == [("mouse.move", 20.0, 30.0), ("mouse.wheel", 0, 320.0)]
    opened = post({"action": "click", "index": 1})
    assert opened["popup"] is True and opened["url"] == popup.url
    assert ("wait_for_load_state", "domcontentloaded") in popup.calls
    assert post({"action": "screenshot"})["url"] == popup.url
    assert "error" in post({"action": "wait", "index": 1})


async def search_changes_source():
    urls = []

    async def respond(request):
        urls.append(request.url.host)
        if len(urls) == 1:
            return httpx.Response(200, text="<html>No matches</html>")
        return httpx.Response(200, text='<a href="https://example.invalid/proof" class="result-link">Registry proof</a>')

    with patch.object(web.settings, "search_endpoint", "https://html.example.invalid/search"), patch.object(
        web, "_client", side_effect=lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(respond), **kwargs)
    ):
        result = await web.web_search("registry marker")
    assert urls == ["html.example.invalid", "lite.duckduckgo.com"]
    assert result["engine"] == "duckduckgo-lite"
    assert result["results"][0]["title"] == "Registry proof"


def compaction_preserves_goal_and_latest_evidence():
    prefix = [{"role": "system", "content": "system"}, {"role": "user", "content": "original goal"}]
    latest = [{"role": "assistant", "content": "current action"}, {"role": "user", "content": "current evidence"}]
    older = [{"role": "user", "content": f"old observation {i}: " + "a" * 1000} for i in range(20)]
    compacted = recovery.compress(prefix + older + latest, limit=1200)
    assert compacted[:2] == prefix and compacted[-2:] == latest
    assert len(compacted) == 5
    assert "old observation 19" in compacted[2]["content"]
    assert sum(len(m["content"]) for m in compacted) <= 1200


async def limits_stop_usage():
    work = AsyncMock()
    budget = recovery.Budget(seconds=0, tokens=1)
    try:
        await budget.run(work)
    except recovery.BudgetExceeded as exc:
        assert str(exc) == "time budget exhausted"
    else:
        raise AssertionError("expired deadline allowed work")
    work.assert_not_awaited()
    try:
        budget.charge("evidence")
    except recovery.BudgetExceeded as exc:
        assert str(exc) == "estimated token budget exhausted"
    else:
        raise AssertionError("exhausted usage budget accepted more work")
