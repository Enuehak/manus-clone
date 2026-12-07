"""Playwright e2e for the frontend against the real backend (MODEL=mock via qa/run_backend_slow.py).
Usage: python qa/e2e_test.py [--base http://localhost:5173] [--preview http://localhost:4173] [-k name]
Prereqs: backend on :8000, `npx vite` on :5173 (dev, proxies /api), `npx vite preview` on :4180 (dist, demo test).
Preferred: `sh qa/run_all.sh` -- it also starts qa/fixtures/serve.py and exports SEARCH_ENDPOINT, so
web_search runs the real parser against the local fixture; browser_navigate/web_fetch use https://example.com.
Prints PASS/FAIL per test and a summary; exit code = number of failures."""
import json, os, re, sys, time, traceback, argparse
from datetime import datetime, timedelta
from urllib.parse import quote

from playwright.sync_api import sync_playwright, expect

ap = argparse.ArgumentParser(); ap.add_argument('--base', default='http://localhost:5173'); ap.add_argument('--preview', default='http://localhost:4180')
ap.add_argument('-k', default=''); ap.add_argument('--shots', default=os.path.join(os.path.dirname(os.path.abspath(__file__)), 'screens')); A = ap.parse_args()
BASE = A.base
TESTS = []
ACK = __import__('re').compile(r'Got it|On it|Sure, working on')  # the instant acknowledgement names the request

def test(f): TESTS.append(f); return f

class Ctx:
    def __init__(s, browser):
        s.ctx = browser.new_context(viewport={'width': 1440, 'height': 900})
        assert s.ctx.request.post(BASE + '/api/session').ok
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

def script(*steps, ensure_ascii=True):
    """A prompt the mock model runs as a fixed tool sequence (backend/app/llm.py MOCK_SCRIPT).
    The planner answers with one step ("Run scripted tools") and each LLM turn calls the next entry."""
    return 'Run this task. MOCK_SCRIPT: ' + json.dumps([list(s) for s in steps], ensure_ascii=ensure_ascii)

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
    expect(p.locator('.row--agent .md').first).to_contain_text(ACK, timeout=5000)  # bug (1)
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
    assert p.locator('.row--agent .md', has_text=ACK).count() == 1, 'duplicate ack'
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
    assert p.locator('.row--agent .md', has_text=ACK).count() == 1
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
    expect(p.locator('.row--agent .md').first).to_contain_text(ACK, timeout=6000)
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
    (no sign-in, no local task list), the replay card replays the recorded events, and revoking the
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
    # The header menu is separate from replay. The computer panel owns the recording timeline.
    expect(q.locator('[data-test=replay-done]')).to_be_visible()
    q.locator('[data-test=share-more]').click()
    expect(q.get_by_role('menuitem', name='Report')).to_be_visible()
    q.keyboard.press('Escape')
    expect(q.get_by_role('menuitem', name='Report')).to_have_count(0)
    q.locator('[data-test=panel-open]').click()
    panel = q.locator('[data-test=computer]')
    track = panel.get_by_role('slider')
    expect(track).to_be_visible()
    track.press('Home')
    expect(track).to_have_attribute('aria-valuenow', '1')
    panel.locator('[data-test=pc-maximize]').click()
    expect(panel.locator('[data-test=pc-maximize]')).to_have_attribute('aria-label', 'Restore')
    panel.locator('[data-test=pc-maximize]').click()
    panel.locator('[data-test=pc-hide]').click()
    expect(q.locator('[data-test=share-signin]')).to_be_visible()
    q.locator('[data-test=share-files]').click()
    dialog = q.get_by_role('dialog', name='Files in this task')
    expect(dialog).to_be_visible()
    dialog.get_by_role('button', name='Images').click()
    expect(dialog.get_by_role('button', name='Images')).to_have_attribute('aria-pressed', 'true')
    q.keyboard.press('Escape')
    expect(dialog).to_have_count(0)
    q.locator('[data-test=replay-again]').click()
    bar = q.locator('[data-test=replay-bar]'); expect(bar).to_be_visible()
    expect(q.locator('[data-test=task-done]')).to_have_count(0)
    q.locator('[data-test=replay-live]').click()
    expect(q.locator('[data-test=replay-done]')).to_be_visible()
    expect(q.locator('.bubble--user')).to_have_count(1)
    expect(q.locator('.notice--done')).to_be_visible()
    # the split header drops Sign in, like the live share page; closing the computer brings it back
    q.locator('[data-test=panel-open]').click()
    expect(q.locator('[data-test=share-signin]')).to_be_hidden()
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
def share_locates_generated_files_in_chat(c):
    p = c.page
    url = '/api/v1/share/test-locate'
    p.route('**' + url, lambda route: route.fulfill(json={'events': [
        {'event': 'message', 'data': {'role': 'assistant', 'content': 'Generated files'}},
        {'event': 'artifact', 'data': {'title': 'Test deck', 'kind': 'slides', 'url': url + '/files/deck',
                                      'filename': 'deck.html', 'mime': 'text/html'}},
        {'event': 'image_generated', 'data': {'title': 'Test chart', 'kind': 'chart', 'url': url + '/files/chart',
                                             'mime': 'image/svg+xml'}},
        {'event': 'message', 'data': {'role': 'assistant', 'content': '\n\n'.join(['Later content'] * 90)}},
        {'event': 'done', 'data': {}},
    ]}))
    p.route('**' + url + '/files/chart', lambda route: route.fulfill(
        content_type='image/svg+xml', body='<svg xmlns="http://www.w3.org/2000/svg" width="400" height="400"/>'))
    p.goto(BASE + '/#/share/test-locate')
    for name, selector in [('Test deck', 'deck-card'), ('Test chart', 'gen-image-chart')]:
        card = p.locator(f'[data-test={selector}]')
        expect(card).to_be_visible()
        p.locator('.chat__scroll').evaluate('e => { e.scrollTop = e.scrollHeight }')
        expect(card).not_to_be_in_viewport()
        p.locator('[data-test=share-files]').click()
        p.locator('.fditem').filter(has_text=name).get_by_role('button', name='More', exact=True).click()
        p.get_by_role('button', name='Locate in chat').click()
        expect(p.get_by_role('dialog')).to_have_count(0)
        expect(card).to_be_in_viewport()


@test
def share_file_tabs_keep_panel_controls_visible(c):
    p = c.page
    p.goto(BASE + '/?demo=1#/share/demo')
    p.locator('[data-test=share-files]').click()
    names = p.locator('.fdname').all_text_contents()
    assert len(names) == 4
    for i, name in enumerate(names):
        if i:
            p.locator('.pc__fhead').get_by_role('button', name='Files in this task').click()
        p.locator('.fdrow').filter(has_text=name).click()
    expect(p.locator('.pc__filetab')).to_have_count(4)
    expect(p.get_by_role('button', name=f'Close: {names[-1]}', exact=True)).to_be_in_viewport(ratio=1)
    for control in ('pc-maximize', 'pc-hide'):
        expect(p.locator(f'[data-test={control}]')).to_be_in_viewport(ratio=1)
    p.locator('[data-test=pc-maximize]').click()
    expect(p.locator('[data-test=pc-maximize]')).to_have_attribute('aria-label', 'Restore')
    p.locator('[data-test=pc-hide]').click()
    expect(p.locator('[data-test=computer]')).to_have_count(0)


