"""Playwright e2e for the frontend against the real backend (MODEL=mock via qa/run_backend_slow.py).
Usage: python qa/e2e_test.py [--base http://localhost:5173] [--preview http://localhost:4173] [-k name]
Prereqs: backend on :8000, `npx vite` on :5173 (dev, proxies /api), `npx vite preview` on :4180 (dist, demo test).
Preferred: `sh qa/run_all.sh` -- it also starts qa/fixtures/serve.py and exports SEARCH_ENDPOINT, so
web_search runs the real parser against the local fixture; browser_navigate/web_fetch use https://example.com.
Prints PASS/FAIL per test and a summary; exit code = number of failures."""
import json, os, re, sys, time, traceback, argparse
from datetime import datetime, timedelta
from playwright.sync_api import sync_playwright, expect

ap = argparse.ArgumentParser(); ap.add_argument('--base', default='http://localhost:5173'); ap.add_argument('--preview', default='http://localhost:4180')
ap.add_argument('-k', default=''); ap.add_argument('--shots', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'screens')); A = ap.parse_args()
BASE = A.base
TESTS = []
def test(f): TESTS.append(f); return f

class Ctx:
    def __init__(s, browser):
        s.ctx = browser.new_context(viewport={'width': 1440, 'height': 900})
        s.page = s.ctx.new_page(); s.sent = []; s.recv = []; s.errors = []; s.requests = []
        s.page.on('console', lambda m: m.type == 'error' and s.errors.append(m.text))
        s.page.on('pageerror', lambda e: s.errors.append(str(e)))
        s.page.on('request', lambda r: s.requests.append(r.url))
        def on_ws(ws):
            ws.on('framesent', lambda p: s.sent.append(json.loads(p)))
            ws.on('framereceived', lambda p: s.recv.append(json.loads(p)))
        s.page.on('websocket', on_ws)
    def close(s): s.ctx.close()

def start_task(p, text):
    p.goto(BASE + '/#/'); p.fill('textarea', text); p.keyboard.press('Enter')
    p.wait_for_url(re.compile(r'#/task/'))
    return p.url.split('#/task/')[1]

def wait_done(p, timeout=40000):
    expect(p.locator('.notice--done')).to_be_visible(timeout=timeout)

def script(*steps):
    """A prompt the mock model runs as a fixed tool sequence (backend/app/llm.py MOCK_SCRIPT).
    The planner answers with one step ("Run scripted tools") and each LLM turn calls the next entry."""
    return 'Run this task. MOCK_SCRIPT: ' + json.dumps([list(s) for s in steps])

@test
def home_renders_and_fonts_offline(c):
    p = c.page; p.goto(BASE + '/#/')
    expect(p.locator('h1')).to_have_text('What can I do for you?')
    expect(p.locator('textarea')).to_have_attribute('placeholder', 'Assign a task or type / for more')
    p.evaluate('document.fonts.ready')
    assert p.evaluate("document.fonts.check('36.5px \"Spectral\"')"), 'Spectral greeting face not loaded'
    assert any('/fonts/spectral-latin-400-normal.woff2' in u for u in c.requests), 'self-hosted font not requested'
    ext = [u for u in c.requests if 'googleapis' in u or 'gstatic' in u]; assert not ext, f'external font requests {ext}'
    ff = p.evaluate("getComputedStyle(document.querySelector('textarea')).fontFamily"); assert ff.startswith('-apple-system'), ff
    h = p.locator('h1').evaluate("e=>{const s=getComputedStyle(e);return [s.fontSize,s.lineHeight,s.fontWeight,s.color]}")
    assert h == ['36.5px', '54px', '400', 'rgb(26, 26, 26)'], h          # 1920x1440 reference ink 366x35 -> 37px Spectral
    rail = p.locator('[data-test=rail]').bounding_box(); assert rail['width'] == 52, rail
    assert p.locator('[data-test=rail]').evaluate("e=>getComputedStyle(e).backgroundColor") == 'rgb(240, 240, 240)'
    cp = p.locator('.composer').bounding_box(); assert (cp['width'], cp['height']) == (768, 163), cp
    assert p.locator('.c-card').evaluate("e=>getComputedStyle(e).borderRadius") == '22px'
    cards = p.locator('.card'); assert cards.count() == 5
    b0 = cards.first.bounding_box(); assert (b0['width'], b0['height']) == (144, 112), b0
    assert p.locator('.c-head .hi').count() == 2 and p.locator('.conn i').count() == 1   # Cloud / Choose project / connector chip
    p.screenshot(path=f'{A.shots}/home.png')

@test
def task_creation_sends_v2_frames_in_order(c):
    p = c.page; sid = start_task(p, 'Write hello')
    expect(p.locator('.bubble--user')).to_contain_text('Write hello')  # bug (1)
    p.wait_for_timeout(1500)
    types = [f.get('type') for f in c.sent]
    assert types[:2] == ['join_session', 'chat'], types
    for f in c.sent[:2]: assert f['version'] == 2 and f['session_id'] == sid, f
    assert c.sent[1]['message'] == 'Write hello'
    assert c.sent[1].get('thinking_mode') == 'fast'   # composer Thinking selector default
    assert any(f.get('type') == 'joined' for f in c.recv) and any(f.get('type') == 'ack' for f in c.recv)

@test
def streaming_messages_title_thinking(c):
    p = c.page; start_task(p, 'Write hello')
    expect(p.locator('.row--agent .md').first).to_contain_text('Got it', timeout=5000)  # bug (1)
    expect(p.locator('[data-test=task-title]')).to_have_text('Mock task', timeout=10000)
    expect(p.locator('.row--agent .md', has_text='Plan ready.')).to_be_visible()
    tl = p.locator('.thinking-line .th-shimmer'); expect(tl).to_be_visible()
    an = tl.evaluate("e=>{const s=getComputedStyle(e);return [s.animationName,s.animationDuration,s.animationTimingFunction,s.animationIterationCount]}")
    assert an[0].split(', ')[0] == 'th-shimmer' and an[1].split(', ')[0] == '4s' and an[2].split(', ')[0] == 'linear' and an[3].split(', ')[0] == 'infinite', an
    # mid-run: a tool chip rendered inside a step group
    expect(p.locator('.tool-chip').first).to_be_visible(timeout=15000)
    p.wait_for_timeout(300)
    p.screenshot(path=f'{A.shots}/task-midrun.png')
    wait_done(p)
    assert p.locator('.row--agent .md', has_text='Got it').count() == 1, 'duplicate ack'
    assert p.locator('.bubble--user').count() == 1, 'user message duplicated'
    assert p.locator('.bubble--user.pending').count() == 0, 'optimistic echo never reconciled'
    p.screenshot(path=f'{A.shots}/task-done.png')

