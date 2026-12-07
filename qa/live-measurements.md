# Live measurements: manus.im (public, signed out), 2026-12-07 ~02:50 KST

How: `qa/live_probe.py` / `qa/live_probe2.py` open the page in headless Chromium at 1440x900 (through the sandbox proxy) and dump `getComputedStyle` + bounding boxes of every visible element to `qa/live/*.json`. Screenshots are next to them (`qa/live/*.png`).
Pages: `https://manus.im/` (signed-out landing with the composer), `https://manus.im/share/lR2i9COtWc3esId2bPF0B0` (finished shared task), `https://manus.im/share/3mxSQfimz4uq6SA1715Ew2?replay=1` (replay).

**Not measured:** the LOGGED-IN app. There's no sidebar on any public page, so the sidebar values below are tokens, not measurements. Logged-in screenshots from the user are pending. Re-measure when they arrive.

**Update 2026-12-07 06:39 KST — the computer panel IS measured now** (live `getComputedStyle`, see the section at the bottom). The panel does open on the signed-out share page: click the step-bar thumbnail at `bar.left+31, bar.top+bar.height/2` (this run: `364,811`), then the right half becomes the 720x900 panel. `qa/tools/measure.js computer` reproduces it.

## Global
| what | measured value |
|---|---|
| UI font | `-apple-system, BlinkMacSystemFont, "Segoe UI Variable Display", "Segoe UI", Helvetica, "Apple Color Emoji", Arial, sans-serif, "Segoe UI Emoji", "Segoe UI Symbol"` (system stack, **not** a webfont, so DM Sans was dropped) |
| serif (greeting, wordmark) | `LibreBaskerville, Georgia, Cambria, ui-serif, "Times New Roman", Times, serif` |
| body | 16px / 24px, 400, color rgb(26,26,26) = #1a1a1a |
| page bg | rgb(248,248,247) = #f8f8f7 |
| secondary text | rgb(77,77,77) #4d4d4d; tertiary rgb(115,115,115) #737373 |
| blue | rgb(0,129,242) #0081f2 |

## Home (landing composer), `qa/live/home.json`
| element | box (x,y,w,h) | styles |
|---|---|---|
| h1 "What can I do for you?" | 513,363,414,54 | Libre Baskerville 36px/54px 400 #1a1a1a, centred |
| composer card | 336,449,768,128 | bg #fff, border 1px (computed colour rgb(229,231,235)), radius 22px, padding 12px 0, shadow `0 12px 32px rgba(0,0,0,.02)`, inner gap 4px |
| + button | 349,532,32,32 | radius 9999px, border 1px rgba(0,0,0,.06), colour #4d4d4d |
| send button (empty) | 1059,532,32,32 | radius 9999px, bg rgba(55,53,47,.08), icon #fff |
| chips row | 336,597,768,40 | 20px below composer, chips gap 8px, centred |
| chip | e.g. 383,597,134,40 | border 1px rgba(0,0,0,.06), radius 9999px, padding 7px 12px; label 14px/21px #1a1a1a |
| "New" badge | 40x20 | 14px/20px #0081f2 on rgba(0,129,242,.08), radius 5px, padding 0 6px (not reproduced) |
| placeholder | "Assign a task or ask anything", x≈353 (16px inset) | |

## Task view (shared task page), `qa/live/share1_top.json`
| element | box | styles |
|---|---|---|
| header | 0,0,1440,52 | padding 10px 20px, bg #f8f8f7 |
| header title | centred, y 15, h 22 | 16px/22px 600 #1a1a1a |
| content column | x 344, w 752 | centred |
| date stamp | 344,68,752,50 | 12px/18px #737373, padding 24px 0 8px, centred (not yet reproduced) |
| user bubble | 419,142,677,72 | bg #fff, radius `12px 12px 4px`, padding 12px, 16px/24px; right-aligned, max ≈ 90% of column |
| agent header | y 268, h 28 | 20px logo + serif wordmark + model badge |
| model badge | 37x20 | 12px/16px #0081f2, border 1px rgba(0,129,242,.28), radius 6px, padding 2px 6px |
| agent text | x 344, w 752 | 16px/24px #1a1a1a |
| step row | icon box 20x20 at x 344; text x 368 | text 14px/20px #4d4d4d; done circle 17x17 rgba(55,53,47,.08) radius 9999px with 9px check; rows 28px apart |
| planner card | 332,790,776,62 | bg rgb(250,250,250), border-top 1px rgba(0,0,0,.06), radius `22px 22px 0 0`, padding-bottom 20px (tucked under the bar below), shadow `0 8px 16px rgba(0,0,0,.02)`; wrapper 800 wide, padding 0 12px 12px |
| planner current task | x 415 | 14px/20px #1a1a1a (after a 30px thumbnail and a check icon) |
| planner "Step 4/4" | | 13px/18px #737373 |
| bottom bar (replay bar on share pages) | 332,832,776,56 | bg #fff, border 1px rgba(0,0,0,.06), radius 12px, padding 9px 12px 9px 16px |
| buttons | | "Watch again" 14px 500 #1a1a1a; dark button bg rgb(26,26,25) #1a1a19, radius 8px |

