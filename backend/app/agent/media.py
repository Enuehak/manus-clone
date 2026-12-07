"""Artwork the agent can make for the user, with no API key and no extra package.

`render_image` draws an SVG itself - a data chart, a flow diagram or a designed poster - so
`generate_image` works on a free, key-less install. If IMAGE_API_URL is configured (a free
text-to-image endpoint) that is tried first in tools.generate_image and this SVG is the fallback.

`render_deck` turns markdown (or an explicit slide list) into ONE self-contained HTML deck: arrow
keys / click to move, a slide counter, and a print stylesheet that puts one slide per page. A
`kind="doc"` variant renders an A4-styled document instead.

Everything here is deterministic: colours and shapes come from a sha256 of the prompt and the
labels, never from `hash()` (which is salted per process), so a test can assert exact output.
"""
from __future__ import annotations

import hashlib
import html
import math
import re

# --------------------------------------------------------------------------------------------- palettes
PALETTES = [
    {"bg": "#0b1220", "bg2": "#16213a", "ink": "#f5f8ff", "sub": "#9aabc9", "a1": "#4f8cff", "a2": "#6ee7c4",
     "grid": "#243252", "card": "#111a2c"},
    {"bg": "#fbfbf9", "bg2": "#f1f2ee", "ink": "#17181a", "sub": "#6b6c68", "a1": "#1f6feb", "a2": "#12a594",
     "grid": "#e2e3dd", "card": "#ffffff"},
    {"bg": "#191627", "bg2": "#241f3d", "ink": "#f7f3ff", "sub": "#b4a9d6", "a1": "#a78bfa", "a2": "#fbbf24",
     "grid": "#332c52", "card": "#1f1a33"},
    {"bg": "#fff8f1", "bg2": "#ffefe0", "ink": "#2a1c12", "sub": "#8a6a55", "a1": "#e8590c", "a2": "#6741d9",
     "grid": "#f2ddca", "card": "#ffffff"},
    {"bg": "#0a1f1c", "bg2": "#10302b", "ink": "#effcf8", "sub": "#8fc4b7", "a1": "#2dd4bf", "a2": "#facc15",
     "grid": "#1b4038", "card": "#0e2a25"},
]
FONT = "Inter, 'Helvetica Neue', Helvetica, Arial, sans-serif"
MONO = "'SFMono-Regular', Menlo, Consolas, monospace"


def _seed(*parts: object) -> int:
    return int(hashlib.sha256("|".join(str(p) for p in parts).encode("utf-8")).hexdigest()[:12], 16)


def palette(seed: int) -> dict:
    return PALETTES[seed % len(PALETTES)]


def esc(s: object) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


# --------------------------------------------------------------------------------------------- text layout
def wrap(text: str, max_chars: int, max_lines: int = 3) -> list[str]:
    """Greedy word wrap; a single over-long word is broken. Extra lines are dropped (with an ellipsis)."""
    words = str(text or "").split()
    if not words:
        return []
    lines, cur = [], ""
    for w in words:
        while len(w) > max_chars:  # break a monster token
            if cur:
                lines.append(cur); cur = ""
            lines.append(w[:max_chars]); w = w[max_chars:]
        cand = (cur + " " + w).strip()
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: max(1, max_chars - 1)] + "\u2026"
    return lines


def fmt_num(v: float) -> str:
    a = abs(v)
    for cut, suf in ((1e9, "B"), (1e6, "M"), (1e3, "K")):
        if a >= cut:
            s = f"{v / cut:.1f}".rstrip("0").rstrip(".")
            return s + suf
    return f"{v:,.0f}" if float(v).is_integer() else f"{v:,.1f}"


def _nice_max(v: float) -> float:
    if v <= 0:
        return 1
    exp = 10 ** math.floor(math.log10(v))
    for m in (1, 1.5, 2, 2.5, 3, 4, 5, 7.5, 10):
        if v <= m * exp:
            return m * exp
    return 10 * exp


def _texts(x, y, lines, size, weight, color, anchor="start", lh=None) -> str:
    lh = lh or round(size * 1.22)
    out = []
    for i, ln in enumerate(lines):
        out.append(f'<text x="{x}" y="{y + i * lh}" font-family="{FONT}" font-size="{size}" '
                   f'font-weight="{weight}" fill="{color}" text-anchor="{anchor}">{esc(ln)}</text>')
    return "".join(out)


