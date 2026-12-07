// node measure.js <page: home|share|computer> ; dumps getComputedStyle for key live elements at 1440x900
//
// FIX 2026-12-07 (qa slot): page.evaluate() passes ONE serialized argument into the page, so the old
// `grab(spec, PROPS)` received the array as `spec` and undefined as `PROPS` and threw.
// grab now takes a single [spec, PROPS] param and is called as page.evaluate(grab, [SPECS.x, PROPS])
// — the same thing as page.evaluate(([s,p])=>grab(s,p), [...]) with the body living in the page.
//
// CALIBRATION 2026-12-07: byText now prefers elements that are actually on screen (the share page keeps
// off-screen copies of the planner row), and the `computer` run also writes a structured panel dump
// under `deep` (header / tab pill / status bar / monaco body / playback timeline / step bar / expanded
// task-progress list) instead of only the old flat probes.
const { chromium } = require('playwright'); const fs = require('fs');
try { fs.mkdirSync('shots', { recursive: true }) } catch {}
const which = process.argv[2];
const sleep = ms => new Promise(r => setTimeout(r, ms));
const SHARE = 'https://manus.im/share/lR2i9COtWc3esId2bPF0B0';
const PROPS = ['fontFamily', 'fontSize', 'lineHeight', 'fontWeight', 'letterSpacing', 'color', 'backgroundColor', 'borderTopWidth', 'borderTopStyle', 'borderTopColor', 'borderBottomWidth', 'borderBottomColor', 'borderRightWidth', 'borderRightColor', 'borderRadius', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'marginTop', 'marginBottom', 'gap', 'boxShadow', 'opacity', 'textAlign'];
function grab([spec, PROPS]) {
  const out = {};
  const onScreen = e => { const r = e.getBoundingClientRect(); return r.width > 0 && r.height > 0 && r.top < innerHeight && r.bottom > 0 && r.left < innerWidth && r.right > 0 };
  const byText = (re, filt) => [...document.querySelectorAll('body *')].filter(e => { const t = (e.innerText || e.textContent || '').trim(); return re.test(t) && (!filt || filt(e)); }).sort((a, b) => (onScreen(b) - onScreen(a)) || ((a.innerText || '').length - (b.innerText || '').length))[0];
  const up = (e, pred, n = 8) => { while (e && n--) { if (pred(e)) return e; e = e.parentElement; } return null; };
  const cs = (e) => { if (!e) return null; const s = getComputedStyle(e); const r = e.getBoundingClientRect(); const o = { box: [r.x, r.y, r.width, r.height].map(Math.round), tag: e.tagName.toLowerCase() }; for (const p of PROPS) { const v = s[p]; if (v && !['0px', 'none', 'normal', 'rgba(0, 0, 0, 0)', 'start', '1'].includes(v) || ['fontFamily', 'fontSize', 'lineHeight', 'fontWeight', 'color'].includes(p)) o[p] = v; } return o; };
  const card = e => up(e, x => { const s = getComputedStyle(x); return parseFloat(s.borderRadius) >= 8 && (s.backgroundColor !== 'rgba(0, 0, 0, 0)' || parseFloat(s.borderTopWidth) > 0); });
  for (const [k, how] of Object.entries(spec)) {
    try {
      let e = null;
      if (how.sel) e = document.querySelector(how.sel);
      if (how.text) e = byText(new RegExp(how.text), how.leaf ? x => x.children.length === 0 : null);
      if (e && how.card) e = card(e);
      if (e && how.parent) for (let i = 0; i < how.parent; i++) e = e.parentElement;
      out[k] = cs(e);
      if (how.before && e) { const b = getComputedStyle(e.querySelector('p') || e, '::before'); out[k].placeholder = { content: b.content, color: b.color, fontSize: b.fontSize }; }
    } catch (err) { out[k] = { error: String(err) } }
  }
  return out;
}
const SPECS = {
  home: {
    body: { sel: 'body' },
    nav_header: { sel: 'header' },
    nav_link_Features: { text: '^Features$', leaf: true },
    signin_btn: { text: '^Sign in$', leaf: true, parent: 0 },
    signup_btn: { text: '^Sign up$', leaf: true },
    announce_banner: { text: '^Introducing Manus 2\\.0$', parent: 2 },
    greeting_h1: { sel: 'h1' },
    composer_card: { sel: '[contenteditable="true"]', card: true },
    composer_editor: { sel: '[contenteditable="true"]', before: true },
    chip_create_slides: { text: '^Create slides$', card: true },
    chip_label: { text: '^Create slides$', leaf: true },
    chip_new_badge: { text: '^New$', leaf: true },
    chip_more: { text: '^More$', leaf: true },
  },
  share: {
    header: { sel: 'header' },
    header_title: { text: '^Analyze Social Sentiment of r/ManusOfficial Past 48 Hours$', leaf: false },
    model_selector: { text: '^Manus 2\\.0 Max$', leaf: true },
    signin_btn: { text: '^Sign in$', leaf: true },
    user_bubble: { text: '^[Aa]nalyze the social sentiment', card: true },
    plan_row_text: { text: '^(Navigate|Search|Collect|Analyz|Access|Gather|Compile|Scrape|Visit|Browse)[^\\n]{5,80}$', leaf: true },
    tool_chip: { text: '^(Browsing|Using|Executing|Creating file|Editing file|Searching|Reading)', leaf: true, card: true },
    task_completed: { text: '^Task completed$', leaf: true },
    file_card: { text: '^Complete r/ManusOfficial Data', card: true },
    planner_bar: { text: '^Step \\d+ ?/ ?\\d+$', leaf: true, card: true },
    planner_step_count: { text: '^Step \\d+ ?/ ?\\d+$', leaf: true },
    replay_bar: { text: '^Manus task replay completed\\.$', card: true },
    replay_text: { text: '^Manus task replay completed\\.$', leaf: true },
    watch_again_btn: { text: '^Watch again$', card: true },
    try_it_btn: { text: '^Try it yourself$', card: true },
    agent_paragraph: { sel: 'p' },
  },
};
// The panel is a right-hand 720px column at 1440x900. Tailwind class substrings are used as anchors because
// the site keeps no stable ids; every entry falls back to text when the class is gone (check the log line).
SPECS.computer = {
  panel_header: { sel: 'div.desktop-drag' },
  panel_tab: { sel: 'div[class*="h-[32px]"][class*="rounded"]' },
  panel_tab_label: { text: "^Manus's computer$", leaf: true },
  status_line: { sel: '[title^="Manus is using"]' },
  status_file_chip: { sel: 'code' },
  editor_heading: { text: '^# Social Sentiment Analysis', leaf: false },
  editor_body_line: { text: '^Posts were collected', leaf: false },
  step_bottom_row: { text: '^Deliver final sentiment analysis report to user$', leaf: true },
  progress_track: { sel: '[role="slider"], input[type="range"]' },
};
// Structured panel dump (runs in the page). Anchors: panel root = the right column.
function collectPanel() {
  const P = ['fontFamily', 'fontSize', 'lineHeight', 'fontWeight', 'letterSpacing', 'color', 'backgroundColor', 'borderTopWidth', 'borderTopColor', 'borderBottomWidth', 'borderBottomColor', 'borderLeftWidth', 'borderLeftColor', 'borderRadius', 'paddingTop', 'paddingRight', 'paddingBottom', 'paddingLeft', 'gap', 'boxShadow', 'opacity', 'display', 'position', 'textAlign'];
  const cs = (e) => {
    if (!e) return null;
    const s = getComputedStyle(e), r = e.getBoundingClientRect();
    const o = { box: [r.x, r.y, r.width, r.height].map(Math.round), tag: e.tagName.toLowerCase(), cls: String(e.className || '').slice(0, 90) };
    for (const p of P) o[p] = s[p];
    const own = [...e.childNodes].filter(n => n.nodeType === 3).map(n => n.textContent.trim()).filter(Boolean).join(' ');
    o.text = (own || (e.innerText || '').trim()).slice(0, 120);
    return o;
  };
  const q = s => document.querySelector(s);
  const all = s => [...document.querySelectorAll(s)];
  const root = all('body *').find(e => { const r = e.getBoundingClientRect(); return Math.abs(r.left - 720) < 3 && r.width > 600 && r.height > 800; });
  const right = all('body *').filter(e => { const r = e.getBoundingClientRect(); return r.left >= 715 && r.width > 2; });
  const header = q('div.desktop-drag');
  const tab = q('div[class*="h-[32px]"][class*="rounded"]');
  const statusBar = all('div').find(e => /h-\[56px\]/.test(String(e.className)) && /border-b/.test(String(e.className)));
  const playRow = all('div').find(e => /h-\[45px\]/.test(String(e.className)));
  const stepButton = all('button').find(e => /p-\[16px\]/.test(String(e.className)) && e.getBoundingClientRect().width > 600);
  const track = all('span').find(e => /h-\[4px\]/.test(String(e.className)) && /flex-1/.test(String(e.className)));
  const lines = all('.monaco-editor .view-line');
  const spans = all('.monaco-editor .view-line span').filter(s => s.textContent.trim());
  const colors = {};
  for (const s of spans) { const st = getComputedStyle(s); const k = st.color + ' | ' + st.fontWeight; if (!colors[k]) colors[k] = s.textContent.trim().slice(0, 40); }
  const monaco = q('.monaco-editor');
  const firstLine = lines[0];
  const statusText = all('[title^="Manus is using"]')[0] || all('div').filter(e => (e.innerText || '').includes('Manus is using') && e.getBoundingClientRect().left > 720 && e.getBoundingClientRect().width < 300)[0];
  return {
    viewport: [innerWidth, innerHeight],
    panel_root: cs(root),
    header: cs(header),
    tab: cs(tab),
    tab_label: cs(tab && tab.querySelector('span')),
    status_bar: cs(statusBar),
    status_text: cs(statusText),
    status_tool_chip: cs(all('span').find(e => e.textContent.trim() === 'Editor' && e.getBoundingClientRect().left > 720) ),
    status_action: cs(all('div').find(e => /truncate/.test(String(e.className)) && /Creating file/.test(e.textContent) && e.getBoundingClientRect().left > 720)),
    status_file_name: cs(all('span').find(e => /font-mono/.test(String(e.className)) && e.getBoundingClientRect().left > 720)),
    editor: { container: cs(monaco), first_line: cs(firstLine), line_font: firstLine ? getComputedStyle(firstLine).font : null, colors: colors },
    timeline: {
      row: cs(playRow),
      prev_button: cs(all('button').find(e => /size-\[24px\]/.test(String(e.className)))),
      track: cs(track),
      fill: cs(track && track.querySelector('span')),
      knob: cs(all('span').find(e => /absolute/.test(String(e.className)) && /-translate-x-1\/2/.test(String(e.className)))),
    },
    step_bar: { button: cs(stepButton), label: cs(stepButton && [...stepButton.querySelectorAll('span')].find(s => /truncate/.test(String(s.className)))), step_count: cs(stepButton && [...stepButton.querySelectorAll('span')].find(s => /^Step /.test(s.textContent.trim()))) },
    step_list: all('div').filter(e => /max-h-\[260px\]/.test(String(e.className))).map(cs),
    panel_divider: all('div').filter(e => { const r = e.getBoundingClientRect(); return r.width <= 10 && r.height > 800 && r.left > 700 && r.left < 730; }).map(e => { const s = getComputedStyle(e); return { box: [e.getBoundingClientRect().x, e.getBoundingClientRect().y, e.getBoundingClientRect().width, e.getBoundingClientRect().height].map(Math.round), bg: s.backgroundColor, shadow: s.boxShadow }; }),
    right_half_count: right.length,
  };
}
(async () => {
  const b = await chromium.launch({ args: ['--disable-gpu', '--no-sandbox'] });
  const p = await (await b.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1, locale: 'en-US' })).newPage();
  await p.goto(which === 'home' ? 'https://manus.im/' : SHARE, { waitUntil: 'domcontentloaded', timeout: 45000 });
  await sleep(9000);
  let res = {};
  if (which === 'share') {
    // measure at the bottom (sticky bars) then scroll to top (user bubble + plan rows)
    res = await p.evaluate(grab, [SPECS.share, PROPS]);
    await p.evaluate(() => { document.querySelectorAll('*').forEach(e => { if (e.scrollHeight > e.clientHeight + 50) e.scrollTop = 0 }); scrollTo(0, 0) }); await sleep(1500);
    const top = await p.evaluate(grab, [SPECS.share, PROPS]);
    for (const k of Object.keys(top)) if (!res[k] || (top[k] && res[k] && res[k].box && res[k].box[1] < 0)) res[k] = top[k];
    await p.screenshot({ path: 'shots/measure-share-top.png' });
  } else if (which === 'computer') {
    const pt = await p.evaluate(() => { const el = [...document.querySelectorAll('body *')].filter(e => /Step\s*\d+\s*\/\s*\d+/.test(e.textContent || '') && e.textContent.length < 200).sort((a, b) => a.textContent.length - b.textContent.length)[0]; let bar = el; for (let i = 0; i < 8; i++) { if (bar.getBoundingClientRect().width > 300) break; bar = bar.parentElement } const r = bar.getBoundingClientRect(); return [r.left + 31, r.top + r.height / 2] });
    console.log('clicked', pt.map(Math.round).join(','));
    await p.mouse.click(pt[0], pt[1]); await sleep(4000);
    res = await p.evaluate(grab, [SPECS.computer, PROPS]);
    res.deep = await p.evaluate(collectPanel);
    // panel container + progress elements by geometry
    res.panel_container = await p.evaluate(() => { const e = [...document.querySelectorAll('body *')].find(e => { const r = e.getBoundingClientRect(); return r.left > 600 && r.top <= 1 && r.height >= innerHeight - 2 && r.width > 600 }); const s = getComputedStyle(e); const r = e.getBoundingClientRect(); return { box: [r.x, r.y, r.width, r.height].map(Math.round), backgroundColor: s.backgroundColor, borderLeft: s.borderLeftWidth + ' ' + s.borderLeftColor, boxShadow: s.boxShadow } });
    res.panel_divider_x = await p.evaluate(() => [...document.querySelectorAll('body *')].filter(e => { const r = e.getBoundingClientRect(); return r.height >= innerHeight - 2 && r.width <= 8 && r.left > 600 && r.left < 800 }).map(e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return { box: [r.x, r.y, r.width, r.height].map(Math.round), bg: s.backgroundColor, borderLeft: s.borderLeftWidth + ' ' + s.borderLeftColor } }));
    res.editor_pre = await p.evaluate(() => { const e = [...document.querySelectorAll('pre, code, .cm-content, [class*=editor] *')].find(x => /Social Sentiment Analysis/.test(x.textContent || '') && x.getBoundingClientRect().left > 700); if (!e) return null; const s = getComputedStyle(e); const r = e.getBoundingClientRect(); return { tag: e.tagName, cls: String(e.className).slice(0, 80), box: [r.x, r.y, r.width, r.height].map(Math.round), fontFamily: s.fontFamily, fontSize: s.fontSize, lineHeight: s.lineHeight, color: s.color, backgroundColor: s.backgroundColor, padding: s.padding } });
    res.colored_spans = await p.evaluate(() => { const m = {}; for (const e of document.querySelectorAll('span')) { const r = e.getBoundingClientRect(); if (r.left < 720 || r.top < 100 || r.top > 800 || !e.textContent.trim()) continue; const s = getComputedStyle(e); const k = s.color + ' ' + s.fontWeight; if (!m[k]) m[k] = e.textContent.trim().slice(0, 30) } return m });
    res.progress = await p.evaluate(() => [...document.querySelectorAll('body *')].filter(e => { const r = e.getBoundingClientRect(); return r.left > 780 && r.top > 800 && r.top < 840 && r.height <= 8 && r.width > 40 }).map(e => { const r = e.getBoundingClientRect(); const s = getComputedStyle(e); return { box: [r.x, r.y, r.width, r.height].map(Math.round), bg: s.backgroundColor, radius: s.borderRadius } }));
    // scroll the monaco body to the top (no click, no edit) so the document heading line is rendered and measurable
    res.editor_top = await p.evaluate(() => {
      const sc = document.querySelector('.monaco-editor .monaco-scrollable-element');
      if (sc) sc.scrollTop = 0;
      return null;
    }).then(() => sleep(800)).then(() => p.evaluate(() => {
      const lines = [...document.querySelectorAll('.monaco-editor .view-line')].slice(0, 3);
      const read = (el) => el ? { text: el.textContent.trim().slice(0, 80), fontSize: getComputedStyle(el).fontSize, lineHeight: getComputedStyle(el).lineHeight, fontFamily: getComputedStyle(el).fontFamily } : null;
      const spans = [...document.querySelectorAll('.monaco-editor .view-line span')].filter(s => s.textContent.trim()).slice(0, 12).map(s => ({ text: s.textContent.trim().slice(0, 50), color: getComputedStyle(s).color, fontWeight: getComputedStyle(s).fontWeight, fontSize: getComputedStyle(s).fontSize }));
      return { lines: lines.map(read), first_spans: spans, scrollTop: document.querySelector('.monaco-editor .monaco-scrollable-element')?.scrollTop };
    }));
    await p.screenshot({ path: 'shots/measure-computer-top.png' });
    // expanded "Task progress" list (the step timeline) — measured into res.deep.expanded
    const bar = await p.evaluate(() => { const b = [...document.querySelectorAll('button')].find(e => /p-\[16px\]/.test(String(e.className)) && e.getBoundingClientRect().width > 600); if (!b) return null; const r = b.getBoundingClientRect(); return [r.left + 40, r.top + r.height / 2] });
    if (bar) {
      await p.mouse.click(bar[0], bar[1]); await sleep(1500);
      res.deep.expanded = await p.evaluate(() => {
        const rows = [...document.querySelectorAll('div')].filter(e => /max-h-\[260px\]/.test(String(e.className)));
        const out = { open: rows.length > 0, header: null, rows: [] };
        const box = rows[0];
        if (box) {
          const head = box.previousElementSibling;
          out.header = head ? { text: head.innerText.replace(/\n/g, ' | '), font: getComputedStyle(head.querySelector('span') || head).font, size: getComputedStyle(head.querySelector('span') || head).fontSize, color: getComputedStyle(head.querySelector('span') || head).color, box: [head.getBoundingClientRect().x, head.getBoundingClientRect().y, head.getBoundingClientRect().width, head.getBoundingClientRect().height].map(Math.round) } : null;
          out.box = { box: [box.getBoundingClientRect().x, box.getBoundingClientRect().y, box.getBoundingClientRect().width, box.getBoundingClientRect().height].map(Math.round), gap: getComputedStyle(box).gap, maxHeight: getComputedStyle(box).maxHeight };
          out.rows = [...box.children].map(r => { const t = r.querySelector('span:last-child'); const s = getComputedStyle(t || r); const rr = r.getBoundingClientRect(); return { text: r.innerText.trim().slice(0, 80), box: [rr.x, rr.y, rr.width, rr.height].map(Math.round), fontSize: s.fontSize, lineHeight: s.lineHeight, color: s.color, gap: getComputedStyle(r).gap } });
          const st = box.parentElement;
          out.shelf_bg = getComputedStyle(st).backgroundColor; out.shelf_pad = getComputedStyle(st).padding;
        }
        return out;
      });
      await p.screenshot({ path: 'shots/measure-computer-expanded.png' });
    }
    await p.screenshot({ path: 'shots/measure-computer.png' });
  } else {
    res = await p.evaluate(grab, [SPECS.home, PROPS]);
  }
  fs.writeFileSync(`shots/measure-${which}.json`, JSON.stringify(res, null, 1));
  console.log(Object.entries(res).map(([k, v]) => k + ':' + (v ? (v.box || (Array.isArray(v) ? v.length : 'ok')) : 'MISSING')).join('\n'));
  await b.close();
})();
