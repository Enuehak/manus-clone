# Pixel / visual report — task screen (2·3단계) and logged-in home (1단계)

## 2026-12-07 08:0x KST — task screen vs the live public share page (2·3단계)

**Reference:** `https://manus.im/share/lR2i9COtW3esId2bPF0B0` (the same public share the fixture replays),
captured live at 1440×900, `deviceScaleFactor 1`, en-US, `America/Los_Angeles`, light scheme, Google One Tap
hidden (third-party overlay, not Manus UI), chat scroller normalised: **top** for the panel-closed pair,
**bottom** (max scroll) for the panel-open pair — applied to **both** pages because the live page opens at the
top but jumps to the end when its computer panel is expanded.
**Clone:** `frontend/dist` served locally, `/?demo=1#/task/demo` (the recorded share stream), same normalisation.

| pair | what | pixel match | SSIM | ink pixel match |
|---|---|---|---|---|
| task chat (panel closed) | live share vs clone | **98.16 %** | **0.9577** | 79.97 % |
| task + computer panel | live share with the panel open vs clone | 88.88 % | **0.7287** | 69.56 % |
| home (regression check) | live signed-out landing vs clone logged-in home | 94.88 % | 0.9017 | 82.87 % |

Two runs each, identical to the last digit (the live page is stable; `results.json` §stability = 1.0 between
runs 1 and 2 for every target). Pixel match is a pixelmatch-v5-style per-pixel colour test (threshold 0.1,
anti-aliasing pixels counted — the stricter variant); SSIM is Gaussian σ=1.5 on luminance.

**Brand masks** (painted magenta on both sides, excluded from every number — the union of the two pages' word
rects, nothing widened):

| pair | masks | masked px |
|---|---|---|
| task chat | `60,15,54,22` "Manus" (header) · `375,853,37,14` "Manus" (replay bar) · header logo links `22,14,24,24` `25,17,18,18` · step-bar icon `349,848,24,24` `349,861,16,16` · `367,242/428/698,42,26` "agent" ×3 · clone mark `20,16,20,20` | 6,254 (0.48 %) |
| task + panel | "Manus" `55,853` `763,17` `736,70` · "Agent's" `761,17` · "Agent" `737,70` · logos `18,12` `21,15` `29,848` `740,16` `741,16` · clone mark `20,14` | 2,833 (0.22 %) |

**Regions**

| region | task chat pm / SSIM | task + panel pm / SSIM |
|---|---|---|
| header | 91.44 / 0.8232 | 90.95 / 0.8129 |
| composer strip | 87.31 / 0.7064 | 87.58 / 0.7353 |
| chat column | **98.16 / 0.9577** | 89.48 / 0.7497 |
| computer panel | — | 88.28 / 0.7078 |

**Where the remaining error is (measured, not guessed).**

1. *Panel document.* The reference is Monaco; the clone is a `<pre>` with markdown colouring. With the reference's
   own font stack the first six lines align to the pixel (ink rows at y 122–264 identical: 48/52/41/165 px), then
   the wrap diverges: the reference breaks its 14 px lines at a width whose word breaks **no single width or
   letter-spacing reproduces** (swept 560–690 px × 0–0.4 px tracking, best 3 of 7 breaks), so everything below
   drifts. Panel body SSIM 0.6465; header 0.92, status bar 0.88, step bar 0.92, playback row 0.77.
2. *Chat strip under the panel-open pair.* Our composer replaces the share page's replay bar and the planner card
   stays visible (the live page hides it when the panel opens) — deliberate differences, region 0.74.
3. *Header copy.* Neutral "Local model" instead of "Manus 2.0 Max", no Sign in / account icons (no accounts in
   this app). Ink match 12–25 % in the header; the box geometry is within 1 px.
4. *Report preview card.* The card is 570×382.5 with its body rendered at 75 % on both sides (`zoom:.75`), but the
   card's markdown wraps on a ~2 % narrower advance here, so its body reads ≈0.63.
