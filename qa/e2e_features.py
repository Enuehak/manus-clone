# Feature e2e (2026-12-08, branch hark/features-1208): composer attachments, deliverables, project picker,
# connectors, dictation / voice chat (Web Speech API stubbed: headless Chromium has none), retry, rail
# Websites / Slides / Video, notifications, Cloud and Use-anywhere menus.
# Loaded by qa/e2e_test.py (exec'd before main(), so `test`, `start_task`, `script`, `wait_done`, `BASE`,
# `expect`, `re`, `json`, `A` come from there). Mock model; MOCK_SCRIPT drives the tools.

def _write(tmp_name, data):
    import tempfile
    d = tempfile.mkdtemp()
    path = os.path.join(d, tmp_name)
    with open(path, 'wb') as f:
        f.write(data)
    return path


def _attach(p, button, *paths):
    with p.expect_file_chooser() as fc:
        p.locator(button).first.click()
    fc.value.set_files(list(paths))
    expect(p.locator('[data-test=attach-chip][data-status=ready]')).to_have_count(len(paths), timeout=10000)


def _tool_outputs(c, sid):
    evs = c.ctx.request.get(f'{BASE}/api/v1/sessions/{sid}/events').json()
    rows = evs if isinstance(evs, list) else evs.get('events', [])
    return json.dumps([e for e in rows if (e.get('event') or e.get('type')) == 'tool'], ensure_ascii=False)


SPEECH_STUB = """
(() => {
  window.__spoken = [];
  class FakeRec {
    constructor() { this.lang = ''; this.interimResults = false; this.continuous = false; window.__rec = this }
    start() { setTimeout(() => {
      const said = window.__say || 'hello from voice';
      const res = [Object.assign([{ transcript: said }], { isFinal: true })];
      this.onresult && this.onresult({ results: res });
      this.onend && this.onend();
    }, 150) }
    stop() { this.onend && this.onend() }
  }
  window.SpeechRecognition = FakeRec; window.webkitSpeechRecognition = FakeRec;
  Object.defineProperty(window, 'speechSynthesis', { configurable: true, value: { speak: u => { window.__spoken.push(u.text) }, cancel() {} } });
  window.SpeechSynthesisUtterance = function (t) { this.text = t };
})();
"""


@test
def feature_attachment_upload_reaches_agent_and_bubble(c):
    p = c.page
    p.goto(BASE + '/#/')
    f = _write('brief.txt', 'quarterly revenue 4242\n'.encode())
    _attach(p, '[data-test=attach-btn]', f)
    expect(p.locator('[data-test=attach-chip]')).to_contain_text('brief.txt')
    p.fill('textarea', script(['shell_exec', {'command': 'cat upload/brief.txt'}]))
    p.keyboard.press('Enter')
    p.wait_for_url(re.compile(r'#/task/'))
    sid = p.url.split('#/task/')[1]
    p.wait_for_timeout(1500)
    chat = [x for x in c.sent if x.get('type') == 'chat'][0]
    assert chat['attachments'] and chat['attachments'][0]['id'], chat
    expect(p.locator('.bubble--user .att')).to_contain_text('brief.txt')
    wait_done(p)
    assert 'quarterly revenue 4242' in _tool_outputs(c, sid)
    # the same file opens in the computer panel from the bubble
    p.locator('.bubble--user .att').first.click()
    expect(p.locator('[data-test=computer]')).to_contain_text('quarterly revenue 4242', timeout=8000)
    # task composer: attach a second file on the finished task, it is staged for the next run
    g = _write('second.csv', b'a,b\n7,8\n')
    _attach(p, '[data-test=task-attach]', g)
    p.fill('.inp input', script(['shell_exec', {'command': 'cat upload/second.csv'}]))
    p.keyboard.press('Enter')
    expect(p.locator('.bubble--user .att', has_text='second.csv')).to_be_visible()
    expect(p.locator('.notice--done')).to_have_count(2, timeout=40000)
    assert '7,8' in _tool_outputs(c, sid)
    p.screenshot(path=f'{A.shots}/feature-attachments.png')


