"""Capture the phone home (dark, ko-KR, 393x695 @3x = the page area of a 1179x2556 phone screenshot)
and score it against a reference phone screenshot cropped to that page area.
usage: python qa/tools/mobile_ref.py --ref IMG.png [--state home|drawer|menu] [--url http://127.0.0.1:5173/] [--out DIR]"""
import argparse, json, pathlib
import numpy as np
from PIL import Image
from skimage.metrics import structural_similarity
from playwright.sync_api import sync_playwright

TOP, H = 177, 2085        # px rows of the page area in the reference (59pt browser inset, 695pt page)

ap = argparse.ArgumentParser()
ap.add_argument('--ref', required=True); ap.add_argument('--state', default='home')
ap.add_argument('--task', action='append', default=[], help='seed a task title into the drawer list (repeatable)')
ap.add_argument('--url', default='http://127.0.0.1:5173/'); ap.add_argument('--out', default='/tmp/mobile-ref')
a = ap.parse_args()
out = pathlib.Path(a.out); out.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    b = p.chromium.launch()
    c = b.new_context(viewport={'width': 393, 'height': 695}, device_scale_factor=3, is_mobile=True, has_touch=True,
                      color_scheme='dark', locale='ko-KR')
    if a.task:
        c.add_init_script('localStorage.setItem("tasks",' + json.dumps(json.dumps([{'id': f'ref-{i}', 'title': t, 'status': 'completed'} for i, t in enumerate(a.task)])) + ')')
    pg = c.new_page(); errs = []
    pg.on('pageerror', lambda e: errs.append(str(e)))
    pg.goto(a.url); pg.wait_for_selector('[data-test=mobile-home]'); pg.wait_for_timeout(800)
    if a.state == 'drawer': pg.click('[data-test=burger]')
    if a.state == 'menu': pg.click('[data-test=model-pill]')
    pg.wait_for_timeout(600)
    shot = out / f'clone-{a.state}.png'; pg.screenshot(path=str(shot)); b.close()
ref = Image.open(a.ref).convert('RGB').crop((0, TOP, 1179, TOP + H)); ref.save(out / f'ref-{a.state}.png')
cl = Image.open(shot).convert('RGB')
A, B = np.asarray(ref).astype(int), np.asarray(cl).astype(int)
pm = float((np.abs(A - B).max(axis=2) <= 26).mean())      # same per-channel tolerance as pixelmatch threshold 0.1
ss = float(structural_similarity(np.asarray(ref.convert('L')), np.asarray(cl.convert('L'))))
Image.fromarray(np.hstack([np.asarray(ref), np.asarray(cl)]).astype('uint8')).resize((786, 695)).save(out / f'side-{a.state}.png')
print(json.dumps({'state': a.state, 'pixel_match_pct': round(pm * 100, 2), 'ssim': round(ss, 4), 'masks': 0, 'page_errors': errs}))