5. Everything structural matches: the 1fr/1fr split (720/720), the chat column 752 px (672 px split), the 190 px
   (144 px) tail that puts "Task completed" at y 710, the 570×382.5 card, the 204×204 charts at x 24/236 (split) and
   344/556 (closed), the 280×56 chip + "View all files" row, the 52 px header, the 776×62 planner card at y 790 and
   the 48/56/45/52 px panel rows.

Reproduce:
```bash
export PLAYWRIGHT_BROWSERS_PATH=/workspace/.cache/ms-playwright \
       LD_LIBRARY_PATH=/workspace/.libs/root/usr/lib/x86_64-linux-gnu
cd frontend && npx vite build && cd ..
python3 qa/tools/capture.py --w 1440 --h 900 --run 1     # live + clone, states logged in log.json
python3 qa/tools/capture.py --w 1440 --h 900 --run 2
python3 qa/tools/compare.py --runs 1,2                   # qa/diff/results.json + sbs/diff PNGs
python3 qa/tools/mobile_task.py                          # 393×852 DPR 3, 16 layout checks
```
Screenshots: `qa/screens/task-share-1440.png` (panel open), `task-share-1440-closed.png`,
`task-sbs-1440.png`, `task-computer-sbs-1440.png`, `task-mobile-393.png`, `task-mobile-393-tail.png`.

---

# Pixel / visual report — logged-in home (1단계), 2026-12-07

**Scope.** `HANDOFF.md` §3 task 1: the logged-in home (52px icon rail, top pills, 5 suggestion cards, bottom composer) built from the real site capture `qa/live-loggedin/last.png` (1920×1440) and `qa/live-loggedin/manus-ui-reference.md`. No GitHub clone was used as a visual source. Manus's logo, wordmark and JS are not copied (neutral diamond mark, "Local model", "Me" avatar).

**Result at 1920×1440 (brand-masked, mask area disclosed below).**

| metric | value | note |
|---|---|---|
| pixelmatch (threshold 0.1, AA ignored) | **99.51 %** | 13,543 differing px of 2,759,080 unmasked |
| pixelmatch, includeAA (stricter) | **99.44 %** | |
| SSIM (Gaussian σ=1.5) | **0.9826** | target ≥ 0.98 |
| MS-SSIM (5 scales) | **0.9876** | scales 0.983 / 0.983 / 0.989 / 0.993 / 0.995 |
| worst 64px patch SSIM | 0.577 at (816,528) — the greeting glyphs | 1,131 patches, p5 = 0.880 |
| CIEDE2000 mean / p95 / p99 | 0.678 / 0.540 / 1.476 | over unmasked px |
| CIE76 mean / p95 | 0.708 / 0.511 | |
| Sobel edge IoU (top 3 % gradient) | 0.425 | |
| Laplacian correlation | 0.563 | |

Every element box is within ±1 px of the reference (greeting ink 802,530,366×36 vs 802,530,366×35; cards 602,607,144×112 ×5; composer 602,1244,768×163; card 602,1288,768×119; + / connector / voice / mic / send 32×32 at the measured x). The remaining 0.4 % of pixels and the SSIM gap live almost entirely in **glyph rasterisation**: the reference was rendered on macOS with SF Pro / the app's serif, this machine has neither (see §Limits).

## Method

