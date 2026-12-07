#!/usr/bin/env python3
"""Probe the live public share page layout (chat internals, panel open/closed, top/bottom).

Writes JSON dumps to /workspace/tmp/live-probe/. Usage:
  PLAYWRIGHT_BROWSERS_PATH=/workspace/.cache/ms-playwright \
  LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu \
  python3 qa/tools/probe_share.py [tag]
No proxy needed from this sandbox (direct HTTPS to manus.im works).
"""
import json, os, sys, time
from playwright.sync_api import sync_playwright

OUT = '/workspace/tmp/live-probe'
os.makedirs(OUT, exist_ok=True)
SHARE = 'https://manus.im/share/lR2i9COtWc3esId2bPF0B0'
TAG = sys.argv[1] if len(sys.argv) > 1 else 'a'

DUMP = r"""
() => {
  const R = r => [Math.round(r.x*10)/10, Math.round(r.y*10)/10, Math.round(r.width*10)/10, Math.round(r.height*10)/10];
  const out = [];
  const H = innerHeight, W = innerWidth;
  const seen = new Set();
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4 || r.bottom < 0 || r.top > H) continue;
    const cs = getComputedStyle(el);
    if (cs.visibility === 'hidden' || cs.display === 'none' || +cs.opacity === 0) continue;
    const own = [...el.childNodes].filter(n => n.nodeType === 3).map(n => n.nodeValue.trim()).join(' ').trim();
    if (own.length > 90) { /* keep only short own text */ }
    const ov = cs.overflowY;
    const tag = el.tagName.toLowerCase();
    const cls = (el.className && typeof el.className === 'string') ? el.className.slice(0, 70) : '';
    const interesting = own.length > 0 && own.length < 90
      || /auto|scroll/.test(ov)
      || /monaco|img|button|textarea/.test(tag + ' ' + cls);
    if (!interesting) continue;
    out.push({
      t: tag, c: cls, box: R(r), text: own.slice(0, 90),
      fs: cs.fontSize, lh: cs.lineHeight, fw: cs.fontWeight, col: cs.color, bg: cs.backgroundColor,
      rad: cs.borderRadius, pad: cs.padding, bord: cs.borderTopWidth + ' ' + cs.borderTopColor,
      ov: ov + '/' + cs.overflowX, pos: cs.position, disp: cs.display,
      z: el === document.scrollingElement ? 1 : 0,
      sw: el.scrollWidth, sh: el.scrollHeight, st: el.scrollTop, ch: el.clientHeight,
    });
  }
  // scroll containers summary
  const sc = [...document.querySelectorAll('body *')].filter(e => {
    const s = getComputedStyle(e); return /auto|scroll/.test(s.overflowY) && e.scrollHeight > e.clientHeight + 4 && e.clientHeight > 100;
  }).map(e => ({ t: e.tagName, c: String(e.className).slice(0, 60), box: R(e.getBoundingClientRect()), st: e.scrollTop, sh: e.scrollHeight, ch: e.clientHeight }));
  return { w: W, h: H, scrollY: scrollY, docH: document.documentElement.scrollHeight, els: out, scrollers: sc };
}
"""

def dump(p, name):
    d = p.evaluate(DUMP)
    json.dump(d, open(f'{OUT}/{TAG}-{name}.json', 'w'), ensure_ascii=False, indent=1)
    return d

def show(d, name, ymin=52, xmax=760):
    print(f'--- {name}: scrollY={d["scrollY"]} docH={d["docH"]} scrollers={d["scrollers"]}')
    for e in d['els']:
        if e['box'][1] < ymin: continue
        if e['text']:
            print(f"{e['t']:7s} {str(e['box']):28s} {e['fs']:>7s}/{e['lh']:>7s} {e['fw']:>3s} {e['col']:<20s} bg{e['bg']:<22s} r{e['rad']:<14s} | {e['text'][:70]}")
        elif e['ov'] != 'visible/visible' or e['t'] in ('img',):
            print(f"{e['t']:7s} {str(e['box']):28s} ov={e['ov']} sh={e['sh']} ch={e['ch']} c={e['c'][:40]}")

with sync_playwright() as pw:
    b = pw.chromium.launch(args=['--disable-gpu', '--no-sandbox', '--font-render-hinting=none'])
    ctx = b.new_context(viewport={'width': 1440, 'height': 900}, device_scale_factor=1, locale='en-US',
                        timezone_id='America/Los_Angeles', color_scheme='light')
    p = ctx.new_page()
    p.goto(SHARE, wait_until='domcontentloaded', timeout=60000)
    # readiness: images loaded + Step n/n
    for _ in range(50):
        ok = p.evaluate("()=>[...document.images].every(i=>i.complete) && /Step\\s*\\d/.test(document.body.innerText)")
        if ok: break
        time.sleep(0.5)
    time.sleep(2)
    p.add_style_tag(content='*{caret-color:transparent!important} #credential_picker_container,#credential_picker_iframe,iframe[src*="accounts.google.com"]{display:none!important}')
    # scroll the chat (not the window) to the top
    p.evaluate("""()=>{const s=[...document.querySelectorAll('body *')].filter(e=>{const c=getComputedStyle(e);return /auto|scroll/.test(c.overflowY)&&e.scrollHeight>e.clientHeight+4&&e.clientHeight>100});s.forEach(e=>e.scrollTop=0);scrollTo(0,0)}""")
    time.sleep(0.6)
    d = dump(p, 'top'); show(d, 'top')
    p.screenshot(path=f'{OUT}/{TAG}-top.png')

    # bottom
    p.evaluate("""()=>{const s=[...document.querySelectorAll('body *')].filter(e=>{const c=getComputedStyle(e);return /auto|scroll/.test(c.overflowY)&&e.scrollHeight>e.clientHeight+4&&e.clientHeight>100});s.forEach(e=>e.scrollTop=e.scrollHeight)}""")
    time.sleep(0.8)
    d = dump(p, 'bottom'); show(d, 'bottom')
    p.screenshot(path=f'{OUT}/{TAG}-bottom.png')

    # open panel via the step-bar thumbnail
    pt = p.evaluate("""()=>{const els=[...document.querySelectorAll('body *')].filter(e=>/Step\\s*\\d+\\s*\\/\\s*\\d+/.test(e.textContent||'')&&(e.textContent||'').length<200);els.sort((a,b)=>a.textContent.length-b.textContent.length);const el=els[0];let bar=el;for(let i=0;i<8&&bar;i++){const r=bar.getBoundingClientRect();if(r.width>Math.min(300,innerWidth*0.7))break;bar=bar.parentElement}const r=bar.getBoundingClientRect();return [r.left+31,r.top+r.height/2]}""")
    p.mouse.click(pt[0], pt[1]); time.sleep(4)
    d = dump(p, 'panel'); show(d, 'panel', xmax=1440)
    p.screenshot(path=f'{OUT}/{TAG}-panel.png')
    # panel internals: click step bar to expand
    p.evaluate("""()=>{const els=[...document.querySelectorAll('button')].filter(e=>/Step\\s*\\d+\\s*\\/\\s*\\d+/.test(e.textContent||''));els[els.length-1]?.click()}""")
    time.sleep(1)
    d = dump(p, 'panel-expanded'); show(d, 'panel-expanded', xmax=1440)
    p.screenshot(path=f'{OUT}/{TAG}-panel-expanded.png')
    print('saved to', OUT)
    b.close()
