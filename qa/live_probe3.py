import json, sys
sys.argv=[sys.argv[0],'x','y']; exec(open('live_probe.py').read().split('with sync_playwright()')[0])
with sync_playwright() as pw:
    b = pw.chromium.launch(proxy=proxy())
    pg = b.new_page(viewport={'width': 1440, 'height': 900})
    pg.goto('https://manus.im/share/lR2i9COtWc3esId2bPF0B0', wait_until='domcontentloaded', timeout=60000); pg.wait_for_timeout(9000)
    # expand first step group then click its first tool row to open the computer panel
    pg.get_by_text('Collect recent posts and comments from r/ManusOfficial').first.click(); pg.wait_for_timeout(1200)
    cands = pg.locator('text=/^(Browsing|Executing command|Creating file|Searching|Scrolling)/')
    print('tool rows', cands.count())
    if cands.count(): cands.first.click(); pg.wait_for_timeout(2500)
    pg.screenshot(path='live/share1_computer.png'); json.dump(pg.evaluate(JS), open('live/share1_computer.json','w'))
    b.close()