- **Reference:** `qa/live-loggedin/last.png` — the owner's signed-in app at 1920×1440, CSS px 1:1 (verified: rail 52, cards 144×112, composer 768 wide, all integer CSS values). It is a lossy re-encode (flat background reads 248,248,248 instead of #f8f8f7; 1 px borders are ±15 levels), which sets a noise floor for any colour metric.
- **Clone capture:** `qa/tools/shoot.py` — headless Chromium (headless shell 1255), viewport 1920×1440, `device_scale_factor=1`, locale en-US, light scheme, caret hidden, animations/transitions disabled, `document.fonts.ready` awaited, 400 ms settle. Built with `npx vite build`, served statically (`python -m http.server`).
- **Metrics:** `qa/tools/vqa.py` (global, colour, edges, text crops, geometry) and `qa/tools/pm.js` (pixelmatch v5, threshold 0.1, optional includeAA, optional mask rects). SSIM/MS-SSIM: scikit-image 0.26 (`gaussian_weights=True, sigma=1.5, use_sample_covariance=False`); MS-SSIM is the standard 5-scale product with weights 0.0448/0.2856/0.3001/0.2363/0.1333. ΔE: sRGB→CIELAB (D65, 2°) then CIE76 and CIEDE2000 (Sharma's formulation). Edges: Sobel/Laplacian on luminance.
- **Masks:** brand-only, 6 rects, **5,720 px = 0.207 %** of the 2,764,800-px frame. Masked px are painted identical on both sides and excluded from the pixelmatch denominator.

| mask | rect (x,y,w,h) |
|---|---|
| reference logo mark (Manus squiggle) | 12, 6, 28, 34 |
| clone logo mark (diamond) | 6, 5, 38, 38 |
| reference model wordmark "Manus 2.0 Lite" | 70, 10, 116, 26 |
| clone model wordmark "Local model" | 66, 10, 90, 26 |
| reference avatar initials "Ra" | 9, 1399, 34, 34 |
| clone avatar initials "Me" | 9, 1399, 34, 34 |

The reference's three top-right pills ("Free plan | Upgrade", "Restore account", "✦ 1,300") are **not masked**: they are account/billing UI that the brief replaces with one neutral status pill ("Private mode", no fake billing or credits), so that region is scored as a real difference (it is visible in `qa/visual-qa/1920/diff.png` at the top right). A variant with the pill strip excluded can be produced with `vqa.py --pills` for anyone who wants the "structure-only" number; the headline numbers above are the honest ones.

## Text regions (the "글자만 보면 97.3%" check)

Each crop is located by its ink bounding box on both sides (luma < 170), padded 6 px, and scored after a ±2 px offset search — so this measures glyph fidelity, not layout.

| region | ref ink x,y,w,h | clone ink | Δxy | Δwh | PM % | PM+AA % | SSIM |
|---|---|---|---|---|---|---|---|
| greeting "What can I do for you?" | 802,530,366,35 | 802,530,366,36 | 0,0 | 0,+1 | 85.8 | 83.3 | 0.533 |
| card 1 "Build a website" | 615,686,93,11 | 615,686,97,11 | 0,0 | +4,0 | 78.9 | 75.4 | 0.207 |
| card 2 "Create slides" | 771,686,80,11 | 771,686,84,11 | 0,0 | +4,0 | 80.0 | 77.2 | 0.231 |
| card 3 "Research a topic" | 927,686,103,14 | 927,686,109,14 | 0,0 | +6,0 | 81.5 | 78.6 | 0.251 |
| card 4 "Make a video" | 1083,686,82,11 | 1083,686,87,11 | 0,0 | +5,0 | 78.6 | 75.0 | 0.156 |
| card 5 "Explore more" | 1239,686,82,14 | 1239,686,87,14 | 0,0 | +5,0 | 82.1 | 79.1 | 0.224 |
| model pill | 77,17,120,12 | 78,19,91,10 | +1,+2 | −29,−2 | 80.0 | 77.9 | 0.133 |
| composer placeholder | 619,1305,220,17 | 620,1305,221,15 | +1,0 | +1,−2 | 86.2 | 82.1 | 0.227 |
| "Cloud" | 641,1261,32,9 | 641,1262,35,10 | 0,+1 | +3,+1 | 80.5 | 80.1 | 0.142 |
| "Choose project" | 719,1261,86,12 | 719,1262,95,13 | 0,+1 | +9,+1 | 81.4 | 80.2 | 0.144 |

Reading this honestly:

- **Positions are essentially exact** (Δx = 0 on 8 of 10 crops, Δy ≤ 2 px). The "±4 px box" criterion is met for every region, and the widths are within +1…+9 px.
- **The pixel percentages in the 78–86 % band are a font-identity floor, not a CSS error.** Three independent checks say so:
  1. The greeting's word starts match the reference to 1–2 px (ref 802/902/967/988/1038/1094 vs clone 802/901/967/990/1038/1093), so advances and kerning already agree; only the glyph shapes differ (Spectral vs the app's unidentifiable serif).
  2. All UI text renders in **Liberation Sans** here (verified with CDP `CSS.getPlatformFontsForNode`); the reference renders in **SF Pro Text** on macOS. Liberation is ~4 % wider per string at the same nominal size, which is exactly the +4…+9 px width delta above. On a Mac the same CSS will pick SF Pro and the widths collapse to the reference.
  3. A 1-px-shift control on a text crop drops SSIM from 1.000 to **0.767** and pixelmatch to the mid-80s — the same band we see. At 11–17 px, one pixel of raster difference costs more than any CSS property can recover.
