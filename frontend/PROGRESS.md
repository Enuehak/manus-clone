# Frontend PROGRESS (shell/scaffold worker) — 2026-12-07 02:37 KST
Vue 3 + Vite. `npm install && npm run dev` (proxies /api → localhost:8000, ws). `?demo=1` plays a canned event stream with no backend. `vite build` passes.

## Owned by this worker (done, first pass)
- Scaffold: package.json, vite.config.js, index.html (Google Fonts: Libre Baskerville + DM Sans)
- src/theme.css — tokens (#34322D / #F8F8F7 / #FFFFFF / #0081f2), .shimmer, .spin, .check, .chip
- src/router.js — tiny hash router (#/, #/task/:id, #/settings/models); no vue-router dependency
- src/App.vue — shell (sidebar + main)
- src/components/Sidebar.vue — placeholder logo "◆ Agent", new task, task list with status dots, collapse
- src/views/HomeView.vue — H1 "What can I do for you?", placeholder "Assign a task or ask anything", 22px radius box, Enter to send
- src/views/TaskView.vue — 490px chat column + 50vw ComputerPanel; mounts ChatColumn(:events), ComputerPanel(:events), PlanSteps(:steps), ThinkingLine(:text) from the other workers; own follow-up input + stop button
- src/views/ModelSettings.vue + src/lib/provider.js — paste key, prefix-based provider detection
- src/stores/ws.js — WS client to /api/v1/ws/chat, auto-reconnect w/ backoff, resume via last_event_id; demo stream
- src/stores/session.js — reactive store: tasks (localStorage), current session reduced from events (title/message/plan/step/tool/thinking/status_update/wait/done/error) + raw `events` array

## Not done / known gaps
- No API_CONTRACT.md existed. Server frame shape taken from backend/app/events.py ({type:"event",event,data}). Client→server messages ({type:"join"|"chat"|"stop", session_id, message, last_event_id}) are ASSUMED; the backend has no websocket route yet. Reconcile.
- Session creation is client-side UUID; no REST call (list/create/delete sessions) — sidebar is localStorage only, no server history.
- Model settings: key NOT sent to backend (no endpoint); only provider + masked preview saved locally. Detection is heuristic.
- Attachments/upload button is a stub. No markdown rendering in my parts. No auth.
- TaskView layout: PlanSteps placed under chat as a block, not the floating/collapsible bar at the input; computer toggle is basic; no responsive/mobile layout, no dark mode.
- Event payload field names (steps[].id/status/description, tool.tool_call_id/function/args/content, thinking.text) are guesses aligned with ai-manus; children consume raw `events`, so mismatch risk is mostly in session.js reducers.
- Not visually checked in a browser (no screenshot taken).

## 2026-12-07 08:0x — task screen rebuilt to the live share page (2·3단계)

- `TaskView` is a 1fr/1fr grid (chat 720 / computer 720 at 1440), full-width chat when the panel is closed, and
  does not show the rail (the reference for this screen is the public share page; the rail stays on home).
  Header 52/48 px, content column 752/672 px, 190/144 px tail so the conversation's last row lands at y 710.
- `ChatColumn` renders the date stamp, the bubble, one block per assistant message (name row, markdown, plan rows,
  action row), the report preview card (570×382.5, body at 75 %), 204×204 charts, the file chip + "View all files"
  and "Task completed".
- `ComputerPanel` rebuilt to the F12 dump: 48/56 px header+status, edge-to-edge mono document (14/19 #24292e,
  markdown #005cc5 700), 45 px playback row, 52 px step bar + "Task progress" shelf. View switch moved into the
  pill menu; Terminal/Browser and chip seeking kept.
- `?demo=1` replays the share fixture (`src/demo/share-fixture.json` + `public/demo-assets/`), recording timestamps
  included; Thinking picker (Fast/Balanced/Deep) sends `thinking_mode`.
- `qa/e2e_test.py` 11/11, mobile 393×852 16/16, 1440×900: task chat SSIM 0.9577 / pm 98.16 %, task+panel 0.7287.

## 2026-12-07 08:1x–08:3x — 5단계: 신기능 이벤트 UI + e2e (browser_frame / search / subagent / preview / model_selected)

- **`browser_frame` + `screenshot_url`**: already merged into the tool by `stores/session.js`; the Browser tab now
  proves it end to end. Live `data:image/jpeg` (ephemeral event) is rendered while the tool runs, then
  `content.screenshot_url` (`/api/v1/files/<id>`) replaces it and the image loads. `[data-test=pc-shot]`.
- **Search / fetch results**: new `components/task/WebCard.vue` — search result list (title, host, 2-line snippet,
  "N results" header) and a fetch page card; rendered under the tool chip in the chat and in the panel's new
  **Web** tab (`[data-test=pc-web]`). Any tool `content.error` becomes one quiet line.
- **Sub-agents**: new `components/task/SubagentGroup.vue` nested under the spawn chip. `stores/session.js` now keeps
  `state.subagents{id -> {parent_tool_call_id, task, status, items, result}}`; worker `thinking`/`tool` events are
  routed there (they no longer overwrite the main thinking line or duplicate chips in the step list). Header
  "N sub-agents / done-total", per-worker narration + chips + result line.
- **Preview**: `preview` is a first-class panel view — **Preview** tab with an `<iframe src=url>` (relative proxy url),
  auto-selected while `preview_port` runs, plus an "Open preview :port" button under the chip. Sandbox lifetime means
  the preview lives for the run (backend behaviour, unchanged).
- **Model sync**: `model_selected` updates `state.model`/`state.modelId`; header pill → `lib/modelLabel.js`
  ("anthropic · claude-sonnet-4-5"), agent badge → provider, and later `chat` frames send the session's `model_id`.
  A pasted key is masked client-side (`lib/secretMask.js`) before the optimistic bubble / task title is stored.
- **Verification**: `npx vite build` OK; `qa/e2e_test.py` **16/16 pass** (5 new: browser live frame → screenshot_url,
  search list + fetch card in chat and panel, nested sub-agent group, preview button + iframe that actually loads
  "Directory listing", chat-key `model_selected` + no plaintext key in DOM/localStorage). Full run ≈ 150 s.
  Default-state visual regression, captured after the change and diffed against the 1단계/2·3단계 shots:
  home 1920×1440 **99.99 % exact / SSIM 0.9999**, task 1440×900 **99.99 % / 0.9998** (differences: the date stamp
  and the running timer only) — `qa/screens/regress-*.png`.
- **Pitfalls learned**: completed step groups fold, so the new cards/chips are asserted after expanding
  `.stepgrp .step`; the same card exists in chat and panel → scope locators with `.step__items` / `[data-test=pc-web]`.
  A `nohup … &` server inside `shell_exec` holds the tool's stdout pipe → the call returns only at its 60 s timeout;
  the preview test starts `http.server` with `code_exec` + `Popen(DEVNULL, start_new_session=True)` (47 ms).
  `python3 -m http.server` answers POST with 501 while `web_search` POSTs, hence `qa/fixtures/serve.py`.
- **Not done**: search results have no favicons; sub-agent rows have no per-worker playback; the preview iframe
  cannot survive the end of a run; a key registered in chat still needs a real provider (litellm) to *run*.
