"""Measure public desktop share actions in a fresh browser context per group."""
import argparse
import json

from playwright.sync_api import Error, sync_playwright

STATE = r"""() => {
  const visible = e => { const r = e.getBoundingClientRect(); return r.width && r.height
    && r.bottom > 0 && r.top < innerHeight && getComputedStyle(e).visibility !== 'hidden'; };
  const label = e => [e.getAttribute('aria-label') || (e.innerText || '').trim().split('\n')[0].slice(0,65),e.tagName];
  const all = s => [...document.querySelectorAll(s)].filter(visible);
  return { layers: all('[role=dialog],[role=menu],[role=alert],[role=tooltip],[role=listbox],[data-test=files-dialog]').map(e =>
    (e.innerText || '').split('\n').filter(Boolean).slice(0,14).map(s=>s.slice(0,65))),
    controls: all('button,[role=button],[role=slider]').map(label).filter(x=>x[0]).slice(0,50),
    focus: label(document.activeElement), panel: !!document.querySelector('.monaco-editor,[data-test=computer]'),
    slider: all('[role=slider],input[type=range]').map(e=>e.getAttribute('aria-valuenow') || e.value || null),
    scroll: all('.simplebar-content-wrapper,.chat__scroll').map(e=>[e.scrollTop,e.scrollHeight-e.clientHeight]),
    auth: /\/(login|auth|sign-in|signin)(\/|$)/i.test(location.pathname + location.hash),
    motion: document.getAnimations().filter(a=>a.playState==='running').map(a=>{
      const e=a.effect,s=getComputedStyle(e.target),t=e.getTiming();
      return [a.transitionProperty || a.animationName || 'WAAPI',t.duration,a.transitionProperty ?
        s.transitionTimingFunction : a.animationName ? s.animationTimingFunction : t.easing]; }) };
}"""
STYLE = """e => {
  const s = getComputedStyle(e);
  return [s.transitionProperty,s.transitionDuration,s.transitionTimingFunction,
    s.animationName,s.animationDuration,s.animationTimingFunction,s.cursor,s.backgroundColor,s.opacity,s.color];
}"""


