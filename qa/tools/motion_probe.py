"""Record what moves on a page: every CSS transition/animation that starts while we load, replay and click.

usage: python qa/tools/motion_probe.py URL OUT.json [--wait MS] [--click "css | text=... | X,Y"]...
A click also samples layout every frame for 1.5 s (`frames`), so script-driven motion shows up as
"first frame that moved .. last frame that moved" even when no CSS transition is declared.
Each record: element (tag.class, size), property/animation name, duration ms, delay ms, easing.
"""
import asyncio, json, sys
from playwright.async_api import async_playwright

HOOK = """
(() => {
  window.__motion = [];
  const desc = el => {
    if (!el || !el.getBoundingClientRect) return '';
    const r = el.getBoundingClientRect();
    const cls = (typeof el.className === 'string' ? el.className : '').split(/\\s+/).filter(Boolean).slice(0, 6).join('.');
    return `${el.tagName.toLowerCase()}${cls ? '.' + cls : ''} ${Math.round(r.width)}x${Math.round(r.height)}@${Math.round(r.x)},${Math.round(r.y)}`;
  };
  const rec = (kind, e) => {
    const cs = getComputedStyle(e.target);
    let easing = '', delay = '';
    try {
      const a = e.target.getAnimations().find(a => (a.transitionProperty || a.animationName) === (e.propertyName || e.animationName));
      if (a) { const t = a.effect.getTiming(); easing = t.easing; delay = t.delay; }
    } catch (_) {}
    window.__motion.push({kind, t: Math.round(performance.now()), el: desc(e.target), text: (e.target.innerText || '').slice(0, 40),
      name: e.propertyName || e.animationName, ms: Math.round((e.elapsedTime || 0) * 1000), easing, delay,
      css: kind === 'transition' ? cs.transition : cs.animation});
  };
  document.addEventListener('transitionend', e => rec('transition', e), true);
  document.addEventListener('animationend', e => rec('animation', e), true);
  document.addEventListener('animationiteration', e => rec('animation-iter', e), true);
})();
"""

RUNNING = """() => document.getAnimations().map(a => { const t = a.effect.getComputedTiming(); const el = a.effect.target;
  const r = el ? el.getBoundingClientRect() : {width:0,height:0};
  return {type: a.constructor.name, name: a.animationName || a.transitionProperty || '', ms: t.duration, delay: t.delay,
          easing: a.effect.getTiming().easing, iter: String(t.iterations),
          keys: a.constructor.name === 'Animation' ? a.effect.getKeyframes().map(k => { const o = {}; for (const p in k) if (!['offset','computedOffset','composite'].includes(p)) o[p] = k[p]; return o; }) : undefined,
          el: el ? el.tagName.toLowerCase() + '.' + String(el.className && el.className.baseVal !== undefined ? el.className.baseVal : el.className).split(/\\s+/).slice(0,5).join('.') : '',
          size: Math.round(r.width) + 'x' + Math.round(r.height)}; })"""


FRAMES = """() => { window.__frames = []; const t0 = performance.now();
  const pts = [[1150, 450], [720, 450], [400, 450], [720, 820], [1150, 120]];
  const snap = () => { const row = {t: Math.round(performance.now() - t0), sw: document.documentElement.scrollWidth, r: []};
    for (const [x, y] of pts) { const el = document.elementFromPoint(x, y); if (!el) { row.r.push(null); continue; }
      let big = el; while (big.parentElement && big.parentElement !== document.body && big.getBoundingClientRect().height < 300) big = big.parentElement;
      const r = big.getBoundingClientRect(), cs = getComputedStyle(big);
      row.r.push([Math.round(r.x * 10) / 10, Math.round(r.y * 10) / 10, Math.round(r.width * 10) / 10, Math.round(r.height * 10) / 10, +(+cs.opacity).toFixed(3)]); }
    window.__frames.push(row); if (performance.now() - t0 < 1500) requestAnimationFrame(snap); };
  requestAnimationFrame(snap); }"""


def moved(frames: list[dict]) -> dict:
    """From per-frame rects: when the layout first changed and when it last changed (ms after the click)."""
    ch = [b["t"] for a, b in zip(frames, frames[1:]) if a["r"] != b["r"] or a["sw"] != b["sw"]]
    return {"frames": len(frames), "first_change_ms": ch[0] if ch else None, "last_change_ms": ch[-1] if ch else None,
            "moving_ms": (ch[-1] - ch[0]) if ch else 0, "changed_frames": len(ch)}


async def main():
    url, out = sys.argv[1], sys.argv[2]
    clicks = [sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--click"]
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1440, "height": 900})
        await pg.add_init_script(HOOK)
        await pg.goto(url, wait_until="domcontentloaded", timeout=90000)
        samples = []
        wait = int(([sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == "--wait"] or ["12000"])[0])
        for i in range(wait // 500):
            await pg.wait_for_timeout(500)
            samples.append({"at": i * 500, "running": await pg.evaluate(RUNNING)})
        steps = []
        for sel in clicks:
            n0 = await pg.evaluate("window.__motion.length")
            try:
                await pg.evaluate(FRAMES)
                if sel[0].isdigit():
                    x, y = (float(v) for v in sel.split(","))
                    await pg.mouse.click(x, y)
                else:
                    await pg.locator(sel).first.click(timeout=5000)
                await pg.wait_for_timeout(60)
                during = await pg.evaluate(RUNNING)
                await pg.wait_for_timeout(1700)
                frames = await pg.evaluate("window.__frames")
                await pg.screenshot(path=out.replace(".json", f"-{len(steps)}.png"))
                steps.append({"click": sel, "during": during, "ended": (await pg.evaluate("window.__motion"))[n0:],
                              "moved": moved(frames), "frames": frames})
            except Exception as e:  # noqa: BLE001
                steps.append({"click": sel, "error": str(e)[:200]})
        json.dump({"url": url, "events": await pg.evaluate("window.__motion"), "samples": samples, "clicks": steps},
                  open(out, "w"), ensure_ascii=False, indent=1)
        await pg.screenshot(path=out.replace(".json", ".png"))
        await b.close()

asyncio.run(main())
