"""Site icons for the chat's sources list: fetched by the server behind the SSRF guard, always a 200."""
import asyncio
import httpx
from app.agent import web

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


def _patch(monkeypatch, seen):
    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(str(req.url))
        if req.url.host == "icons.example.com":
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        if req.url.host == "svg.example.com":
            return httpx.Response(200, content=b"<svg onload='x'/>", headers={"content-type": "image/svg+xml"})
        return httpx.Response(404, text="no")
    monkeypatch.setattr(web, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(web, "_resolve", lambda host, port: [(0, 0, 0, "", ("10.0.0.9" if "internal" in host else "93.184.216.34", port))])
    monkeypatch.setattr(web, "_ICONS", {})


def test_favicon_fetches_caches_and_refuses_unsafe_hosts(monkeypatch):
    seen = []
    _patch(monkeypatch, seen)
    assert asyncio.run(web.favicon("icons.example.com")) == (PNG, "image/png")
    assert asyncio.run(web.favicon("ICONS.example.com")) == (PNG, "image/png")
    assert seen == ["https://icons.example.com/favicon.ico"], "second lookup comes from the cache"
    assert asyncio.run(web.favicon("missing.example.com")) is None
    assert asyncio.run(web.favicon("svg.example.com")) is None, "SVG could carry script: not served"
    before = len(seen)
    for bad in ("internal.example.com", "127.0.0.1", "localhost", "a/b.com", "x.com:8080", "", "evil.com/../x"):
        assert asyncio.run(web.favicon(bad)) is None, bad
    assert len(seen) == before, "private, numeric and malformed hosts are never requested"


def test_favicon_endpoint_is_always_200(monkeypatch):
    from fastapi.testclient import TestClient
    from app.main import app
    _patch(monkeypatch, [])
    c = TestClient(app)
    r = c.get("/api/v1/favicon", params={"host": "icons.example.com"})
    assert (r.status_code, r.headers["content-type"], r.headers["x-icon"], r.content) == (200, "image/png", "site", PNG)
    r = c.get("/api/v1/favicon", params={"host": "missing.example.com"})
    assert (r.status_code, r.headers["content-type"], r.headers["x-icon"]) == (200, "image/gif", "none")
    assert r.headers["x-content-type-options"] == "nosniff"
