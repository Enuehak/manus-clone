"""Agent-chat checks and screenshots (docs/CHAT_PARITY.md): a Korean request run against the slowed mock backend.

  python3 qa/chat_polish_check.py --base http://127.0.0.1:5173 --shots /tmp/shots

Needs the same stack as qa/run_all.sh (mock backend with MOCK_DELAY, vite dev, the search fixture).
Asserts: live status changes with the run, thought block + elapsed, tool cards (readable Korean title, state,
raw value only in the detail), reload / leave-and-return while running, sources, completion card, code copy,
edit-and-resend, regenerate, scroll-to-bottom. Screenshots: desktop, 393px DPR3 dark and light, ko-KR.
"""
import argparse, json, os, re, sys, time
from playwright.sync_api import sync_playwright, expect

ap = argparse.ArgumentParser(); ap.add_argument('--base', default='http://127.0.0.1:5173'); ap.add_argument('--shots', default='/tmp/chat-shots')
A = ap.parse_args(); os.makedirs(A.shots, exist_ok=True)
REPORT = "# 아이브 리즈\n\n| 항목 | 값 |\n|---|---|\n| 그룹 | IVE |\n\n```python\nprint('hello')\n```\n"
STEPS = [['web_search', {'query': '아이브 리즈 나이', 'max_results': 3}],
         ['shell_exec', {'command': 'sleep 5; echo ready'}],              # slow enough to see a running card
         ['web_fetch', {'url': 'https://example.com'}],
         ['file_write', {'path': 'report.md', 'content': REPORT}]]
ASK = '아이브 리즈 나이 알려줘. MOCK_SCRIPT: ' + json.dumps(STEPS, ensure_ascii=False)
RESULTS = []
def check(name, ok, detail=''):
    RESULTS.append((name, bool(ok), detail)); print(('PASS ' if ok else 'FAIL ') + name + (f' — {detail}' if detail else ''), flush=True)

def new(browser, **kw):
    ctx = browser.new_context(locale='ko-KR', **kw)
    assert ctx.request.post(A.base + '/api/session').ok
    ctx.grant_permissions(['clipboard-read', 'clipboard-write'])
    page = ctx.new_page(); page.errors = []
    page.on('console', lambda m: m.type == 'error' and 'WebSocket' not in m.text and page.errors.append(m.text))
    page.on('pageerror', lambda e: page.errors.append(str(e)))
    return ctx, page

def start(p, text):
    p.goto(A.base + '/#/'); p.fill('textarea', text); p.keyboard.press('Enter')
    p.wait_for_url(re.compile(r'#/task/')); return p.url

def run_phone(browser, scheme):
    ctx, p = new(browser, viewport={'width': 393, 'height': 852}, device_scale_factor=3, is_mobile=True, has_touch=True, color_scheme=scheme)
    start(p, ASK)
    expect(p.locator('[data-test=tool-card][data-state=running]').first).to_be_visible(timeout=30000)
    p.wait_for_timeout(1200)
    p.screenshot(path=f'{A.shots}/phone-{scheme}-ko-running.png')
    expect(p.locator('[data-test=completion-card]')).to_be_visible(timeout=120000)
    p.wait_for_timeout(2500)
    w = p.evaluate('document.documentElement.scrollWidth')
    check(f'phone {scheme}: no horizontal overflow at 393px', w <= 393, f'scrollWidth={w}')
    over = p.evaluate("""[...document.querySelectorAll('[data-test=completion-card],[data-test=sources],[data-test=tool-card],[data-test=thought-block]')]
        .filter(e => e.getBoundingClientRect().right > 393.5).length""")
    check(f'phone {scheme}: cards stay inside the viewport', over == 0, f'{over} overflowing')
    p.screenshot(path=f'{A.shots}/phone-{scheme}-ko-finished.png')
    p.locator('[data-test=chat-scroll]').evaluate('e => e.scrollTo(0, Math.max(0, e.scrollHeight - e.clientHeight - 520))')
    p.locator('.stepgrp .step').first.click(); p.wait_for_timeout(600)
    p.locator('[data-test=chat-scroll]').evaluate("e => { const s = e.querySelector('.stepgrp'); e.scrollTo(0, s.offsetTop - 80) }")
    p.wait_for_timeout(400)
    p.screenshot(path=f'{A.shots}/phone-{scheme}-ko-steps.png')
    check(f'phone {scheme}: no console errors', not p.errors, '; '.join(p.errors)[:300])
    ctx.close()