## Share page, re-measured 2026-12-07 06:41 KST (panel closed, 1440x900, en-US)
| element | box (x,y,w,h) | styles |
|---|---|---|
| header | 0,0,1440,52 | see table above |
| header title (centred) | 222,15,1010,22 | 16px/22px 600 #1a1a1a (the box spans the free header space; the text itself is centred at 1440/2) |
| model selector "Manus 2.0 Max" | 60,15,124,22 | unchanged |
| Sign in | 1369,17,39,18 | |
| planner card (sticky) | 332,790,776,62 | unchanged |
| planner "Step 4/4" | 1026,802,45,18 | 13px/18px #737373 |
| replay bar | 332,832,776,56 | unchanged |
| "Try it yourself" | 955,842,140,36 | |
| "Task completed" row | 368,686,88,20 | 14px/20px #4d4d4d |
| file card "Complete r/ManusOfficial Data …" | 344,614,280,56 | white, radius 12, 1px rgba(0,0,0,.06) |
| plan row (last visible) | 373,859,317,20 | 14px/20px #4d4d4d |

Two `measure.js share` entries still report MISSING — this is a spec limit, not a missing element: `user_bubble` (the message text is split by the inline reddit link, and the `card` walk-up finds no radius>=8 ancestor within 8 levels) and `tool_chip` (a match lands on an off-screen copy). Their values from the 02:50 probe (bubble 419,142,677,72; radius `12px 12px 4px`, padding 12) are still the reference.

## Computer panel — measured 2026-12-07 06:39 KST (`qa/shots/measure-computer.json`, `shots/measure-computer*.png`)
Live `https://manus.im/share/lR2i9COtWc3esId2bPF0B0`, panel opened from the step-bar thumbnail, 1440x900, deviceScaleFactor 1, en-US. Every value below is `getComputedStyle` / `getBoundingClientRect` on the live page — no values from CSS class strings.

