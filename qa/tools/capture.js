// usage: node capture.js <W> <H> <run> [comma list of target names]
// Captures real Manus public pages + clone pages at one viewport, and records
// (a) brand mask boxes and (b) region boxes from each page's own DOM.
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const fs = require('fs');
const [W, H, RUN, ONLY] = [+process.argv[2], +process.argv[3], process.argv[4], process.argv[5]];
const OUT = `/tmp/qa-tools/shots/${W}x${H}/run${RUN}`; fs.mkdirSync(OUT, { recursive: true });
const sleep = ms => new Promise(r => setTimeout(r, ms));
const mobile = W < 600;
const FREEZE = `*{caret-color:transparent!important}`; // applied identically to real and clone
const SHARE = 'https://manus.im/share/lR2i9COtWc3esId2bPF0B0';
const CLONE = 'http://127.0.0.1:4173';
const TARGETS = [
  { name: 'real-home', url: 'https://manus.im/', wait: 8000, kind: 'real' },
  { name: 'real-share', url: SHARE, wait: 10000, kind: 'real' },
  { name: 'real-share-computer', url: SHARE, wait: 10000, kind: 'real', action: 'openComputer' },
  { name: 'clone-home', url: CLONE + '/', wait: 3000, kind: 'clone' },
  { name: 'clone-task', url: CLONE + '/?demo=1#/task/demo', wait: 12000, kind: 'clone' },
  { name: 'clone-task-closed', url: CLONE + '/?demo=1#/task/demo', wait: 12000, kind: 'clone', action: 'closeComputer' },
].filter(t => !ONLY || ONLY.split(',').includes(t.name));

