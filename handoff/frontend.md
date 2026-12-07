# Frontend handoff: manus-clone/frontend (written 2026-12-07 03:02 KST)

## 0b. Update 2026-12-07 08:1x–08:3x KST — 5단계: UI for the new events + e2e (DONE)

- **Browser tab** now shows the live `browser_frame` (`data:image/jpeg`, ephemeral, merged into the tool by
  `stores/session.js`) and then the replayable `content.screenshot_url` (`/api/v1/files/<id>`, same-site cookie);
  `[data-test=pc-shot]`.
- **Search / fetch**: `components/task/WebCard.vue` — result list (title / host / 2-line snippet, "N results") under
  the tool chip in the chat and in the panel's new **Web** tab; fetch renders a page card. Errors are one quiet line.
- **Sub-agents**: `components/task/SubagentGroup.vue` nested under the spawn chip; `state.subagents` holds each
  worker's own items (their `thinking`/`tool` events no longer hit the main thinking line or the step list).
- **Preview**: panel **Preview** tab = `<iframe src=url>` (auto while `preview_port` runs) + "Open preview :port"
  under the chip. The preview dies with the sandbox at the end of the run.
- **Model sync**: `model_selected` → `state.model/modelId` → header pill (`lib/modelLabel.js`) and agent badge;
  later `chat` frames send the session's `model_id`. Pasted keys are masked client-side (`lib/secretMask.js`)
  before the optimistic bubble / task title is stored.
- **Verified**: `vite build` OK · `qa/e2e_test.py` **16/16 pass** (new: browser frame→screenshot, search+fetch,
  sub-agents, preview iframe (really loads), chat-key model_selected without plaintext in DOM/localStorage) ·
  default-state regression home 1920×1440 99.99 %/SSIM 0.9999, task 1440×900 99.99 %/0.9998 (`qa/screens/regress-*.png`).
- **Test seams** (qa/ only): `run_backend_slow.py` stubs `keychat.verify` for a key containing `E2ETEST`;
  `SEARCH_ENDPOINT` → `qa/fixtures/serve.py` (real parser, no DDG bot check). `python3 -m http.server` 501s POST.
- **Not done**: favicons, per-worker playback, preview surviving the run, a real keyed model needs litellm.

## 0a. Update 2026-12-07 08:0x KST — 2·3단계: task screen + computer panel + share fixture