@test
def share_zoom_keeps_image_edges_reachable(c):
    p = c.page
    p.goto(BASE + '/?demo=1#/share/demo')
    p.locator('[data-test=share-files]').click()
    p.locator('.fdrow').filter(has_text='sentiment_dashboard.png').click()
    for _ in range(6):
        p.get_by_role('button', name='Zoom in').click()
    expect(p.get_by_role('button', name='250%')).to_be_visible()
    edges = p.locator('.pc__photocanvas').evaluate("""e => {
        const view = e.getBoundingClientRect()
        const img = e.querySelector('img')
        e.scrollTo(0, 0)
        const start = img.getBoundingClientRect()
        e.scrollTo(e.scrollWidth, e.scrollHeight)
        const end = img.getBoundingClientRect()
        return {left: start.left - view.left, top: start.top - view.top,
                right: view.right - end.right, bottom: view.bottom - end.bottom,
                x: e.scrollLeft, y: e.scrollTop}
    }""")
    assert edges['x'] > 0 and edges['y'] > 0, edges
    assert min(edges['left'], edges['top'], edges['right'], edges['bottom']) >= -1, edges


@test
def share_html_preview_opens_citations_in_a_new_tab(c):
    p = c.page
    url = '/api/v1/share/test-citations'
    p.route('**' + url, lambda route: route.fulfill(json={'events': [
        {'event': 'artifact', 'data': {'title': 'Cited report', 'kind': 'doc', 'url': url + '/files/report',
                                      'filename': 'report.html', 'mime': 'text/html'}},
        {'event': 'done', 'data': {}},
    ]}))
    p.route('**' + url + '/files/report', lambda route: route.fulfill(content_type='text/html',
        body='<!doctype html><h1>Report</h1><a href="../refs/article">Reference</a>'))
    c.ctx.route('**' + url + '/refs/article', lambda route: route.fulfill(content_type='text/html',
        headers={'X-Frame-Options': 'DENY'}, body='<h1>Reference article</h1>'))
    p.goto(BASE + '/#/share/test-citations')
    p.locator('[data-test=share-files]').click()
    p.locator('.fdrow').filter(has_text='Cited report').click()
    preview = p.locator('iframe[data-test=pc-file-preview]')
    expect(preview).to_have_attribute('sandbox', 'allow-popups allow-popups-to-escape-sandbox')
    with p.expect_popup() as popup:
        preview.content_frame.get_by_role('link', name='Reference').click()
    expect(popup.value.get_by_role('heading', name='Reference article')).to_be_visible()
    assert popup.value.evaluate('window.opener === null')
    expect(preview.content_frame.get_by_role('heading', name='Report')).to_be_visible()


@test
def image_generation_and_slide_deck_cards(c):
    """generate_image -> `image_generated` -> a real image card (SVG that loads) + the panel's Image tab;
    create_slides_doc -> `artifact` -> a deck preview card with the slide count."""
    p = c.page
    sid = start_task(p, script(['generate_image', {'prompt': 'revenue by channel', 'title': 'Revenue by channel',
                                            'data': {'labels': ['Web', 'App', 'Shop'], 'values': [120, 84, 45]}}],
                         ['create_slides_doc', {'title': 'Q4 Plan',
                                                'content': '## Where we are\n- 12k users\n- 4% paid\n\n## What ships\n- App v2\n- Team workspaces'}],
                         ['create_slides_doc', {'kind': 'doc', 'title': 'Q4 Report', 'content': '# Quarterly results'}]))
    wait_done(p, 120000)
    img = p.locator('[data-test=gen-image]')
    expect(img).to_be_visible(timeout=15000)
    src = img.get_attribute('src')
    assert src.startswith('/api/v1/files/'), src
    assert img.evaluate('e=>e.complete && e.naturalWidth') >= 800, 'the generated image did not load'
    expect(p.locator('[data-test=gen-image-chart]')).to_be_visible()
    card = p.locator('[data-test=deck-card]', has_text='Q4 Plan')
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

    token = p.evaluate("sid => fetch('/api/v1/sessions/'+sid+'/share', {method: 'POST'}).then(r=>r.json()).then(j=>j.token)",
                       sid)
    share_api = f'/api/v1/share/{token}'
    payload = p.evaluate('url => fetch(url).then(r=>r.json())', share_api)
    image = next(f for f in payload['files'] if f['mime'].startswith('image/'))
    slides, doc = [f for f in payload['files'] if f['mime'].startswith('text/html')]
    assert len(payload['files']) == 3
    assert not any(e['data'].get('attachments') for e in payload['events'])
    labels = {e['data']['url']: e['data']['title'] for e in payload['events']
              if e['event'] in ('artifact', 'image_generated')}
    mobile = c.ctx.browser.new_context(viewport={'width': 393, 'height': 695}, is_mobile=True, has_touch=True, locale='ko-KR')
    try:
        q = mobile.new_page()
        def open_files():
            q.goto(BASE + '/#/share/' + token)
            expect(q.locator('[data-test=replay-done]')).to_be_visible()
            q.locator('[data-test=share-more]').tap()
            q.locator('[data-test=share-header]').get_by_role('button', name='모든 파일 보기', exact=True).tap()
            dialog = q.locator('[data-test=files-dialog]')
            expect(dialog).to_be_visible()
            return dialog

        for file, heading in ((slides, 'Where we are'), (doc, 'Quarterly results')):
            dialog = open_files()
            assert dialog.locator('.fdrow').count() == 3, dialog.inner_text()
            dialog.locator('.fdrow', has_text=labels[file['url']]).tap()
            frame = q.frame_locator('iframe[data-test=pc-file-preview]')
            rendered = frame.get_by_role('heading', name=heading)
            expect(rendered).to_be_visible()
            if file == slides:
                rendered.tap()
                second_slide = frame.get_by_role('heading', name='What ships')
                expect(second_slide).to_be_visible()
                q.set_viewport_size({'width': 800, 'height': 695})
                expect(q.locator('[data-test=pc]')).not_to_have_class(re.compile(r'\bpc--sheet\b'))
                expect(q.locator('[data-test=pc-editor]')).to_be_hidden(timeout=2000)
                expect(second_slide).to_be_visible()
                q.set_viewport_size({'width': 393, 'height': 695})
                expect(q.locator('[data-test=pc]')).to_have_class(re.compile(r'\bpc--sheet\b'))
                expect(second_slide).to_be_visible()
            q.screenshot(path=f'{A.shots}/mobile-share-{file["name"]}.png')
            q.locator('[data-test=pc-hide]').tap()

        dialog = open_files()
        dialog.locator('.fdrow', has_text=labels[image['url']]).tap()
        opened = q.locator('[data-test=pc-image-img]')
        expect(opened).to_be_visible()
        q.wait_for_function("() => document.querySelector('[data-test=pc-image-img]')?.naturalWidth > 0")

        # A file repeated as a message attachment keeps its label and appears only once.
        payload['events'].append({'event': 'agent_message', 'data': {'attachments': [
            {'filename': image['name'], 'asset': image['url'], 'title': 'Attached chart', 'type': 'image'}
        ]}})
        q.route('**' + share_api, lambda route: route.fulfill(json=payload))
        q.goto('about:blank')
        dialog = open_files()
        assert dialog.locator('.fdrow').count() == 3, dialog.inner_text()
        expect(dialog.locator('.fdrow', has_text='Attached chart')).to_be_visible()
    finally:
        mobile.close()

    p.locator('[data-test=share-btn]').click()
    link = p.locator('[data-test=share-toast] code').inner_text()
    p.goto(BASE + '/#/share/' + link.split('#/share/')[1])
    p.locator('[data-test=share-files]').click()
    p.locator('.fdrow').filter(has_text='Q4 Plan').click()
    preview = p.locator('iframe[data-test=pc-file-preview]')
    expect(preview).to_have_attribute('sandbox', 'allow-popups allow-popups-to-escape-sandbox allow-scripts')
    deck = preview.content_frame
    expect(deck.get_by_role('heading', name='Where we are')).to_be_visible()
    box = preview.bounding_box()
    p.mouse.click(box['x'] + box['width'] * .8, box['y'] + box['height'] * .5)
    expect(deck.get_by_role('heading', name='What ships')).to_be_visible()

