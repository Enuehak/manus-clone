#!/usr/bin/env python3
"""Second probe: chat message block geometry (live share, panel closed/open) and bubbles."""
import json, os, time, sys
from playwright.sync_api import sync_playwright
OUT = '/workspace/tmp/live-probe'
SHARE = 'https://manus.im/share/lR2i9COtWc3esId2bPF0B0'
DUMP = r"""
() => {
  const R = r => [Math.round(r.x*10)/10, Math.round(r.y*10)/10, Math.round(r.width*10)/10, Math.round(r.height*10)/10];
  const rows = [];
  const add = (el, tag) => {
    const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    rows.push({tag, t: el.tagName.toLowerCase(), c: String(el.className||'').slice(0,80), box: R(r),
      bg: cs.backgroundColor, rad: cs.borderRadius, pad: cs.padding, gap: cs.gap, disp: cs.display,
      border: cs.borderTopWidth+' '+cs.borderTopColor, ov: cs.overflowY, txt: (el.textContent||'').trim().slice(0,50)});
  };
  // column blocks: elements ~752 wide (closed) or ~568 wide at x=344/24 (open)
  for (const el of document.querySelectorAll('body *')) {
    const r = el.getBoundingClientRect();
    if (r.height < 8) continue;
    const w = Math.round(r.width), x = Math.round(r.left);
    if (((w === 752 && (x === 344 || x === 24)) || (w === 568 || w === 566 || w === 570 || w === 677 || w === 648 || w === 594 || w === 595)) ) add(el, 'col');
  }
  // bubbles: any element with asymmetric radius or white bg in the chat column
  for (const el of document.querySelectorAll('body *')) {
    const cs = getComputedStyle(el), r = el.getBoundingClientRect();
    if (r.height < 24 || r.width < 60 || r.height > 400) continue;
    if (cs.borderRadius !== '0px' && (cs.backgroundColor !== 'rgba(0, 0, 0, 0)' )) add(el, 'bubble');
  }
  // message list: direct children of the container that holds the date div
  const dateEl = [...document.querySelectorAll('div,span,p')].find(e => /^[A-Z][a-z]{2} \d{1,2} \d{1,2}:\d{2} (AM|PM)$/.test((e.textContent||'').trim()));
  let chain = [];
  if (dateEl) { let e = dateEl; for (let i = 0; i < 7 && e; i++) { add(e, 'anc' + i); chain.push(e); e = e.parentElement; } }
  return {rows, chain_boxes: chain.map(e => R(e.getBoundingClientRect())), scrollY: scrollY};
}
"""
with sync_playwright() as pw:
    b = pw.chromium.launch(args=['--disable-gpu','--no-sandbox','--font-render-hinting=none'])
    ctx = b.new_context(viewport={'width':1440,'height':900}, device_scale_factor=1, locale='en-US', timezone_id='America/Los_Angeles', color_scheme='light')
    p = ctx.new_page(); p.goto(SHARE, wait_until='domcontentloaded', timeout=60000)
    for _ in range(60):
        if p.evaluate("()=>[...document.images].every(i=>i.complete) && /Step\\s*\\d/.test(document.body.innerText)"): break
        time.sleep(0.5)
    time.sleep(2)
    p.add_style_tag(content='#credential_picker_container,#credential_picker_iframe,iframe[src*="accounts.google.com"]{display:none!important}')
    p.evaluate("""()=>{[...document.querySelectorAll('body *')].filter(e=>{const c=getComputedStyle(e);return /auto|scroll/.test(c.overflowY)&&e.scrollHeight>e.clientHeight+4&&e.clientHeight>100}).forEach(e=>e.scrollTop=0)}""")
    time.sleep(0.5)
    d = p.evaluate(DUMP)
    json.dump(d, open(f'{OUT}/blocks-closed.json','w'), ensure_ascii=False, indent=1)
    print('=== CLOSED (scroll 0) chain:', d['chain_boxes'])
    for r in d['rows']:
        if r['box'][1] < 52: continue
        print(f"{r['tag']:4s} {str(r['box']):30s} {r['disp']:6s} bg{r['bg']:<20s} r{r['rad']:<16s} pad{r['pad']:<18s} gap{r['gap']:<8s} | {r['txt'][:46]}")
    # bottom
    p.evaluate("""()=>{[...document.querySelectorAll('body *')].filter(e=>{const c=getComputedStyle(e);return /auto|scroll/.test(c.overflowY)&&e.scrollHeight>e.clientHeight+4&&e.clientHeight>100}).forEach(e=>e.scrollTop=e.scrollHeight)}""")
    time.sleep(0.5)
    d = p.evaluate(DUMP); json.dump(d, open(f'{OUT}/blocks-closed-bottom.json','w'), ensure_ascii=False, indent=1)
    print('=== CLOSED (bottom)')
    for r in d['rows']:
        if r['box'][1] < 52 or r['box'][1] > 760: continue
        print(f"{r['tag']:4s} {str(r['box']):30s} {r['disp']:6s} bg{r['bg']:<20s} r{r['rad']:<16s} pad{r['pad']:<18s} gap{r['gap']:<8s} | {r['txt'][:46]}")
    b.close()