@test
def plan_steps_ticker_timer_labels(c):
    p = c.page; start_task(p, 'Write hello')
    pl = p.locator('.planner'); expect(pl).to_be_visible(timeout=10000)
    expect(pl.locator('.ticker-line')).to_have_text('Write hello file', timeout=5000)
    expect(pl.locator('.plan-count')).to_have_text('Step 1/2')
    spin = pl.locator('.plan-state .th-spin'); expect(spin).to_be_visible()
    assert spin.evaluate("e=>getComputedStyle(e).animationDuration") == '1s'
    t1 = pl.locator('.plan-timer').inner_text(); p.wait_for_timeout(2100); t2 = pl.locator('.plan-timer').inner_text()
    assert re.fullmatch(r'\d+:\d\d', t1) and t1 != t2, (t1, t2)
    chev = pl.locator('.plan-header .th-chevron')
    tr = chev.evaluate("e=>{const s=getComputedStyle(e);return [s.transitionDuration,s.transitionTimingFunction]}")
    assert tr == ['0.3s', 'cubic-bezier(0.4, 0, 0.2, 1)'], tr
    pl.locator('.plan-header').click()
    expect(pl.locator('.plan-header')).to_have_attribute('aria-expanded', 'true')
    expect(pl.locator('.step-title')).to_have_text(['Write hello file', 'Report result'])  # bug (2)
    p.wait_for_timeout(400)
    p.screenshot(path=f'{A.shots}/task-plan-open.png')
    expect(pl.locator('.step.is-doing .step-title')).to_have_text('Report result', timeout=20000)
    expect(pl.locator('.ticker-line')).to_have_text('Task progress')  # open state shows title
    pl.locator('.plan-header').click()
    expect(pl.locator('.plan-header')).to_have_attribute('aria-expanded', 'false')
    try:
        expect(pl.locator('.ticker-line')).to_have_count(1, timeout=2000)   # old line must finish its 280ms exit
        expect(pl.locator('.ticker-line')).to_have_text('Report result')
    except AssertionError: raise AssertionError(f"ticker={pl.locator('.ticker-line').all_inner_texts()} html={pl.inner_html()[:600]}")
    expect(pl.locator('.plan-list')).to_be_hidden(timeout=1000)  # collapse animation must finish (was hanging)
    wait_done(p)
    expect(pl.locator('.plan-count')).to_have_text('Step 2/2')
    t3 = pl.locator('.plan-timer').inner_text(); p.wait_for_timeout(1500)
    assert pl.locator('.plan-timer').inner_text() == t3, 'timer kept running after completion'
    expect(pl.locator('.plan-state .plan-done')).to_be_visible()   # live: green 16px check, no disc

@test
def computer_panel_tabs_timeline_layout(c):
    p = c.page; start_task(p, 'Write hello')
    pc = p.locator('.pc'); expect(pc).to_be_visible()
    # before any tool: idle copy, no file chip, no timeline / step bar count
    expect(p.locator('[data-test=pc-empty]')).to_be_visible()
    assert p.locator('[data-test=pc-status] .pc__file').count() == 0, 'file chip shown before any tool'
    assert p.locator('[data-test=timeline]').count() == 0, 'timeline shown before tools'
    assert p.locator('[data-test=stepbar-count]').count() == 0, 'step bar shown before a plan'
    # 1fr/1fr split at 1440: chat 720 / panel 720 (live: 0-720 / 720-1440)
    cw = p.locator('[data-test=chat-col]').bounding_box()['width']; pw = p.locator('[data-test=computer]').bounding_box()['width']
    assert abs(cw - 720) <= 1, cw
    assert abs(pw - 720) <= 1, pw
    # file_write -> editor view with content
    expect(p.locator('[data-test=pc-status] .pc__file')).to_have_text('hello.txt', timeout=15000)
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Editor')
    expect(p.locator('[data-test=pc-editor]')).to_contain_text('hi', timeout=5000)
    expect(p.locator('[data-test=stepbar-count]')).to_have_text(re.compile(r'Step 1/[12]'))
    # shell -> terminal view
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Terminal', timeout=10000)
    expect(p.locator('.pc__term')).to_contain_text('$ cat hello.txt', timeout=5000)
    expect(p.locator('.pc__term')).to_contain_text('hi')
    # chip click seeks the panel back to the file_write frame, then the track's right edge returns to live
    p.locator('.tool-chip', has_text='Creating file').click()
    expect(p.locator('[data-test=stepbar-count]')).to_have_text(re.compile(r'Step 1/[12]'))
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Editor')
    box = p.locator('.pc__track').bounding_box()
    p.mouse.click(box['x'] + box['width'] - 1, box['y'] + box['height'] / 2)
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Terminal')
    # manual view switch through the tab pill menu
    p.locator('.pc__pill').click()
    p.locator('.pc__mitem', has_text='Editor').click()
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Editor')
    p.locator('.pc__pill').click(); p.locator('.pc__mitem', has_text='Auto').click()
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Terminal')
    # close / reopen: chat takes the full width again
    p.evaluate("()=>document.querySelector('.pc [aria-label=Close]').click()")
    p.wait_for_timeout(250)
    assert p.locator('[data-test=computer]').count() == 0
    assert p.locator('[data-test=chat-col]').bounding_box()['width'] > 1400
    p.locator('.hbtn, [data-test=task-header] [aria-label="Show computer"]').first.click()
    expect(p.locator('[data-test=computer]')).to_be_visible()
    wait_done(p)

@test
def stop_session(c):
    p = c.page; start_task(p, 'Write hello')
    expect(p.locator('.planner')).to_be_visible(timeout=10000)
    p.locator('button.stop').click()
    p.wait_for_timeout(300)
    assert any(f.get('type') == 'stop_session' and f.get('version') == 2 for f in c.sent), [f.get('type') for f in c.sent]
    expect(p.locator('.notice--done')).to_be_visible(timeout=5000)
    expect(p.locator('button.send')).to_be_visible()
    assert any(f.get('type') == 'stopped' for f in c.recv)
    expect(p.locator('.thinking-line')).to_have_count(0)
    p.locator('[data-test=task-header] a.mark').click()      # task screen is full-bleed: back home for the rail
    expect(p.locator('h1')).to_be_visible()
    p.locator('[data-k=tasks]').click()
    expect(p.locator('.flyout .item .dot').first).to_have_class(re.compile('completed'))

