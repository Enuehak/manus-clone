#!/usr/bin/env python3
"""Task screen on a phone: no horizontal overflow, every panel inside the viewport, screenshots.

  python3 qa/tools/mobile_task.py [--w 393] [--h 852] [--dsf 3]
Serves frontend/dist locally, replays the demo fixture, closes the computer panel (mobile default)
and asserts the layout invariants; writes qa/screens/task-mobile-<w>.png + a JSON report.
"""
import argparse, functools, http.server, json, os, socketserver, threading, time
from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument('--w', type=int, default=393)
ap.add_argument('--h', type=int, default=852)
ap.add_argument('--dsf', type=float, default=3)
ap.add_argument('--port', type=int, default=4190)
ap.add_argument('--out', default=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'screens'))
A = ap.parse_args()
DIST = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'frontend', 'dist')
os.makedirs(A.out, exist_ok=True)


class Q(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a): pass


socketserver.TCPServer.allow_reuse_address = True
srv = socketserver.TCPServer(('127.0.0.1', A.port), functools.partial(Q, directory=DIST))
threading.Thread(target=srv.serve_forever, daemon=True).start()

JS = r"""() => {
  const R = e => { if (!e) return null; const b = e.getBoundingClientRect();
    return {x: +b.x.toFixed(1), y: +b.y.toFixed(1), w: +b.width.toFixed(1), h: +b.height.toFixed(1), right: +b.right.toFixed(1), bottom: +b.bottom.toFixed(1)}; };
  const q = s => document.querySelector(s);
  const all = [...document.querySelectorAll('.chat__scroll *')].filter(e => {
    const b = e.getBoundingClientRect(); const cs = getComputedStyle(e);
    return b.width > 0 && b.height > 0 && cs.visibility !== 'hidden' && cs.position !== 'absolute' && b.top < innerHeight * 3;
  });
  const widest = all.map(e => [Math.round(e.getBoundingClientRect().right), e.tagName + '.' + String(e.className).slice(0, 24)]);
  widest.sort((a, b) => b[0] - a[0]);
  return {
    doc: {sw: document.documentElement.scrollWidth, cw: document.documentElement.clientWidth, iw: innerWidth, ih: innerHeight, dpr: devicePixelRatio},
    lists: {chat: document.querySelectorAll('.chat__scroll').length},
    header: R(q('[data-test=task-header]')), title: R(q('[data-test=task-title]')),
    chat: R(q('[data-test=chat-col]')), computer: R(q('[data-test=computer]')),
    bubble: R(q('.bubble--user')), card: R(q('[data-test=file-preview]')), imgs: R(q('.imgs')),
    chips: R(q('.fchips')), done: R(q('[data-test=task-done]')),
    composer: R(q('[data-test=task-composer]')), planner: R(q('.planner')),
    thinking: R(q('[data-test=thinking] button')),
    widest: widest.slice(0, 5),
  };
}"""

checks = []
def chk(name, ok, detail=''):
    checks.append({'check': name, 'ok': bool(ok), 'detail': detail})

with sync_playwright() as pw:
    b = pw.chromium.launch(args=['--disable-gpu', '--no-sandbox'])
    ctx = b.new_context(viewport={'width': A.w, 'height': A.h}, device_scale_factor=A.dsf, is_mobile=True, has_touch=True,
                        locale='en-US', timezone_id='America/Los_Angeles', color_scheme='light',
                        user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1')
    p = ctx.new_page()
    p.on('pageerror', lambda e: checks.append({'check': 'no page errors', 'ok': False, 'detail': str(e)[:200]}))
    p.goto(f'http://127.0.0.1:{A.port}/?demo=1#/task/demo', wait_until='load')
    p.wait_for_selector('[data-test=task-done]', timeout=40000)
    p.wait_for_function("() => [...document.images].every(i => i.complete && i.naturalWidth > 0)", timeout=20000)
    time.sleep(0.8)
    p.evaluate("() => { const s = document.querySelector('.chat__scroll'); if (s) s.scrollTop = 0 }")
    time.sleep(0.3)
    d = p.evaluate(JS)
    p.screenshot(path=os.path.join(A.out, f'task-mobile-{A.w}.png'))
    d2 = p.evaluate(JS)
    p.evaluate("() => { const s = document.querySelector('.chat__scroll'); if (s) s.scrollTop = s.scrollHeight }")
    time.sleep(0.3)
    p.screenshot(path=os.path.join(A.out, f'task-mobile-{A.w}-tail.png'))
    d3 = p.evaluate(JS)
    b.close()
srv.shutdown()

for tag, d in (('top', d), ('tail', d3)):
    chk(f'{tag}: no horizontal overflow', d['doc']['sw'] == d['doc']['cw'], d['doc'])
    chk(f'{tag}: widest element within viewport', d['widest'][0][0] <= d['doc']['cw'] + 1, d['widest'][:3])
    for k in ('header', 'chat', 'composer'):
        v = d.get(k)
        chk(f'{tag}: {k} inside viewport', v and v['x'] >= 0 and v['right'] <= d['doc']['cw'] + 1, v)
chk('computer panel hidden on phone', d['computer'] is None, d['computer'])
chk('user bubble inside column', d['bubble'] and d['bubble']['right'] <= d['doc']['cw'], d['bubble'])
chk('report card inside viewport', d.get('card') is None or d['card']['right'] <= d['doc']['cw'] + 1, d.get('card'))
chk('charts inside viewport', d.get('imgs') is None or d['imgs']['right'] <= d['doc']['cw'] + 1, d.get('imgs'))
chk('thinking button in composer', d['thinking'] and d['thinking']['right'] <= d['doc']['cw'], d['thinking'])
chk('tail: done row visible width', d3['done'] and d3['done']['w'] <= d3['doc']['cw'], d3['done'])

fails = [c for c in checks if not c['ok']]
json.dump({'viewport': [A.w, A.h, A.dsf], 'checks': checks, 'raw': {'top': d, 'tail': d3}},
          open(os.path.join(A.out, f'task-mobile-{A.w}.json'), 'w'), indent=1)
print(f"{len(checks)-len(fails)}/{len(checks)} checks pass at {A.w}x{A.h} @{A.dsf}x")
for c in fails:
    print('FAIL', c['check'], c['detail'])
raise SystemExit(1 if fails else 0)