def _svg(w: int, h: int, body: str, label: str = "") -> str:
    lbl = f'<title>{esc(label)}</title>' if label else ""
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'role="img" aria-label="{esc(label)}">{lbl}{body}</svg>')


# --------------------------------------------------------------------------------------------- chart
def render_chart(labels: list, values: list, title: str, subtitle: str, w: int, h: int, kind: str, p: dict) -> str:
    n = max(1, min(len(values), 14))
    labels, values = [str(x) for x in labels][:n], [float(v) for v in values][:n]
    while len(labels) < n:
        labels.append(str(len(labels) + 1))
    title_lines = wrap(title, 34, 2)
    out = [f'<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
           f'<stop offset="0" stop-color="{p["bg"]}"/><stop offset="1" stop-color="{p["bg2"]}"/></linearGradient>'
           f'<linearGradient id="bar" x1="0" y1="1" x2="0" y2="0">'
           f'<stop offset="0" stop-color="{p["a1"]}" stop-opacity=".55"/>'
           f'<stop offset="1" stop-color="{p["a1"]}"/></linearGradient></defs>'
           f'<rect width="{w}" height="{h}" fill="url(#bg)"/>']
    out.append(_texts(round(w * .06), round(h * .11), title_lines or ["Chart"], max(26, round(w / 26)), 700, p["ink"]))
    if subtitle:
        sy = round(h * .11) + len(title_lines or [1]) * round(max(26, round(w / 26)) * 1.22) + round(h * .012)
        out.append(_texts(round(w * .06), sy, wrap(subtitle, 62, 1), max(14, round(w / 62)), 400, p["sub"]))
    top = round(h * .24)
    if kind == "donut":
        return _svg(w, h, "".join(out) + _donut(labels, values, w, h, top, p), title)

    left, right, bottom = round(w * .075), round(w * .055), round(h * .13)
    x0, x1, y0, y1 = left, w - right, top, h - bottom
    vmax = _nice_max(max(values) or 1)
    grid = 4
    for i in range(grid + 1):
        yy = y1 - (y1 - y0) * i / grid
        out.append(f'<line x1="{x0}" y1="{round(yy)}" x2="{x1}" y2="{round(yy)}" stroke="{p["grid"]}" stroke-width="1"/>')
        out.append(_texts(x0 - 10, round(yy) + 5, [fmt_num(vmax * i / grid)], max(11, round(w / 95)), 400, p["sub"], "end"))
    slot = (x1 - x0) / n
    if kind == "line":
        pts = []
        for i, v in enumerate(values):
            cx = x0 + slot * (i + .5); cy = y1 - (y1 - y0) * (v / vmax)
            pts.append((cx, cy))
        area = " ".join(f"{'M' if i == 0 else 'L'}{round(x, 1)},{round(y, 1)}" for i, (x, y) in enumerate(pts))
        out.append(f'<path d="{area} L{round(pts[-1][0], 1)},{y1} L{round(pts[0][0], 1)},{y1} Z" '
                   f'fill="{p["a1"]}" fill-opacity=".16"/>')
        out.append(f'<path d="{area}" fill="none" stroke="{p["a1"]}" stroke-width="{max(2, round(w / 300))}" '
                   f'stroke-linejoin="round" stroke-linecap="round"/>')
        for (cx, cy), v in zip(pts, values):
            out.append(f'<circle cx="{round(cx, 1)}" cy="{round(cy, 1)}" r="{max(3, round(w / 240))}" fill="{p["bg"]}" '
                       f'stroke="{p["a1"]}" stroke-width="{max(2, round(w / 400))}"/>')
            out.append(_texts(round(cx), round(cy) - 14, [fmt_num(v)], max(10, round(w / 100)), 600, p["ink"], "middle"))
    else:
        bw = min(round(w / 12), slot * .58)
        for i, v in enumerate(values):
            bh = max(2, (y1 - y0) * (v / vmax))
            cx = x0 + slot * (i + .5)
            out.append(f'<rect x="{round(cx - bw / 2)}" y="{round(y1 - bh)}" width="{round(bw)}" height="{round(bh)}" '
                       f'rx="{min(8, round(bw / 4))}" fill="url(#bar)"/>')
            out.append(_texts(round(cx), round(y1 - bh) - 9, [fmt_num(v)], max(10, round(w / 100)), 600, p["ink"], "middle"))
    for i, lab in enumerate(labels):
        cx = x0 + slot * (i + .5)
        out.append(_texts(round(cx), y1 + round(h * .045), wrap(lab, max(6, int(slot / (max(11, round(w / 95)) * .58))), 1),
                          max(11, round(w / 95)), 400, p["sub"], "middle"))
    out.append(f'<line x1="{x0}" y1="{y1}" x2="{x1}" y2="{y1}" stroke="{p["sub"]}" stroke-opacity=".55" stroke-width="1.2"/>')
    return _svg(w, h, "".join(out), title)