@test
def resume_after_reload(c):
    p = c.page; sid = start_task(p, 'Write hello')
    expect(p.locator('.tool-chip').first).to_be_visible(timeout=15000)
    p.reload()
    expect(p.locator('.bubble--user')).to_have_text(re.compile('Write hello'), timeout=5000)
    expect(p.locator('[data-test=task-title]')).to_have_text('Mock task')
    expect(p.locator('.tool-chip').first).to_be_visible()
    wait_done(p)
    assert p.locator('.row--agent .md', has_text='Got it').count() == 1
    assert p.locator('.tool-chip').count() == 0, 'completed step groups should fold'
    p.locator('.stepgrp .step').first.click()   # unfold step 1: exactly its 2 tools, no duplicates from replay+live
    expect(p.locator('.tool-chip')).to_have_count(2)
    assert p.locator('.notice--done').count() == 1

@test
def steering_message_midrun(c):
    p = c.page; start_task(p, 'Write hello')
    expect(p.locator('.planner')).to_be_visible(timeout=10000)
    p.fill('.inp input', 'also add a newline'); p.keyboard.press('Enter')
    expect(p.locator('.bubble--user', has_text='also add a newline')).to_have_count(1)
    wait_done(p)
    expect(p.locator('.bubble--user', has_text='also add a newline')).to_have_count(1)
    expect(p.locator('.bubble--user.pending')).to_have_count(0)  # server echoed it (folded at next agent turn)

@test
def model_settings(c):
    p = c.page; p.goto(BASE + '/#/settings/models')
    expect(p.locator('[data-test=model-row]').first).to_contain_text('Local · basic')
    p.fill('[data-test=api-key]', 'not-a-real-key')
    expect(p.locator('[data-test=detected]')).to_contain_text('Unknown')
    p.fill('[data-test=api-key]', 'sk-ant-api03-zzzz')
    expect(p.locator('[data-test=detected]')).to_contain_text('Anthropic')
    p.click('[data-test=add-model]')
    expect(p.locator('[data-test=model-error]')).to_be_visible(timeout=20000)  # no real key: backend rejects
    assert p.evaluate("localStorage.getItem('models')") in (None, '[]'), 'raw key persisted?'
    assert 'sk-ant' not in (p.evaluate("JSON.stringify(localStorage)")), 'key leaked to localStorage'
    expect(p.locator('[data-test=model-row] input').first).to_be_checked()   # builtin is the default
    p.evaluate("localStorage.setItem('model_id','nonexistent')"); p.reload()
    expect(p.locator('[data-test=model-row] input').first).not_to_be_checked()
    p.locator('[data-test=model-row] input').first.check()
    assert p.evaluate("localStorage.getItem('model_id')") == 'builtin'

@test
def sidebar_lists_tasks(c):
    p = c.page; sid = start_task(p, 'Write hello')
    expect(p.locator('.bubble--user')).to_contain_text('Write hello')
    assert p.locator('[data-test=rail]').count() == 0        # task screen has no rail (the live share page has none)
    p.locator('[data-test=task-header] a.mark').click()
    expect(p.locator('h1')).to_be_visible()
    assert p.locator('[data-test=rail]').bounding_box()['width'] == 52
    assert p.locator('[data-test=tasks-flyout]').count() == 0
    p.locator('[data-k=tasks]').click()
    fly = p.locator('[data-test=tasks-flyout]'); expect(fly).to_be_visible()
    expect(fly.locator('.item').first).to_contain_text('Mock task')
    assert sid in fly.locator('.item').first.get_attribute('href')
    p.mouse.click(900, 400); expect(fly).to_have_count(0)                           # outside click closes
    p.locator('[data-k=tasks]').click()
    expect(p.locator('.flyout .item .dot').first).to_have_class(re.compile('completed'), timeout=30000)
    p.locator(f'[data-test=tasks-flyout] .item[href="#/task/{sid}"]').click()
    expect(p.locator('.notice--done')).to_be_visible(timeout=8000)                    # replay from server
    assert p.locator('[data-test=rail]').count() == 0
    p.locator('[data-test=task-header] a.mark').click()
    p.locator('[data-k=new]').click(); expect(p.locator('h1')).to_be_visible()

@test
def demo_mode_dist_build(c):
    """?demo=1 replays qa/share-fixture.json (the public share page's own task) offline."""
    p = c.page; p.goto(A.preview + '/?demo=1#/')
    p.fill('textarea', 'demo prompt'); p.keyboard.press('Enter')
    expect(p.locator('.bubble--user')).to_contain_text('analyze the social sentiment', timeout=6000)  # (1) the recording's prompt
    expect(p.locator('.bubble--user')).to_have_count(1)
    expect(p.locator('.row--agent .md').first).to_contain_text('Got it', timeout=6000)
    expect(p.locator('[data-test=task-title]')).to_contain_text('Analyze Social Sentiment', timeout=8000)
    expect(p.locator('[data-test=date-stamp]')).to_contain_text('Mar')                 # fixture recording date
    expect(p.locator('.tool-chip').first).to_be_visible(timeout=15000)
    expect(p.locator('[data-test=stepbar-count]')).to_have_text('Step 4/4', timeout=20000)
    assert p.locator('[data-test=pc-status] .pc__file').inner_text().strip() != ''      # (3)
    expect(p.locator('[data-test=pc-tool]')).to_contain_text('Editor')
    p.locator('[data-test=task-done]').wait_for(timeout=20000)
    p.locator('.plan-header').click()
    titles = p.locator('.plan .step-title').all_inner_texts()
    assert titles == ['Collect recent posts and comments from r/ManusOfficial',
                      'Classify sentiment and analyze themes across collected data',
                      'Create visualizations and compile sentiment report',
                      'Deliver final sentiment analysis report to user'], titles         # (2)
    assert p.locator('[data-test=chat-col]').bounding_box()['width'] >= 700              # (5) 1fr/1fr
    p.evaluate("()=>document.querySelector('.pc [aria-label=Close]').click()")
    p.wait_for_timeout(300)
    expect(p.locator('[data-test=file-preview]')).to_be_visible()
    expect(p.locator('[data-test=attachments] img').first).to_be_visible()
    shots = p.locator('[data-test=attachments] img').count()
    assert shots >= 2, shots
    p.locator('[data-test=view-all-files]').click()
    expect(p.locator('[data-test=files-dialog]')).to_be_visible()
    p.screenshot(path=f'{A.shots}/demo-dist.png')