- **Task screen is the public share page, measured box by box** (`qa/live-measurements.md` §Task view / §Computer panel):
  - Header 52 px (16/22 600 centred title); with the computer panel open it becomes 48 px with the title left at x 48.
  - `.task` is a 1fr/1fr grid: chat 0–720, computer 720–1440 (the live split), full width when the panel is closed.
    **The 52 px rail is not shown on the task route** (`App.vue`) because the live reference for that screen is
    the public share page, which has none — the rail stays on home. With the panel open on ≤900 px the panel takes
    the whole screen.
  - Chat content column 752 px centred (672 px split), wrapper padding 16/24, **bottom padding 190 px (144 px split)**
    so the tail of the conversation ends at y 710 like the live page. The bottom stack (planner 776×62 + 56 px
    composer bar) is absolutely positioned over the scroller, exactly like the live sticky bar.
  - `ChatColumn.vue` now renders: date stamp (12/18 #737373), user bubble (max 96 %, radius 12 12 4, no border),
    one block per assistant message (26 px name row, 16/24 markdown, plan rows 28 px, 48 px action row), the report
    preview card (570×382.5, body at `zoom:.75` like the live card), 204×204 chart thumbnails, the 280×56 file chip +
    "View all files in this task", and the green "Task completed" row with the copy/share icons.
  - Plan rows per message follow the live page: a message shows the non-pending steps as of the *end of its own
    segment* (message 1 → step 1; message 2 → steps 1–4; the delivery message → none) with the final statuses.
- **`ComputerPanel.vue` rebuilt to the F12 dump**: no card/shadow, 1 px left divider, 48 px header with the 32 px
  tab pill ("Agent's computer" neutral), 56 px status bar (`Agent is using` + Editor/Terminal/Browser + action +
  monospace file), edge-to-edge mono document (14/19 #24292e, markdown #005cc5 700, padding 15/16 with a 86 px
  right margin), 45 px playback row (⏮⏭, 4 px track #0081f2, 14 px knob) and the 52 px step bar with the
  "Task progress" shelf. Terminal/Browser still work; the view switch lives in the pill menu so the default
  rendering matches the reference. Seeking: chip → frame, track click, ⏭ at the end (or the track's right edge) → live.
- **`?demo=1` replays the share fixture** (`src/demo/share-fixture.json`, assets in `public/demo-assets/`, served
  from `qa/share-fixture-assets/`): the real task title, prompt, date (the recording's timestamps), 4 plan steps,
  3 assistant messages, 21 tool calls, the report card, both charts, the file chip and "Task completed".
  `?speed=<n>` compresses the 451 s recording (default 45 ≈ 10 s).
- **Thinking picker** (`components/thinking/ThinkingPicker.vue`): 32 px icon button (home composer next to the
  connector chip, task composer at the left), popover with Fast / Balanced / Deep + descriptions, persisted in
  `localStorage.thinking_mode` and sent as `thinking_mode` in the chat frame (default `fast`, which is the state
  the 1단계 home was measured in — the popover is closed by default).
- **Fonts are scoped by reference.** `theme.css` keeps `--font-ui` with the Linux fallbacks ("Liberation Sans",
  "FreeSans") for the app chrome; the task screen sets `--font-ui: var(--font-ui-ref)`, i.e. the live page's own
  declaration verbatim (`-apple-system, BlinkMacSystemFont, "Segoe UI Variable Display", "Segoe UI", Helvetica,
  "Apple Color Emoji", Arial, sans-serif, …`). On macOS/iOS/Windows both resolve to the same UI face as the live
  site; on this Linux box the task screen renders exactly what manus.im renders here (FreeSerif) while home keeps
  the sans look of the 1단계 delivery. That is what makes the task comparison like-for-like.
- **Verification**: `vite build` OK · `qa/e2e_test.py` **11/11 pass** · 1440×900 vs the live share page:
  **task chat SSIM 0.9577 / pm 98.16 %**, **task + panel 0.7287 / 88.88 %** (2 identical runs, masks disclosed in
  `qa/pixel-report.md`) · mobile 393×852 DPR 3: 16/16 layout checks, no horizontal overflow · home regression
  check vs the live landing 0.9017 (unchanged).
- **Not done / limits**: the panel document is a `<pre>` with markdown colouring, not Monaco — the reference wraps
  its 14 px lines at a width no single width/tracking reproduces word-for-word (≤3 of 7 measured breaks), so the
  panel body stays ≈0.65 and the panel-open frame ≈0.73. Our composer replaces the share page's replay bar
  (deliberate). Header copy is neutral by design ("Local model", no account pills, no Sign in).


## 0. Update 2026-12-07 06:05 KST — 1단계 logged-in home shipped

- Shell is now the **52 px icon rail** (`components/Sidebar.vue`) + `HomeView.vue` logged-in home (model pill, one neutral status pill, greeting at 38 % height, 5 cards 144×112, composer 768 wide with Cloud/Choose project head). All values pixel-measured from `qa/live-loggedin/last.png`; table in `qa/live-measurements.md`.
- `qa/e2e_test.py` **11/11 pass** (`qa/e2e_run.log`); `vite build` passes. Run everything with `sh qa/run_all.sh` (boots backend+dev+preview; the servers die with the command — do not expect them to persist between shell calls).
- Visual QA (1920×1440, brand mask 0.207 %): **pm 99.51 %, SSIM 0.9826, MS-SSIM 0.9876**, ΔE2000 mean 0.68. Text crops 78–86 % PM — font-identity floor, explained in `qa/pixel-report.md`.
- Greeting face is **Spectral** (OFL, self-hosted) at 36.5 px / −0.2 px tracking, not Libre Baskerville: Liberation/ Libre Baskerville are 13 % too wide against the reference. Sizes the e2e asserts: h1 36.5/54/400, composer 768×163, card 144×112, rail 52 (#f0f0f0).
- Responsive ≤720 px verified at 393×852 (DPR 3) and 390×844: 25/25 layout checks; screenshots in `qa/screens/`.
- On this Linux box `-apple-system/Helvetica/Arial` do not resolve, and `system-ui` resolves to **FreeSerif**. `--font-ui` therefore names `"Liberation Sans","FreeSans"` after Arial. Do not drop those: at DPR 3 the UI text otherwise falls back to a serif.

Vue 3 + Vite, no router or state library. It talks to the backend over WS `/api/v1/ws/chat` (protocol v2) and REST `/api/*`. `vite build` passes (checked 03:02 KST).

## 1. Current state (with evidence)
**Works end to end** against the real backend with the mock model. The e2e suite is `qa/e2e_test.py` (16 tests as of 08:3x: the 11 below + the five 5단계 ones, §0b). **Latest full run: 16 passed, 0 failed of 16**, ~150 s (`sh qa/run_all.sh`; `qa/e2e_run.log` is the older 11-test run).
- Home → task creation. The frames go out in order `join_session` then `chat`, both `version:2`, and the chat is queued until the server answers `joined`.
- Streaming renders the user bubble (optimistic, reconciled with the server echo), the ack, title, "Plan ready", step groups with narration and tool chips, "Task completed", and errors.
- Planner: collapsed shows the current-task ticker (280 ms slide), a running timer (stops at a terminal status) and n/m. Expanded shows step labels. Chevron 300 ms cubic-bezier(.4,0,.2,1); spinner 1 s; shimmer 4 s linear (asserted from computed style).
- Computer panel:
  - Editor tab shows file_write content; Terminal tab shows `content.console` (`$ cmd` + output).
  - Timeline reads Step n/m. Clicking a chip seeks to that frame; "Jump to live" works; tabs switch by hand.
  - Before the first tool the panel shows an idle state with no empty pill and no "Step 0/0".
  - Opens and closes in 200 ms.
- `stop_session` → `stopped` + done notice. Reloading mid-run replays and continues with no duplicates. Mid-task steering message works.
- Model settings: GET/POST `/api/models`. The backend error is shown; no raw key is stored in the browser; the model choice is kept in `localStorage.model_id` and sent with `chat`.
- `?demo=1` against the dist build (`vite preview`) renders everything.
- The user's 5 reported demo bugs (empty chat, unlabeled plan rows, empty pill, Step 0/0, chat squeezed to 420 px) are each asserted fixed in `demo_mode_dist_build` and `computer_panel_tabs_timeline_layout`.

**Bugs found and fixed by the tests:**
- The `.th-fade-in` animation overrode the shimmer, so the thinking line never shimmered.
- The PlanSteps collapse hung half-faded: there was no reflow before the height transition, so `transitionend` never fired. Fixed with a reflow plus a timeout fallback.
- ChatColumn and ComputerPanel read `e.type` while the store kept `{event,data}`, so the chat rendered nothing.
- Plan statuses were not mapped (running/completed ≠ doing/done).
- A 300 ms setTimeout race on the first chat.

**Not done / failing / unverified (honest):**
- ~~The logged-in home design is NOT implemented.~~ **Done 2026-12-07 06:05** (see §0): rail + home are measured from `qa/live-loggedin/last.png`; `handoff/Sidebar.rail.staged.vue` is superseded by `components/Sidebar.vue`.
- The computer panel was never measured live (no task or tool rows reachable). Its styles come from bundle class strings.
- ~~`browser_frame`, `screenshot_url`, and the new tools are wired but untested; search/fetch results and the `preview`/`subagent` events have no dedicated UI.~~ **Done 2026-12-07 08:3x** — see §0b: all five 5단계 items have UI and an e2e test (16/16).
- No date stamp above the first message (the live page has one). No attachments/upload. No auth (APP_TOKEN cookie) UI. No dark mode or responsive layout.
- Screenshots only at 1440x900. Comparison images are `qa/screens/compare-home.png` and `compare-task.png`. The `qa/diff/*` files were written by another process during this session; I did not create or check them.

## 2. File map (frontend/)
- `index.html`: shell. Preloads the self-hosted serif; no external fonts.
- `public/fonts/`: Libre Baskerville 400/700 woff2 + OFL license. The UI uses the system font stack, as the live site does; DM Sans was removed after live measurement.
- `src/main.js`: mounts the app and imports `fonts.css` + `theme.css`.
- `src/theme.css`: live-measured tokens (colours, font stacks) plus the `--th-*` aliases the thinking components read.
- `src/router.js`: hash router (`#/`, `#/task/:id`, `#/settings/models`).
- `src/App.vue`: shell (Sidebar + main); opens a task when the route changes.
- `src/stores/ws.js`: WS client.
  - Queues frames until `joined`; reconnects with backoff and resumes with `last_event_id` (skips ephemeral `.e` ids).
  - Handles `error`/`stream_end`; sends `leave_session` on close.
  - Also holds `demo()`, the offline stream for `?demo=1`.
- `src/stores/session.js`: reduces events into `store.current`.
  - State fields: `events`, `plan`, `tools{id}`, `stepItems{step_id:[text|tool]}`, `thinking`, `startedAt`, `endedAt`, `status`, `conn`.
  - Dedupes by event_id; reconciles the optimistic echo; merges `browser_frame` into the tool. Task list lives in localStorage.
- `src/lib/toolLabel.js`: tool event → chip `{tool, verb, arg}`.
- `src/lib/provider.js`: API-key prefix → provider hint.
- `src/views/HomeView.vue`: greeting, composer, chips (signed-out landing measurements).
- `src/views/TaskView.vue`: header, ChatColumn, ThinkingLine, PlanSteps planner + composer, ComputerPanel (200 ms panel transition), elapsed timer.
- `src/views/ModelSettings.vue`: model list/add/select.
- `src/components/Sidebar.vue`: current 300 px text sidebar. To be replaced by the rail.
- `src/components/task/ChatColumn.vue`: messages (safe mini-markdown), step groups (fold when completed), tool chips, notices.
- `src/components/task/ComputerPanel.vue`: Terminal/Browser/Editor tabs, timeline scrubber, seek by `selectedToolId`.
- `src/components/thinking/{ThinkingLine,ToolChip,PlanSteps}.vue`, `animations.css`: motion tokens and keyframes.
- QA (in `../qa/`):
  - `e2e_test.py`: the 11 tests.
  - `run_suite.sh`: N repeated runs to `e2e_runs.log`.
  - `run_backend_slow.py`: starts the unmodified backend with the mock LLM slowed by `MOCK_DELAY`.
  - `start_backend.sh`, `ws_probe.py` (raw WS dump; `probe_events.txt` is a real event sequence).
  - `live_probe*.py`: computed-style dumps of manus.im into `live/`.
  - `live-measurements.md`, `screens/`.

## 3. Commands
```sh
cd /workspace/work/manus-clone
pip install playwright && python -m playwright install chromium        # once
MOCK_DELAY=2.5 sh qa/start_backend.sh                                   # backend :8000, mock model, slowed
cd frontend && npm install && NO_PROXY='*' npx vite --port 5173 --strictPort &      # dev, proxies /api (ws too)
npx vite build && NO_PROXY='*' npx vite preview --port 4180 --strictPort &           # dist, for the demo test
cd .. && NO_PROXY='*' python qa/e2e_test.py            # all tests (~2.5 min); -k <name> for one
sh qa/run_suite.sh 3                                   # 3 runs -> qa/e2e_runs.log
python qa/ws_probe.py                                  # raw event dump
```
Port 4173 was taken by another agent's preview (`/tmp/clone-snap`), which is why the demo test uses 4180.

## 4. Event contract as the frontend uses it
Source of truth: `backend/app/agent/loop.py`, `events.py`, `main.py`, and `frontend/API_CONTRACT.md` (the backend agent updated it 2026-12-07).
- Server frames:
  - `joined` (starts the outgoing queue flush), `ack`, `event{event,data}`, `stream_end` (conn = idle).
  - `stopped`, `ping` (ignored).
  - `error{error,code}`: shown as an error row; it does not change task status.
- `data.event_id` `"<ms>-<seq>"` is the resume cursor; ids ending in `.e` are ephemeral. `data.ts_ms` is used for timestamps and the timer.
- Event fields read:
  - `status_update.agent_status` (running starts the timer; completed/error/waiting stop it).
  - `message.role`/`content` (role user replaces the optimistic echo).
  - `thinking.step_id`/`text`; `title.title`.
  - `plan.steps[{id,description,status pending|running|completed|failed,result}]`; `step{id,description,status,result}`.
  - `tool{tool_call_id,name,function,args,brief,step_id,status calling|called,content,duration_ms}`.
  - `browser_frame{tool_call_id,url,image}`; `wait`, `done`, `error.error`.
- Content shapes read:
  - shell/code: `content.console[{command,output,exit_code}]`.
  - file: `content.content` (`old_content` is not shown yet).
  - browser: `content.screenshot_url` / `url`.
  - any tool: `content.error`.
- Ignored for now: `intent`, `model_selected`, `sandbox`, `preview`, `subagent`, and search `results` / fetch `text`.

## 5. Next 10 tasks (priority order)
1. ~~Logged-in shell: icon rail.~~ **Done** (52 px rail, tooltips, Tasks flyout; e2e `sidebar_lists_tasks` rewritten).
   - Accept: at 1920x1440 and 1440x900 the rail is 52 px wide with a 1px #0000000f border. It shows 10 icons in the reference order with a divider after Video, then cast, bell with red dot, and green initials avatar.
   - Hover shows a dark tooltip. The Tasks icon opens a flyout listing tasks ("No tasks yet" when empty).
   - Update the `sidebar_lists_tasks` test to use the flyout. Pixel side-by-side against `qa/live-loggedin/last.png`.
2. ~~Logged-in home (`HomeView`).~~ **Done** — see §0 and `qa/pixel-report.md`.
   - Top bar: model pill left; "Free plan | Upgrade" and credits pills right (use neutral copy, e.g. "Local model ⌄", no fake billing).
   - Greeting centred at about 38% of viewport height.
   - 5 cards, 144x112 at 1920 (reference), 12 px gap, white, radius ≈12, 1px border, coloured icon top-left (blue/red/green/amber/grey), 14px label bottom-left.
   - Composer pinned to the bottom, 768 wide: grey header strip with "Cloud" and "Choose project", white input card radius 22, placeholder "Assign a task or type / for more", + and connector chip left, voice/mic/round grey send right.
   - Accept: element boxes within ±4px of the reference, measured by a Playwright test.
3. **Task view in the same shell.** Same rail, composer style matching the home composer, planner tucked above it. Accept: the task e2e tests stay green; header and column metrics stay at the live-measured values (52px header, ~752px column).
4. ~~**Test the new backend tools for real**~~ **DONE 08:3x** — `browser_frame_live_then_screenshot` (live data URL observed on screen, then `/api/v1/files/<id>` that loads) and `search_results_and_fetch_card` (3-result list from the real parser + fetch card).
5. ~~**Sub-agent and preview UI.**~~ **DONE 08:3x** — `subagent_nested_group` (2 workers nested under the spawn chip, worker chips kept out of the step list) and `preview_port_button_and_iframe` (button + panel iframe that loads the proxied page).
6. **Measure the computer panel live** once a logged-in task exists (rerun `qa/live_probe*.py` with the session). Accept: `live-measurements.md` has a computer-panel table and ComputerPanel matches it within ±2px.
7. **Date stamp + message metadata.** Add a 12px/18px #737373 centred date above the first user message (measured). Accept: covered by the streaming test.
8. **Auth.** If `/api/health` or the WS returns 401/4001, prompt for the APP_TOKEN and set the `mc_token` cookie. Accept: an e2e test with APP_TOKEN set on the backend.
9. **Server task list.** Use `GET /api/v1/sessions` instead of localStorage only. Accept: tasks created in another browser context appear in the flyout.
10. **Profile popover + settings modal skeleton** per `manus-ui-reference.md` §3. Placeholder content only; no fake billing actions. Accept: opens from the avatar and closes on Esc or click outside.

## 6. Pitfalls
- **pkill/pgrep -f with the script name kills your own shell** (the command line contains the pattern). Use `pgrep -f "[p]ython run_backend_slow"`; `qa/start_backend.sh` does this.
- The sandbox has an HTTP proxy in the environment. Use `NO_PROXY='*'` for local tests. The Python `websockets` client needs `proxy=None`. `live_probe.py` reads the proxy through `urllib.request.getproxies()` (never print it).
- The mock run takes about 12 s at `MOCK_DELAY=2.5`. With smaller delays the mid-run assertions race. Tests that assert a step is still running depend on this delay.
- The `th-ticker` Transition briefly has 2 `.ticker-line` nodes. Assert `to_have_count(1)` before the text.
- Completed step groups fold by default, so tool chips are not in the DOM until a group is expanded.
- Don't edit `src/` while the suite runs against vite dev: HMR reloads break tests that are in flight.
- The backend agent changes `backend/` concurrently. The running backend process doesn't pick up their changes until restarted.
- The live site's UI font is the system stack. The greeting font is Libre Baskerville (self-hosted here). Don't reintroduce Google Fonts.
- Never use Manus's logo, wordmark or name; the placeholders are "◆ agent" and the diamond rail logo.
- The logged-in reference screenshot is a 1920x1440 render: scale its px values when testing at 1440x900.