// Runs in the page. Returns {masks:[[x,y,w,h,label]], regions:{name:[x,y,w,h]}}
function inspect(kind) {
  const W = innerWidth, H = innerHeight;
  const R = r => [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)];
  const vis = r => r.width > 0 && r.height > 0 && r.bottom > 0 && r.top < H && r.right > 0 && r.left < W;
  const masks = [];
  // brand words: real = "Manus"/"manus" as a whole word (not r/ManusOfficial); clone = "Agent" brand + ◆ glyph
  const re = kind === 'real' ? /(^|[^A-Za-z/])(manus)(?![A-Za-z])/gi : /(◆\s*)?\bAgent\b/g;
  const tw = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let n; while ((n = tw.nextNode())) {
    const t = n.nodeValue; re.lastIndex = 0; let m;
    const pe = n.parentElement; if (!pe) continue; const cs = getComputedStyle(pe); if (cs.visibility === 'hidden' || cs.display === 'none') continue;
    while ((m = re.exec(t))) {
      let s = m.index, e = m.index + m[0].length;
      if (kind === 'real') { s = m.index + m[1].length; e = s + m[2].length; }
      const rg = document.createRange(); rg.setStart(n, s); rg.setEnd(n, e);
      for (const r of rg.getClientRects()) if (vis(r)) masks.push([...R(r), 'brand-word:' + t.slice(s, e)]);
    }
  }
  // logos: small svg/img in the top bar left area, or immediately left of a brand word
  for (const el of document.querySelectorAll('svg,img')) {
    const r = el.getBoundingClientRect(); if (!vis(r) || r.width > 48 || r.height > 48 || r.width < 8) continue;
    const topLeft = r.top < 56 && r.left < Math.min(120, W * 0.3);
    const nearWord = masks.some(m => m[4].startsWith('brand') && Math.abs((m[1] + m[3] / 2) - (r.top + r.height / 2)) < 14 && m[0] - r.right >= -2 && m[0] - r.right < 20);
    if (topLeft || nearWord) masks.push([...R(r), 'logo:' + el.tagName.toLowerCase()]);
  }
  // home-page wordmark link (svg wordmark has no text node)
  for (const a of document.querySelectorAll('a[href="/"],a[href="https://manus.im/"]')) { const r = a.getBoundingClientRect(); if (vis(r) && r.top < 60 && r.width < 200) masks.push([...R(r), 'logo:home-link']); }
  if (kind === 'real') for (const a of document.querySelectorAll('a')) { const r = a.getBoundingClientRect(); if (vis(r) && r.top < 56 && r.left < W * 0.25 && r.width < 200 && a.querySelector('svg,img')) masks.push([...R(r), 'logo:header-link']); }
  if (kind === 'clone') for (const el of document.querySelectorAll('.logo')) { const r = el.getBoundingClientRect(); if (vis(r)) masks.push([...R(r), 'logo:clone']); }

  // regions
  const regions = {};
  const box = el => el ? R(el.getBoundingClientRect()) : null;
  const q = s => document.querySelector(s);
  const full = [...document.querySelectorAll('body *')].map(e => [e, e.getBoundingClientRect()]).filter(([e, r]) => r.height >= H - 2 && r.top <= 1);
  if (kind === 'clone') {
    regions.sidebar = box(q('aside.sb'));
    regions.header = box(q('.chatcol > header')) || null;
    regions.chat = box(q('.chatcol'));
    regions.composer = box(q('.chatcol .bottom')) || box(q('.home .box'));
    regions.computer = box(q('.computer'));
  } else {
    const ta = q('textarea') || q('[contenteditable="true"]');
    if (ta) { let c = ta; while (c && c !== document.body) { const s = getComputedStyle(c); if (parseFloat(s.borderRadius) >= 12 && parseFloat(s.borderTopWidth) > 0) break; c = c.parentElement; } regions.composer = box(c); }
    const hdr = [...document.querySelectorAll('header,nav')].map(e => [e, e.getBoundingClientRect()]).filter(([e, r]) => r.top < 2 && r.height > 30 && r.height < 120 && r.left < 2);
    if (hdr.length) regions.header = R(hdr.sort((a, b) => b[1].width - a[1].width)[0][1]);
    // share: computer panel = full-height column starting right of center; chat = full-height column at x=0 narrower than viewport
    const right = full.filter(([e, r]) => r.left > W * 0.3 && r.width > 200).sort((a, b) => b[1].width - a[1].width)[0];
    if (right) regions.computer = R(right[1]);
    const left = full.filter(([e, r]) => r.left < 1 && r.width < W - 2 && r.width > 200).sort((a, b) => b[1].width - a[1].width)[0];
    if (location.pathname.startsWith('/share')) {
      regions.chat = left ? R(left[1]) : [0, 0, W, H];
      // the sticky bottom bar (step bar + replay-completed bar) is the composer-equivalent
      const bars = [...document.querySelectorAll('div')].map(e => [e, e.getBoundingClientRect()]).filter(([e, r]) => getComputedStyle(e).position === 'sticky' && r.bottom > H - 40 && r.height > 30 && r.height < 200 && vis(r));
      if (bars.length) regions.composer = R(bars.sort((a, b) => b[1].height - a[1].height)[0][1]);
    }
  }
  return { masks, regions };
}

async function openComputer(p) {
  // Click the small screenshot thumbnail at the left of the sticky step bar (the row showing "Step n/n").
  for (let attempt = 0; attempt < 4; attempt++) {
    const pt = await p.evaluate(() => {
      const els = [...document.querySelectorAll('body *')].filter(e => /Step\s*\d+\s*\/\s*\d+/.test(e.textContent || '') && (e.textContent || '').length < 200);
      els.sort((a, b) => (a.textContent.length - b.textContent.length));
      const el = els[0]; if (!el) return null;
      let bar = el; for (let i = 0; i < 8 && bar; i++) { const r = bar.getBoundingClientRect(); if (r.width > Math.min(300, innerWidth * 0.7)) break; bar = bar.parentElement; }
      const r = bar.getBoundingClientRect(); return [r.left + 31, r.top + r.height / 2];
    });
    if (pt) {
      await p.mouse.click(pt[0], pt[1]); await sleep(3500);
      const ok = await p.evaluate(() => /is using|computer/i.test(document.body.innerText));
      if (ok) return 'clicked ' + pt.map(Math.round).join(',') + ' (attempt ' + (attempt + 1) + ')';
    }
    await sleep(2000);
  }
  return 'FAILED to open computer panel';
}
async function closeComputer(p) {
  const b = p.locator('.computer button[aria-label="Close"]');
  if (await b.count()) { await b.first().evaluate(x => x.click()); await sleep(1200); return 'closed'; } return 'close btn not found';
}