@test
def browser_frame_live_then_screenshot(c):
    """browser_navigate: the ephemeral `browser_frame` (data:image) renders live in the Browser tab, then the
    persisted `content.screenshot_url` (/api/v1/files/<id>) replaces it and the image genuinely loads."""
    p = c.page; start_task(p, script(['browser_navigate', {'url': 'https://example.com'}]))
    # watch img.src mutations: the live frame is only on screen between `tool calling` and `tool called`
    p.evaluate("""()=>{window.__dataFrames=[];const mo=new MutationObserver(ms=>{for(const m of ms){const n=m.target;
      if(n&&n.tagName==='IMG'&&String(n.currentSrc||n.src).startsWith('data:image'))window.__dataFrames.push(String(n.src).slice(0,40))}});
      mo.observe(document.body,{subtree:true,childList:true,attributes:true,attributeFilter:['src']});window.__mo=mo}""")
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Browser', timeout=90000)
    p.wait_for_function('window.__dataFrames && window.__dataFrames.length > 0', timeout=90000)
    frames = [f for f in c.recv if f.get('type') == 'event' and f.get('event') == 'browser_frame']
    assert frames, 'no browser_frame frame reached the socket'
    fd = frames[0]['data']
    assert fd['image'].startswith('data:image/jpeg;base64,'), fd['image'][:40]
    assert fd['url'].startswith('https://example.com'), fd.get('url')
    assert fd['tool_call_id'] and fd.get('step_id') == '1', fd
    wait_done(p, 90000)
    shot = p.locator('[data-test=pc-shot]')
    expect(shot).to_be_visible()
    src = shot.get_attribute('src')
    assert src.startswith('/api/v1/files/'), src                                  # replayable screenshot_url
    assert shot.evaluate('e=>e.complete && e.naturalWidth') > 100, 'screenshot image did not load'
    called = [f['data'] for f in c.recv if f.get('event') == 'tool' and f['data'].get('status') == 'called'
              and f['data'].get('function') == 'browser_navigate']
    assert called and called[0]['content']['screenshot_url'] == src, called[:1]


@test
def search_results_and_fetch_card(c):
    """web_search -> result list (title/url/snippet) in the chat and in the panel's Web tab;
    web_fetch -> page card. SEARCH_ENDPOINT points at qa/fixtures/ddg.html so the real parser is exercised."""
    p = c.page
    start_task(p, script(['web_search', {'query': 'example domain', 'max_results': 3}],
                         ['web_fetch', {'url': 'https://example.com'}]))
    wait_done(p, 90000)
    p.locator('.stepgrp .step').first.click()
    sr = p.locator('.step__items [data-test=search-results]')
    expect(sr).to_be_visible()
    rows = sr.locator('[data-test=search-result]')
    expect(rows).to_have_count(3)                                                # max_results is honoured
    expect(rows.first).to_contain_text('Example Domain')
    assert rows.first.get_attribute('href').startswith('https://example.com'), rows.first.get_attribute('href')
    expect(rows.nth(1)).to_contain_text('iana.org')                             # host line under the title
    f = p.locator('.step__items [data-test=fetch-card]')
    expect(f).to_be_visible()
    expect(f).to_contain_text('Example Domain')
    assert len(f.locator('.wp').inner_text()) > 40, 'fetched page text missing from the card'
    tool_ev = [f['data'] for f in c.recv if f.get('event') == 'tool' and f['data'].get('status') == 'called']
    s = next(t for t in tool_ev if t.get('function') == 'web_search')['content']
    assert s['engine'] == 'duckduckgo-html' and len(s['results']) == 3, s.get('engine')
    assert set(s['results'][0]) >= {'title', 'url', 'snippet'}, s['results'][0]
    # the panel's Web tab shows the same list for the selected search tool
    p.locator('.step__item > .tool-chip', has_text='Searching').click()
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Web')
    expect(p.locator('[data-test=pc-web] [data-test=search-results]')).to_be_visible()
    p.screenshot(path=f'{A.shots}/task-search.png')


@test
def subagent_nested_group(c):
    """spawn_subagents -> the workers' `subagent` lifecycle plus their own thinking/tool events render as a
    nested group under the spawn chip; worker rows stay out of the main step list."""
    p = c.page
    start_task(p, script(['spawn_subagents', {'tasks': ['alpha item', 'beta item']}]))
    wait_done(p, 120000)
    p.locator('.stepgrp .step').first.click()
    g = p.locator('.step__items [data-test=subagent-group]')
    expect(g).to_be_visible()
    ws_ = g.locator('[data-test=subagent]')
    expect(ws_).to_have_count(2)
    texts = ws_.all_inner_texts()
    assert 'alpha item' in texts[0] and 'beta item' in texts[1], texts
    expect(g.locator('[data-test=subagent-count]')).to_have_text('2/2 done')
    assert g.locator('.tool-chip').count() == 2, 'each worker should show its own tool chip'
    assert p.locator('.step__item > .tool-chip').count() == 1, 'worker tools must not repeat at the top level'
    res = g.locator('[data-test=subagent-result]')
    expect(res).to_have_count(2)
    assert 'ALPHA ITEM' in res.first.inner_text().upper(), res.first.inner_text()
    subs = [f['data'] for f in c.recv if f.get('event') == 'subagent']
    assert [s['status'] for s in subs[:2]] == ['running', 'running'], subs[:2]
    assert all(s['parent_tool_call_id'] for s in subs), 'parent_tool_call_id missing'
    workers = [f['data'] for f in c.recv if f.get('event') == 'thinking' and f['data'].get('subagent_id')]
    assert len(workers) >= 2, 'worker thinking events should carry subagent_id'
    # a worker's own chip is clickable and seeks the computer panel to that frame
    g.locator('.tool-chip').first.click()
    expect(p.locator('.tool-chip.is-selected')).to_have_count(1)
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Terminal')      # code_exec frame is current
    p.screenshot(path=f'{A.shots}/task-subagents.png')


