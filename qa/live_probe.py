"""Open the live public manus.im pages in headless Chromium and dump computed styles of visible elements.
Uses the sandbox HTTP(S) proxy from the environment if one is set (read by urllib, never printed)."""
import json, sys, urllib.request, urllib.parse
from playwright.sync_api import sync_playwright
def proxy():
    p = urllib.request.getproxies().get('https')
    if not p: return None
    u = urllib.parse.urlparse(p)
    d = {'server': f'{u.scheme}://{u.hostname}:{u.port}'}
    if u.username: d['username'] = urllib.parse.unquote(u.username); d['password'] = urllib.parse.unquote(u.password or '')
    return d
URL = sys.argv[1]; OUT = sys.argv[2]; WAIT = int(sys.argv[3]) if len(sys.argv) > 3 else 8000
JS = r"""() => {
 const props=['display','position','width','height','paddingTop','paddingRight','paddingBottom','paddingLeft','marginTop','marginBottom','gap',
 'fontFamily','fontSize','fontWeight','lineHeight','letterSpacing','color','backgroundColor','backgroundImage','borderTopWidth','borderTopColor','borderTopStyle','borderRightWidth','borderBottomWidth','borderLeftWidth','borderRadius','boxShadow','opacity','textAlign'];
 const out=[];let i=0;
 for(const el of document.querySelectorAll('body *')){
  const r=el.getBoundingClientRect(); if(r.width<1||r.height<1||r.bottom<0||r.top>window.innerHeight*1.5) continue;
  const s=getComputedStyle(el); if(s.visibility==='hidden'||s.display==='none') continue;
  const o={i:i++,tag:el.tagName.toLowerCase(),cls:(el.className&&el.className.baseVal===undefined?String(el.className):'').slice(0,200),
   text:(el.childNodes.length&&[...el.childNodes].some(n=>n.nodeType===3&&n.textContent.trim()))?el.textContent.trim().slice(0,80):'',
   aria:el.getAttribute('aria-label')||'',ph:el.getAttribute('placeholder')||'',
   box:[Math.round(r.x),Math.round(r.y),Math.round(r.width),Math.round(r.height)]};
  for(const p of props)o[p]=s[p]; out.push(o)}
 return out}"""
with sync_playwright() as pw:
    b = pw.chromium.launch(proxy=proxy())
    pg = b.new_page(viewport={'width': 1440, 'height': 900})
    r = pg.goto(URL, wait_until='domcontentloaded', timeout=60000); print('status', r.status if r else None)
    pg.wait_for_timeout(WAIT)
    pg.screenshot(path=OUT + '.png')
    data = pg.evaluate(JS); json.dump(data, open(OUT + '.json', 'w'), indent=0)
    print('elements', len(data), 'title', pg.title())
    b.close()