def run_desktop(browser):
    ctx, p = new(browser, viewport={'width': 1440, 'height': 900}, color_scheme='light')
    url = start(p, ASK)
    # (6) waiting state: skeleton first, then a status line that follows the run
    seen, sk = [], False
    t0 = time.time()
    while time.time() - t0 < 30 and (len(seen) < 4 or not p.locator('[data-test=tool-card]').count()):
        sk = sk or p.locator('[data-test=skeleton]').count() == 1
        for tx in p.locator('[data-test=live-status] .livestat__txt, [data-test=thinking-status]').all_inner_texts():
            tx = tx.strip()
            if tx and tx not in seen: seen.append(tx)
        p.wait_for_timeout(80)
    check('skeleton shown before the first answer', sk)
    check('live status follows the run (>= 4 different texts)', len(seen) >= 4, ' → '.join(seen))
    check('live status is Korean, never a static Thinking', all(re.search('[가-힣]', s) for s in seen) and 'Thinking' not in seen, '')
    expect(p.locator('[data-test=tool-card]').first).to_be_visible(timeout=30000)
    expect(p.locator('.stepgrp [data-test=thought-block]').first).to_be_visible()
    tb = p.locator('.stepgrp [data-test=thought-block]').first
    check('thought block is open while the step runs', tb.locator('.thought__line').count() >= 1, tb.inner_text().replace('\n', ' | ')[:160])
    p.wait_for_timeout(1100)
    check('thought block shows elapsed time', re.search(r'\d+(\.\d)?초|\d+분', tb.locator('[data-test=thought-time]').inner_text()) is not None, tb.locator('[data-test=thought-time]').inner_text())
    expect(p.locator('[data-test=tool-card][data-state=running]').first).to_be_visible(timeout=30000)
    p.screenshot(path=f'{A.shots}/desktop-ko-running.png')
    # (10) reload mid-run, then leave the page and come back: the task keeps running, everything is restored
    n_before = p.locator('[data-test=tool-card]').count()
    p.reload()
    expect(p.locator('[data-test=tool-card]').first).to_be_visible(timeout=15000)
    expect(p.locator('[data-test=thinking-status]')).to_be_visible(timeout=15000)
    n_after = p.locator('[data-test=tool-card]').count()
    check('reload mid-run: tool cards restored and the run is still live', n_after >= n_before >= 1, f'cards before={n_before} after={n_after}')
    check('reload mid-run: user message not duplicated', p.locator('.bubble--user').count() == 1, str(p.locator('.bubble--user').count()))
    p.goto(A.base + '/#/'); p.wait_for_timeout(6000)              # away from the task while it runs
    p.goto(url)
    expect(p.locator('[data-test=tool-card]').first).to_be_visible(timeout=15000)
    t0 = time.time()                                                # the cached view is shown first, the replay follows
    while time.time() - t0 < 5 and p.locator('[data-test=tool-card]').count() <= n_after and not p.locator('[data-test=completion-card]').count(): p.wait_for_timeout(100)
    n_back = p.locator('[data-test=tool-card]').count()
    check('leave and return: the task progressed in the background', n_back > n_after or p.locator('[data-test=completion-card]').count() == 1, f'cards {n_after} -> {n_back}, restored {time.time() - t0:.1f}s after reopening')
    expect(p.locator('[data-test=completion-card]')).to_be_visible(timeout=120000)
    check('finished: live status and skeleton are gone', p.locator('[data-test=live-status]').count() == 0 and p.locator('.thinking-line').count() == 0)
    check('thought block auto-collapsed with the step', p.locator('.stepgrp [data-test=thought-block]').count() == 0, 'step group folded')
    # (7) completion card
    card = p.locator('[data-test=completion-card]')
    txt = card.inner_text()
    check('completion card: summary, elapsed, steps, tool calls, files', all(k in txt for k in ('소요 시간', '단계', '도구 호출', '파일', '만에 마쳤어요')), txt.replace('\n', ' | ')[:200])
    check('completion card: tool-call count is 4', card.locator('[data-test=completion-tools] dd').inner_text() == '4', card.locator('[data-test=completion-tools] dd').inner_text())
    check('completion card: report.md listed', 'report.md' in txt)
    n_sug = card.locator('[data-test=suggestion]').count()
    check('completion card: 2-3 follow-up chips', 2 <= n_sug <= 3, f'{n_sug}: ' + ' / '.join(card.locator('[data-test=suggestion]').all_inner_texts()))
    # (4) sources
    src = p.locator('[data-test=sources] [data-test=source]')
    hosts = p.locator('[data-test=sources] [data-test=source-host]').all_inner_texts()
    check('sources list with domains', src.count() >= 3 and any('example.com' in h for h in hosts), ' , '.join(hosts))
    p.wait_for_function("[...document.querySelectorAll('[data-test=sources] [data-test=source-icon]')].every(e => e.complete)", timeout=15000)
    icons = p.locator('[data-test=sources] [data-test=source-icon]').evaluate_all('els => els.map(e => [e.complete, e.naturalWidth])')
    check('source icons load without a failed request', len(icons) >= 3 and all(c for c, _ in icons), f'{icons} (naturalWidth 1 = letter tile shown)')
    p.wait_for_timeout(800)
    p.screenshot(path=f'{A.shots}/desktop-ko-finished.png')
    # (3) tool cards
    p.locator('.stepgrp .step').first.click()
    cards = p.locator('.step__item > [data-test=tool-card]')
    expect(cards).to_have_count(4)
    titles = cards.locator('[data-test=tool-title]').all_inner_texts()
    check('tool titles are readable Korean', titles[0] == '"아이브 리즈 나이" 검색 완료' and titles[1] == '명령 실행 완료' and titles[2] == 'example.com 확인 완료' and titles[3] == 'report.md 작성 완료', ' / '.join(titles))
    check('no raw URL / JSON in titles', not any(re.search(r'https?://|^URL|[{}\[\]]', x) for x in titles + p.locator('.step__title').all_inner_texts()))
    states = cards.evaluate_all('els => els.map(e => e.dataset.state)')
    check('tool states: all done', states == ['done'] * 4, str(states))
    check('every finished card shows a duration', cards.locator('[data-test=tool-time]').count() == 4, ' / '.join(cards.locator('[data-test=tool-time]').all_inner_texts()))
    check('raw value hidden until expanded', p.locator('[data-test=tool-detail]').count() == 0)
    cards.nth(1).locator('[data-test=tool-more]').click()
    det = cards.nth(1).locator('[data-test=tool-detail]').inner_text()
    check('raw value in the expandable detail', 'sleep 5; echo ready' in det, det.replace('\n', ' | ')[:160])
    check('step shows its elapsed time', p.locator('[data-test=step-time]').count() >= 1, ' / '.join(p.locator('[data-test=step-time]').all_inner_texts()))
    tb = p.locator('.stepgrp [data-test=thought-block]').first
    check('thought block stays collapsed after the step ended (expandable)', tb.locator('.thought__line').count() == 0)
    tb.locator('[data-test=thought-toggle]').click()
    lines = tb.locator('.thought__line').all_inner_texts()
    check('thought block lists the server thinking events in Korean', len(lines) >= 4 and '웹 검색 중' in lines and '마무리하는 중' in lines, ' / '.join(lines))
    p.screenshot(path=f'{A.shots}/desktop-ko-steps-open.png')
    # (9) scroll button + auto-scroll stop
    sc = p.locator('[data-test=chat-scroll]')
    sc.evaluate('e => e.scrollTo(0, 0)'); p.wait_for_timeout(300)
    expect(p.locator('[data-test=scroll-bottom]')).to_be_visible()
    p.locator('[data-test=scroll-bottom]').click(); p.wait_for_timeout(900)
    gap = sc.evaluate('e => e.scrollHeight - e.scrollTop - e.clientHeight')
    check('scroll-to-bottom button returns to the tail and hides', gap < 2 and p.locator('[data-test=scroll-bottom]').count() == 0, f'gap={gap}')
    # (5) message copy, edit-and-resend, regenerate
    p.locator('.row--user').first.hover()
    p.locator('[data-test=user-copy]').first.click()
    check('user message copy', p.evaluate('navigator.clipboard.readText()').startswith('아이브 리즈 나이 알려줘'))
    p.locator('[data-test=user-edit-open]').click()
    box = p.locator('[data-test=user-edit] textarea')
    check('edit box holds the original request', box.input_value().startswith('아이브 리즈 나이 알려줘'))
    md = "코드와 표를 보여줘 MOCK_SCRIPT: " + json.dumps([['shell_exec', {'command': 'sleep 4; echo ok'}], ['file_write', {'path': 'a.py', 'content': 'x=1'}]])
    box.fill(md); p.locator('[data-test=user-edit-send]').click()
    expect(p.locator('.bubble--user')).to_have_count(2, timeout=8000)
    check('edit-and-resend starts a new turn with the edited text', '코드와 표를 보여줘' in p.locator('.bubble--user').nth(1).inner_text())
    # auto-scroll stops when the reader scrolls up during a run
    expect(p.locator('[data-test=tool-card][data-state=running]').first).to_be_visible(timeout=30000)
    sc.evaluate('e => e.scrollTo(0, 0)'); p.wait_for_timeout(200)
    expect(p.locator('[data-test=completion-card]')).to_have_count(2, timeout=60000)
    top = sc.evaluate('e => e.scrollTop')
    check('auto-scroll stops after scrolling up', top == 0 and p.locator('[data-test=scroll-bottom]').count() == 1, f'scrollTop={top}')
    p.locator('[data-test=scroll-bottom]').click(); p.wait_for_timeout(900)
    check('one regenerate button, on the last answer', p.locator('[data-test=regenerate]').count() == 1)
    p.locator('[data-test=regenerate]').click()
    expect(p.locator('.bubble--user')).to_have_count(3, timeout=8000)
    check('regenerate re-sends the last request', '코드와 표를 보여줘' in p.locator('.bubble--user').nth(2).inner_text())
    expect(p.locator('[data-test=completion-card]')).to_have_count(3, timeout=60000)
    # call ids restart with every run: the first answer keeps its own sources and files
    first = p.locator('[data-test=completion-card]').nth(0)
    check('earlier answer keeps its own sources and files after follow-up runs', p.locator('[data-test=sources]').count() == 1
          and p.locator('[data-test=sources] [data-test=source]').count() >= 3 and 'report.md' in first.inner_text()
          and first.locator('[data-test=completion-tools] dd').inner_text() == '4', first.inner_text().replace('\n', ' | ')[:120])
    check('only the last completion card offers follow-ups', p.locator('[data-test=completion-card]').nth(0).locator('[data-test=suggestion]').count() == 0
          and p.locator('[data-test=completion-card]').nth(2).locator('[data-test=suggestion]').count() >= 2)
    check('desktop: no console errors', not p.errors, '; '.join(p.errors)[:300])
    ctx.close()