@test
def preview_port_button_and_iframe(c):
    """preview_port -> `preview` event with the proxy url, an "Open preview" button in the chat and the
    panel's Preview tab loading that url in an iframe."""
    p = c.page; port = 8781
    # The sandbox lives for the length of the run, so the preview is checked mid-run; the two
    # message_notify turns keep the run (and the exposed port) alive while the iframe loads.
    # code_exec + Popen(DEVNULL, start_new_session) detaches the server: a `nohup ... &` inside
    # shell_exec holds the tool's stdout pipe open and the call only returns at the 60 s timeout.
    code = ("import subprocess,sys\n"
            f"subprocess.Popen([sys.executable,'-m','http.server','{port}'],stdin=subprocess.DEVNULL,\n"
            "                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)\n"
            "print('up')")
    start_task(p, script(['code_exec', {'language': 'python', 'code': code}],
                         ['preview_port', {'port': port}],
                         ['message_notify', {'text': 'Preview is up'}],
                         ['message_notify', {'text': 'Have a look'}]))
    pe = []
    for _ in range(300):
        pe = [f['data'] for f in c.recv if f.get('type') == 'event' and f.get('event') == 'preview']
        if pe: break
        p.wait_for_timeout(200)
    assert pe, 'no preview event on the socket'
    sid = p.url.split('#/task/')[1]
    assert pe[0]['url'] == f'/api/v1/preview/{sid}/{port}/', pe[0]
    assert pe[0]['mode'] == 'proxy' and pe[0]['port'] == port, pe[0]
    btn = p.locator('[data-test=open-preview]')
    expect(btn).to_be_visible(timeout=15000)          # step still running: chips are unfolded
    assert str(port) in btn.inner_text(), btn.inner_text()
    btn.click()
    fr = p.locator('[data-test=pc-iframe]')
    expect(fr).to_be_visible(timeout=10000)
    src = fr.get_attribute('src')
    assert '/api/v1/preview/' in src and str(port) in src, src
    expect(p.frame_locator('[data-test=pc-iframe]').locator('body')).to_contain_text('Directory listing', timeout=15000)
    p.screenshot(path=f'{A.shots}/task-preview.png')
    wait_done(p, 90000)


@test
def chat_key_model_selected_syncs_ui(c):
    """A key pasted into the chat is registered by the backend (provider check stubbed for the E2ETEST marker in
    qa/run_backend_slow.py) and its `model_selected{model,model_id,provider,key_last4}` updates the UI at once.
    The plaintext key never appears in the page or localStorage; the bubble shows the mask."""
    p = c.page; key = 'sk-ant-api03-E2ETEST' + 'k' * 24 + 'Q7Zx'
    start_task(p, 'register this api key ' + key)
    expect(p.locator('.notice--done')).to_be_visible(timeout=30000)
    expect(p.locator('[data-test=model-badge]').first).to_have_text('anthropic')   # one per agent message
    pill = p.locator('[data-test=model-pill]')
    expect(pill).to_contain_text('anthropic')
    expect(pill).to_contain_text('claude-sonnet-4-5')
    ms = [f['data'] for f in c.recv if f.get('event') == 'model_selected' and f['data'].get('model_id')]
    assert ms, 'no model_selected with model_id'
    d = ms[0]
    assert d['provider'] == 'anthropic' and d['key_last4'] == 'Q7Zx' and d['model'] == 'anthropic/claude-sonnet-4-5', d
    expect(p.locator('.bubble--user')).to_contain_text('sk-a...Q7Zx')      # masked echo, not the key
    assert key not in p.content(), 'plaintext key rendered in the page'
    assert key not in p.evaluate("JSON.stringify(localStorage)"), 'plaintext key in localStorage'
    assert key not in p.evaluate("JSON.stringify(document.body.innerText)")
    # a later message in the same session is sent with the session's new model_id
    p.fill('.inp input', 'MOCK_SCRIPT: []')
    p.keyboard.press('Enter')
    p.wait_for_timeout(800)
    chats = [f for f in c.sent if f.get('type') == 'chat']
    assert chats[-1].get('model_id') == d['model_id'], chats[-1].get('model_id')


@test
def share_link_creates_a_readonly_replay(c):
    """Share button -> POST /api/v1/sessions/{sid}/share -> #/share/<token> opens read-only for anyone
    (no sign-in, no local task list), the replay bar steps through the recorded events, and revoking the
    token stops the link."""
    p = c.page; sid = start_task(p, 'Write hello')
    wait_done(p)
    p.locator('[data-test=share-btn]').click()
    toast = p.locator('[data-test=share-toast]')
    expect(toast).to_be_visible(timeout=10000)
    link = toast.locator('code').inner_text()
    assert '#/share/' in link, link
    token = link.split('#/share/')[1]
    payload = p.evaluate("t=>fetch('/api/v1/share/'+t).then(r=>r.json())", token)
    assert payload['session']['id'] == sid and payload['count'] > 0, payload

    other = c.ctx.browser.new_context(viewport={'width': 1440, 'height': 900})
    q = other.new_page()
    errs = []
    q.on('pageerror', lambda e: errs.append(str(e)))
    q.goto(BASE + '/#/share/' + token)
    expect(q.locator('[data-test=share-badge]')).to_have_text(re.compile(r'\S'))      # model pill, like the live share page
    expect(q.locator('[data-test=share-title]')).to_have_text('Mock task')
    expect(q.locator('.bubble--user')).to_contain_text('Write hello')
    q.locator('.stepgrp .step').first.click()          # finished steps fold, like the live task view
    expect(q.locator('.tool-chip').first).to_be_visible()
    expect(q.locator('[data-test=task-done]')).to_be_visible()
    assert q.locator('[data-test=rail]').count() == 0
    assert q.locator('.inp input').count() == 0, 'a shared view must not accept messages'
    assert q.locator('[data-test=share-btn]').count() == 0, 'a viewer cannot re-share anonymously'
    # a finished task opens on the "replay completed" card; the header's … button brings the scrubber
    expect(q.locator('[data-test=replay-done]')).to_be_visible()
    q.locator('[data-test=share-more]').click()
    bar = q.locator('[data-test=replay-bar]'); expect(bar).to_be_visible()
    count = q.locator('[data-test=replay-count]').inner_text()
    total = int(count.split('/')[1].strip())
    assert total >= 5, count
    # stepping back removes events from the view; End brings the finished task back
    q.locator('[data-test=replay-back]').click()
    expect(q.locator('[data-test=replay-count]')).to_have_text(f'{total - 1} / {total}')
    box = q.locator('[data-test=replay-track]').bounding_box()
    q.mouse.click(box['x'] + 1, box['y'] + box['height'] / 2)
    expect(q.locator('[data-test=replay-count]')).to_have_text(f'0 / {total}')
    expect(q.locator('.bubble--user')).to_have_count(0)
    q.locator('[data-test=replay-live]').click()
    expect(q.locator('[data-test=replay-done]')).to_be_visible()
    expect(q.locator('.bubble--user')).to_have_count(1)
    expect(q.locator('.notice--done')).to_be_visible()
    # the split header drops Sign in, like the live share page; closing the computer brings it back
    q.locator('[data-test=computer] .pc__x').click()
    expect(q.locator('[data-test=share-signin]')).to_be_visible()
    q.screenshot(path=f'{A.shots}/share-replay.png')
    assert not errs, errs
    other.close()

    # revoking the token stops that link for everyone
    assert p.evaluate("id=>fetch('/api/v1/sessions/'+id+'/share',{method:'DELETE'}).then(r=>r.json())", sid)['shared'] is False
    gone = c.ctx.browser.new_context(viewport={'width': 1440, 'height': 900}).new_page()
    gone.goto(BASE + '/#/share/' + token)
    expect(gone.locator('[data-test=share-error]')).to_be_visible(timeout=10000)
    assert gone.locator('.bubble--user').count() == 0


