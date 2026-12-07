from unittest.mock import AsyncMock, patch

import httpx

from app.agent import recovery, web


async def search_changes_source():
    urls = []

    async def respond(request):
        urls.append(request.url.host)
        if len(urls) == 1:
            return httpx.Response(200, text="<html>No matches</html>")
        return httpx.Response(200, text='<a href="https://example.invalid/proof" class="result-link">Proof</a>')

    with patch.object(web.settings, "search_endpoint", "https://html.example.invalid/search"), patch.object(
        web, "_client", side_effect=lambda **kwargs: httpx.AsyncClient(transport=httpx.MockTransport(respond), **kwargs)
    ):
        result = await web.web_search("registry marker")
    assert urls == ["html.example.invalid", "lite.duckduckgo.com"]
    assert result["engine"] == "duckduckgo-lite"
    assert result["results"][0]["title"] == "Proof"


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