**Geometry.** The panel is exactly the right half: `x=720, w=720, h=900`. The chat column keeps 0–720 and its content column narrows (on the screenshot the message card runs x≈30–594 instead of 344–1096; the chat column's inner layout was not measured in detail). The two halves share `#f8f8f7`; the only separator is a 1px line at `x=720` painted `rgba(0,0,0,0.06)` over the background. There is no card, no shadow, no rounded corner on the panel: the header and bars are edge-to-edge.

| part | box (x,y,w,h) | computed style |
|---|---|---|
| panel root | 720,0,720,900 | bg `#f8f8f7`, border-left none, shadow none |
| divider | 720,0,1,900 | bg `rgba(0,0,0,0.06)` (plus a transparent 10px drag handle at 715,0,10,900) |
| **header** | 720,0,720,48 | bg `#f8f8f7`, border-bottom 1px `rgba(0,0,0,0.06)`, padding 0 12px 0 0, gap 4px, flex row |
| tab pill | 732,8,160,32 | bg `rgba(55,53,47,0.06)`, radius 8px, padding 0 5px 0 8px, gap 2px, inner icon 16x16 at 740,16 |
| tab label "Manus's computer" | 763,14,124,20 | 13px/19.5px 400 `#1a1a1a` (system stack); close ✕ 24x24 at 864,12 |
| panel actions (⤢ ⧉) | 1360,8,32,32 and 1396,8,32,32 | transparent, radius 6px, 16x16 icon `#4d4d4d` |
| **status bar** | 720,48,720,56 | bg transparent, border-bottom 1px `rgba(0,0,0,0.06)`, padding 12px 16px, gap 8px |
| status text "Manus is using" | 736,68,102,16 | 12px/16px 400 `#737373` |
| status tool label "Editor" | 809,70,29,12 | 12px/16px 400 `#737373` (same colour as the sentence — no chip, no border) |
| status action "Creating file" | 855,67,561,17 | 12px/16px 400 `#737373`, single line, truncating |
| status file name `sentiment_report.md` | 916,69,133,14 | 12px/16px 400 `#737373`, `font-family: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, "Liberation Mono", "Courier New", monospace`, margin-left 4px |
| **editor body (Monaco)** | 720,104,720,699 | bg `#f8f8f7`, no border, no inner card; content starts 16px in (line-underlay x 736) and 15px down (first line y 119) |
| editor line | 736,119,704,19 | 14px/19px 400, `font-family: "Droid Sans Mono", "monospace", monospace`, colour `rgb(36,41,46)` = `#24292e` |
| markdown `#`/`##` heading span | — | `rgb(0,92,197)` = `#005cc5`, weight 700, 14px (GitHub markdown theme) |
| markdown `**bold**` span | — | `#24292e`, weight 700 |
| markdown link punctuation `[ ]( )` | — | `#005cc5`, weight 400 |
| line number gutter | 720,104,16,4005 | bg `#f8f8f7`, no border, digits 14px `#24292e` at 19px line height |
| **playback timeline row** | 720,803,720,45 | bg `#f8f8f7`, border-bottom 1px `rgba(0,0,0,0.06)`, padding 12px 16px, gap 8px |
| ⏮ / ⏭ buttons | 736,814,24,24 and 768,814,24,24 | transparent, no radius, 16x16 icon `#4d4d4d`, 8px apart |
| track | 800,824,624,4 | bg `rgba(55,53,47,0.08)`, radius 9999px (1px clear gap to the buttons: 8px gap, track takes the rest) |
| filled part | inside track, `height 4px` | `#0081f2` (rgb 0,129,242), radius 9999px |
| knob | 1417,819,14,14 | 14x14 circle `#0081f2`, radius 9999px, `-translate-x-1/2` at the play head |
| **step bar** | 720,848,720,52 | button, bg transparent, padding 16px 0 16px 16px, hover `rgba(55,53,47,0.04)` |
| step bar row | 736,864,704,20 | gap 8px; ✓ 12x12 at 736,868 |
| step bar label | 756,864,256,20 | 14px/20px 400 `#1a1a1a`, truncating |
| "Step 4/4" | 1365,866,39,16 | 12px/16px 400 `#737373`; chevron 16x16 at 1408,866 (rotates up when open) |
| **expanded "Task progress"** (click step bar) | 720,748,720,152 | shelf bg `rgba(55,53,47,0.04)`, padding 16px 0 16px 16px, gap 8px; the timeline row above moves to y=703 |
| "Task progress" header | 736,764,704,20 | 14px/20px **500** `#1a1a1a`; the same "Step 4/4" 12px/16px `#737373` sits right-aligned at 1365,766 |
| step list | 736,792,704,92 | gap 4px, `max-height: 260px`, `overflow-y: auto` |
| step row | e.g. 736,792,337,20 | min-height 20px, gap 8px; ✓ 12x12 then label 14px/20px 400 `#1a1a1a` |

**Panel behaviour worth copying**
- Opening splits the viewport 50/50 (`1fr/1fr`), not a fixed 720px: the panel takes the right half and the chat column reflows to the remaining left half.
- The header is where the tab chrome lives (`48px`), the tool status is a separate `56px` bar below it, and neither is inside a card.
- The body is a real Monaco editor (`.monaco-editor`), not a `<pre>`: `line-height 19px`, 16px gutter, and the document's markdown is syntax-coloured with the GitHub light theme (`#005cc5` headings/links, `#24292e` body, 700 for bold).
- Bottom stack, from the bottom up: step bar (52px) → playback timeline (45px, only in replay) → content. Expanding the step bar turns the bottom into a 16px-padded `rgba(55,53,47,0.04)` shelf listing all plan steps (max 260px, scrolls).
- At the end of the replay the timeline is at 100%: fill and knob sit at the right edge (x 1417).

**How these were measured / how to re-run**
- `qa/tools/measure.js` is fixed (see its header comment). Run it from a directory that has `playwright` installed:
```bash
# node is not on PATH in this sandbox; a self-contained copy lives at /workspace/tools/node
# chromium's missing system libs are unpacked at /workspace/tools/sysroot (LD_LIBRARY_PATH)
export PATH=/workspace/tools/node/bin:$PATH
export PLAYWRIGHT_BROWSERS_PATH=/workspace/.cache/ms-playwright
export LD_LIBRARY_PATH=/workspace/tools/sysroot/usr/lib/x86_64-linux-gnu
node measure.js home | share | computer      # writes shots/measure-<page>.json (+ png)
```
- No proxy is needed from this sandbox: direct HTTPS to manus.im works (the earlier `proxy.js` note applies to the browser sandbox, not here).
- Results copied to `qa/shots/measure-{home,share,computer}.json`; screenshots `qa/shots/measure-computer.png` (expanded), `measure-computer-closed.png`, `measure-computer-top.png`.

**Known gaps in the tool (honest)**
- `editor_heading` / `editor_body_line` in `SPECS.computer` report MISSING / a wrong (left-column) match: Monaco virtualises lines, so the document's first heading is not in the DOM until the editor is scrolled to the top. The run therefore also stores `editor_top` (after setting the editor's `scrollTop = 0`, no click, no edit) and that is the authoritative heading measurement.
- `editor_pre` stays null for the same reason (`pre, code` selectors do not exist in a Monaco editor).
- `status_file_chip` matches a `code` element in the collapsed step list, not the status bar; use `deep.status_file_name` instead.
- Values above come from one run at 06:39 KST; the panel content (which tool is running) changes per run, so the status line's wording will differ while the geometry does not.