@test
def image_generation_and_slide_deck_cards(c):
    """generate_image -> `image_generated` -> a real image card (SVG that loads) + the panel's Image tab;
    create_slides_doc -> `artifact` -> a deck preview card with the slide count."""
    p = c.page
    start_task(p, script(['generate_image', {'prompt': 'revenue by channel', 'title': 'Revenue by channel',
                                            'data': {'labels': ['Web', 'App', 'Shop'], 'values': [120, 84, 45]}}],
                         ['create_slides_doc', {'title': 'Q4 Plan',
                                                'content': '## Where we are\n- 12k users\n- 4% paid\n\n## What ships\n- App v2\n- Team workspaces'}]))
    wait_done(p, 120000)
    img = p.locator('[data-test=gen-image]')
    expect(img).to_be_visible(timeout=15000)
    src = img.get_attribute('src')
    assert src.startswith('/api/v1/files/'), src
    assert img.evaluate('e=>e.complete && e.naturalWidth') >= 800, 'the generated image did not load'
    expect(p.locator('[data-test=gen-image-chart]')).to_be_visible()
    card = p.locator('[data-test=deck-card]')
    expect(card).to_be_visible()
    expect(card.locator('[data-test=deck-sub]')).to_have_text('2 slides · HTML')
    expect(card).to_contain_text('Where we are')
    assert card.get_attribute('href').startswith('/api/v1/files/'), card.get_attribute('href')
    evs = [f['event'] for f in c.recv if f.get('type') == 'event']
    for name in ('image_generated', 'artifact'):
        assert name in evs, (name, evs[-10:])
    art = [f['data'] for f in c.recv if f.get('event') == 'artifact'][0]
    assert art['kind'] == 'slides' and art['slides'] == 2 and art['preview']['title'] == 'Where we are', art
    # the deck itself is a real page with both slides
    deck = p.evaluate("u=>fetch(u).then(r=>r.text())", card.get_attribute('href'))
    assert deck.count('<section class="slide') == 2 and 'Team workspaces' in deck
    # its chip selects the panel's Image tab (the finished step is folded, like every completed step)
    p.locator('.stepgrp .step').first.click()
    p.locator('.tool-chip', has_text='Creating image').click()
    expect(p.locator('[data-test=pc-tool]')).to_have_text('Image')
    expect(p.locator('[data-test=pc-image-img]')).to_be_visible()
    p.screenshot(path=f'{A.shots}/task-image-deck.png')


@test
def live_view_take_control_drives_the_page(c):
    """Take control on the live browser: local mode has no desktop, so clicks and typing are posted to
    /api/v1/sandbox/{sid}/input and each answer repaints the frame."""
    p = c.page
    start_task(p, script(['browser_navigate', {'url': 'https://example.com'}],
                         ['message_notify', {'text': 'Reading the page'}],
                         ['message_notify', {'text': 'Still reading'}],
                         ['message_notify', {'text': 'Almost done'}]))
    tc = p.locator('[data-test=take-control]')
    expect(tc).to_be_visible(timeout=90000)
    tc.click()
    expect(p.locator('[data-test=live-control]')).to_be_visible()
    surface = p.locator('[data-test=live-surface]')
    expect(surface).to_be_visible(timeout=20000)
    expect(p.locator('[data-test=live-mode]')).to_have_text('Live view')
    frame = p.locator('[data-test=live-frame]')
    expect(frame).to_be_visible()
    before = frame.get_attribute('src')
    box = frame.bounding_box()
    p.mouse.click(box['x'] + box['width'] * .5, box['y'] + box['height'] * .9)
    changed = False
    for _ in range(40):
        if p.locator('[data-test=live-frame]').get_attribute('src') != before:
            changed = True; break
        p.wait_for_timeout(250)
    assert changed, 'a take-control click did not come back with a new frame'
    inputs = [u for u in c.requests if '/api/v1/sandbox/' in u and u.endswith('/input')]
    assert inputs, 'no input request reached the backend'
    p.fill('[data-test=live-type]', 'hello')
    p.keyboard.press('Enter')
    for _ in range(40):
        if len([u for u in c.requests if '/api/v1/sandbox/' in u and u.endswith('/input')]) >= 3:
            break
        p.wait_for_timeout(250)
    assert len([u for u in c.requests if '/api/v1/sandbox/' in u and u.endswith('/input')]) >= 3, c.requests[-5:]
    p.screenshot(path=f'{A.shots}/task-live-view.png')
    p.locator('[data-test=live-stop]').click()
    assert p.locator('[data-test=live-control]').count() == 0
    expect(p.locator('[data-test=take-control]')).to_be_visible()