@test
def feature_task_files_attached_to_final_answer(c):
    p = c.page
    sid = start_task(p, script(['file_write', {'path': 'summary.md', 'content': '# Summary\nSales grew 12%.'}],
                               ['shell_exec', {'command': "printf 'q,v\\n1,2\\n' > table.csv"}]))
    wait_done(p)
    card = p.locator('[data-test=file-preview]')
    expect(card).to_have_attribute('data-file-name', 'summary.md')
    expect(card).to_contain_text('Sales grew 12%')
    expect(p.locator('.fchip', has_text='table.csv')).to_be_visible()
    href = card.locator('a[download]').get_attribute('href')
    r = c.ctx.request.get(BASE + href)
    assert r.ok and r.body() == b'# Summary\nSales grew 12%.', (r.status, r.body()[:60])
    p.locator('[data-test=view-all-files]').click()
    expect(p.locator('[data-test=files-dialog]')).to_contain_text('table.csv')


@test
def feature_choose_project_starts_task_inside_it(c):
    p = c.page
    p.goto(BASE + '/#/')
    p.locator('[data-test=project-btn]').click()
    expect(p.locator('[data-test=project-menu-pop]')).to_be_visible()
    p.locator('[data-test=project-new]').click()
    p.fill('[data-test=project-new-name]', 'Feature project')
    p.keyboard.press('Enter')
    expect(p.locator('[data-test=project-btn]')).to_contain_text('Feature project')
    p.fill('textarea', 'Write hello')
    with p.expect_response(lambda r: r.url.endswith('/api/v1/sessions') and r.request.method == 'POST') as created:
        p.keyboard.press('Enter')
    task = created.value.json()
    assert task.get('project_id'), task
    projects = c.ctx.request.get(BASE + '/api/v1/projects').json()
    assert any(x['id'] == task['project_id'] and x['name'] == 'Feature project' for x in projects)
    wait_done(p)


@test
def feature_connectors_switch_tools_off(c):
    p = c.page
    p.goto(BASE + '/#/')
    p.evaluate("localStorage.removeItem('connectors_off')")
    p.reload()
    p.locator('[data-test=connectors-btn]').click()
    item = p.locator('[data-connector=search]')
    expect(item).to_have_attribute('aria-checked', 'true')
    item.click()
    expect(item).to_have_attribute('aria-checked', 'false')
    p.keyboard.press('Escape')
    sid = start_task(p, script(['web_search', {'query': 'example domain'}]))
    wait_done(p)
    chat = [x for x in c.sent if x.get('type') == 'chat'][0]
    assert 'web_search' in chat.get('disabled_tools', []), chat
    assert 'switched web_search off' in _tool_outputs(c, sid)
    p.evaluate("localStorage.removeItem('connectors_off')")


@test
def feature_microphone_dictates_and_voice_chat_sends_and_speaks(c):
    p = c.page
    p.add_init_script(SPEECH_STUB)
    p.goto(BASE + '/#/')
    p.evaluate("window.__say = 'Write hello'")
    p.locator('[data-test=mic-btn]').click()
    expect(p.locator('textarea')).to_have_value('Write hello', timeout=4000)
    p.fill('textarea', '')
    # voice chat: what is said is sent, and the replies are read aloud
    p.locator('[data-test=voice-btn]').click()
    p.wait_for_url(re.compile(r'#/task/'), timeout=8000)
    expect(p.locator('.bubble--user')).to_contain_text('Write hello')
    wait_done(p)
    spoken = p.evaluate('window.__spoken')
    assert spoken and any(s.strip() for s in spoken), spoken
    p.locator('[data-test=task-header]').count()  # task view still in place


@test
def feature_unsupported_voice_input_says_so(c):
    p = c.page
    p.add_init_script("delete window.SpeechRecognition; delete window.webkitSpeechRecognition")
    p.goto(BASE + '/#/')
    p.locator('[data-test=mic-btn]').click()
    expect(p.locator('[data-test=speech-error]')).to_contain_text('not supported')


@test
def feature_retry_resends_the_question(c):
    p = c.page
    start_task(p, 'Write hello')
    wait_done(p)
    before = [x for x in c.sent if x.get('type') == 'chat']
    p.locator('[data-test=msg-retry]').first.click()
    p.wait_for_timeout(800)
    after = [x for x in c.sent if x.get('type') == 'chat']
    assert len(after) == len(before) + 1 and after[-1]['message'] == 'Write hello', after
    expect(p.locator('.notice--done')).to_have_count(2, timeout=40000)


