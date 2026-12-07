import argparse
import json
import pathlib

from playwright.sync_api import sync_playwright

ap = argparse.ArgumentParser()
ap.add_argument('--browser', choices=('chromium', 'webkit'), default='chromium')
ap.add_argument('--url', default='http://127.0.0.1:5173/')
ap.add_argument('--out', default='worker-out')
ap.add_argument('--task', action='append', help='seed a task title into the drawer list (repeatable)')
ap.add_argument('--scheme', choices=('dark', 'light'), default='dark')
a = ap.parse_args()

out = pathlib.Path(a.out)
out.mkdir(parents=True, exist_ok=True)
files = []
page_errors = []

with sync_playwright() as p:
    browser = getattr(p, a.browser).launch()
    context = browser.new_context(
        viewport={'width': 393, 'height': 695},
        device_scale_factor=3,
        is_mobile=True,
        has_touch=True,
        color_scheme=a.scheme,
        locale='ko-KR',
    )
    task_titles = a.task or ['AI 에이전트의 경품 응모 지원']
    tasks = [{'id': f'ref-{i}', 'title': title, 'status': 'completed'} for i, title in enumerate(task_titles)]
    context.add_init_script('localStorage.setItem("tasks",' + json.dumps(json.dumps(tasks)) + ')')

    for state in ('home', 'drawer', 'menu'):
        page = context.new_page()
        page.on('pageerror', lambda error: page_errors.append(str(error)))
        page.goto(a.url)
        page.wait_for_selector('[data-test=mobile-home]')
        page.wait_for_timeout(800)
        if state == 'drawer':
            page.click('[data-test=burger]')
        if state == 'menu':
            page.click('[data-test=model-pill]')
        page.wait_for_timeout(600)
        shot = out / f'{a.browser}-{state}.png'
        page.screenshot(path=str(shot))
        files.append(str(shot))
        page.close()

    context.close()
    browser.close()

print(json.dumps({'browser': a.browser, 'files': files, 'page_errors': page_errors}, ensure_ascii=False))
