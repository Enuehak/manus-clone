"""Keyless web search and web_fetch (URL -> plain text).
Runs in the backend process, so web_fetch refuses private/loopback/link-local/cluster addresses (SSRF guard)
and re-checks every redirect hop."""
from __future__ import annotations
import asyncio, html, ipaddress, os, re, socket
from base64 import urlsafe_b64decode
from binascii import Error as Base64Error
from html.parser import HTMLParser
from urllib.parse import parse_qs, quote, unquote, urlparse
import httpx
from ..config import settings

UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
WIKI_UA = "manus-clone/1.0 (https://github.com/Enuehak/manus-clone)"
_transport: httpx.AsyncBaseTransport | None = None  # tests inject httpx.MockTransport
_resolve = socket.getaddrinfo                        # tests patch DNS; the SSRF check always runs


def _client(timeout=20, **kw) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=_transport, headers={"user-agent": UA}, timeout=timeout, **kw)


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


def parse_bing(page: str, limit: int) -> list[dict]:
    out = []
    for block in re.split(r"""<li\b[^>]*\bclass=["'][^"']*\bb_algo\b[^"']*["'][^>]*>""", page)[1:]:
        heading = re.search(r"""<h2\b[^>]*>\s*<a\b[^>]*\bhref=["']([^"']+)["'][^>]*>(.*?)</a>""", block, re.S)
        if not heading:
            continue
        url = html.unescape(heading[1])
        if url.startswith("https://www.bing.com/ck/a?"):
            encoded = parse_qs(urlparse(url).query).get("u", [""])[0]
            if encoded.startswith("a1"):
                value = encoded[2:]
                try:
                    url = urlsafe_b64decode(value + "=" * (-len(value) % 4)).decode()
                except (Base64Error, UnicodeError):
                    continue
        snippet = re.search(r"<p\b[^>]*>(.*?)</p>", block, re.S)
        out.append({"title": _strip(heading[2]), "url": url, "snippet": _strip(snippet[1]) if snippet else ""})
        if len(out) >= limit:
            break
    return out


_SEARCH_TIMEOUT = 3


_NAVER_LINK = re.compile(r'<a[^>]+href="(https?://[^"]+)"[^>]*>(.*?)</a>', re.S)
_NAVER_SKIP = re.compile(r"^https?://(?:(?!blog\.|cafe\.|post\.|kin\.|n\.news\.|m\.blog\.|sports\.|m\.entertain\.)[^/]*naver\.com"
                         r"|[^/]*(?:pstatic\.net|navercorp\.com))|^https?://[^/]+/?$|/w/%EB%82%98%EB%AC%B4%EC%9C%84%ED%82%A4:")
_NAVER_NOISE = re.compile(r"›|^[\d. ]+(?:초|분|시간|일|주|개월|년) 전$|^\d{4}\.\d{1,2}\.\d{1,2}\.?$")


def parse_naver(page: str, limit: int) -> list[dict]:
    """Organic links from a Naver result page: the first anchor text is the title, the longest later one the snippet."""
    found: dict[str, dict] = {}
    for href, inner in _NAVER_LINK.findall(page):
        url, text = html.unescape(href), _strip(inner).replace("새 창 열림", "").strip()
        if _NAVER_SKIP.search(url) or len(text) < 8 or _NAVER_NOISE.search(text):
            continue
        hit = found.setdefault(url, {"title": text[:160], "url": url, "snippet": ""})
        if text != hit["title"] and len(text) > len(hit["snippet"]):
            hit["snippet"] = text[:300]
    return list(found.values())[:limit]


def parse_rss(page: str, limit: int) -> list[dict]:
    out = []
    for item in re.findall(r"<item>(.*?)</item>", page, re.S)[:limit]:
        get = lambda tag: html.unescape(_strip((re.search(rf"<{tag}[^>]*>(.*?)</{tag}>", item, re.S) or [None, ""])[1]
                                               .replace("<![CDATA[", "").replace("]]>", "")))
        out.append({"title": get("title"), "url": get("link").strip(), "snippet": _strip(get("description"))[:300]})
    return out


_WORD = re.compile(r"[0-9A-Za-z\u00c0-\u024f\u0400-\u052f\u3040-\u30ff\u4e00-\u9fff\uac00-\ud7a3]{2,}")


def relevant(query: str, results: list[dict]) -> list[dict]:
    """Results sharing a word with the query first; none at all when no result does (a blocked engine
    answers with unrelated filler pages)."""
    words = {w.lower() for w in _WORD.findall(query)}
    if not words:
        return results
    hit = lambda x: any(w in f"{x.get('title', '')} {x.get('snippet', '')} {unquote(x.get('url', ''))}".lower() for w in words)
    return sorted(results, key=lambda x: not hit(x)) if any(map(hit, results)) else []


_HANGUL = re.compile(r"[\uac00-\ud7a3]")
_SOURCE_NAMES = ("auto", "duckduckgo-html", "duckduckgo-lite", "bing", "wikipedia", "naver", "google-news", "searxng")