def run_failure(browser):
    """A tool the SSRF guard refuses: failed card, visible retry notes, and a completion card that does not claim success."""
    ctx, p = new(browser, viewport={'width': 1440, 'height': 900}, color_scheme='dark')
    start(p, '내부 주소 열어줘. MOCK_SCRIPT: ' + json.dumps([['web_fetch', {'url': 'http://127.0.0.1:9/private'}]]))
    expect(p.locator('[data-test=completion-card]')).to_be_visible(timeout=120000)
    notes = p.locator('[data-test=activity-retry]')
    check('retry shown as timeline notes', notes.count() >= 1 and '재시도' in notes.first.inner_text(), f'{notes.count()} notes: {notes.first.inner_text()!r}')
    check('strategy switch shown as a timeline note', p.locator('[data-test=timeline-note]', has_text='계획을 다시').count() >= 1, ' / '.join(p.locator('[data-test=timeline-note]').all_inner_texts()))
    p.locator('.stepgrp .step').first.click()
    card = p.locator('.step__item > [data-test=tool-card]').first
    check('failed tool card state + Korean title', card.get_attribute('data-state') == 'failed' and '실패' in card.locator('[data-test=tool-title]').inner_text(), card.locator('[data-test=tool-title]').inner_text())
    card.locator('[data-test=tool-more]').click()
    det = card.locator('[data-test=tool-detail]').inner_text()
    check('failed card: raw URL and error only in the detail', 'http://127.0.0.1:9/private' in det and 'refusing' in det, det.replace('\n', ' | ')[:200])
    summ = p.locator('[data-test=completion-summary]').inner_text()
    check('completion card reports the unfinished step', '마치지 못' in summ, summ)
    p.wait_for_timeout(500); p.screenshot(path=f'{A.shots}/desktop-dark-ko-failed.png')
    check('failure: no console errors', not p.errors, '; '.join(p.errors)[:300])
    ctx.close()

