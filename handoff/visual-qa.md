# Visual QA handoff: resume guide (written 2026-12-07 03:03 KST)

Full numbers, region tables, mask boxes and the top-10 fix list are in `qa/pixel-report.md`. Raw data is in `qa/diff/results.json` and the diff images in `qa/diff/`. This file explains how to reproduce the measurement and what remains.

## Current scores (clone snapshot hash b38e610a073ea54d, 02:43 KST; STALE, see below)
| viewport | home pm / SSIM | task+computer pm / SSIM | task chat-only pm / SSIM |
|---|---|---|---|
| 1440x900 | 96.94 / 0.927 | 94.40 / 0.633 | 96.61 / 0.835 |
| 1280x800 | 96.18 / 0.908 | 93.8 / 0.614 | 96.04 / 0.813 |
| 390x844 | 88.54 / 0.778 | 94.87 / 0.568 | 92.65 / 0.701 |
- pm = pixelmatch threshold 0.1 with AA ignored, brand-masked. Both runs agree within 0.04.
- pm is inflated by the shared flat background. **Track SSIM and pm+AA (89–96%) as the real signal.** A "99%" pm does not mean a visual match; require SSIM ≥ 0.98 as well.
- The frontend has changed a lot since the snapshot (live tokens were applied). **First action: re-run on the current tree.**

## Re-run exactly (CURRENT pipeline, 2026-12-07 08:0x — Python, no node needed)
```bash
# CURRENT: capture + compare in Python (playwright + scikit-image are installed here)
export PLAYWRIGHT_BROWSERS_PATH=/workspace/.cache/ms-playwright \
       LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu
cd frontend && npx vite build && cd ..
python3 qa/tools/capture.py --w 1440 --h 900 --run 1    # live share + clone (states in log.json)
python3 qa/tools/compare.py --runs 1,2                  # -> qa/diff/{results.json,*-sbs.png,*-diff.png}
python3 qa/tools/mobile_task.py                         # 393x852 DPR3 task-screen invariants
# targets: real-home, real-share, real-share-computer, clone-home, clone-task, clone-task-closed
# (--targets a,b to filter; --fonts norm injects a shared font stack on both sides, off by default)
```

## LEGACY node pipeline (kept for reference; pm.js' CLI drifted from compare.py, do not mix)
```bash
# tools (one-time)
mkdir -p /tmp/qa-tools && cd /tmp/qa-tools && npm init -y >/dev/null && npm i playwright pixelmatch@5 pngjs && npx playwright install chromium
pip install numpy scikit-image pillow
cp /workspace/work/manus-clone/qa/tools/* /tmp/qa-tools/
# snapshot the clone (never build in frontend/ — another agent edits it)
rm -rf /tmp/clone-snap && mkdir /tmp/clone-snap && cd /workspace/work/manus-clone/frontend && tar --exclude=node_modules --exclude=dist -cf - . | (cd /tmp/clone-snap && tar xf -)
cd /tmp/clone-snap && find src public index.html -type f | sort | xargs sha256sum | sha256sum | cut -c1-16   # record hash
npm install && npx vite build
# captures: one live target per process (3 live contexts in parallel crashed the browser); clone targets can be batched
cd /tmp/qa-tools
for vp in "1440 900" "1280 800" "390 844"; do for run in 1 2; do
  for t in real-home real-share real-share-computer; do timeout 60 node capture.js $vp $run $t; done
  timeout 60 node capture.js $vp $run clone-home,clone-task,clone-task-closed
done; done
python3 compare.py /workspace/work/manus-clone/qa/diff     # ~100 s; writes results.json + diff PNGs
cp results.json /workspace/work/manus-clone/qa/diff/
```
- **Proxy:** live pages only load when Chromium is given the sandbox proxy. `proxy.js` reads it from the environment. Without it `page.goto` times out (this is not a site block).
- **capture.js** handles preview (`vite preview --host 127.0.0.1 --port 4173`), the viewport, `deviceScaleFactor 1`, the mobile UA under 600px, caret hiding, video pause, hiding Google One Tap (live), clicking "Continue with web" on mobile live home, readiness (the placeholder `p[data-placeholder="Assign a task or ask anything"]`, share images complete and a "Step n/n" bar), and opening the live computer panel by clicking the step-bar thumbnail at bar.left+31 (retried 4x; the log records "clicked x,y"). Check `shots/<vp>/run<n>/log.json` for `FAILED to open computer panel`; when it appears, re-run that target.
- **Live URLs:** `https://manus.im/` and `https://manus.im/share/lR2i9COtWc3esId2bPF0B0`. Clone: `/`, `/?demo=1#/task/demo` (12s wait for the demo stream), and the same with the panel closed via `.computer button[aria-label=Close]`.
- **Masks** (compare.py `keep_mask`): word rects of "Manus" (live) and "◆ Agent" (clone), plus logo svg/img ≥16px in the top-left header or adjacent to a brand word, plus the live header logo link (h ≥ 24). The union is painted #ff00ff on both images and excluded. Example at 1440: `220,12,101,32 home logo link; 714,70,42,16 "Manus" in banner; 12,17,15,26 + 35,20,46,21 clone ◆ Agent`.
- **Thresholds:** pixelmatch 0.1 (pm) and 0.1+includeAA (pm_aa). SSIM is Gaussian σ1.5. "ink" is pixels more than 6/255 from #f8f8f7.
- **Regions:** the union of the live and clone DOM boxes for sidebar / header / composer / chat / computer.