@test
def feature_rail_websites_slides_video_and_notifications(c):
    p = c.page
    start_task(p, script(['create_slides_doc', {'title': 'Rail deck', 'slides': [{'title': 'One', 'bullets': ['a']}]}],
                         ['file_write', {'path': 'site/index.html', 'content': '<!doctype html><title>Shop</title><h1>Shop</h1>'}]))
    wait_done(p)
    p.goto(BASE + '/#/')
    p.locator('[data-test=rail] [data-k=slides]').click()
    expect(p.locator('[data-test=library-title]')).to_have_text('Slides')
    expect(p.locator('.library-page')).to_contain_text('rail', ignore_case=True)
    expect(p.locator('.library-page')).not_to_contain_text('index.html')
    p.locator('[data-test=rail] [data-k=web]').click()
    expect(p.locator('[data-test=library-title]')).to_have_text('Websites')
    expect(p.locator('.library-page')).to_contain_text('index.html')
    p.locator('[data-test=rail] [data-k=video]').click()
    expect(p.locator('[data-test=library-title]')).to_have_text('Videos')
    expect(p.locator('[data-test=library-empty]')).to_contain_text('No videos yet')
    # notifications: the finished task is listed and opens; the dot clears once seen
    p.evaluate("localStorage.setItem('notifications_seen', '1')")
    p.goto(BASE + '/#/'); p.reload()
    expect(p.locator('[data-test=unread-dot]')).to_be_visible(timeout=20000)
    p.locator('[data-test=rail] [aria-label=Notifications]').click()
    expect(p.locator('[data-test=notification]').first).to_contain_text('Task completed')
    p.keyboard.press('Escape')
    expect(p.locator('[data-test=unread-dot]')).to_have_count(0)
    p.locator('[data-test=rail] [aria-label=Notifications]').click()
    p.locator('[data-test=notification]').first.click()
    p.wait_for_url(re.compile(r'#/task/'))


@test
def feature_cloud_and_use_anywhere_menus(c):
    p = c.page
    p.goto(BASE + '/#/')
    p.locator('[data-test=cloud-btn]').click()
    expect(p.locator('[data-test=cloud-pop]')).to_contain_text('Cloud computer')
    p.locator('[data-test=cloud-my-browser]').click()
    expect(p.locator('dialog.settings-dialog')).to_be_visible()
    p.keyboard.press('Escape')
    p.locator('[data-test=rail] [aria-label="Use anywhere"]').click()
    pop = p.locator('[data-test=anywhere-pop]')
    expect(pop).to_contain_text('On your phone')
    p.context.grant_permissions(['clipboard-read', 'clipboard-write'])
    p.locator('[data-test=anywhere-phone]').click()
    expect(pop).to_contain_text('Link copied')
    assert p.evaluate('navigator.clipboard.readText()').startswith(BASE)


@test
def feature_phone_composer_attach_project_and_menus(c):
    m = c.ctx.browser.new_context(viewport={'width': 390, 'height': 844}, is_mobile=True, has_touch=True)
    try:
        p = m.new_page()
        p.goto(BASE + '/#/')
        f = _write('phone.txt', b'phone upload 99')
        _attach(p, '[data-test=attach-btn]', f)
        p.locator('[data-test=connectors-btn]').click()
        expect(p.locator('[data-test=connectors-pop]')).to_be_visible()
        p.keyboard.press('Escape')
        p.locator('[data-test=project-btn]').click()
        expect(p.locator('[data-test=project-menu-pop]')).to_be_visible()
        p.keyboard.press('Escape')
        p.fill('textarea', script(['shell_exec', {'command': 'cat upload/phone.txt'}]))
        p.keyboard.press('Enter')
        p.wait_for_url(re.compile(r'#/task/'))
        expect(p.locator('.notice--done')).to_be_visible(timeout=40000)
        sid = p.url.split('#/task/')[1]
        evs = m.request.get(f'{BASE}/api/v1/sessions/{sid}/events').json()
        assert 'phone upload 99' in json.dumps(evs)
    finally:
        m.close()