(async () => {
  let srv;
  if (TARGETS.some(t => t.kind === 'clone')) {
    srv = spawn('npx', ['vite', 'preview', '--host', '127.0.0.1', '--port', '4173', '--strictPort'], { cwd: '/tmp/clone-snap', stdio: 'ignore', detached: true });
    for (let i = 0; i < 40; i++) { try { await (await fetch('http://127.0.0.1:4173/')).text(); break } catch (e) { await sleep(250) } }
  }
  const browser = await chromium.launch({ proxy: require('./proxy')(), args: ['--disable-gpu', '--no-sandbox', '--font-render-hinting=none'] });
  const log = {};
  for (const t of TARGETS) { await (async () => {
    const ctx = await browser.newContext({ viewport: { width: W, height: H }, deviceScaleFactor: 1, isMobile: mobile, hasTouch: mobile,
      locale: 'en-US', timezoneId: 'America/Los_Angeles', colorScheme: 'light',
      userAgent: mobile ? 'Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1'
        : 'Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' });
    const p = await ctx.newPage();
    try {
      const r = await p.goto(t.url, { waitUntil: 'domcontentloaded', timeout: 45000 });
      await sleep(t.wait);
      let act = null;
      if (t.kind === 'real') {
        // normalisation (reported): hide Google One Tap overlay (third-party, not Manus UI)
        await p.addStyleTag({ content: '#credential_picker_container,#credential_picker_iframe,iframe[src*="accounts.google.com"]{display:none!important}' }).catch(() => {});
        if (mobile) { const c = p.getByText('Continue with web', { exact: true }); if (await c.count()) { await c.first().click().catch(() => {}); await sleep(4000); act = 'continue-with-web; '; } }
        // readiness: home placeholder fully typed / share images loaded
        const t0 = Date.now();
        while (Date.now() - t0 < 25000) {
          const ready = await p.evaluate(path => {
            if (path === '/') return !!document.querySelector('p[data-placeholder="Assign a task or ask anything"]');
            return [...document.images].filter(i => { const r = i.getBoundingClientRect(); return r.bottom > 0 && r.top < innerHeight }).every(i => i.complete && i.naturalWidth > 0) && /Step\s*\d/.test(document.body.innerText);
          }, new URL(t.url).pathname).catch(() => false);
          if (ready) break; await sleep(500);
        }
        act = (act || '') + 'ready-after-' + Math.round((Date.now() - t0) / 1000) + 's';
      }
      if (t.action === 'openComputer') act = (act || '') + '; ' + await openComputer(p);
      if (t.action === 'closeComputer') act = await closeComputer(p);
      await p.addStyleTag({ content: FREEZE }).catch(() => {});
      await p.evaluate(() => document.querySelectorAll('video').forEach(v => { try { v.pause(); v.currentTime = 0 } catch (e) {} }));
      await sleep(700);
      const info = await p.evaluate(inspect, t.kind);
      await p.screenshot({ path: `${OUT}/${t.name}.png`, timeout: 60000 });
      log[t.name] = { url: t.url, status: r && r.status(), title: await p.title(), finalUrl: p.url(), action: act, ...info };
    } catch (e) { log[t.name] = { url: t.url, error: String(e).slice(0, 300) }; }
    await ctx.close();
  })(); }
  const f = `${OUT}/log.json`; const prev = fs.existsSync(f) ? JSON.parse(fs.readFileSync(f)) : {};
  fs.writeFileSync(f, JSON.stringify({ ...prev, ...log }, null, 1));
  for (const [k, v] of Object.entries(log)) console.log(k, v.error || `${v.status} masks=${v.masks.length} regions=${Object.entries(v.regions).filter(e => e[1]).map(e => e[0] + ':' + e[1].join('/')).join(' ')} ${v.action || ''}`);
  await browser.close();
  if (srv) try { process.kill(-srv.pid) } catch (e) {}
})();
