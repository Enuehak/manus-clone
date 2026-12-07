import json, sys
sys.argv=[sys.argv[0],'x','y']; exec(open('live_probe.py').read().split('with sync_playwright()')[0])
with sync_playwright() as pw:
    b = pw.chromium.launch(proxy=proxy())
    pg = b.new_page(viewport={'width': 1440, 'height': 900})
    pg.goto('https://manus.im/share/3mxSQfimz4uq6SA1715Ew2?replay=1', wait_until='domcontentloaded', timeout=60000)
    for t in (6, 14):
        pg.wait_for_timeout(6000 if t == 6 else 8000)
        pg.screenshot(path=f'live/replay_{t}s.png'); json.dump(pg.evaluate(JS), open(f'live/replay_{t}s.json', 'w'))
    # top of the completed share1 page (user message + step groups)
    pg.goto('https://manus.im/share/lR2i9COtWc3esId2bPF0B0', wait_until='domcontentloaded', timeout=60000); pg.wait_for_timeout(9000)
    pg.evaluate("()=>{for(const e of document.querySelectorAll('*')){if(e.scrollHeight>e.clientHeight+50&&getComputedStyle(e).overflowY.match(/auto|scroll/))e.scrollTop=0}window.scrollTo(0,0)}")
    pg.wait_for_timeout(1500); pg.screenshot(path='live/share1_top.png'); json.dump(pg.evaluate(JS), open('live/share1_top.json', 'w'))
    b.close()
print('ok')