- One improvement is measurable: the greeting's ink box went 2026-12-07 from 417 px wide (Libre Baskerville 36 px) to **366 px**, matching the reference exactly, after replacing the greeting face with Spectral 36.5 px / −0.2 px tracking selected by a 18-font × 4-size × 5-tracking sweep (glyph-aligned SSIM 0.61 vs 0.33 for Libre Baskerville). See `qa/tools/fontmatch.py`, `/workspace/.tools/qa/sweep.py`, `sweep2.json`.

## Fixed-size block comparison (works at 1440×900 too)

The reference only exists at 1920×1440, so for 1440×900 the same-size blocks (cards row 768×112, composer 768×164, greeting ink 366×35) are compared directly — the blocks have identical CSS sizes at both viewports, only their position changes.

| block | 1920×1440 SSIM / PM | 1440×900 SSIM / PM | ΔE76 mean |
|---|---|---|---|
| greeting (ink-aligned) | 0.377 / 80.5 % | 0.377 / 80.5 % | 13.7 |
| cards row 768×112 | 0.858 / 96.0 % | 0.858 / 96.0 % | 2.45 |
| composer 768×164 | 0.923 / 96.9 % | 0.923 / 96.9 % | 1.08 |

(These use a tighter 6-px pad and a different threshold than the text-crop table, so the greeting number sits below the 0.533 above; both are reported rather than picking the friendlier one.)

## Geometry (1920×1440, ref → clone)

| element | ref box | clone box | Δx,Δy,Δw,Δh | IoU |
|---|---|---|---|---|
| rail | 0,0,52,1440 | 0,0,52,1440 | 0,0,0,0 | 1.000 |
| logo button | 10,8,32,32 | 9.5,8,32,32 | −0.5,0,0,0 | 0.969 |
| icon new / video / projects / tasks | 32×32 at y 57 / 316 / 374 / 411 | 9.5, y 57.5 / 316.5 / 374.5 / 411.5 | −0.5,+0.5,0,0 | 0.940 |
| rail divider | 12,361,28,2 | 11.5,361,28,1 | −0.5,0,0,−1 | 0.487 |
| cast / bell | y 1327 / 1358 | y 1328 / 1358 | −0.5,+1 / 0 | 0.911 / 0.969 |
| avatar 28 px | 12,1402,28,28 | 11.5,1402,28,28 | −0.5,0,0,0 | 0.965 |
| composer | 602,1244,768,164 | 602,1244,768,163 | 0,0,0,−1 | 0.994 |
| composer head 44 px | 602,1244,768,44 | 602,1244,768,44 | 0,0,0,0 | 1.000 |
| composer card | 602,1288,768,119 | 602,1288,768,119 | 0,0,0,0 | 1.000 |
| cards 1–5 | 602+156i,607,144,112 | same, y 607.2 | 0,+0.2 | 0.996 |
| + / connector | 614,1363 / 655,1363, 32×32 | same | 0,0 | 1.000 |
| voice / mic / send | 1253 / 1285 / 1325, 1363 | 1254 / 1286 / 1326 | +1,0 | 0.939 |