def run_markdown(browser):
    """Code block header + copy, table, streamed text with a caret (assistant message injected through the store)."""
    ctx, p = new(browser, viewport={'width': 1440, 'height': 900}, color_scheme='light')
    start(p, '코드 예시 보여줘')
    expect(p.locator('[data-test=completion-card]')).to_be_visible(timeout=120000)
    body = "예시입니다.\n\n```python\ndef hi():\n    return 'hi'\n```\n\n| 이름 | 값 |\n|---|---|\n| a | 1 |\n\n" + '문장을 조금 더 길게 이어서 스트리밍되는 모습을 확인합니다. ' * 6
    p.evaluate("""async body => {
        // the dev server may version the module URL (?t=...): import the instance the app itself loaded
        const url = performance.getEntriesByType('resource').map(r => r.name).filter(n => n.includes('/stores/session.js')).pop()
        const m = await import(url || '/src/stores/session.js');
        m.apply(m.store.current, 'message', {event_id: Date.now() + '-0', role: 'assistant', content: body}) }""", body)
    last = p.locator('.row--agent .md').last
    expect(last).to_have_attribute('data-streaming', '1', timeout=2000)
    p.wait_for_timeout(250)
    caret = last.evaluate("e => getComputedStyle(e.lastElementChild, '::after').width")
    part = len(last.inner_text())
    check('fresh answer streams with a caret', caret == '7px' and part < len(body), f'caret width={caret}, {part}/{len(body)} chars shown')
    p.screenshot(path=f'{A.shots}/desktop-ko-streaming.png')
    expect(last).not_to_have_attribute('data-streaming', '1', timeout=6000)
    check('code block has a language label', last.locator('.codeblk__lang').inner_text() == 'python')
    check('markdown table rendered', last.locator('table td').count() == 2)
    last.locator('[data-copy-code]').click()
    clip = p.evaluate('navigator.clipboard.readText()')
    said = last.locator('[data-copy-code]').inner_text()
    check('code copy button copies the code only', clip == "def hi():\n    return 'hi'", repr(clip))
    check('copy button confirms in Korean', said == '복사했습니다', said)
    last.scroll_into_view_if_needed(); p.wait_for_timeout(300)
    p.screenshot(path=f'{A.shots}/desktop-ko-code.png')
    check('markdown: no console errors', not p.errors, '; '.join(p.errors)[:300])
    ctx.close()

with sync_playwright() as pw:
    b = pw.chromium.launch()
    for fn, args in ((run_desktop, ()), (run_failure, ()), (run_markdown, ()), (run_phone, ('dark',)), (run_phone, ('light',))):
        try: fn(b, *args)
        except Exception as e: check(f'{fn.__name__}{args} completed', False, str(e)[:600])
    b.close()
ok = sum(1 for _, o, _ in RESULTS if o)
print(f'\nSUMMARY: {ok} passed, {len(RESULTS) - ok} failed of {len(RESULTS)}')
sys.exit(0 if ok == len(RESULTS) else 1)
