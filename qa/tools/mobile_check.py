"""Mobile/desktop layout invariants + screenshots. Usage: python3 qa/tools/mobile_check.py URL W H DSF OUTDIR NAME"""
import json, sys, os
from playwright.sync_api import sync_playwright

url, w, h, dsf, outdir, name = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]), float(sys.argv[4]), sys.argv[5], sys.argv[6]
os.makedirs(outdir, exist_ok=True)
JS = """() => {
  const q = s => document.querySelector(s);
  const r = e => { if (!e) return null; const b = e.getBoundingClientRect();
    return {x: +b.x.toFixed(1), y: +b.y.toFixed(1), w: +b.width.toFixed(1), h: +b.height.toFixed(1),
            right: +b.right.toFixed(1), bottom: +b.bottom.toFixed(1),
            vis: getComputedStyle(e).visibility !== 'hidden' && getComputedStyle(e).display !== 'none' && b.width > 0}; };
  const cards = [...document.querySelectorAll('.card')].map(r);
  const h1 = q('h1'); const lines = h1 ? Math.round(h1.getBoundingClientRect().height / parseFloat(getComputedStyle(h1).lineHeight)) : 0;
  return {
    doc: {scrollW: document.documentElement.scrollWidth, clientW: document.documentElement.clientWidth,
          scrollH: document.documentElement.scrollHeight, innerW: innerWidth, innerH: innerHeight, dpr: devicePixelRatio},
    rail: r(q('[data-test=rail]')), topbar: r(q('.topbar')), model: r(q('.model')), status: r(q('.pill')),
    h1: r(h1), h1Lines: lines, cardsWrap: r(q('.cards')), cards,
    composer: r(q('.composer')), chead: r(q('.c-head')), ccard: r(q('.c-card')),
    cloud: r(q('.c-head .hi')), project: r(q('.c-head .hi:nth-child(2)')),
    plus: r(q('.plus')), conn: r(q('.conn i')), voice: r(q('.c-right .ib:nth-child(1)')),
    mic: r(q('.c-right .ib:nth-child(2)')), send: r(q('.send')),
    avatar: r(q('.avatar')),
  };
}"""
with sync_playwright() as p:
    b = p.chromium.launch()
    ctx = b.new_context(viewport={'width': w, 'height': h}, device_scale_factor=dsf, is_mobile=w <= 500, has_touch=w <= 500,
                        user_agent='Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1' if w <= 500 else None)
    pg = ctx.new_page(); pg.goto(url, wait_until='networkidle'); pg.add_style_tag(content='*{caret-color:transparent!important}')
    pg.wait_for_timeout(400)
    d = pg.evaluate(JS)
    shot = os.path.join(outdir, f'{name}.png'); pg.screenshot(path=shot)
    b.close()

checks = []
def chk(name, ok, detail=''):
    checks.append({'check': name, 'ok': bool(ok), 'detail': detail})
d = d
chk('no horizontal overflow', d['doc']['scrollW'] <= d['doc']['clientW'], f"scrollW={d['doc']['scrollW']} clientW={d['doc']['clientW']}")
chk('no vertical scroll', d['doc']['scrollH'] <= d['doc']['innerH'] + 1, f"scrollH={d['doc']['scrollH']} innerH={d['doc']['innerH']}")
for k in ('rail', 'model', 'h1', 'composer', 'cloud', 'project', 'plus', 'conn', 'voice', 'mic', 'send', 'avatar'):
    chk(f'{k} visible', d[k] and d[k]['vis'], str(d[k]))
chk('5 cards', len(d['cards']) == 5, str(len(d['cards'])))
chk('cards inside viewport', all(c['x'] >= 0 and c['right'] <= d['doc']['innerW'] + 0.5 for c in d['cards']),
    str([(c['x'], c['right']) for c in d['cards']]))
chk('cards do not overlap composer', max(c['bottom'] for c in d['cards']) <= d['composer']['y'] + 0.5,
    f"cards bottom {max(c['bottom'] for c in d['cards'])} composer top {d['composer']['y']}")
chk('composer inside viewport', d['composer']['bottom'] <= d['doc']['innerH'] + 0.5 and d['composer']['right'] <= d['doc']['innerW'] + 0.5, str(d['composer']))
chk('composer buttons inside card', all(d[k]['x'] >= d['ccard']['x'] - 0.5 and d[k]['right'] <= d['ccard']['right'] + 0.5 for k in ('plus', 'conn', 'voice', 'mic', 'send')),
    str([(k, d[k]['x'], d[k]['right']) for k in ('plus', 'conn', 'voice', 'mic', 'send')]))
chk('h1 does not overlap cards', d['h1']['bottom'] <= d['cardsWrap']['y'] + 0.5, f"h1 bottom {d['h1']['bottom']} cards top {d['cardsWrap']['y']}")
chk('cards do not overlap model bar', d['cardsWrap']['y'] >= d['topbar']['bottom'] - 1, f"cards {d['cardsWrap']['y']} topbar {d['topbar']['bottom']}")
if w <= 500:
    chk('greeting wraps to 2 lines (mobile reference)', d['h1Lines'] == 2, f"lines={d['h1Lines']}")
    cols = sorted({round(c['x']) for c in d['cards'][:4]})
    chk('2-column card grid (rows 1-2)', len(cols) == 2, str(cols))
    cx = (d['cardsWrap']['x'] + d['cardsWrap']['right']) / 2; last = d['cards'][4]
    chk('5th card centred (2+2+1)', abs((last['x'] + last['right']) / 2 - cx) <= 2, f"last={(last['x']+last['right'])/2} wrap={cx}")
    chk('status pill hidden on mobile', d['status'] is None or not d['status']['vis'], str(d['status']))
res = {'viewport': [w, h], 'dpr': dsf, 'screenshot': shot, 'layout': d, 'checks': checks,
       'passed': sum(c['ok'] for c in checks), 'total': len(checks)}
json.dump(res, open(os.path.join(outdir, f'{name}.json'), 'w'), indent=1)
for c in checks:
    print(('PASS ' if c['ok'] else 'FAIL ') + c['check'] + ('' if c['ok'] else '  <- ' + c['detail']))
print(f"{res['passed']}/{res['total']} checks passed; shot {shot}")