def _donut(labels: list, values: list, w: int, h: int, top: int, p: dict) -> str:
    total = sum(values) or 1
    cx, cy, r, sw = round(w * .32), round((top + h * .9) / 2), round(min(w, h) * .21), round(min(w, h) * .075)
    start = -90.0
    colors = [p["a1"], p["a2"], p["sub"], "#8b5cf6", "#f97316", "#22d3ee", "#ef4444"]
    out = [f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{p["grid"]}" stroke-width="{sw}"/>']
    for i, v in enumerate(values):
        frac = v / total
        if frac <= 0:
            continue
        circ = 2 * math.pi * r
        dash = circ * frac
        out.append(f'<circle cx="{cx}" cy="{cy}" r="{r}" fill="none" stroke="{colors[i % len(colors)]}" '
                   f'stroke-width="{sw}" stroke-dasharray="{round(dash, 2)} {round(circ - dash, 2)}" '
                   f'stroke-dashoffset="{round(-circ * (start - (-90)) / 360 - circ * sum(values[:i]) / total, 2)}" '
                   f'stroke-linecap="butt" transform="rotate(-90 {cx} {cy})"/>')
    out.append(_texts(cx, cy + 4, [fmt_num(total)], max(22, round(w / 26)), 700, p["ink"], "middle"))
    out.append(_texts(cx, cy + max(22, round(w / 26)) + 14, ["total"], max(11, round(w / 90)), 400, p["sub"], "middle"))
    lx = round(w * .58)
    for i, (lab, v) in enumerate(zip(labels, values)):
        yy = top + 12 + i * max(26, round(h * .055))
        out.append(f'<rect x="{lx}" y="{yy - 11}" width="12" height="12" rx="3" fill="{colors[i % len(colors)]}"/>')
        out.append(_texts(lx + 22, yy, [f"{lab}"], max(12, round(w / 80)), 500, p["ink"]))
        out.append(_texts(w - round(w * .055), yy, [fmt_num(v)], max(12, round(w / 80)), 600, p["sub"], "end"))
    return "".join(out)


# --------------------------------------------------------------------------------------------- diagram
def render_diagram(steps: list, title: str, subtitle: str, w: int, h: int, p: dict) -> str:
    steps = [str(s).strip() for s in steps if str(s).strip()][:8] or ["Step"]
    title_lines = wrap(title, 38, 2)
    out = [f'<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
           f'<stop offset="0" stop-color="{p["bg"]}"/><stop offset="1" stop-color="{p["bg2"]}"/></linearGradient>'
           f'<marker id="ar" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto">'
           f'<path d="M0 0L10 5L0 10z" fill="{p["a1"]}"/></marker></defs>'
           f'<rect width="{w}" height="{h}" fill="url(#bg)"/>']
    out.append(_texts(round(w * .06), round(h * .11), title_lines or ["Diagram"], max(24, round(w / 28)), 700, p["ink"]))
    if subtitle:
        out.append(_texts(round(w * .06), round(h * .11) + len(title_lines or [1]) * round(max(24, round(w / 28)) * 1.22),
                          wrap(subtitle, 60, 1), max(13, round(w / 66)), 400, p["sub"]))
    n = len(steps)
    top = round(h * .26)
    if n <= 4:  # one row of boxes, arrows between
        gap = round(w * .045)
        bw = (w - 2 * round(w * .06) - gap * (n - 1)) / n
        bh = round(h * .26)
        for i, s in enumerate(steps):
            x = round(w * .06) + i * (bw + gap)
            y = top + round((h * .64 - bh) / 2)
            out.append(f'<rect x="{x}" y="{y}" width="{round(bw)}" height="{bh}" rx="16" fill="{p["card"]}" '
                       f'stroke="{p["grid"]}" stroke-width="1.5"/>')
            out.append(f'<circle cx="{x + 28}" cy="{y + 28}" r="14" fill="{p["a1"]}"/>')
            out.append(_texts(x + 28, y + 33, [str(i + 1)], 14, 700, p["bg"], "middle"))
            out.append(_texts(x + 18, y + round(bh * .62), wrap(s, max(10, int(bw / 9.2)), 3), max(13, round(w / 80)), 500, p["ink"]))
            if i < n - 1:
                x1 = x + bw + 4; x2 = x + bw + gap - 4; cy2 = y + bh // 2
                out.append(f'<line x1="{round(x1)}" y1="{cy2}" x2="{round(x2)}" y2="{cy2}" stroke="{p["a1"]}" '
                           f'stroke-width="2" marker-end="url(#ar)"/>')
    else:  # vertical flow
        row = min(round(h * .52 / n), round(h * .12))
        for i, s in enumerate(steps):
            y = top + i * row
            out.append(f'<rect x="{round(w * .09)}" y="{y}" width="{round(w * .82)}" height="{round(row * .78)}" rx="12" '
                       f'fill="{p["card"]}" stroke="{p["grid"]}" stroke-width="1.3"/>')
            out.append(f'<circle cx="{round(w * .09) + 26}" cy="{y + round(row * .39)}" r="12" fill="{p["a1"]}"/>')
            out.append(_texts(round(w * .09) + 26, y + round(row * .39) + 4, [str(i + 1)], 12, 700, p["bg"], "middle"))
            out.append(_texts(round(w * .09) + 50, y + round(row * .39) + 5, wrap(s, 70, 1), max(13, round(w / 80)), 500, p["ink"]))
            if i < n - 1:
                xa = round(w * .09) + 26
                out.append(f'<line x1="{xa}" y1="{y + round(row * .8)}" x2="{xa}" y2="{y + row - 2}" stroke="{p["a1"]}" '
                           f'stroke-width="2" marker-end="url(#ar)"/>')
    return _svg(w, h, "".join(out), title)


# --------------------------------------------------------------------------------------------- poster
def render_poster(prompt: str, title: str, subtitle: str, w: int, h: int, p: dict, seed: int) -> str:
    big = 60 + round(h / 30)
    lines = wrap(title, 16, 3)
    body = [f'<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="{p["bg"]}"/><stop offset="1" stop-color="{p["bg2"]}"/></linearGradient>'
            f'<linearGradient id="or" x1="0" y1="0" x2="1" y2="1">'
            f'<stop offset="0" stop-color="{p["a2"]}" stop-opacity=".9"/>'
            f'<stop offset="1" stop-color="{p["a1"]}" stop-opacity=".25"/></linearGradient></defs>'
            f'<rect width="{w}" height="{h}" fill="url(#bg)"/>']
    # composition derived from the prompt: rings, a bar stack, and a diagonal light band
    r0 = round(min(w, h) * (.30 + (seed % 7) * .012))
    cx = round(w * (.68 if seed % 2 else .72)); cy = round(h * (.36 + (seed >> 3) % 5 * .03))
    body.append(f'<circle cx="{cx}" cy="{cy}" r="{r0}" fill="none" stroke="url(#or)" stroke-width="{round(r0 * .22)}"/>')
    body.append(f'<circle cx="{cx}" cy="{cy}" r="{round(r0 * .62)}" fill="{p["a1"]}" fill-opacity=".14"/>')
    body.append(f'<circle cx="{cx + round(r0 * .18)}" cy="{cy - round(r0 * .2)}" r="{round(r0 * .12)}" fill="{p["a2"]}" fill-opacity=".85"/>')
    for i in range(4):
        bh = round(h * (.06 + ((seed >> (i * 4)) % 9) * .022))
        bx = round(w * .06) + i * round(w * .035)
        body.append(f'<rect x="{bx}" y="{h - bh - round(h * .09)}" width="{round(w * .018)}" height="{bh}" rx="6" '
                    f'fill="{p["a1"]}" fill-opacity="{.25 + i * .18:.2f}"/>')
    body.append(f'<path d="M0 {round(h * .78)} L{w} {round(h * .58)} L{w} {round(h * .62)} L0 {round(h * .82)} Z" '
                f'fill="{p["a2"]}" fill-opacity=".10"/>')
    body.append(_texts(round(w * .06), round(h * .47), lines or [prompt[:30]], max(30, min(big, round(w / max(6, len(lines[0]) if lines else 8) * 1.5))), 700, p["ink"]))
    sub = subtitle or prompt
    sy = round(h * .47) + len(lines or [1]) * round(max(30, round(w / 30)) * 1.18) + round(h * .02)
    body.append(_texts(round(w * .06), sy, wrap(sub, 52, 2), max(14, round(w / 58)), 400, p["sub"]))
    body.append(f'<line x1="{round(w * .06)}" y1="{round(h * .9)}" x2="{round(w * .06) + 44}" y2="{round(h * .9)}" '
                f'stroke="{p["a1"]}" stroke-width="4" stroke-linecap="round"/>')
    return _svg(w, h, "".join(body), title or prompt)


# --------------------------------------------------------------------------------------------- entry points
def render_image(args: dict) -> dict:
    """Pick a layout and return {content(bytes), mime, ext, width, height, kind, title, caption}."""
    prompt = str(args.get("prompt") or args.get("text") or "An illustration").strip()[:400]
    title = str(args.get("title") or prompt.split(".")[0][:60] or "Untitled").strip()
    subtitle = str(args.get("subtitle") or "").strip()
    data = args.get("data") if isinstance(args.get("data"), dict) else None
    steps = args.get("steps") if isinstance(args.get("steps"), list) else None
    kind = str(args.get("kind") or "auto").lower()
    if kind not in ("auto", "chart", "diagram", "poster"):
        kind = "auto"
    if kind == "auto":
        kind = "chart" if data else ("diagram" if steps else "poster")
    seed = _seed(prompt, title, kind)
    p = palette(seed)
    if kind == "chart":
        vals = data.get("values") if data else []
        vals = [float(v) for v in (vals or []) if isinstance(v, (int, float)) or str(v).replace(".", "", 1).lstrip("-").isdigit()]
        vals = vals[:14] or [1]
        labels = [str(x) for x in (data.get("labels") or [])] if data else []
        w = clamp(args.get("width"), 320, 2400, 1200)
        h = clamp(args.get("height"), 240, 2400, 675)
        chart = str((data or {}).get("chart") or args.get("chart") or "bar").lower()
        chart = chart if chart in ("bar", "line", "donut") else "bar"
        svg = render_chart(labels, vals, title, subtitle, w, h, chart, p)
    elif kind == "diagram":
        st = steps or [s for s in re.split(r"\s*(?:->|→|,|\n)\s*", prompt) if s.strip()]
        w = clamp(args.get("width"), 320, 2400, 1200)
        h = clamp(args.get("height"), 240, 2400, 700)
        svg = render_diagram(st, title, subtitle, w, h, p)
    else:
        w = clamp(args.get("width"), 256, 2400, 1024)
        h = clamp(args.get("height"), 256, 2400, 1024)
        svg = render_poster(prompt, title, subtitle, w, h, p, seed)
    return {"content": svg.encode("utf-8"), "mime": "image/svg+xml", "ext": "svg", "width": w, "height": h,
            "kind": kind, "title": title, "caption": subtitle or prompt[:120]}


# --------------------------------------------------------------------------------------------- decks / docs
_MD_LINK = re.compile(r"\[([^\]]+)\]\((https?://[^)\s]+)\)")
_MD_BOLD = re.compile(r"\*\*([^*]+)\*\*")
_MD_CODE = re.compile(r"`([^`]+)`")


def inline_md(text: str) -> str:
    s = esc(text)
    s = _MD_LINK.sub(lambda m: f'<a href="{esc(m.group(2))}" rel="noopener">{m.group(1)}</a>', s)
    s = _MD_BOLD.sub(r"<strong>\1</strong>", s)
    s = _MD_CODE.sub(r"<code>\1</code>", s)
    s = re.sub(r"(?<!\*)\*([^*]+)\*(?!\*)", r"<em>\1</em>", s)
    return s


def _clean_title(t: object, fallback: str = "Slides") -> str:
    s = re.sub(r"^\s*#+\s*", "", str(t or "")).strip()
    return s[:120] or fallback


def slides_from_markdown(md: str) -> list[dict]:
    """`## ` headings or `---` rules start a new slide; `- ` / `1. ` lines become bullets."""
    chunks, cur = [], {"title": "", "bullets": []}
    for raw in str(md or "").splitlines():
        line = raw.rstrip()
        if re.match(r"^\s*---+\s*$", line) or re.match(r"^\s*##\s+\S", line):
            if cur["title"] or cur["bullets"]:
                chunks.append(cur)
            cur = {"title": _clean_title(re.sub(r"^\s*---+\s*", "", line), ""), "bullets": []}
            continue
        if not line.strip():
            continue
        m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if m:
            cur["bullets"].append(m.group(1).strip())
        elif re.match(r"^\s*#\s+\S", line) and not cur["title"] and not cur["bullets"]:
            cur["title"] = _clean_title(line, "")
        else:
            cur["bullets"].append(re.sub(r"^\s*#+\s*", "", line).strip())
    if cur["title"] or cur["bullets"]:
        chunks.append(cur)
    if chunks and not chunks[0]["title"] and chunks[0]["bullets"]:
        chunks[0]["title"] = chunks[0]["bullets"].pop(0)  # a leading H1 line becomes the cover title
    return chunks


def normalize_slides(args: dict) -> list[dict]:
    raw = args.get("slides")
    out: list[dict] = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                b = item.get("bullets") or item.get("points") or item.get("body") or []
                if isinstance(b, str):
                    b = [x.strip(" -") for x in b.splitlines() if x.strip()]
                out.append({"title": _clean_title(item.get("title"), "Slide"),
                            "bullets": [str(x) for x in (b if isinstance(b, list) else [b])][:8]})
            elif isinstance(item, str) and item.strip():
                lines = [x.strip(" -") for x in item.splitlines() if x.strip()]
                out.append({"title": _clean_title(lines[0] if lines else item, "Slide"), "bullets": lines[1:][:8]})
    if not out:
        out = slides_from_markdown(str(args.get("content") or args.get("markdown") or ""))
    if not out:
        out = [{"title": _clean_title(args.get("title") or args.get("prompt"), "Slides"),
                "bullets": ["Add content with the content or slides argument."]}]
    return out[:40]


DECK_CSS = """
:root{--ink:#16181c;--sub:#6a6f78;--line:#e6e7e4;--bg:#fbfbf9;--accent:#1f6feb;--accent2:#12a594}
*{box-sizing:border-box}
html,body{margin:0;height:100%;background:var(--bg);color:var(--ink);
  font-family:Inter,'Helvetica Neue',Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
.deck{height:100%;position:relative}
.slide{position:absolute;inset:0;display:none;padding:7vh 8vw;background:var(--bg)}
.slide.is-active{display:flex;flex-direction:column;justify-content:center;animation:fade .25s ease}
@keyframes fade{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
.slide.cover{background:linear-gradient(135deg,#0b1220,#1b2b4d);color:#f5f8ff}
.slide.cover .kicker{color:#9fb6e8}
.slide h1{font-size:clamp(30px,5.4vw,68px);line-height:1.08;letter-spacing:-.02em;margin:0 0 .35em;max-width:20ch}
.slide h2{font-size:clamp(22px,3.2vw,44px);line-height:1.15;letter-spacing:-.015em;margin:0 0 .5em;max-width:24ch}
.kicker{font-size:clamp(11px,1.15vw,15px);letter-spacing:.16em;text-transform:uppercase;color:var(--sub);margin:0 0 1.1em}
.slide ul{margin:0;padding:0;list-style:none;display:grid;gap:.55em;max-width:64ch}
.slide li{position:relative;padding-left:1.5em;font-size:clamp(14px,1.55vw,22px);line-height:1.45;color:var(--ink)}
.slide li:before{content:'';position:absolute;left:0;top:.55em;width:.55em;height:.55em;border-radius:2px;background:var(--accent)}
.slide.cover li{color:#dbe6ff}
.slide.cover li:before{background:var(--accent2)}
.slide p{font-size:clamp(14px,1.5vw,21px);line-height:1.55;max-width:62ch;margin:0 0 .7em;color:#2a2d33}
.slide code{background:#f0f1ee;border-radius:4px;padding:.06em .3em;font-size:.92em}
.slide a{color:var(--accent)}
.snum{position:absolute;right:4vw;bottom:3.2vh;font-size:12px;letter-spacing:.08em;color:var(--sub);font-variant-numeric:tabular-nums}
.slide.cover .snum{color:#9fb6e8}
.bar{position:fixed;left:0;right:0;bottom:0;height:3px;background:var(--line)}
.bar i{display:block;height:100%;width:0;background:var(--accent);transition:width .2s ease}
.hint{position:fixed;right:14px;top:12px;font-size:11px;color:var(--sub);opacity:.75}
@media print{
  html,body{height:auto;background:#fff}
  .slide{position:relative;display:flex!important;height:100vh;page-break-after:always;animation:none}
  .bar,.hint{display:none}
}
"""

DECK_JS = """
(function(){var s=[].slice.call(document.querySelectorAll('.slide')),i=0,n=s.length,
 bar=document.querySelector('.bar i');
 function show(k){i=Math.max(0,Math.min(n-1,k));s.forEach(function(x,j){x.classList.toggle('is-active',j===i)});
  if(bar)bar.style.width=(n>1?((i+1)/n*100):100)+'%';}
 function step(d){show(i+d)}
 document.addEventListener('keydown',function(e){
  if(['ArrowRight','ArrowDown',' ','PageDown','Enter'].indexOf(e.key)>=0){e.preventDefault();step(1)}
  else if(['ArrowLeft','ArrowUp','PageUp','Backspace'].indexOf(e.key)>=0){e.preventDefault();step(-1)}
  else if(e.key==='Home'){show(0)} else if(e.key==='End'){show(n-1)}});
 document.addEventListener('click',function(e){if(e.target.closest('a'))return;
  step(e.clientX < window.innerWidth*0.28 ? -1 : 1)});
 show(0)})();
"""

DOC_CSS = """
:root{--ink:#1a1a1a;--sub:#6b6b66;--line:#e5e5e0}
*{box-sizing:border-box}
body{margin:0;background:#f5f5f2;color:var(--ink);
  font-family:Inter,'Helvetica Neue',Helvetica,Arial,sans-serif;-webkit-font-smoothing:antialiased}
.page{max-width:820px;margin:0 auto;background:#fff;padding:64px 72px 80px;min-height:100vh;
  box-shadow:0 1px 2px rgba(0,0,0,.06)}
h1{font-family:'Iowan Old Style',Georgia,'Times New Roman',serif;font-size:40px;line-height:1.15;letter-spacing:-.01em;margin:0 0 28px}
h2{font-size:22px;line-height:1.3;margin:34px 0 10px}
h3{font-size:17px;margin:24px 0 8px}
p,li{font-size:16px;line-height:1.65;color:#2a2a2a}
p{margin:0 0 14px}
ul,ol{padding-left:22px;margin:0 0 14px}
li{margin:4px 0}
a{color:#1f6feb}
code{background:#f2f2ef;border-radius:4px;padding:2px 5px;font-size:14px}
pre{background:#f7f7f4;border:1px solid var(--line);border-radius:10px;padding:14px 16px;overflow:auto}
pre code{background:none;padding:0}
hr{border:0;border-top:1px solid var(--line);margin:28px 0}
table{border-collapse:collapse;width:100%;font-size:15px;margin:14px 0}
th,td{border-bottom:1px solid var(--line);padding:8px 10px;text-align:left}
th{background:#fafaf7;font-weight:600}
@media print{body{background:#fff}.page{box-shadow:none;padding:0;max-width:none}}
"""


def md_to_html(md: str) -> str:
    """A small, safe markdown subset (headings, lists, paragraphs, code fences, tables, rules)."""
    out, in_code, list_open, tbl = [], False, None, []

    def close_list():
        nonlocal list_open
        if list_open:
            out.append(f"</{list_open}>"); list_open = None

    def flush_table():
        nonlocal tbl
        if not tbl:
            return
        head, *rows = tbl
        html_rows = "".join("<tr>" + "".join(f"<td>{inline_md(c)}</td>" for c in r) + "</tr>" for r in rows)
        out.append("<table><thead><tr>" + "".join(f"<th>{inline_md(c)}</th>" for c in head) + "</tr></thead><tbody>"
                   + html_rows + "</tbody></table>")
        tbl = []

    for raw in str(md or "").splitlines():
        line = raw.rstrip()
        if line.strip().startswith("```"):
            if not in_code:
                close_list(); flush_table()
                out.append("<pre><code>"); in_code = True
            else:
                out.append("</code></pre>"); in_code = False
            continue
        if in_code:
            out.append(esc(line))
            continue
        if re.match(r"^\s*\|.*\|\s*$", line):
            close_list()
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                continue
            tbl.append(cells); continue
        flush_table()
        m = re.match(r"^(#{1,4})\s+(.*)$", line)
        if m:
            close_list(); lvl = len(m.group(1))
            out.append(f"<h{lvl}>{inline_md(m.group(2))}</h{lvl}>"); continue
        if re.match(r"^\s*---+\s*$", line):
            close_list(); out.append("<hr>"); continue
        m = re.match(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$", line)
        if m:
            want = "ul" if not re.match(r"^\s*\d", line) else "ol"
            if list_open != want:
                close_list(); out.append(f"<{want}>"); list_open = want
            out.append(f"<li>{inline_md(m.group(1))}</li>"); continue
        if not line.strip():
            close_list(); continue
        close_list()
        out.append(f"<p>{inline_md(line)}</p>")
    close_list(); flush_table()
    if in_code:
        out.append("</code></pre>")
    return "\n".join(out)


def render_deck(args: dict) -> dict:
    """Return {content(bytes), mime, ext, kind, title, slides, preview} for a slides deck or a document."""
    kind = str(args.get("kind") or "slides").lower()
    kind = "doc" if kind in ("doc", "document", "report") else "slides"
    title = _clean_title(args.get("title") or args.get("prompt"), "Document" if kind == "doc" else "Slides")
    if kind == "doc":
        body_md = str(args.get("content") or args.get("markdown") or "")
        if not body_md and isinstance(args.get("slides"), list):
            body_md = "\n\n".join(f"## {s.get('title', '')}\n" + "\n".join(f"- {b}" for b in s.get("bullets", []))
                                  for s in args["slides"] if isinstance(s, dict))
        article = md_to_html(body_md or f"# {title}\n")
        page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
                f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title>'
                f'<style>{DOC_CSS}</style></head><body><article class="page">{article}</article></body></html>')
        return {"content": page.encode("utf-8"), "mime": "text/html; charset=utf-8", "ext": "html", "kind": "doc",
                "title": title, "slides": 0,
                "preview": {"title": title, "bullets": [re.sub(r"<[^>]+>", "", x)[:110] for x in article.split("</p>")[:3] if x.strip()][:2]}}
    slides = normalize_slides(args)
    sections = []
    for i, s in enumerate(slides):
        bullets = "".join(f"<li>{inline_md(b)}</li>" for b in s["bullets"] if str(b).strip())
        head = f"<h1>{inline_md(s['title'])}</h1>" if i == 0 else f"<h2>{inline_md(s['title'])}</h2>"
        kicker = f'<p class="kicker">{esc(title)}</p>' if i == 0 else ""
        sections.append(f'<section class="slide{" cover" if i == 0 else ""}">{kicker}{head}'
                        f'{"<ul>" + bullets + "</ul>" if bullets else ""}'
                        f'<span class="snum">{i + 1} / {len(slides)}</span></section>')
    page = (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width,initial-scale=1"><title>{esc(title)}</title>'
            f'<style>{DECK_CSS}</style></head><body><main class="deck">{"".join(sections)}</main>'
            f'<div class="bar"><i></i></div><div class="hint">\u2190 \u2192</div>'
            f'<script>{DECK_JS}</script></body></html>')
    return {"content": page.encode("utf-8"), "mime": "text/html; charset=utf-8", "ext": "html","kind": "slides",
            "title": title, "slides": len(slides),
            "preview": {"title": slides[0]["title"], "bullets": [str(b)[:110] for b in slides[0]["bullets"][:3]]}}


def slug(s: str, fallback: str = "file") -> str:
    out = re.sub(r"[^A-Za-z0-9\uac00-\ud7a3._-]+", "-", str(s or "")).strip("-._").lower()
    return (out[:48] or fallback)