@test
def mobile_task_layout(c):
    """A real (mock-model) task on a phone: nothing wider than the screen at 390 and 393 CSS px, DPR 3."""
    UA = ('Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) '
          'Version/17.0 Mobile/15E148 Safari/604.1')
    JS = """() => { const R = e => { if (!e) return null; const b = e.getBoundingClientRect(); return {x: b.x, right: b.right, w: b.width} };
      const q = s => document.querySelector(s); const de = document.documentElement;
      const wide = [...document.querySelectorAll('body *')].filter(e => e.getBoundingClientRect().right > de.clientWidth + 1
        && !e.closest('.chat__scroll pre, .chat__scroll table')).length;
      return {sw: de.scrollWidth, cw: de.clientWidth, wide, header: R(q('[data-test=task-header]')), chat: R(q('[data-test=chat-col]')),
              composer: R(q('[data-test=task-composer]')), bubble: R(q('.bubble--user')), computer: R(q('[data-test=computer]')),
              done: R(q('.notice--done'))} }"""
    for w, h in ((390, 844), (393, 852)):
        ctx = c.ctx.browser.new_context(viewport={'width': w, 'height': h}, device_scale_factor=3, is_mobile=True,
                                        has_touch=True, user_agent=UA)
        try:
            p = ctx.new_page(); errs = []
            p.on('pageerror', lambda e: errs.append(str(e)))
            p.goto(BASE + '/#/'); p.fill('textarea', 'Write hello'); p.locator('button.send').tap()
            p.wait_for_url(re.compile(r'#/task/'))
            expect(p.locator('.notice--done')).to_be_visible(timeout=40000)
            for where in ('top', 'tail'):
                p.evaluate("w => { const s = document.querySelector('.chat__scroll'); if (s) s.scrollTop = w === 'top' ? 0 : s.scrollHeight }", where)
                p.wait_for_timeout(200)
                d = p.evaluate(JS); tag = f'{w}x{h} {where}'
                assert d['sw'] == d['cw'] == w, f'{tag}: horizontal overflow {d}'
                assert d['wide'] == 0, f'{tag}: {d["wide"]} elements wider than the screen'
                for k in ('header', 'chat', 'composer', 'bubble'):
                    assert d[k] and d[k]['x'] >= 0 and d[k]['right'] <= w + 1, f'{tag}: {k} outside the screen {d[k]}'
                assert d['computer'] is None, f'{tag}: computer panel must start closed on a phone'
            assert d['done'] and d['done']['w'] <= w, f'{w}x{h}: done row {d["done"]}'
            assert not errs, f'{w}x{h}: page errors {errs}'
            p.screenshot(path=f'{A.shots}/e2e-mobile-task-{w}.png')
        finally:
            ctx.close()


def open_personal(page, view, mobile):
    page.goto(BASE + '/#/')
    if mobile:
        if view == 'upgrade':
            page.locator('[data-test=connect-model]').click()
        elif view == 'recovery':
            page.get_by_role('button', name='계정 복구').click()
        elif view == 'computer':
            page.get_by_role('button', name='Manus에서 Computer Use 활성화').click()
        else:
            page.locator('[data-test=burger]').click()
            drawer = page.locator('[data-test=drawer]')
            if view == 'settings':
                drawer.get_by_role('link', name='Settings', exact=False).or_(drawer.get_by_role('link', name='설정', exact=False)).click()
            elif view == 'referrals':
                drawer.locator('[data-test=invite]').click()
            else:
                drawer.get_by_role('button', name={'skills': '플러그인 및 스킬', 'automations': '자동화'}[view]).click()
    else:
        rail = page.locator('[data-test=rail]')
        if view in ('skills', 'automations', 'computer'):
            rail.locator('[data-k=' + {'skills': 'plugins', 'automations': 'auto', 'computer': 'browser'}[view] + ']').click()
        else:
            rail.locator('.avatar').click()
            if view != 'settings':
                page.locator('[data-test=settings-tab-account]').click()
                page.locator('[data-test=open-' + view + ']').click()
    dialog = page.locator('.settings-dialog')
    expect(dialog).to_be_visible()
    assert dialog.evaluate('d => d.matches(":modal")')
    assert dialog.evaluate('d => d.getBoundingClientRect().width') == (393 if mobile else 1152 if view == 'settings' else 640)
    if mobile:
        assert dialog.evaluate('d => d.getBoundingClientRect().height') == 695
    if view != 'settings':
        expect(dialog.locator('[data-test=feature-' + view + ']')).to_be_visible()
    return dialog


def personal_pair(c, view, exercise):
    folder = os.path.join(A.shots, 'settings-15')
    os.makedirs(folder, exist_ok=True)
    for mobile in (False, True):
        size = {'width': 393, 'height': 695} if mobile else {'width': 1440, 'height': 900}
        ctx = c.ctx.browser.new_context(viewport=size, device_scale_factor=3 if mobile else 1, is_mobile=mobile,
                                        has_touch=mobile, locale='ko-KR', color_scheme='dark',
                                        permissions=['clipboard-read', 'clipboard-write'])
        try:
            page = ctx.new_page()
            page.on('pageerror', lambda e: c.errors.append(str(e)))
            dialog = open_personal(page, view, mobile)
            expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
            expect(page.locator('html')).to_have_attribute('lang', 'ko')
            expect(dialog.get_by_text('불러오는 중…')).to_have_count(0)
            page.screenshot(path=f'{folder}/{view}-{"phone" if mobile else "desktop"}.png', animations='disabled')
            if mobile:
                exercise(page, dialog)
        finally:
            ctx.close()


@test
def personal_settings_tabs(c):
    def exercise(page, dialog):
        expect(dialog.get_by_role('heading', name='설정')).to_be_visible()
        for key, title in [('account', '계정'), ('personalization', '개인화'), ('skills', '스킬'), ('shortcuts', '단축키'), ('help', '도움말'), ('general', '일반')]:
            dialog.locator('[data-test=settings-tab-' + key + ']').click()
            expect(dialog.get_by_role('heading', name=title, exact=True)).to_be_visible()
        dialog.get_by_role('button', name='라이트').click()
        expect(page.locator('html')).to_have_attribute('data-theme', 'light')
        dialog.get_by_role('button', name='자동').click()
        expect(page.locator('html')).to_have_attribute('data-theme', 'dark')
        dialog.get_by_label('언어').select_option('en')
        expect(dialog.get_by_role('heading', name='General')).to_be_visible()
        dialog.get_by_label('Language').select_option('system')
        expect(dialog.get_by_role('heading', name='일반')).to_be_visible()
        page.keyboard.press('Escape')
        expect(dialog).not_to_be_visible()
    personal_pair(c, 'settings', exercise)


@test
def personal_upgrade_comparison(c):
    def exercise(page, dialog):
        expect(dialog.get_by_role('heading', name='플랜 비교')).to_be_visible()
        assert dialog.locator('.settings-card').count() == 3
        requests = []
        page.on('request', lambda request: requests.append(request.url))
        dialog.get_by_role('button', name='플랜 선택').first.click()
        expect(dialog.get_by_role('status')).to_have_text('개인용 버전에서는 결제가 없습니다')
        assert not requests
        dialog.get_by_role('button', name='모델 연결').click()
        expect(dialog.locator('[data-test=api-key]')).to_have_attribute('type', 'password')
    personal_pair(c, 'upgrade', exercise)