def run(browser, a):
    live = a.side == 'live'
    ko = a.locale == 'ko-KR'
    out = {}

    def word(k, e):
        return k if ko else e

    again = word('다시 보기', 'Watch again')
    files = word('이 작업의 모든 파일 보기', 'View all files in this task')
    actions = [
        [('hover model', "header :text-is('Manus 2.0 Max')", '[data-test=share-badge]'),
         ('model', "header :text-is('Manus 2.0 Max')", '[data-test=share-badge]'), ('key:Escape model',),
         ('hover copy', 'header .lucide-link >> xpath=..', '[data-test=share-copy]'),
         ('header copy', 'header .lucide-link >> xpath=..', '[data-test=share-copy]'),
         ('header files', 'header .lucide-file-search-corner >> xpath=..', '[data-test=share-files]'),
         ('key:Escape header files',),
         ('header more', 'header .lucide-ellipsis >> xpath=..', '[data-test=share-more]'),
         ('key:Escape more',), ('key:Tab page',), ('scroll',),
         ('login', f":text-is('{word('로그인', 'Sign in')}')", '[data-test=share-signin]')],
        [('all files', f":text-is('{files}')", '[data-test=view-all-files]'),
         ('key:Tab files',),
         ('file filter', f"[role=dialog] button:text-is('{word('이미지','Images')}')", '[data-filter=image]'),
         ('file preview', "[role=dialog] :text-is('sentiment_dashboard.png')", '[data-test=files-dialog] .fdrow'),
         ('key:Escape files',),
         ('reopen all files', f":text-is('{files}')", '[data-test=view-all-files]'),
         ('close files', '[role=dialog] .lucide-x', '[data-test=files-close]')],
        [('image', 'img.aspect-square', '.imgs a'), ('key:Escape image',)],
        [('attachment', (460, 655), '.fchip')],
        [('message copy', (470, 695), '[data-test=done-copy]'),
         ('message share', (502, 695), '[data-test=done-branch]')],
        [('step progress', (1064, 812), '.planner .plan-header')],
        [('panel open', (367, 815), '[data-test=panel-open]'),
         ('replay position', (970, 826), '.pc__track'),
         ('panel menu', (1376, 24), '.pc__pill'),
         ('key:Escape panel menu',)],
        [('reopen panel', (367, 815), '[data-test=panel-open]'),
         ('panel maximize', (1376, 24), '[data-test=pc-maximize]'),
         ('panel close', (1413, 24), '[data-test=pc-hide]')],
        [('watch again', f":text-is('{again}')", '[data-test=replay-again]'),
         ('skip to results', f":text-is('{word('결과로 이동','Skip to results')}')", '[data-test=replay-live]')],
        [('try yourself', f":text-is('{word('직접 시도하기', 'Try it yourself')}')", '[data-test=replay-try]')],
    ]
    for group in actions:
        ctx = browser.new_context(viewport={'width':1440,'height':900}, device_scale_factor=1,
                                  locale=a.locale, color_scheme='dark',
                                  permissions=['clipboard-read','clipboard-write'])
        p = ctx.new_page()
        try:
            p.goto(a.live_url if live else a.base + '/?demo=1#/share/demo',
                   wait_until='domcontentloaded', timeout=20000)
            p.get_by_text(again, exact=True).first.wait_for(timeout=10000)
            p.wait_for_timeout(650)
            for name, *choices in group:
                selector = choices[0 if live else 1] if choices else None
                point = selector if isinstance(selector, tuple) else None
                target = p.locator(selector).first if isinstance(selector, str) else None
                row = out[name] = {'before': p.evaluate(STATE)}
                try:
                    pages = len(ctx.pages)
                    if target:
                        row['style'] = target.evaluate(STYLE, timeout=1600)
                    elif point:
                        element = p.evaluate_handle('([x,y]) => document.elementFromPoint(x,y)', point)
                        row['style'] = element.evaluate(STYLE)
                    if name.startswith('key:'):
                        p.keyboard.press(name.split()[0][4:])
                    elif name == 'scroll':
                        p.mouse.move(600,450)
                        p.mouse.wheel(0,-650)
                    elif name.startswith('hover'):
                        target.hover(timeout=2200)
                    elif point:
                        p.mouse.click(*point)
                    else:
                        target.click(timeout=2200, force=name == 'message share')
                    row['immediate'] = p.evaluate(STATE)
                    p.wait_for_timeout(700 if name.startswith('hover') else 375)
                    row['after'] = p.evaluate(STATE)
                    row['tabs_opened'] = len(ctx.pages) - pages
                    if name in ('login', 'try yourself'):
                        row['auth_navigation'] = p.evaluate("() => location.pathname === '/login'")
                    if name.startswith('hover'):
                        row['hover'] = target.evaluate(STYLE, timeout=1600)
                    if name in ('header copy','message copy'):
                        row['clipboard_chars'] = p.evaluate('navigator.clipboard.readText().then(t=>t.length).catch(()=>-1)')
                except Error as e:
                    row['error'] = type(e).__name__
        except Error as e:
            out[group[0][0]] = {'error': type(e).__name__, 'stage': 'page ready'}
        finally:
            ctx.close()
    return out


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('--base', default='http://127.0.0.1:5191')
    ap.add_argument('--live-url', help='Public share URL to measure')
    ap.add_argument('--locale', required=True, choices=['ko-KR','en-US'])
    ap.add_argument('--side', required=True, choices=['live','clone'])
    args = ap.parse_args()
    if args.side == 'live' and not args.live_url:
        ap.error('--side live requires --live-url')
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        print(json.dumps(run(browser, args), ensure_ascii=False, indent=2))