## Applied in the clone (2026-12-07)
- `frontend/src/theme.css` carries the tokens above. `HomeView.vue`: h1 / composer / chips at the measured sizes (h1 top 363px at 1440x900). `TaskView.vue`: header 52px, centred 16px/600 title, ~752px column (`max-width:800px` + 12px padding + 12px chat padding), planner card + composer. `ChatColumn.vue`: bubble, agent header, badge, step rows.
- Deliberate differences: placeholder logo "◆ agent" instead of Manus's mark and name; model badge says "Local"; chips are our own labels ("Research", "Analyze data") instead of "Create games"/"Video"; the composer replaces the share-only replay bar.
- The e2e test `home_renders_and_fonts_offline` asserts h1 36/54/400/#1a1a1a, composer 768x128 radius 22, 5 chips of 40px height.

## Logged-in app home — `qa/live-loggedin/last.png` (1920×1440, CSS px 1:1), measured 2026-12-07

Pixel-measured from the owner's signed-in capture (it is a lossy re-encode, so ±1 level on flat fills and ±15 on 1-px borders). This table replaced guesswork for the rail and the app composer.

| element | box (x,y,w,h) | styles / notes |
|---|---|---|
| rail | 0,0,52,1440 | bg **#f0f0f0** (not #f8f8f7), right border 1 px rgba(0,0,0,.05) → renders 227 |
| rail logo | ink 15,10,21×28 | 32 px hit area centred at (26,24); top padding 8 |
| rail icons (8) | 32 px boxes, centres y = 73.5, 111, 148, 185, 222, 259, 296, 333 | pitch 37 (32 px button + 5 px gap), icon ink ≈ 16–17 px, colour #4d4d4d |
| divider | 12,361,28,2 | 1 px line at y 361–362, width 28 |
| projects / tasks | centres y = 390, 427.5 | |
| cast / bell / avatar | centres 1343 / 1374 / 1416 | bottom padding 10, avatar 28 px green circle |
| model selector text | ink 77,17,120×12 | 14 px / 500, #1a1a1a + chevron |
| account pills | 1474,8,164×32 · 1646,8,166×32 · 1820,8,76×32 | radius 10, 1 px border ≈ #dadada, 8 px gaps, right edge 1896 |
| greeting | ink 802,530,366×35 | serif, height 35 px → ascender/cap 24, descender 8; line box centred at 38.0 % of 1440; **not** Libre Baskerville (that renders 415×39 at 36 px) |
| cards row | 602,607,768×112 | 5 × 144×112, gap 12, radius 12, bg #fff, 1 px border rgba(0,0,0,.06) |
| card icon | ink 616,624,22×20 | 24 px box at padding 12/14, 20 px tinted line icon |
| card label | ink 615,686 | 15 px / 20, #1a1a1a, at padding-bottom 16 |
| composer head | 602,1244,768×44 | bg #fafafa, radius 22 22 0 0, 1 px border rgba(0,0,0,.04); cloud icon 16 px at x 618, "Cloud" 14 px at 641, inbox icon at 697, "Choose project" at 719 |
| composer card | 602,1288,768×119 | bg #fff, radius 22, 1 px border ≈ rgba(0,0,0,.14) (renders 201) |
| placeholder | ink 619,1305,220×17 | "Assign a task or type / for more", ~16 px, #a6a6a6 |
| + / connector | 614,1363,32×32 · 655,1363,32×32 | 32 px circles, 1 px rgba(0,0,0,.06); connector holds a 16×16 blue square (#2f4ff0) |
| voice / mic / send | 1253 · 1285 · 1325, 1363, 32×32 | send is a filled circle bg rgba(55,53,47,.08) with a grey arrow |

## Task screen internals — measured 2026-12-07 07:1x–07:5x KST (`qa/tools/probe_share*.py`)

Live `https://manus.im/share/lR2i9COtWc3esId2bPF0B0`, 1440×900, `getComputedStyle`/`getBoundingClientRect` while
the page is scrolled to the top, to the bottom, and with the computer panel open. Applies to `ChatColumn.vue`.

**Chat column (panel closed).** Scroller wrapper `[320,52,800,1708.7]`, padding `16px 24px 80px` → content
`[344,68,752,…]`. Date stamp `[344,68,752,50]` padding `24px 0 8px`, 12/18 #737373. User row `[344,118,752,112]`
= 24 px above, bubble `[443,142,653,48]` (`background #fff`, radius `12px 12px 4px`, padding 12, **no border**),
40 px below. Each assistant message is one block with **padding-top 12**: name row 26 px (20 px logo, serif
wordmark, 12/16 badge `border 1px rgba(0,129,242,.28)`, radius 6), 8 px, markdown 16/24, 8 px, plan rows 28 px
each + 8 px, action row 28 px + 20 px. Measured tops: msg1 230/242/276/332, msg2 416/428/462/518, msg3 686/698/732.
The plan rows under a message are the non-pending steps **as of the end of that message's segment** (msg1 → 1 row,
msg2 → 4 rows, msg3 → 0) with the final statuses.

