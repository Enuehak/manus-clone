"""Capture the clone at a viewport and dump element boxes + computed styles (F12-level)."""
import json, sys, os
from playwright.sync_api import sync_playwright

SEL = {
  'rail': '[data-test=rail]',
  'logo': '.rail .logo',
  'first_icon': '.rail .ri[data-k=new]',
  'video_icon': '.rail .ri[data-k=video]',
  'projects_icon': '.rail .ri[data-k=projects]',
  'tasks_icon': '.rail .ri[data-k=tasks]',
  'divider': '.rail hr',
  'cast': '.rail .bot .ri[aria-label="Use anywhere"]',
  'bell': '.rail .bot .bell',
  'avatar': '.rail .avatar',
  'topbar': '.topbar',
  'model': '.model',
  'status': '.pill',
  'h1': 'h1',
  'cards': '.cards',
  'card0': '.card:nth-child(1)',
  'card1': '.card:nth-child(2)',
  'card2': '.card:nth-child(3)',
  'card3': '.card:nth-child(4)',
  'card4': '.card:nth-child(5)',
  'composer': '.composer',
  'chead': '.c-head',
  'ccard': '.c-card',
  'textarea': '.c-card textarea',
  'plus': '.plus',
  'conn': '.conn',
  'voice': '.c-right .ib:nth-child(1)',
  'mic': '.c-right .ib:nth-child(2)',
  'send': '.send',
  'cloud': '.c-head .hi:nth-child(1)',
  'project': '.c-head .hi:nth-child(2)',
}

JS = """(sels) => {
  const out = {};
  for (const [k, s] of Object.entries(sels)) {
    const e = document.querySelector(s);
    if (!e) { out[k] = null; continue; }
    const r = e.getBoundingClientRect();
    const cs = getComputedStyle(e);
    out[k] = { box: [r.x, r.y, r.width, r.height],
      display: cs.display, position: cs.position, w: cs.width, h: cs.height,
      pt: cs.paddingTop, pr: cs.paddingRight, pb: cs.paddingBottom, pl: cs.paddingLeft,
      mt: cs.marginTop, mb: cs.marginBottom, gap: cs.gap,
      bt: cs.borderTopWidth, br: cs.borderRightWidth, bb: cs.borderBottomWidth, bl: cs.borderLeftWidth,
      btc: cs.borderTopColor, brc: cs.borderRightColor,
      radius: cs.borderRadius, shadow: cs.boxShadow, bg: cs.backgroundColor,
      font: cs.fontFamily, fs: cs.fontSize, fw: cs.fontWeight, lh: cs.lineHeight,
      ls: cs.letterSpacing, color: cs.color, textAlign: cs.textAlign };
  }
  // text ink boxes: h1 and card labels via Range
  const inkOf = (sel) => { const e = document.querySelector(sel); if (!e) return null;
    const r = document.createRange(); r.selectNodeContents(e); const b = r.getBoundingClientRect();
    return [b.x, b.y, b.width, b.height]; };
  out._ink = { h1: inkOf('h1'), lbl0: inkOf('.card:nth-child(1) .lbl'), model: inkOf('.model span'),
               status: inkOf('.pill') };
  out._doc = { scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth,
               scrollH: document.documentElement.scrollHeight, innerW: innerWidth, innerH: innerHeight };
  return out;
}"""

def main():
    url, w, h, outbase = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), sys.argv[4]
    dsf = float(sys.argv[5]) if len(sys.argv) > 5 else 1
    mobile = w <= 500
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={'width': w, 'height': h}, device_scale_factor=dsf, locale='en-US',
                            color_scheme='light',
                            user_agent=None if not mobile else 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1',
                            is_mobile=mobile, has_touch=mobile)
        pg = ctx.new_page()
        pg.goto(url, wait_until='networkidle')
        pg.add_style_tag(content='*,*::before,*::after{caret-color:transparent!important;animation:none!important;transition:none!important}')
        try:
            pg.evaluate("document.fonts.ready.then(()=>1)")
        except Exception:
            pass
        pg.wait_for_timeout(400)
        data = pg.evaluate(JS, SEL)
        pg.screenshot(path=outbase + '.png')
        json.dump(data, open(outbase + '.json', 'w'), indent=1)
        b.close()
    print('shot', outbase + '.png')

main()