## Prioritised fix list (do in this order; coordinates at 1440x900, detail in pixel-report.md §Top 10)
1. Layout skeleton: remove or shrink the 300px sidebar (live public pages have none; the logged-in rail is reportedly ~52px). Task view becomes a 50/50 grid (chat 0–720, computer 720–1440). On mobile, hide the sidebar.
2. Font: system stack `-apple-system,BlinkMacSystemFont,"Segoe UI",Helvetica,Arial,sans-serif` for UI, with Libre Baskerville only for the greeting. Drop DM Sans if it is still present.
3. Home: centred h1 36/54 at y=363; composer 768x128 at 336,449, radius 22; chips row 768x40 at y=597 (5 pills, radius 9999, 14px). Decide on the nav (56px) + banner (44px) + video card (240x135 at 600,164): include them or accept a capped home score.
4. Computer panel: 48px header with a tab pill; a 12px #737373 status line at y≈75; edge-to-edge mono content (15px/19px, blue headings), no inner card; remove the Terminal/Browser/Editor tabs; ⏮⏭ + track at y≈826; 48px step row at the bottom.
5. Task chat: centred 16px/600 header title; 752px content column (x 344–1096 when the panel is closed); planner card 776x62 at 332,790 (radius 22 22 0 0, #fafafa) tucked under a 776x56 white bar (radius 12). The clone's composer replaces the live replay bar, which is a deliberate difference.
6. Re-measure, then work through the remaining diff hotspots in `*-sbs.png` (blue boxes = regions, red = diff).

## What it takes to reach 99%
- Pixel-level 99% requires the same layout, the same fonts rendered by the same engine, and the **same content**. The live share shows a specific Reddit-sentiment task, with chart images and a long markdown report. The clone demo shows "Research task" with 2 steps. Even with perfect CSS, the content difference alone keeps the task views well below 99% (est. SSIM ≤ 0.9).
- To get there honestly, make the clone render the **same task content**. Add a demo fixture that replays the public share's events (its event API is documented in `manus-research/devtools/report.md` §3) with the same text and images. Then compare like for like.
- Home can approach 99% pm only if the clone renders the signed-out landing (nav, banner, video, chips) or the comparison masks them. Masking content regions to raise a score would be manipulation; don't. If the clone intentionally differs (signed-in app, no nav), report the capped score and say why.
- Brand masks are fixed. Do not widen them.

## Open items
- (DONE 2026-12-07 06:39 KST) `qa/tools/measure.js` fixed and calibrated: `grab` now takes a single `[spec, PROPS]` param (`page.evaluate` passes one serialized arg — the old `(spec, PROPS)` signature got the array as `spec`). It also prefers on-screen elements (the share page keeps an off-screen copy of the planner row), writes `shots/measure-*.json` (+ png), and the `computer` run adds a structured `deep` dump (header / tab pill / status bar / Monaco body / playback timeline / step bar / expanded task-progress list). Node is not on PATH in this sandbox; run it with
  `export PATH=/workspace/tools/node/bin:$PATH PLAYWRIGHT_BROWSERS_PATH=/workspace/.cache/ms-playwright LD_LIBRARY_PATH=/workspace/tools/sysroot/usr/lib/x86_64-linux-gnu` then `node measure.js home|share|computer`. Measured values are appended to `qa/live-measurements.md` ("Computer panel" section); results are in `qa/shots/`.
- (DONE 2026-12-07 06:45 KST) Demo fixture drafted: `qa/share-fixture.json` (75 events, clone WS v2 shape), raw API capture `qa/share-fixture-raw.json`, assets `qa/share-fixture-assets/` (report + data markdown + the two charts), notes `qa/share-fixture.README.md`, builder `qa/tools/build-share-fixture.py`.
- (DONE 2026-12-07 08:0x) Fixture **wired**: `frontend/src/demo/share-fixture.json` + `frontend/public/demo-assets/`; `stores/ws.js` `demo()` replays it with the recording's timestamps (`?speed=` divides 451 s, default 45 ≈ 10 s). Task-view scores and their limits are in `qa/pixel-report.md` §2·3단계; live chat-internals measurements in `qa/live-measurements.md` §"Task screen internals".
- The logged-in reference exists at `qa/live-loggedin/` (1920x1440, from another task) and was not used in scoring.
