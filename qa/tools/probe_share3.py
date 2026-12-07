#!/usr/bin/env python3
"""Probe 3: panel-open chat wrapper geometry + computer panel internals (live share)."""
import json, os, time
from playwright.sync_api import sync_playwright
OUT = '/workspace/tmp/live-probe'
SHARE = 'https://manus.im/share/lR2i9COtWc3esId2bPF0B0'
DUMP = r"""
() => {
  const R = r => [Math.round(r.x*10)/10, Math.round(r.y*10)/10, Math.round(r.width*10)/10, Math.round(r.height*10)/10];
  const out = [];
  const info = (el, tag) => { const r = el.getBoundingClientRect(), cs = getComputedStyle(el);
    out.push({tag, t: el.tagName.toLowerCase(), c: String(el.className||'').slice(0,70), box: R(r), pad: cs.padding,
      bg: cs.backgroundColor, rad: cs.borderRadius, disp: cs.display, gap: cs.gap, mw: cs.maxWidth, w: cs.width,
      fs: cs.fontSize, lh: cs.lineHeight, fw: cs.fontWeight, col: cs.color, border: cs.borderLeftWidth+'/'+cs.borderTopWidth+' '+cs.borderTopColor,
      txt: (el.textContent||'').trim().slice(0,40)}); };
  // ancestor chain from the date stamp (may be scrolled out but still in DOM)
  const dateEl = [...document.querySelectorAll('div,span,p')].find(e => /^[A-Z][a-z]{2} \d{1,2} \d{1,2}:\d{2} (AM|PM)$/.test((e.textContent||'').trim()));
  if (dateEl) { let e = dateEl; for (let i=0;i<8&&e;i++){ info(e,'anc'+i); e=e.parentElement } }
  // panel parts by text
  const find = (re, max) => [...document.querySelectorAll('body *')].filter(e => re.test((e.textContent||'').trim()) && (e.textContent||'').trim().length < (max||80));
  for (const [re, max] of [[/^.?Agent.s computer$|^.?Manus.s computer$/, 40]]) {}
  const pill = find(/^(Manus|Agent)'s computer$/, 40).sort((a,b)=>a.textContent.length-b.textContent.length)[0];
  if (pill) { let e = pill; for (let i=0;i<4&&e;i++){ info(e,'pill'+i); e=e.parentElement } }
  const using = find(/^(Manus|Agent) is using$/, 40)[0]; if (using) { info(using,'using'); info(using.parentElement,'using-row'); info(using.parentElement.parentElement,'status-bar'); }
  const editor = document.querySelector('.monaco-editor'); if (editor) { info(editor,'monaco'); info(editor.parentElement,'monaco-p'); info(editor.parentElement.parentElement,'monaco-pp'); }
  const stepbar = [...document.querySelectorAll('button')].filter(e=>/Step \d+\/\d+/.test(e.textContent||'')).pop();
  if (stepbar) { info(stepbar,'stepbar'); for (const c of stepbar.children) { info(c,'stepbar-child'); for (const cc of c.children) info(cc,'stepbar-gc'); } }
  const track = [...document.querySelectorAll('body *')].filter(e=>{const cs=getComputedStyle(e); return cs.height==='4px' && parseFloat(cs.borderRadius)>100}); 
  track.slice(0,2).forEach(e=>{info(e,'track'); info(e.parentElement,'track-parent')});
  return out;
}
"""
with sync_playwright() as pw:
    b = pw.chromium.launch(args=['--disable-gpu','--no-sandbox','--font-render-hinting=none'])
    ctx = b.new_context(viewport={'width':1440,'height':900}, device_scale_factor=1, locale='en-US', timezone_id='America/Los_Angeles', color_scheme='light')
    p = ctx.new_page(); p.goto(SHARE, wait_until='domcontentloaded', timeout=60000)
    for _ in range(60):
        if p.evaluate("()=>[...document.images].every(i=>i.complete) && /Step\\s*\\d/.test(document.body.innerText)"): break
        time.sleep(0.5)
    time.sleep(2)
    p.add_style_tag(content='#credential_picker_container,#credential_picker_iframe,iframe[src*="accounts.google.com"]{display:none!important}')
    pt = p.evaluate("""()=>{const els=[...document.querySelectorAll('body *')].filter(e=>/Step\\s*\\d+\\s*\\/\\s*\\d+/.test(e.textContent||'')&&(e.textContent||'').length<200);els.sort((a,b)=>a.textContent.length-b.textContent.length);const el=els[0];let bar=el;for(let i=0;i<8&&bar;i++){const r=bar.getBoundingClientRect();if(r.width>Math.min(300,innerWidth*0.7))break;bar=bar.parentElement}const r=bar.getBoundingClientRect();return [r.left+31,r.top+r.height/2]}""")
    p.mouse.click(pt[0], pt[1]); time.sleep(4)
    for r in p.evaluate(DUMP):
        print(f"{r['tag']:11s} {r['t']:6s} {str(r['box']):30s} disp={r['disp']:6s} pad={r['pad']:<22s} gap={r['gap']:<7s} mw={r['mw']:<8s} w={r['w']:<8s} bg={r['bg']:<20s} r={r['rad']:<10s} {r['fs']}/{r['lh']} {r['fw']} {r['col']} | {r['txt'][:36]}")
    json.dump(p.evaluate(DUMP), open(f'{OUT}/panel-parts.json','w'), indent=1, ensure_ascii=False)
    p.screenshot(path=f'{OUT}/panel-now.png')
    b.close()
