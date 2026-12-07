"""web_search (DuckDuckGo HTML endpoint, no key) + web_fetch (URL -> plain text).
Runs in the backend process, so web_fetch refuses private/loopback/link-local/cluster addresses (SSRF guard)
and re-checks every redirect hop."""
from __future__ import annotations
import asyncio, html, ipaddress, os, re, socket
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlparse
import httpx
from ..config import settings

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
_transport: httpx.AsyncBaseTransport | None = None  # tests inject httpx.MockTransport
_resolve = socket.getaddrinfo                        # tests patch DNS; the SSRF check always runs


def _client(**kw) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=_transport, headers={"user-agent": UA}, timeout=20, **kw)


def _strip(s: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", s)).strip()


def _real_url(href: str) -> str:
    href = html.unescape(href)
    if href.startswith("//"):
        href = "https:" + href
    q = parse_qs(urlparse(href).query)
    return unquote(q["uddg"][0]) if "uddg" in q else href  # DDG redirect wrapper


def parse_ddg(page: str, limit: int) -> list[dict]:
    out = []
    for block in re.split(r'<div[^>]+class="[^"]*\bresult\b', page)[1:]:
        a = re.search(r'<a[^>]+class="[^"]*result__a[^"]*"[^>]+href="([^"]+)"[^>]*>(.*?)</a>', block, re.S) \
            or re.search(r'<a[^>]+href="([^"]+)"[^>]+class="[^"]*result__a[^"]*"[^>]*>(.*?)</a>', block, re.S)
        if not a:
            continue
        sn = re.search(r'class="[^"]*result__snippet[^"]*"[^>]*>(.*?)</(?:a|div|td)>', block, re.S)
        url = _real_url(a.group(1))
        if "duckduckgo.com/y.js" in url:  # ads
            continue
        out.append({"title": _strip(a.group(2)), "url": url, "snippet": _strip(sn.group(1)) if sn else ""})
        if len(out) >= limit:
            break
    return out


def parse_ddg_lite(page: str, limit: int) -> list[dict]:
    links = re.findall(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*class=[\"']result-link[\"'][^>]*>(.*?)</a>", page, re.S)
    snips = re.findall(r"<td[^>]*class=[\"']result-snippet[\"'][^>]*>(.*?)</td>", page, re.S)
    out = []
    for i, (href, title) in enumerate(links):
        url = _real_url(href)
        if "duckduckgo.com/y.js" in url:
            continue
        out.append({"title": _strip(title), "url": url, "snippet": _strip(snips[i]) if i < len(snips) else ""})
        if len(out) >= limit:
            break
    return out


class SearchBlocked(RuntimeError):
    pass


def _challenged(r: httpx.Response) -> bool:
    return r.status_code in (202, 403, 429) or "anomaly" in r.text[:20000].lower()


async def web_search(query: str, max_results: int = 8, source: str = "auto") -> dict:
    """DDG html -> DDG lite -> SEARXNG_URL (optional self-hosted, JSON api). First non-challenged answer wins."""
    if not query.strip():
        raise ValueError("empty query")
    n = max(1, min(int(max_results), 20))
    if source not in ("auto", "duckduckgo-html", "duckduckgo-lite", "searxng"):
        raise ValueError("invalid search source")
    tried = []
    empty = None
    async with _client(follow_redirects=True) as c:
        for name, url, parser in (("duckduckgo-html", settings.search_endpoint, parse_ddg),
                                  ("duckduckgo-lite", "https://lite.duckduckgo.com/lite/", parse_ddg_lite)):
            if source not in ("auto", name):
                continue
            try:
                r = await c.post(url, data={"q": query, "kl": "wt-wt"})
            except httpx.HTTPError as e:
                tried.append(f"{name}: {type(e).__name__}"); continue
            if _challenged(r):
                tried.append(f"{name}: bot challenge (HTTP {r.status_code})"); continue
            if r.status_code >= 400:
                tried.append(f"{name}: HTTP {r.status_code}"); continue
            result = {"query": query, "results": parser(r.text, n), "engine": name}
            if result["results"] or source != "auto":
                return result
            empty = result
        sx = os.environ.get("SEARXNG_URL", "")
        if sx and source in ("auto", "searxng"):
            try:
                r = await c.get(sx.rstrip("/") + "/search", params={"q": query, "format": "json"})
                if r.status_code == 200:
                    res = [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", "")}
                           for x in r.json().get("results", [])[:n]]
                    return {"query": query, "results": res, "engine": "searxng"}
                tried.append(f"searxng: HTTP {r.status_code}")
            except (httpx.HTTPError, ValueError) as e:
                tried.append(f"searxng: {type(e).__name__}")
    if empty is not None:
        return empty
    if source == "searxng" and not sx:
        raise ValueError("searxng is not configured")
    raise SearchBlocked("all search engines refused: " + "; ".join(tried))


class _Text(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "head", "template"}
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr", "section", "article", "header", "footer", "pre"}

    def __init__(self):
        super().__init__(); self.parts, self.skip, self.title, self._in_title = [], 0, "", False

    def handle_starttag(self, tag, attrs):
        if tag == "title": self._in_title = True
        if tag in self.SKIP: self.skip += 1
        elif tag in self.BLOCK: self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag == "title": self._in_title = False
        if tag in self.SKIP and self.skip: self.skip -= 1
        elif tag in self.BLOCK: self.parts.append("\n")

    def handle_data(self, data):
        if self._in_title: self.title += data
        if not self.skip: self.parts.append(data)


def html_to_text(page: str) -> tuple[str, str]:
    p = _Text(); p.feed(page)
    text = re.sub(r"[ \t\r\f\v]+", " ", "".join(p.parts))
    text = re.sub(r"\n\s*\n+", "\n\n", text).strip()
    return p.title.strip(), text


async def _check_public(url: str) -> None:
    u = urlparse(url)
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("only http(s) URLs")
    infos = await asyncio.to_thread(_resolve, u.hostname, u.port or (443 if u.scheme == "https" else 80))
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if not ip.is_global:
            raise PermissionError(f"refusing non-public address {ip} for {u.hostname}")


async def web_fetch(url: str, max_chars: int = 12000) -> dict:
    if "://" not in url:
        url = "https://" + url
    async with _client(follow_redirects=False) as c:
        for _ in range(6):
            await _check_public(url)
            r = await c.get(url)
            if r.is_redirect and r.headers.get("location"):
                url = str(r.url.join(r.headers["location"])); continue
            break
        r.raise_for_status()
    ctype = r.headers.get("content-type", "")
    if "html" in ctype or r.text.lstrip()[:15].lower().startswith(("<!doctype", "<html")):
        title, text = html_to_text(r.text)
    elif ctype.startswith("text/") or "json" in ctype or "xml" in ctype:
        title, text = "", r.text
    else:
        raise ValueError(f"unsupported content-type {ctype}")
    mc = max(500, min(int(max_chars), 50000))
    return {"url": str(r.url), "status": r.status_code, "title": title, "text": text[:mc], "truncated": len(text) > mc}