async def web_search(query: str, max_results: int = 8, source: str = "auto") -> dict:
    """Return the first nonempty result set, without retrying a challenged provider."""
    if not query.strip():
        raise ValueError("empty query")
    n = max(1, min(int(max_results), 20))
    if source not in _SOURCE_NAMES:  # models invent names such as "google"; the default chain is what they mean
        source = "auto"
    tried = []
    ddg_blocked = False
    empty = False
    korean = bool(_HANGUL.search(query))
    wiki = "ko" if korean else "en"
    ddg_args = {"data": {"q": query, "kl": "wt-wt"}}
    sources = [("duckduckgo-html", "POST", settings.search_endpoint, ddg_args, parse_ddg),
               ("duckduckgo-lite", "POST", "https://lite.duckduckgo.com/lite/", ddg_args, parse_ddg_lite),
               ("bing", "GET", "https://www.bing.com/search", {"params": {"q": query}}, parse_bing),
               ("wikipedia", "GET", f"https://{wiki}.wikipedia.org/w/rest.php/v1/search/page",
                {"params": {"q": query, "limit": n}, "headers": {"user-agent": WIKI_UA}}, None),
               ("naver", "GET", "https://search.naver.com/search.naver", {"params": {"query": query}}, parse_naver),
               ("google-news", "GET", "https://news.google.com/rss/search",
                {"params": {"q": query, **({"hl": "ko", "gl": "KR", "ceid": "KR:ko"} if korean else {})}}, parse_rss)]
    if korean:  # Korean questions are answered best by Korean engines; the global ones stay as fallbacks
        sources = sources[4:] + sources[:4]
    if sx := os.environ.get("SEARXNG_URL"):
        sources.append(("searxng", "GET", sx.rstrip("/") + "/search", {"params": {"q": query, "format": "json"}}, None))
    elif source == "searxng":
        raise ValueError("searxng is not configured")
    async with _client(timeout=_SEARCH_TIMEOUT, follow_redirects=True) as c:
        for name, method, url, kw, parser in sources:
            if source not in ("auto", name) or (name == "duckduckgo-lite" and ddg_blocked):
                continue
            try:
                async with asyncio.timeout(_SEARCH_TIMEOUT):
                    r = await c.request(method, url, **kw)
                challenged = _challenged(r) if name.startswith("duckduckgo") else r.status_code in (202, 403, 429)
                if challenged:
                    ddg_blocked |= name.startswith("duckduckgo")
                    tried.append(f"{name}: 요청 제한 또는 챌린지(HTTP {r.status_code})")
                    continue
                if not r.is_success:
                    tried.append(f"{name}: 응답 오류(HTTP {r.status_code})")
                    continue
                if parser:
                    results = parser(r.text, n * 4)
                elif name == "wikipedia":
                    results = [{"title": x["title"], "url": f"https://{wiki}.wikipedia.org/wiki/" + quote(x["key"], safe=""),
                                "snippet": _strip(x.get("excerpt") or "")} for x in r.json().get("pages", [])[:n]]
                else:
                    results = [{"title": x.get("title", ""), "url": x.get("url", ""), "snippet": x.get("content", "")}
                               for x in r.json().get("results", [])[:n]]
                results = [x for x in results if x["url"].startswith(("http://", "https://"))]
                if source == "auto" and results and not (results := relevant(query, results)):
                    tried.append(f"{name}: 검색어와 무관한 결과")
                    empty = True
                    continue
                results = results[:n]
                if results or source != "auto":
                    return {"query": query, "results": results, "engine": name}
                empty = True
                tried.append(f"{name}: 검색 결과 없음")
            except (TimeoutError, httpx.TimeoutException):
                tried.append(f"{name}: 시간 초과")
            except httpx.HTTPError as e:
                tried.append(f"{name}: 연결 오류({type(e).__name__})")
            except (KeyError, TypeError, ValueError, AttributeError):
                tried.append(f"{name}: 응답 형식을 읽을 수 없음")
    reasons = "; ".join(tried)
    if empty:
        return {"query": query, "results": [],
                "error": f"검색 결과가 없어요. 검색어를 바꿔 다시 시도해 보세요. {reasons}"}
    raise SearchBlocked("웹 검색에 실패했어요. " + reasons)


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


# ---------------------------------------------------------------- site icons for the chat's sources list
_ICONS: dict[str, tuple[bytes, str] | None] = {}     # host -> (bytes, content-type) | None (no icon); process cache
_HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


async def favicon(host: str) -> tuple[bytes, str] | None:
    """`https://<host>/favicon.ico` through the same SSRF guard as web_fetch; None when there is none.

    The browser asks this server instead of the site (or a third-party icon service), so a missing icon is
    never a failed request in the page and the reader's address is not sent to every cited site.
    """
    host = (host or "").strip().lower().rstrip(".")
    if not _HOST_RE.match(host):
        return None
    if host in _ICONS:
        return _ICONS[host]
    icon = None
    try:
        url = f"https://{host}/favicon.ico"
        async with _client(timeout=4, follow_redirects=False) as c:
            for _ in range(4):
                await _check_public(url)
                r = await c.get(url)
                if r.is_redirect and r.headers.get("location"):
                    url = str(r.url.join(r.headers["location"])); continue
                break
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        # raster icons only: an SVG could carry script, and anything else is an error page
        if r.status_code == 200 and 0 < len(r.content) <= 200_000 and ctype in (
                "image/x-icon", "image/vnd.microsoft.icon", "image/png", "image/gif", "image/jpeg", "image/webp"):
            icon = (r.content, ctype)
    except Exception:
        icon = None
    if len(_ICONS) > 2000:
        _ICONS.clear()
    _ICONS[host] = icon
    return icon