@test
def live_view_take_control_drives_the_page(c):
    """Take control on the live browser: local mode has no desktop, so clicks and typing are posted to
    /api/v1/sandbox/{sid}/input and each answer repaints the frame."""
    p = c.page
    sid = start_task(p, script(['browser_navigate', {'url': 'https://example.com'}],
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
    busy = p.locator('[data-test=live-control] .lc__busy')
    expect(busy).to_be_hidden()
    before = frame.get_attribute('src')
    box = frame.bounding_box()
    def input_action(action):
        return lambda r: (r.url == f'{BASE}/api/v1/sandbox/{sid}/input'
                          and r.request.method == 'POST' and r.request.post_data_json['action'] == action)

    with p.expect_response(input_action('click')) as click:
        p.mouse.click(box['x'] + box['width'] * .5, box['y'] + box['height'] * .9)
    assert click.value.ok
    screenshot = click.value.json()['screenshot_url']
    assert screenshot != before, 'a take-control click did not come back with a new frame'
    expect(frame).to_have_attribute('src', screenshot)
    inputs = [u for u in c.requests if '/api/v1/sandbox/' in u and u.endswith('/input')]
    assert inputs, 'no input request reached the backend'
    expect(busy).to_be_hidden()
    p.fill('[data-test=live-type]', 'hello')
    with p.expect_response(input_action('key')) as key, p.expect_response(input_action('type')) as typing:
        p.keyboard.press('Enter')
    assert typing.value.ok and typing.value.request.post_data_json['text'] == 'hello'
    assert key.value.ok and key.value.request.post_data_json['key'] == 'Enter'
    assert len([u for u in c.requests if '/api/v1/sandbox/' in u and u.endswith('/input')]) >= 3, c.requests[-5:]
    p.screenshot(path=f'{A.shots}/task-live-view.png')
    p.locator('[data-test=live-stop]').click()
    assert p.locator('[data-test=live-control]').count() == 0
    expect(p.locator('[data-test=take-control]')).to_be_visible()

# 39 chars, Gemini shape; accepted only by the stub verifier. Unique per run: a key whose placement is
# already saved does not re-open the picker.
GEMINI_FAKE = 'AIzaSy' + 'E2ETEST' + ('%022d' % time.time_ns())[-22:] + 'k9Qz'
REC = {'fast': 'gemini-2.5-flash-lite', 'balanced': 'gemini-2.5-flash', 'deep': 'gemini-2.5-pro'}

@test
def model_picker_opens_saves_and_survives_reload(c):
    """Pasting a (fake) key registers it and `model_choices` opens the model picker by itself: provider, masked
    key, searchable chat models, one recommended model per thinking depth. "Use these" stores the placement
    (PUT /api/models/{id}/tiers) and the header chip, the thinking picker, Settings and a reload all show it."""
    p = c.page; key = GEMINI_FAKE
    start_task(p, 'register this api key ' + key)
    dlg = p.locator('[data-test=model-picker]')
    expect(dlg).to_be_visible(timeout=30000)                       # opened without a click
    ch = [f['data'] for f in c.recv if f.get('event') == 'model_choices']
    assert len(ch) == 1 and ch[0]['provider'] == 'gemini' and ch[0]['key_last4'] == 'k9Qz', ch
    assert ch[0]['recommended'] == REC and len(ch[0]['models']) == 6, ch[0]   # 10 listed, 4 cannot chat
    expect(p.locator('[data-test=mp-key]')).to_contain_text('Google Gemini')
    expect(p.locator('[data-test=mp-key]')).to_contain_text('····k9Qz')
    expect(p.locator('#mp-title')).to_have_text('Choose models')
    expect(p.locator('.mp__opt')).to_have_count(6)
    for tier, m in REC.items():
        expect(p.locator(f'.mp__tier[data-tier={tier}] [data-test=mp-tier-model]')).to_have_text(m)
    # motion: backdrop 200ms, body 240ms cubic-bezier(0.23,1,0.32,1)
    css = p.evaluate("""() => { const v = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
        return [v('--dur-mask'), v('--dur-dialog')] }""")
    assert css == ['200ms', '240ms'], css
    # keyboard: focus starts on the default button, Tab never leaves the dialog
    assert p.evaluate("document.activeElement.dataset.test") == 'mp-save'
    for _ in range(14):
        p.keyboard.press('Tab')
        assert p.evaluate("!!document.activeElement.closest('.mp__body')"), 'focus left the dialog'
    p.keyboard.press('Shift+Tab')
    assert p.evaluate("!!document.activeElement.closest('.mp__body')")
    # Esc closes; the chat card re-opens it
    p.keyboard.press('Escape'); expect(dlg).to_have_count(0)
    card = p.locator('[data-test=model-card]')
    expect(card).to_have_attribute('data-saved', '0')
    p.click('[data-test=model-card-open]'); expect(dlg).to_be_visible()
    # search + change the deep model; Enter in the search box takes the first match
    p.click('.mp__tier[data-tier=deep]')
    p.fill('[data-test=mp-search]', 'zzz'); expect(p.locator('[data-test=mp-empty]')).to_be_visible()
    p.fill('[data-test=mp-search]', '3 pro'); expect(p.locator('.mp__opt')).to_have_count(1)
    p.keyboard.press('Enter')
    expect(p.locator('.mp__tier[data-tier=deep] [data-test=mp-tier-model]')).to_have_text('gemini-3-pro-preview')
    p.screenshot(path=f'{A.shots}/e2e-model-picker-1440.png')
    # Enter on the default button saves
    p.locator('[data-test=mp-save]').focus(); p.keyboard.press('Enter')
    expect(dlg).to_have_count(0)
    want = {**REC, 'deep': 'gemini-3-pro-preview'}
    expect(card).to_have_attribute('data-saved', '1')
    mid = ch[0]['model_id']
    assert p.evaluate("localStorage.getItem('model_id')") == mid
    got = p.evaluate("id => fetch('/api/models/' + id + '/tiers').then(r => r.json())", mid)
    assert got['tiers'] == want, got
    p.wait_for_timeout(300)
    assert [f['data']['tiers'] for f in c.recv if f.get('event') == 'model_tiers'] == [want]
    pill = p.locator('[data-test=model-pill]')
    expect(pill).to_contain_text('gemini-2.5-flash')               # balanced is the default depth
    p.click('[data-test=thinking] button'); pop = p.locator('[data-test=thinking-pop]')
    expect(pop.locator('[data-test=thinking-model]')).to_have_text(['gemini-2.5-flash-lite', 'gemini-2.5-flash', 'gemini-3-pro-preview'])
    pop.locator('[data-thinking=deep]').click(); expect(pop).to_have_count(0)
    expect(pill).to_contain_text('gemini-3-pro-preview')           # deep selected -> the chip follows
    p.screenshot(path=f'{A.shots}/e2e-model-picker-saved-1440.png')
    # the next message runs on the deep model's frame
    p.fill('.inp input', 'MOCK_SCRIPT: []'); p.keyboard.press('Enter'); p.wait_for_timeout(800)
    chat = [f for f in c.sent if f.get('type') == 'chat'][-1]
    assert chat.get('model_id') == mid and chat.get('thinking_mode') == 'deep', chat
    # reload: the picker does not come back, the saved placement does
    p.reload()
    expect(card).to_have_attribute('data-saved', '1', timeout=15000)
    expect(card).to_contain_text('gemini-3-pro-preview')
    p.wait_for_timeout(600); expect(dlg).to_have_count(0)
    expect(pill).to_contain_text('gemini-3-pro-preview')
    # Settings shows and edits the same placement
    p.goto(BASE + '/#/settings/models')
    row = p.locator('[data-test=model-tiers]').last
    expect(row.locator('[data-tier=deep]')).to_contain_text('gemini-3-pro-preview')
    row.locator('[data-test=edit-tiers]').click(); expect(dlg).to_be_visible()
    p.click('[data-test=mp-reset]'); p.click('[data-test=mp-save]'); expect(dlg).to_have_count(0)
    expect(row.locator('[data-tier=deep]')).to_contain_text('gemini-2.5-pro')
    # the key itself is nowhere in the page, storage or frames
    assert key not in p.content() and key not in p.evaluate("JSON.stringify(localStorage)")
    assert key not in json.dumps(c.recv), 'plaintext key in a received frame'
    p.evaluate("localStorage.removeItem('model_id'); localStorage.removeItem('model_tiers')")


@test
def model_picker_on_a_phone(c):
    """393 CSS px, DPR 3: the picker is a bottom sheet inside the screen, saves by touch, and the mobile home
    model menu then names the model of each depth."""
    ctx = c.ctx.browser.new_context(viewport={'width': 393, 'height': 695}, device_scale_factor=3, is_mobile=True,
                                    has_touch=True, locale='ko-KR', color_scheme='dark')
    try:
        assert ctx.request.post(BASE + '/api/session').ok
        p = ctx.new_page(); errs = []
        p.on('pageerror', lambda e: errs.append(str(e)))
        p.goto(BASE + '/#/'); p.fill('textarea', 'register this api key ' + GEMINI_FAKE[:-4] + 'p3Wd'); p.locator('button.send').tap()
        dlg = p.locator('[data-test=model-picker]'); expect(dlg).to_be_visible(timeout=30000)
        expect(p.locator('#mp-title')).to_have_text('모델 선택'); expect(p.locator('[data-test=mp-save]')).to_have_text('이대로 사용')
        p.wait_for_timeout(400)
        d = p.evaluate("""() => { const de = document.documentElement, b = document.querySelector('.mp__body').getBoundingClientRect();
            const out = [...document.querySelectorAll('.mp__body *')].filter(e => { const r = e.getBoundingClientRect(); return r.width && (r.right > de.clientWidth + 1 || r.left < -1) }).length;
            const small = [...document.querySelectorAll('.mp__tier,.mp__opt,.mp__btn')].filter(e => e.getBoundingClientRect().height < 44).length;
            return {sw: de.scrollWidth, cw: de.clientWidth, x: b.x, right: b.right, bottom: b.bottom, vh: innerHeight, out, small} }""")
        assert d['sw'] == d['cw'] == 393 and d['x'] == 0 and d['right'] == 393 and d['out'] == 0, d
        assert abs(d['bottom'] - d['vh']) <= 1 and d['small'] == 0, d
        p.screenshot(path=f'{A.shots}/e2e-model-picker-393.png')
        p.locator('[data-test=mp-save]').tap(); expect(dlg).to_have_count(0)
        expect(p.locator('[data-test=model-card]')).to_have_attribute('data-saved', '1')
        p.goto(BASE + '/#/'); p.locator('[data-test=model-pill]').tap()
        expect(p.locator('[data-test=model-menu] [data-test=tier-model]')).to_have_count(3)
        # titles are the real model names (id in the title attribute), each with its maker's mark; no made-up tiers
        rows = p.locator('[data-test=model-menu] [data-test=tier-model]')
        ids = [rows.nth(i).get_attribute('title') for i in range(3)]
        assert sorted(ids) == sorted(REC.values()), ids
        txt = p.locator('[data-test=model-menu]').inner_text()
        assert 'Gemini 2.5 Flash' in txt and 'Manus 2.0' not in txt and 'Flex' not in txt and not p.locator('[data-test=model-menu] b i').count(), txt
        expect(p.locator('[data-test=model-menu] [data-provider=gemini]')).to_have_count(4)   # 3 depths + the pool row
        expect(p.locator('[data-test=model-pill-name]')).to_contain_text('Gemini 2.5')
        assert not errs, errs
    finally:
        ctx.close()


def pool_keys(n, tag='PL'):
    """n fake Gemini keys the mock verifier accepts (E2ETEST marker); never real."""
    return ['AIzaSy' + 'E2ETEST' + f'{tag}{i:020d}' + f'k{i:03d}' for i in range(1, n + 1)]


@test
def key_pool_from_chat_and_home_menu(c):
    """Phone, ko-KR. No key: the home model menu has the built-in model and "connect my API key" only.
    "제미나이 키 등록해 줘" (no key in it) -> a key form in the chat with the issue-page link; six pasted keys
    are checked and stored as one pool -> the picker opens -> the home menu names the real model of each depth.
    Settings lists the six keys (mask, state, uses) and deletes one. No plaintext key in page, storage or frames."""
    for m in c.ctx.request.get(BASE + '/api/models').json():
        if m['id'] != 'builtin': c.ctx.request.delete(BASE + '/api/models/' + m['id'])
    ctx = c.ctx.browser.new_context(viewport={'width': 393, 'height': 695}, device_scale_factor=3, is_mobile=True,
                                    has_touch=True, locale='ko-KR', color_scheme='dark')
    keys = pool_keys(6)
    try:
        assert ctx.request.post(BASE + '/api/session').ok
        p = ctx.new_page(); errs = []; recv = []
        p.on('pageerror', lambda e: errs.append(str(e)))
        p.on('websocket', lambda ws: ws.on('framereceived', lambda f: recv.append(f)))
        p.goto(BASE + '/#/'); p.locator('[data-test=model-pill]').tap()
        menu = p.locator('[data-test=model-menu]')
        expect(menu.locator('[role=menuitem], [role=menuitemradio]')).to_have_count(2)
        expect(menu.locator('[data-test=connect-key]')).to_contain_text('내 API 키 연결')
        txt = menu.inner_text(); assert 'Manus' not in txt and 'Flex' not in txt, txt
        p.screenshot(path=f'{A.shots}/e2e-home-menu-nokey-393.png')
        p.reload()
        p.fill('textarea', '제미나이 키 등록해 줘'); p.locator('button.send').tap()
        form = p.locator('[data-test=key-form]'); expect(form).to_be_visible(timeout=30000)
        expect(form.locator('[data-test=key-link]')).to_have_attribute('href', 'https://aistudio.google.com/apikey')
        expect(form.locator('[data-test=key-count]')).to_contain_text('0 / 10')
        assert form.locator('[data-test=key-input]').evaluate("e => getComputedStyle(e).webkitTextSecurity") == 'disc'
        form.locator('[data-test=key-input]').fill('\n'.join(keys))
        p.screenshot(path=f'{A.shots}/e2e-key-form-393.png')
        form.locator('[data-test=key-submit]').tap()
        dlg = p.locator('[data-test=model-picker]'); expect(dlg).to_be_visible(timeout=30000)
        expect(form.locator('[data-test=key-results] li')).to_have_count(6)
        assert form.locator('[data-test=key-input]').input_value() == ''
        p.locator('[data-test=mp-save]').tap(); expect(dlg).to_have_count(0)
        rows = ctx.request.get(BASE + '/api/models').json()
        mine = [m for m in rows if m.get('provider') == 'gemini']
        assert len(mine) == 6 and all(m['pool']['size'] == 6 and m['status'] == 'ok' for m in mine), mine
        assert sorted(m['key_last4'] for m in mine) == sorted(k[-4:] for k in keys)
        p.goto(BASE + '/#/'); p.locator('[data-test=model-pill]').tap()
        expect(menu.locator('[data-test=tier-model]')).to_have_text(['Gemini 2.5 Pro', 'Gemini 2.5 Flash', 'Gemini 2.5 Flash Lite'])
        expect(menu.locator('[data-test=pool-size]')).to_contain_text('6/10')
        p.screenshot(path=f'{A.shots}/e2e-home-menu-pool-393.png')
        p.goto(BASE + '/#/settings/models')
        ks = p.locator('[data-test=pool-key]'); expect(ks).to_have_count(6)
        expect(ks.first.locator('[data-test=key-status]')).to_have_text('정상')
        expect(ks.first.locator('[data-test=key-uses]')).to_contain_text('0')
        p.once('dialog', lambda d: d.accept()); ks.first.locator('[data-test=key-delete]').tap()
        expect(ks).to_have_count(5)
        blob = p.content() + p.evaluate("JSON.stringify(localStorage)") + json.dumps([str(f) for f in recv]) + json.dumps(rows)
        assert not [k for k in keys if k in blob], 'plaintext key leaked'
        assert not errs, errs
    finally:
        for m in ctx.request.get(BASE + '/api/models').json():
            if m['id'] != 'builtin': ctx.request.delete(BASE + '/api/models/' + m['id'])
        ctx.close()


@test
def model_picker_keyboard_and_filters(c):
    """Desktop: the picker filters by chip and by search, arrow keys move through the rows, Enter places the
    focused model on the current depth, Esc closes."""
    p = c.page
    r = c.ctx.request.post(BASE + '/api/models/keys', data={'text': pool_keys(1, 'KB')[0]}); assert r.ok, r.text()
    mid = r.json()['model_id']
    try:
        p.goto(BASE + '/#/'); p.evaluate("id => fetch('/api/models/' + id + '/tiers').then(r => r.json())", mid)
        p.evaluate("id => localStorage.setItem('model_id', id)", mid); p.reload()
        p.click('[data-test=model-pill]'); dlg = p.locator('[data-test=model-picker]'); expect(dlg).to_be_visible()
        opts = dlg.locator('.mp__opt'); n = opts.count(); assert n >= 4, n
        assert dlg.locator('.mp__opt .pi').count() == n                       # every row has a maker mark
        chips = dlg.locator('[data-test=mp-chips] .mp__chip'); assert chips.count() >= 2
        chips.nth(1).click(); assert 0 < opts.count() < n; chips.nth(0).click(); expect(opts).to_have_count(n)
        p.fill('[data-test=mp-search]', 'lite'); assert 0 < opts.count() < n
        p.fill('[data-test=mp-search]', ''); expect(opts).to_have_count(n)
        dlg.locator('[data-tier=deep]').first.click()
        p.focus('[data-test=mp-search]'); p.keyboard.press('ArrowDown'); p.keyboard.press('ArrowDown')
        want = p.evaluate("document.activeElement.dataset.model"); assert want, 'arrow keys did not reach a row'
        p.keyboard.press('Enter')
        expect(dlg.locator('[data-tier=deep]').first).to_contain_text(want)
        p.screenshot(path=f'{A.shots}/e2e-model-picker-1440.png')
        p.keyboard.press('Escape'); expect(dlg).to_have_count(0)
    finally:
        c.ctx.request.delete(BASE + '/api/models/' + mid)
        p.evaluate("localStorage.removeItem('model_id'); localStorage.removeItem('model_tiers')")


@test
def manual_verification_code_pauses_until_submitted(c):
    p = c.page
    p.add_init_script("Object.defineProperty(navigator, 'language', {get: () => 'ko-KR'})")
    fixture = """<form onsubmit="event.preventDefault(); this.replaceWith('Verification complete')">
      <input autofocus required pattern="[0-9]{6}" autocomplete="one-time-code" aria-label="Verification code">
      <button>Verify</button></form>"""
    sid = start_task(p, script(['browser_navigate', {'url': 'data:text/html,' + quote(fixture)}],
                               ['browser_extract', {}]))
    card = p.locator('[data-test=activity-takeover]')
    expect(card).to_contain_text('인증코드 직접 입력', timeout=30000)
    card.get_by_role('button', name='제어권 가져오기').click()
    expect(p.locator('[data-test=live-frame]')).to_be_visible()
    finish = p.get_by_role('button', name='인증 완료', exact=True)
    resume = lambda r: r.url.endswith(f'/sandbox/{sid}/resume')
    with p.expect_response(resume) as early:
        finish.click()
    assert early.value.status == 409
    expect(p.get_by_role('alert')).to_contain_text('아직 사용자 인증이 필요')
    p.screenshot(path=f'{A.shots}/manual-verification-ko.png')

    field = p.locator('[data-test=live-type]')
    expect(field).to_have_attribute('type', 'password')
    field.fill('135790')
    with p.expect_response(lambda r: r.url.endswith(f'/sandbox/{sid}/input')
                           and r.request.post_data_json.get('action') == 'key') as submitted:
        field.press('Enter')
    assert submitted.value.ok
    with p.expect_response(resume) as completed:
        finish.click()
    assert completed.value.ok
    expect(p.locator('[data-test=live-control]')).to_have_count(0)
    wait_done(p)
    assert any(f.get('event') == 'tool' and
               f.get('data', {}).get('content', {}).get('text') == 'Verification complete' for f in c.recv)


@test
def captcha_takeover_updates_to_framed_verification_code(c):
    p = c.page
    p.add_init_script("Object.defineProperty(navigator, 'language', {get: () => 'ko-KR'})")
    fixture = """<button autofocus data-captcha onclick="this.remove(); document.getElementById('frame').hidden = false">Continue</button>
      <iframe id="frame" hidden srcdoc='<form><input autocomplete="one-time-code"></form>'></iframe>"""
    sid = start_task(p, script(['browser_navigate', {'url': 'data:text/html,' + quote(fixture)}]))
    card = p.locator('[data-test=activity-takeover]')
    expect(card).to_contain_text('CAPTCHA', timeout=30000)
    card.get_by_role('button', name='제어권 가져오기').click()
    expect(p.locator('[data-test=live-frame]')).to_be_visible()
    expect(p.locator('[data-test=live-type]')).to_have_attribute('type', 'password')
    p.locator('[data-test=live-surface]').press('Enter')
    expect(p.locator('[data-test=activity-takeover]').last).to_contain_text('인증코드 직접 입력')
    with p.expect_response(lambda r: r.url.endswith(f'/sandbox/{sid}/resume')) as early:
        p.get_by_role('button', name='인증 완료', exact=True).click()
    assert early.value.status == 409
    p.screenshot(path=f'{A.shots}/framed-verification-ko.png')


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
            assert ctx.request.post(BASE + '/api/session').ok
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


@test
def mobile_share_replay_and_computer_sheet(c):
    ctx = c.ctx.browser.new_context(viewport={'width': 393, 'height': 695}, device_scale_factor=3,
                                    is_mobile=True, has_touch=True, color_scheme='dark', locale='ko-KR')
    try:
        p = ctx.new_page()
        errors = []
        p.on('pageerror', lambda error: errors.append(str(error)))
        p.goto(BASE + '/?demo=1#/share/demo')
        replay = p.locator('[data-test=replay-done]')
        expect(replay).to_be_visible()
        for selector in ('share-badge', 'share-copy', 'share-show-computer', 'share-signin', 'computer'):
            expect(p.locator(f'[data-test={selector}]')).to_be_hidden()

        header = p.locator('[data-test=share-header]').bounding_box()
        title = p.locator('[data-test=share-title]').bounding_box()
        assert header == {'x': 0, 'y': 0, 'width': 393, 'height': 48}, header
        assert title == {'x': 44, 'y': 13, 'width': 297, 'height': 22}, title
        assert p.locator('[data-test=chat-scroll]').evaluate(
            'e => Math.abs(e.scrollHeight - e.scrollTop - e.clientHeight) <= 1')
        images = p.locator('.imgs .img')
        expect(images).to_have_count(2)
        first, second = [i.bounding_box() for i in images.all()]
        assert first == {'x': 24, 'y': 0.5, 'width': 204, 'height': 204}, first
        assert (second['x'], second['y'] - first['y']) == (24, 212), second
        expect(images.first).to_have_css('border-top-color', 'rgba(255, 255, 255, 0.03)')
        files = p.locator('[data-test=view-all-files]')
        expect(files).to_have_text('모든 파일 보기')
        files_box, chip = files.bounding_box(), p.locator('.fchip').bounding_box()
        assert files_box['y'] == chip['y'] and files_box['x'] == chip['x'] + chip['width'] + 8
        expect(p.locator('.fchip__meta')).to_have_text('마크다운 · 3.76 KB')
        bar = p.locator('.bbar .done').bounding_box()
        assert bar == {'x': 12, 'y': 592.5, 'width': 369, 'height': 90}, bar
        p.screenshot(path=f'{A.shots}/e2e-mobile-share.png')

        more = p.locator('[data-test=share-more]')
        more.tap()
        expect(more).to_have_attribute('aria-expanded', 'true')
        p.locator('[data-test=share-header]').get_by_role('button', name='모든 파일 보기', exact=True).tap()
        dialog = p.locator('[data-test=files-dialog]')
        expect(dialog).to_be_visible()
        assert dialog.locator('.fdrow').count() == 4
        dialog.get_by_role('button', name='닫기', exact=True).tap()
        expect(dialog).to_be_hidden()

        steps = p.locator('.planner .plan-header')
        steps.tap()
        expect(steps).to_have_attribute('aria-expanded', 'true')
        expect(p.locator('.planner .step')).to_have_count(4)
        steps.tap()
        expect(steps).to_have_attribute('aria-expanded', 'false')

        thumb = p.locator('[data-test=share-computer-thumb]')
        thumb.tap()
        sheet = p.get_by_role('dialog', name='Manus의 컴퓨터')
        expect(sheet.locator('[data-test=pc-editor]')).to_be_visible()
        assert sheet.bounding_box() == {'x': 0, 'y': 0, 'width': 393, 'height': 695}
        expect(p.locator('[data-test=chat-col]')).to_have_attribute('inert', '')
        p.screenshot(path=f'{A.shots}/e2e-mobile-share-computer.png')
        sheet.locator('[data-test=pc-hide]').tap()
        expect(sheet).to_be_hidden()
        expect(thumb).to_be_focused()
        assert p.locator('[data-test=chat-scroll]').evaluate(
            'e => Math.abs(e.scrollHeight - e.scrollTop - e.clientHeight) <= 1')

        replay.locator('[data-test=replay-again]').tap()
        skip = p.locator('[data-test=replay-bar] [data-test=replay-live]')
        expect(skip).to_have_text('결과로 이동')
        skip.tap()
        expect(replay).to_be_visible()
        replay.locator('[data-test=replay-try]').tap()
        p.wait_for_url(re.compile(r'#/\s*$'))
        assert not errors, errors
    finally:
        ctx.close()


def workspace_browser(c, mobile=False):
    ctx = c.ctx.browser.new_context(
        viewport={'width': 393, 'height': 695} if mobile else {'width': 1440, 'height': 900},
        device_scale_factor=3 if mobile else 1, is_mobile=mobile, has_touch=mobile,
        locale='ko-KR', color_scheme='dark',
    )
    assert ctx.request.post(BASE + '/api/session').ok
    return ctx


def workspace_shot(p, layout, state):
    p.screenshot(path=f'{A.shots}/workspace-{layout}-{state}.png', animations='disabled')


@test
def workspace_project_and_task_controls(c):
    with workspace_browser(c) as ctx:
        p = ctx.new_page()
        p.goto(BASE + '/#/')
        client = ctx.request
        queued = client.post(BASE + '/api/v1/sessions', data={'title': '진행 중인 검증 작업'}).json()['id']
        client.patch(BASE + '/api/v1/sessions/' + queued, data={'title': '진행 중인 검증 작업'})
        p.locator('[data-k=projects]').click()
        projects = p.locator('[data-test=projects-flyout]')
        expect(projects).to_be_visible()
        expect(projects.locator('.new-project')).to_be_visible()
        workspace_shot(p, 'desktop', 'sidebar')
        projects.get_by_role('button', name='새 프로젝트', exact=True).first.click()
        expect(p.get_by_role('dialog', name='새 프로젝트')).to_be_visible()
        p.get_by_label('프로젝트 이름', exact=True).fill('기획 검증')
        p.get_by_role('button', name='만들기', exact=True).click()
        p.wait_for_url(re.compile(r'#/project/'))
        pid = p.url.split('#/project/')[1]
        expect(p.get_by_role('heading', name='기획 검증')).to_be_visible()
        workspace_shot(p, 'desktop', 'project')
        p.locator('[data-test=project-page-menu]').click()
        workspace_shot(p, 'desktop', 'project-menu')
        p.get_by_role('menuitem', name='프로젝트 이름 바꾸기').click()
        p.get_by_label('프로젝트 이름', exact=True).fill('기획 검증 완료')
        p.get_by_role('button', name='저장', exact=True).click()
        expect(p.get_by_role('heading', name='기획 검증 완료')).to_be_visible()
        p.locator('[data-k=tasks]').click()
        flyout = p.locator('[data-test=tasks-flyout]')
        flyout.locator('[data-test=task-filter]').click()
        workspace_shot(p, 'desktop', 'filter')
        p.get_by_role('menuitemradio', name='진행 중', exact=True).click()
        row = flyout.locator('.task-row', has_text='진행 중인 검증 작업')
        expect(row).to_be_visible()
        row.locator('[data-test=task-menu]').click()
        workspace_shot(p, 'desktop', 'task-menu')
        p.get_by_role('menuitem', name='이름 바꾸기').click()
        p.get_by_label('작업 이름', exact=True).fill('작업 메뉴 검증')
        p.get_by_role('button', name='저장', exact=True).click()
        row = flyout.locator('.task-row', has_text='작업 메뉴 검증')
        expect(row).to_be_visible()
        for action, checked in [('고정', '고정 해제'), ('즐겨찾기에 추가', '즐겨찾기에서 제거')]:
            row.locator('[data-test=task-menu]').click()
            p.get_by_role('menuitem', name=action, exact=True).click()
            if action == '고정':
                expect(flyout.locator('.task-row').first).to_contain_text('작업 메뉴 검증')
            else:
                expect(row.locator('.marked')).to_have_text('★')
            row.locator('[data-test=task-menu]').click()
            expect(p.get_by_role('menuitem', name=checked, exact=True)).to_be_visible()
            p.keyboard.press('Escape')
        flyout.locator('[data-test=task-filter]').click()
        p.get_by_role('menuitemradio', name='즐겨찾기', exact=True).click()
        expect(flyout.locator('.task-row')).to_have_count(1)
        row.locator('[data-test=task-menu]').click()
        p.get_by_role('menuitem', name='프로젝트로 이동').click()
        p.get_by_label('프로젝트 선택').select_option(pid)
        p.get_by_role('button', name='이동', exact=True).click()
        expect(p.locator('.project-page .task-row')).to_contain_text('작업 메뉴 검증')
        row.locator('[data-test=task-menu]').click()
        p.get_by_role('menuitem', name='공유', exact=True).click()
        p.get_by_role('button', name='공유 링크 만들기').click()
        share = p.get_by_role('textbox', name='공유 링크')
        expect(share).to_have_value(re.compile(r'#/share/'))
        token = share.input_value().split('#/share/')[1]
        assert client.get(BASE + '/api/v1/share/' + token).ok
        p.get_by_role('button', name='공유 중지').click()
        expect(share).not_to_be_visible()
        assert client.get(BASE + '/api/v1/share/' + token).status == 404
        p.reload()
        expect(p.locator('.project-page .task-row')).to_contain_text('작업 메뉴 검증')
        p.locator('[data-test=project-page-menu]').click()
        p.get_by_role('menuitem', name='프로젝트 삭제').click()
        p.get_by_role('button', name='삭제', exact=True).click()
        expect(p.locator('[data-test=composer]')).to_be_visible()
        p.locator('[data-k=tasks]').click()
        flyout.locator('[data-test=task-filter]').click()
        p.get_by_role('menuitemradio', name='프로젝트에 속하지 않은 작업').click()
        row.locator('[data-test=task-menu]').click()
        p.get_by_role('menuitem', name='삭제', exact=True).click()
        p.get_by_role('button', name='삭제', exact=True).click()
        expect(row).to_have_count(0)
        assert client.get(BASE + '/api/v1/sessions/' + queued).status == 404


@test
def workspace_library_and_search_desktop_and_mobile(c):
    p = c.page
    sid = start_task(p, script(['generate_image', {'prompt': '검증 매출표', 'title': '검증 매출표',
                                                  'data': {'labels': ['Q1', 'Q2'], 'values': [4, 2]}}],
                               ['create_slides_doc', {'title': '검증 문서', 'content': '## 바람개비 테스트\n- 확인'}],
                               ensure_ascii=False))
    wait_done(p, 90000)
    artifacts = [f for f in c.ctx.request.get(BASE + '/api/v1/library').json() if f['session_id'] == sid]
    assert len(artifacts) == 2, artifacts
    image = next(f for f in artifacts if f['mime'].startswith('image/'))
    document = next(f for f in artifacts if f['mime'].startswith('text/html'))
    for layout in ('desktop', 'mobile'):
        with workspace_browser(c, mobile=layout == 'mobile') as ctx:
            p = ctx.new_page()
            p.goto(BASE + '/#/')
            assert p.evaluate("navigator.language") == 'ko-KR'
            assert p.evaluate("matchMedia('(prefers-color-scheme: dark)').matches")
            if layout == 'mobile':
                assert p.evaluate("devicePixelRatio") == 3
                p.locator('[data-test=burger]').click()
                drawer = p.locator('[data-test=drawer]')
                expect(drawer).to_be_visible()
                task = drawer.locator(f'.task-row:has(a[href="#/task/{sid}"])')
                expect(task).to_be_attached()
                workspace_shot(p, layout, 'sidebar')
                task.locator('[data-test=task-menu]').click()
                workspace_shot(p, layout, 'task-menu')
                p.keyboard.press('Escape')
                drawer.locator('[data-test=task-filter]').click()
                workspace_shot(p, layout, 'filter')
                p.keyboard.press('Escape')
                drawer.get_by_role('button', name='새 프로젝트', exact=True).first.click()
                p.get_by_label('프로젝트 이름', exact=True).fill('휴대폰 검증 프로젝트')
                p.get_by_role('button', name='만들기', exact=True).click()
                expect(p.get_by_role('heading', name='휴대폰 검증 프로젝트')).to_be_visible()
                workspace_shot(p, layout, 'project')
                p.locator('[data-test=project-page-menu]').click()
                workspace_shot(p, layout, 'project-menu')
                p.keyboard.press('Escape')
                p.locator('[data-test=burger]').click()
                drawer.get_by_role('button', name='라이브러리', exact=True).click()
            else:
                p.locator('[data-k=library]').click()
            expect(p.get_by_role('heading', name='라이브러리')).to_be_visible()
            img = p.get_by_role('button', name=image['name'], exact=True)
            expect(img).to_be_visible()
            p.wait_for_function("name => [...document.images].some(i => i.closest('button')?.title === name && i.naturalWidth > 0)", arg=image['name'])
            workspace_shot(p, layout, 'library-grid')
            p.get_by_role('button', name='목록 보기', exact=True).click()
            expect(p.locator('[data-test=library-list]').first).to_be_visible()
            workspace_shot(p, layout, 'library-list')
            img.click()
            preview = p.get_by_role('dialog', name='파일 미리보기')
            expect(preview.get_by_role('img', name=image['name'])).to_be_visible()
            p.wait_for_function("() => document.querySelector('dialog[open] img')?.naturalWidth > 0")
            workspace_shot(p, layout, 'library-preview')
            p.keyboard.press('Escape')
            p.get_by_role('button', name=document['name'], exact=True).click()
            expect(preview.frame_locator('iframe').get_by_text('바람개비 테스트')).to_be_visible()
            preview.get_by_role('button', name='닫기').click()
            if layout == 'desktop':
                star = p.get_by_role('button', name='즐겨찾기: ' + image['name'])
                star.click()
                expect(star).to_have_attribute('aria-pressed', 'true')
                p.reload()
                p.get_by_role('button', name='내 즐겨찾기').click()
                expect(star).to_have_attribute('aria-pressed', 'true')
                expect(p.get_by_role('button', name=document['name'], exact=True)).to_have_count(0)
                p.keyboard.press('Control+k')
            else:
                p.locator('[data-test=burger]').click()
                p.locator('[data-test=drawer]').get_by_role('button', name='검색', exact=True).click()
            query = p.get_by_role('combobox', name='작업 검색…')
            expect(query).to_be_focused()
            query.fill('검증 매출표')
            result = p.get_by_role('option', name=re.compile('검증 매출표'))
            expect(result).to_be_visible()
            workspace_shot(p, layout, 'search')
            query.press('ArrowDown')
            query.press('Enter')
            p.wait_for_url(re.compile(r'#/task/' + sid))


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
            assert ctx.request.post(BASE + '/api/session').ok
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


@test
def public_landing_for_unconfigured_user(c):
    with c.ctx.browser.new_context(anon=True, locale='ko-KR', viewport={'width': 393, 'height': 695},
                                   device_scale_factor=3, is_mobile=True, has_touch=True) as ctx:
        p = ctx.new_page()
        p.goto(BASE + '/')
        expect(p.locator('[data-test=public-landing] h1')).to_have_text('무엇을 도와드릴까요?')
        assert p.evaluate('document.documentElement.scrollWidth') == 393
        trailer = p.get_by_role('button', name='Manus 2.0 소개', exact=True)
        trailer.press('Enter')
        dialog = p.get_by_role('dialog', name='Manus 2.0 소개')
        close = dialog.get_by_role('button', name='닫기')
        link = dialog.get_by_role('link')
        expect(close).to_be_focused()
        p.keyboard.press('Shift+Tab')
        expect(link).to_be_focused()
        p.keyboard.press('Tab')
        expect(close).to_be_focused()
        p.keyboard.press('Tab')
        expect(link).to_be_focused()
        p.keyboard.press('Escape')
        expect(dialog).to_be_hidden()
        expect(trailer).to_be_focused()
        p.get_by_role('button', name='메뉴', exact=True).click()
        p.get_by_role('navigation', name='메뉴').get_by_role('link', name='가격').click()
        expect(p).to_have_url(BASE + '/pricing')


@test
def public_pricing_has_no_checkout(c):
    with c.ctx.browser.new_context(anon=True, locale='ko-KR') as ctx:
        p = ctx.new_page()
        p.goto(BASE + '/pricing')
        expect(p.locator('h1')).to_have_text('Manus 가격 요금제')
        p.get_by_role('button', name='연간 · 17% 절약하기').click()
        expect(p.locator('.public-plan--pro strong')).to_have_text('$17')
        for button in p.locator('.public-plan__action').all():
            button.click()
            notice = p.get_by_role('alertdialog')
            expect(notice).to_have_text(re.compile('개인용 버전에서는 결제가 없습니다'))
            close = notice.get_by_role('button', name='닫기', exact=True)
            expect(close).to_be_focused()
            for key in ('Tab', 'Shift+Tab'):
                p.keyboard.press(key)
                expect(close).to_be_focused()
            p.keyboard.press('Escape')
            expect(notice).to_be_hidden()
            expect(button).to_be_focused()
            button.click()
            p.get_by_role('button', name='닫기', exact=True).click()
            expect(button).to_be_focused()
        expect(p).to_have_url(BASE + '/pricing')


@test
def public_login_and_signup_use_the_same_local_dialog(c):
    with c.ctx.browser.new_context(anon=True, locale='ko-KR') as ctx:
        p = ctx.new_page()
        p.goto(BASE + '/')
        p.get_by_role('button', name='로그인', exact=True).click()
        dialog = p.get_by_role('dialog', name='Manus에 오신 것을 환영합니다')
        expect(dialog).to_be_visible()
        expect(dialog.get_by_role('button', name='Google으로 계속하기')).to_be_disabled()
        assert not dialog.locator('input[type=email]').count()
        p.keyboard.press('Escape')
        expect(dialog).not_to_be_visible()
        p.get_by_role('button', name='가입', exact=True).click()
        expect(dialog).to_be_visible()
        expect(p).to_have_url(BASE + '/')
        dialog.get_by_role('button', name='계속', exact=True).click()
        expect(p.locator('[data-test=rail]')).to_be_visible()
        p.reload()
        expect(p.locator('[data-test=rail]')).to_be_visible()
        assert not p.locator('[data-test=public-landing]').count()


@test
def workspace_project_task_title_keeps_boundary_emoji(c):
    p = c.page
    project = c.ctx.request.post(BASE + '/api/v1/projects', data={'name': 'Unicode title regression'}).json()
    p.goto(BASE + '/#/project/' + project['id'])
    title = 'a' * 59 + '😀'
    p.locator('textarea').fill(title + ' rest of the prompt')
    with p.expect_response(lambda r: r.url.endswith('/api/v1/sessions') and r.request.method == 'POST') as created:
        p.locator('textarea').press('Enter')
    assert created.value.status == 201
    assert created.value.json()['title'] == title
    p.wait_for_url(re.compile(r'#/task/' + created.value.json()['id']))
    wait_done(p)


@test
def workspace_deleted_task_link_cannot_send_messages(c):
    task = c.ctx.request.post(BASE + '/api/v1/sessions', data={'title': 'Deleted task fixture'}).json()
    assert c.ctx.request.delete(BASE + '/api/v1/sessions/' + task['id']).status == 204
    c.page.goto(BASE + '/#/task/' + task['id'])
    expect(c.page.get_by_role('alert')).to_have_text('This task has been deleted.')
    expect(c.page.get_by_role('textbox', name='Message')).to_have_count(0)
    assert any(f.get('code') == 404 for f in c.recv)
    assert not any(f.get('type') == 'chat' for f in c.sent)

    other = c.ctx.request.post(BASE + '/api/v1/sessions', data={'title': 'Existing task fixture'}).json()
    c.page.evaluate("id => { location.hash = '#/task/' + id }", other['id'])
    expect(c.page.get_by_role('alert')).to_have_count(0)
    expect(c.page.get_by_role('textbox', name='Message')).to_be_editable()


def main():
    res = []
    with sync_playwright() as pw:
        b = pw.chromium.launch()
        # Every context enters the app (local session cookie) unless it asks to stay a visitor with anon=True.
        _new_context = b.new_context
        def new_context(*a, anon=False, **k):
            ctx = _new_context(*a, **k)
            if not anon:
                assert ctx.request.post(BASE + '/api/session').ok
            return ctx
        b.new_context = new_context
        for t in TESTS:
            if A.k and A.k not in t.__name__: continue
            c = Ctx(b); t0 = time.time()
            try:
                t(c)
                expected_status = {
                    'model_settings': 400,
                    'manual_verification_code_pauses_until_submitted': 409,
                    'captcha_takeover_updates_to_framed_verification_code': 409,
                }.get(t.__name__)
                errs = [e for e in c.errors if 'WebSocket' not in e and f'status of {expected_status}' not in e]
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
# feature tests (composer attachments, deliverables, menus): qa/e2e_features.py
exec(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'e2e_features.py'), encoding='utf-8').read())
main()