Icon glyphs (inside the 24 px box): ref 22×20, 20×18, 24×20, 20×20, 18×4 → clone 22×18, 20×19, 23×22, 20×20, 18×4.

## Colour

Background #f8f8f7, rail #f0f0f0, composer head #fafafa, cards #fff, borders rgba(0,0,0,.05/.06/.14), text #1a1a1a, secondary #4d4d4d, icon tints #0081f2 / #e0605c / #2eae56 / #e8a52f / #8c8c8c. ΔE2000 over the whole frame: mean 0.68, p95 0.54, p99 1.48 — i.e. the palette noise is at the reference image's own compression floor.

## Mobile (owner request 2026-12-07)

Same component, flow layout under 720 px: rail 48 px, "Local model" only (status pill hidden), 34 px / 44 px two-line greeting, 2+2+1 cards (last card centred), composer full width with Cloud · Choose project · + · connector chip · voice · mic · send.

| viewport | checks | result |
|---|---|---|
| 393×852, DPR 3 (iPhone 15 Pro, mobile UA) | 25 | **25/25 pass** — scrollWidth 393 = clientWidth, no vertical scroll, 2-line greeting, 2-column grid, 5th card centred, every control inside the card, cards don't overlap the composer |
| 390×844, DPR 1 | 25 | **25/25 pass** |
| 1440×900, DPR 1 | 21 | **21/21 pass** (no overlap, composer 768×163 at bottom 33, h1 ink 366×36) |

Screenshots: `qa/screens/iphone15pro-393x852.png` (1179×2556), `qa/screens/mobile-390x844.png`, `qa/screens/desktop-1440x900.png`, plus `qa/screens/home-1920x1440.png`, `home-1440x900.png`, `rail-tooltip.png`, `tasks-flyout.png`. Machine-readable results: `qa/screens/*.json`, `qa/visual-qa/1920/metrics.json`, `qa/visual-qa/blocks-{1920,1440}/blocks.json`.

## DOM / computed-style map (F12 level)