@test
def personal_recovery_persists(c):
    def exercise(page, dialog):
        dialog.get_by_label('복구 이메일').fill('fixture@example.invalid')
        dialog.get_by_label('백업 코드').fill('placeholder-code')
        dialog.get_by_role('button', name='저장', exact=True).click()
        expect(dialog.get_by_role('status')).to_have_text('복구 정보를 등록했습니다')
        page.reload()
        page.get_by_role('button', name='계정 복구').click()
        expect(dialog.get_by_text('복구 정보를 등록했습니다')).to_be_visible()
        expect(dialog.get_by_label('복구 이메일')).to_have_value('')
        expect(dialog.get_by_label('백업 코드')).to_have_value('')
    personal_pair(c, 'recovery', exercise)


@test
def personal_referral_link_and_local_credits(c):
    def exercise(page, dialog):
        dialog.get_by_role('button', name='초대 링크 만들기').click()
        link = dialog.get_by_role('textbox', name='초대 링크').first
        expect(link).to_be_visible()
        invite = link.input_value()
        balance = int(dialog.locator('[data-test=credit-balance]').inner_text().replace(',', ''))
        dialog.get_by_role('button', name='복사', exact=True).first.click()
        expect(dialog.get_by_role('button', name='복사했습니다')).to_be_visible()
        assert page.evaluate('navigator.clipboard.readText()') == invite
        for result in ('초대를 수락했습니다', '이미 수락한 초대입니다'):
            page.goto(invite)
            dialog.get_by_role('button', name='초대 수락').click()
            expect(dialog.get_by_role('status')).to_have_text(result)
            dialog.locator('[data-test=settings-close]').click()
            expect(dialog).not_to_be_visible()
        page.locator('[data-test=burger]').click()
        page.locator('[data-test=invite]').click()
        expect(dialog.locator('[data-test=credit-balance]')).to_have_text(f'{balance + 2500:,}')
    personal_pair(c, 'referrals', exercise)


@test
def personal_skills_upload_and_toggle(c):
    def exercise(page, dialog):
        name = f'format-{time.time_ns()}.md'
        with page.expect_file_chooser() as file_chooser:
            dialog.get_by_role('button', name='스킬 업로드').click()
        file_chooser.value.set_files({'name': name, 'mimeType': 'text/markdown', 'buffer': b'Use short paragraphs.'})
        switch = dialog.get_by_role('switch', name=name)
        expect(switch).to_have_attribute('aria-checked', 'false')
        switch.click()
        expect(switch).to_have_attribute('aria-checked', 'true')
        dialog.locator('[data-test=settings-close]').click()
        page.locator('[data-test=burger]').click()
        page.get_by_role('button', name='플러그인 및 스킬').click()
        expect(switch).to_have_attribute('aria-checked', 'true')
        switch.click()
        expect(switch).to_have_attribute('aria-checked', 'false')
    personal_pair(c, 'skills', exercise)


@test
def personal_automation_create_and_pause(c):
    def exercise(page, dialog):
        title = f'Scheduled fixture {time.time_ns()}'
        dialog.get_by_label('작업 지시').fill(title)
        dialog.get_by_label('첫 실행').fill((datetime.now() + timedelta(days=1)).strftime('%Y-%m-%dT%H:%M'))
        dialog.get_by_label('반복').select_option('86400')
        page.evaluate("localStorage.setItem('model_id', 'fixture-model-id')")
        with page.expect_request(lambda request: request.url.endswith('/api/v1/schedules') and request.method == 'POST') as created:
            dialog.get_by_role('button', name='예약 작업 만들기').click()
        assert created.value.post_data_json['model_id'] == 'fixture-model-id'
        switch = dialog.get_by_role('switch', name=title)
        expect(switch).to_have_attribute('aria-checked', 'true')
        for state in ('false', 'true', 'false'):
            switch.click()
            expect(switch).to_have_attribute('aria-checked', state)
    personal_pair(c, 'automations', exercise)


@test
def personal_computer_use_setting(c):
    def exercise(page, dialog):
        switch = dialog.get_by_role('switch', name='Computer Use')
        expect(switch).to_have_attribute('aria-checked', 'true')
        switch.click()
        expect(switch).to_have_attribute('aria-checked', 'false')
        assert page.request.get(BASE + '/api/v1/settings').json()['computer_use'] is False
        switch.click()
        expect(switch).to_have_attribute('aria-checked', 'true')
        assert page.request.get(BASE + '/api/v1/settings').json()['computer_use'] is True
    personal_pair(c, 'computer', exercise)


@test
def personal_automation_opens_last_run(c):
    page = c.page
    sid = '1234567890abcdef'
    page.route('**/api/v1/schedules', lambda route: route.fulfill(json=[
        {'id': 'scheduled-fixture', 'prompt': 'One-time fixture', 'interval_seconds': 0,
         'enabled': 0, 'last_session_id': sid},
    ]))
    page.goto(BASE + '/#/')
    page.locator('[data-k=auto]').click()
    dialog = page.locator('.settings-dialog')
    link = dialog.get_by_role('link', name='Last run')
    expect(link).to_have_attribute('href', f'#/task/{sid}', timeout=3000)
    expect(dialog.get_by_role('switch', name='One-time fixture')).to_be_disabled()
    link.click()
    expect(dialog).not_to_be_visible()
    expect(page.locator('[data-test=task-header]')).to_be_visible()
    assert page.url.endswith(f'#/task/{sid}')


def main():
    res = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        for t in TESTS:
            if A.k and A.k not in t.__name__: continue
            c = Ctx(b); t0 = time.time()
            try:
                t(c)
                errs = [e for e in c.errors if 'WebSocket' not in e and not (t.__name__ == 'model_settings' and 'status of 400' in e)]  # the 400 is the expected key rejection
                assert not errs, f'console errors: {errs}'
                res.append((t.__name__, 'PASS', '')); print(f'PASS {t.__name__} ({time.time()-t0:.1f}s)', flush=True)
            except Exception as e:
                try: c.page.screenshot(path=f'{A.shots}/FAIL-{t.__name__}.png')
                except Exception: pass
                msg = (str(e).splitlines() or [''])[0][:300] + '\n' + ''.join(traceback.format_exc().splitlines(True)[-4:-1])
                if os.environ.get('E2E_VERBOSE'):
                    print(traceback.format_exc(), flush=True)
                res.append((t.__name__, 'FAIL', msg)); print(f'FAIL {t.__name__} ({time.time()-t0:.1f}s): {msg}', flush=True)
            finally: c.close()
        b.close()
    f = sum(r[1] == 'FAIL' for r in res); print(f'\nSUMMARY: {len(res)-f} passed, {f} failed of {len(res)}')
    sys.exit(f)
main()
