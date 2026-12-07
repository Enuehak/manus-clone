"""List every element on a page that declares a transition or animation (computed style), grouped.

usage: python qa/tools/motion_inventory.py URL OUT.json [--wait MS] [--click SELECTOR]...
"""
import asyncio, json, sys
from playwright.async_api import async_playwright

JS = """() => {
  const out = {};
  for (const el of document.querySelectorAll('*')) {
    const cs = getComputedStyle(el);
    const tr = cs.transitionDuration.split(',').some(d => parseFloat(d) > 0);
    const an = cs.animationName && cs.animationName !== 'none';
    if (!tr && !an) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    const key = [tr ? `T ${cs.transitionProperty} | ${cs.transitionDuration} | ${cs.transitionTimingFunction} | ${cs.transitionDelay}` : '',
                 an ? `A ${cs.animationName} | ${cs.animationDuration} | ${cs.animationTimingFunction} | ${cs.animationIterationCount}` : ''].filter(Boolean).join(' ;; ');
    const cls = (typeof el.className === 'string' ? el.className : (el.className.baseVal || '')).trim().split(/\\s+/).slice(0, 8).join('.');
    const o = out[key] || (out[key] = {n: 0, examples: []});
    o.n++;
    if (o.examples.length < 4) o.examples.push(`${el.tagName.toLowerCase()}.${cls} ${Math.round(r.width)}x${Math.round(r.height)}@${Math.round(r.x)},${Math.round(r.y)} "${(el.innerText || '').slice(0, 30).replace(/\\n/g, ' ')}"`);
  }
  return out;
}"""


async def main():
    url, out = sys.argv[1], sys.argv[2]
    arg = lambda f: [sys.argv[i + 1] for i, a in enumerate(sys.argv) if a == f]  # noqa: E731
    wait = int((arg("--wait") or ["9000"])[0])
    async with async_playwright() as p:
        b = await p.chromium.launch()
        pg = await b.new_page(viewport={"width": 1440, "height": 900})
        await pg.goto(url, wait_until="domcontentloaded", timeout=90000)
        await pg.wait_for_timeout(wait)
        res = {"url": url, "states": {"loaded": await pg.evaluate(JS)}}
        for sel in arg("--click"):
            try:
                await pg.locator(sel).first.click(timeout=5000)
                await pg.wait_for_timeout(1200)
                res["states"]["after " + sel] = await pg.evaluate(JS)
            except Exception as e:  # noqa: BLE001
                res["states"]["after " + sel] = {"error": str(e)[:200]}
        json.dump(res, open(out, "w"), ensure_ascii=False, indent=1)
        await pg.screenshot(path=out.replace(".json", ".png"))
        await b.close()

asyncio.run(main())