Dumped from the running build with `getBoundingClientRect` + `getComputedStyle` (`qa/shots/clone-1920.json`, raw for every element in `qa/tools/shoot.py`'s selector map). Structure:

```
.shell(flex)
├─ aside.rail(flex column, 52×1440, bg #f0f0f0, border-right 1px rgba(0,0,0,.05), padding 8/0/10)
│  ├─ a.logoa(log 32×32, radius 8)  └─ nav.stack(gap 5, margin-top 17.5) → 8 × button.ri(32×32, radius 8)
│  ├─ hr(28×1, rgba(0,0,0,.08), margin 12.5)  └─ nav.stack → projects, tasks
│  └─ div.bot(margin-top auto) → cast, bell(+red dot), a.avatar(28 px, #3da546)
└─ main → section.home(position relative, 1868×1440)
   ├─ header.topbar(absolute, 52..1920×52, padding 8/24/0/25, flex space-between)
   │  ├─ button.model(100×32, radius 8, 14/20/500, gap 5) └─ span.pill(110×32, radius 10, border 1px rgba(0,0,0,.12), 14/20)
   ├─ div.hero(absolute, top calc(38% − 27px), flex column centred)
   │  ├─ h1(367.6×54 box, Spectral 36.5/54/400, letter-spacing −0.2, ink 366×36)
   │  └─ div.cards(display grid, 5×144px, gap 12) → button.card(144×112, padding 14/12/16/12, radius 12, border 1px rgba(0,0,0,.06))
   └─ form.composer(absolute, left 50% translateX(−50%), bottom 33, 768×163)
      ├─ div.c-head(768×44, bg #fafafa, radius 22 22 0 0, border 1px rgba(0,0,0,.04) top/left/right, padding 0 16, gap 20) → 2 × button.hi(24 h, gap 5, 14/20)
      └─ div.c-card(768×119, bg #fff, radius 22, border 1px rgba(0,0,0,.14), padding 0 0 11)
         ├─ textarea(766×74, padding 11/16/0, font 16/24, ls .2, colour #1a1a1a, placeholder #a6a6a6)
         └─ div.c-row(32 h, padding 0 11, flex space-between) → + · connector (32×32 circles) | voice · mic · send(32 circle, bg rgba(55,53,47,.08))
```

Colour tokens: `--bg #f8f8f7`, `--text #1a1a1a`, `--text-2 #4d4d4d`, `--text-3 #737373`, `--accent #0081f2`, rail `#f0f0f0`, composer head `#fafafa`. Fonts: `--font-ui = -apple-system, BlinkMacSystemFont, "Segoe UI Variable Display", "Segoe UI", Helvetica, Arial, "Liberation Sans", "FreeSans", sans-serif, …`; `--font-serif = "Spectral", Georgia, Cambria, ui-serif, "Times New Roman", Times, serif` (self-hosted woff2, OFL). Box-shadow: none on cards; 0 4px 12px rgba(0,0,0,.12) on tooltips; 0 8px 32px rgba(0,0,0,.12) on the Tasks flyout.

The signed-in app itself is behind Google auth, so its live `getComputedStyle` could not be dumped (the public signed-out landing dump, `qa/live/home.json`, has no rail and a different composer). The values above are therefore derived from the reference pixels; the reference numbers they are matched against are in `qa/live-measurements.md` §"Logged-in app home".

## Limits (why this is not 100 %)

1. **Different typefaces.** The greeting serif of the app is not identifiable from the screenshot (Libre Baskerville is 13 % wider); the best of 18 OFL candidates, Spectral, reaches glyph-aligned SSIM 0.61. UI text is SF Pro Text on the reference and Liberation Sans here.
2. **Rendering engine.** macOS CoreText rasterises heavier than headless Chromium on Linux; antialiasing gamma cannot be matched by CSS.
3. **Lossy reference.** `last.png` is a re-encode of a WebP: flat colours ±1 level, 1-px borders ±15 levels, chroma bleed around coloured icons. This alone caps ΔE at ≈0.5 even for identical geometry.
4. **Deliberate differences** (documented, scored, not masked): one neutral status pill instead of three account/billing pills; neutral diamond logo, "Local model", "Me"; our own card icons; card labels are our copy ("Build a website" …) which match the reference copy.
5. Everything above is reproducible: `sh qa/run_all.sh` (e2e), `python3 qa/tools/shoot.py <url> 1920 1440 qa/shots/clone-1920`, then `python3 qa/tools/vqa.py --ref qa/live-loggedin/last.png --shot qa/shots/clone-1920.png --dom qa/shots/clone-1920.json --out qa/visual-qa/1920`.

## Mobile home model menu: no longer compared with the Manus capture (intentional)

Since `devin/27-key-pool-picker` the model pill and its menu show the model that is actually called
(real name + the maker's mark, or the built-in model and "connect my API key"). The earlier
"Manus 2.0 Max / Manus 2.0 / Manus 2.0 Lite / Manus Flex" rows and Pro badges were removed at the user's
request, so `qa/tools/mobile_ref.py --state menu` and the header wordmark region are expected to differ from the
reference capture. SSIM for that state was not re-measured after the change. `qa/e2e_test.py`
(`model_picker_on_a_phone`, `key_pool_from_chat_and_home_menu`) now asserts the real-model menu instead.
