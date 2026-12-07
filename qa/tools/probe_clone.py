#!/usr/bin/env python3
"""Capture + measure the clone's task screen (dist build) at 1440x900 for layout iteration.

  python3 qa/tools/probe_clone.py            # panel open (bottom) + closed (top/bottom)
Writes /workspace/tmp/clone-shots/*.png and prints the chat column block boxes.
"""
import functools, http.server, json, os, socketserver, threading, time
from playwright.sync_api import sync_playwright

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
DIST = os.path.join(ROOT, 'frontend', 'dist')
OUT = '/workspace/tmp/clone-shots'
os.makedirs(OUT, exist_ok=True)
PORT = 4182

class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass

def serve():
    handler = functools.partial(Q, directory=DIST)
    socketserver.TCPServer.allow_reuse_address = True
    srv = socketserver.TCPServer(('127.0.0.1', PORT), handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv

BLOCKS = r"""
() => {
  const R = r => [Math.round(r.x*10)/10, Math.round(r.y*10)/10, Math.round(r.width*10)/10, Math.round(r.height*10)/10];
  const rows = [];
  const add = (el, tag) => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    rows.push({tag, t: el.tagName.toLowerCase(), c: String(el.className||'').slice(0,60), box: R(r), bg: cs.backgroundColor,
      rad: cs.borderRadius, pad: cs.padding, disp: cs.display, txt: (el.textContent||'').trim().slice(0,46)}); };
  for (const el of document.querySelectorAll('.chat__scroll *')) {
    const r = el.getBoundingClientRect(); if (r.height < 8) continue;
    const cs = getComputedStyle(el);
    if (cs.position === 'absolute') continue;
    if (r.width > 300) add(el, 'blk');
  }
  const sc = document.querySelector('.chat__scroll');
  return {rows, scroller: sc ? {box: R(sc.getBoundingClientRect()), st: sc.scrollTop, sh: sc.scrollHeight, ch: sc.clientHeight} : null};
}
"""

def dump(p, name, shot=True):
    d = p.evaluate(BLOCKS)
    print(f'--- {name} scroller={d["scroller"]}')
    for r in sorted(d['rows'], key=lambda x: x['box'][1]):
        if r['box'][1] < 20: continue
        print(f"{r['t']:5s} {str(r['box']):30s} {r['disp']:6s} bg{r['bg']:<20s} r{r['rad']:<14s} | {r['txt'][:44]}")
    if shot: p.screenshot(path=f'{OUT}/{name}.png')

with sync_playwright() as pw:
    srv = serve()
    b = pw.chromium.launch(args=['--disable-gpu', '--no-sandbox', '--font-render-hinting=none'])
    ctx = b.new_context(viewport={'width': 1440, 'height': 900}, device_scale_factor=1, locale='en-US',
                        timezone_id='America/Los_Angeles', color_scheme='light')
    p = ctx.new_page()
    p.on('console', lambda m: m.type == 'error' and print('CONSOLE', m.text))
    p.on('pageerror', lambda e: print('PAGEERROR', e))
    p.goto(f'http://127.0.0.1:{PORT}/?demo=1#/task/demo', wait_until='load')
    # wait for the replay to finish
    p.wait_for_selector('[data-test=task-done]', timeout=30000)
    p.wait_for_function("()=>[...document.images].every(i=>i.complete && i.naturalWidth>0)", timeout=15000)
    time.sleep(0.8)
    # panel open, scrolled to bottom (the live panel-open capture is at the bottom)
    dump(p, 'open-bottom')
    # panel closed, scrolled to bottom
    p.evaluate("()=>document.querySelector('.pc [aria-label=Close]').click()")
    time.sleep(0.5)
    dump(p, 'closed-bottom')
    # panel closed, scrolled to top
    p.evaluate("()=>{document.querySelector('.chat__scroll').scrollTop=0}")
    time.sleep(0.4)
    dump(p, 'closed-top')
    b.close(); srv.shutdown()