**Attachments of the final message.** Report preview card `[344,982,570,382.5]`: header 61 px (title 14/20 500 at
x+45, two 32 px buttons right), body padding `8px 16px`, `max-height 319.5`, 40 px fade. **The card body is rendered
at 75 %**: its `<h2>` computes 24px but draws 18 px tall and its paragraphs sit 18 px apart (`16px*0.75`,
`24px*0.75`) — a `zoom:.75` in the clone reproduces it. Chart thumbnails `img [344,401.7,204,204]` and `[556,…]`
(object-fit cover, radius 8, 8 px gap). File chip `[344,613.7,280,56]` (radius 12, icon 20 px, title 14/20,
meta 12/16 #737373) + "View all files in this task" `[632,613.7,280,55]`. "Task completed" row 28 px, 12 px below,
text `#3da546`, then a 1 px divider and the copy/share icons 16 px.

**Panel-open chat column.** Chat takes 0–720; the column becomes `[0,−901,720,1732.7]` — padding `16px 24px 80px`,
content **672 wide at x=24**; the attachment block is a fixed 568 px (report card 570 with its 1 px border), i.e. it
does not grow with the column. The top of the content sits at −901 while the scroller starts at 0, so the **live
page hides its planner row when the panel is open** (bottom stack 68 px instead of 110) — the clone keeps the
planner but uses a 144 px tail so the tail rows land on the same y. In this state the gaps under the card measure
`card → charts 7.5`, `charts → file chips 17`, `chips → Task completed 7` (the clone mirrors those only when split).

**Header.** Closed: 52 px, padding `10px 20px`; model text 18/22 500 at x 60, centred title 16/22 600 (box
`507,15,440,22`), right icons at 1244/1284/1324, "Sign in" `1356,12,64,28`. Open: header 48 px, title 16/22 600 at
`48,13` (left-aligned), model selector hidden. The clone: mark at x 20, title at x 48/centred, 52 px (48 px split).

**Computer panel font.** Its Monaco lines are `14px/19px`, document font `"Droid Sans Mono","monospace",monospace`
→ with no such family on this box **both the live page and the clone fall back to FreeSerif**, which is why the
panel text matches glyph-for-glyph for the first lines. The reference wraps at ~620 px of content (text starts at
x 736, longest line ends 1331, line box 704 wide) and applies ≈0.1–0.18 px of extra advance; the clone uses
`padding 15px 86px 24px 16px` + `letter-spacing:.18px`, which aligns the first six lines exactly and then drifts
(no single width/tracking reproduces the reference's breaks — swept 560–690 × 0.0–0.4).
