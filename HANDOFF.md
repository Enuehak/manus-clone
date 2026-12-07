# HANDOFF — Manus-style agent clone (as of 2026-12-07 03:05 KST)

Read this file first, then the three part guides:
- `handoff/frontend.md` — UI state, e2e tests, file map, next tasks
- `handoff/backend.md` — tools, 87 tests, OpenShift steps, next tasks
- `handoff/visual-qa.md` — how to re-run the pixel measurement exactly, fix list
Also: `PROGRESS.md` (dated log), `frontend/API_CONTRACT.md` (WS v2 protocol; look for "CHANGED 2026-12-07").

## 0. Owner's requirements (non-negotiable, from Ra)
1. Look and behave as close to Manus (manus.im) as possible: layout, interactions, thinking/step process, ms-level animation timing.
   - Pass mark: 99% visual match, measured honestly (logo + brand name masked and reported). Use pixel match AND SSIM >= 0.98. No score manipulation.
   - Reference = the REAL live site only (manus.im, logged-in app, public share pages). NEVER a GitHub clone.
   - Logo, the name "Manus", and Manus's proprietary JS are NOT copied: use neutral placeholders. Recreating layout/styles is fine.
2. Full feature parity target: shell, browser (headless + live view), files, web search, code exec, port preview, image gen, slides/docs, scheduled tasks, parallel sub-agents, replay/share.
3. Built-in default AI with no key (Ollama, `lfm3:1.7b`); "Add model" screen auto-detects provider from the pasted key prefix.
4. One sandbox (computer) per task = a Kubernetes Pod on Red Hat OpenShift Developer Sandbox (14 GB RAM, ~3 CPU, no root, no Docker daemon). Images built by GitHub Actions to ghcr.io.
5. Instant ack on every message, then work; mid-task steering via message queue; intent expansion from a 1-line prompt; persistent memory; self-verify loop.
6. Free tools only. Self-score each area strictly (security, design, code) with evidence; never inflate.
7. Owner communicates in Korean.

## 1. Where things stand (honest)
| Area | State | Evidence |
|---|---|---|
| Backend | 21 tools incl. code_exec, web_search/fetch, browser_*, preview_port, spawn_subagents, schedule_task, generate_image, create_slides_doc, discover_free_infra, auto_signup_service, Alexa skill webhook (Korean answers as SSML audio MP3); share tokens; live-view/take-control API | pytest **406 pass / 8 skip / 0 fail** (previous run with Chromium libs: 385/1, not re-measured after the 2026-12-07 night changes; branch cov **91%** on the earlier suite; skips = Chromium/node/live-search env gaps — `handoff/backend.md` §4c) |
| Frontend task UI | Runs end-to-end vs real backend (mock model); all `5단계` events have UI, plus share replay, generated-image/deck cards and take-control live view | playwright e2e **19/19** pass (`qa/e2e_test.py`); default-state regression home 0.9999 / task 0.9998 SSIM |
| Logged-in home design | NOT built | reference: `qa/live-loggedin/last.png` + `manus-ui-reference.md`; draft rail `handoff/Sidebar.rail.staged.vue` (untested) |
| Visual match (02:43 snapshot, now outdated) | Home 96.9% px / SSIM 0.927; Task+panel 94.4% / 0.633; Chat only 96.6% / 0.835 @1440x900 | `qa/pixel-report.md`, `qa/diff/` |
| Mobile | Broken (sidebar pushes content off-screen) | 390x844 SSIM 0.57–0.78 |
| Real model | Never driven by a real LLM | — |
| OpenShift | Never applied; Dockerfile never built | — |
| Distributed workers | GitHub Actions / VPS / ssh dispatch + local fallback, 44 tests | `tests/test_distributed_workers.py` (mock transports); a real Actions run / VPS / Windows runner is unverified — `handoff/distributed-workers.md` |
| Live web search | Blocked from this machine (DDG bot check) | 1 skipped test |

=> Below 99%. Do not claim otherwise.

## 2. Run it
```
# backend (mock model works without Ollama)
cd backend && pip install -r requirements.txt && pytest -q
uvicorn app.main:app --port 8000
# frontend
cd frontend && npm install && npm run dev      # :5173
npm run build && npx vite preview               # demo without backend: /?demo=1
# e2e
python qa/e2e_test.py
# pixel measurement: see handoff/visual-qa.md (qa/tools/capture.js, compare.py)
```

## 3. Next tasks, in priority order (each needs its acceptance check)
1. Build the logged-in home from `qa/live-loggedin/` (52px icon rail, top pills, 5 cards, bottom composer w/ Cloud + Choose project). Accept: SSIM >= 0.95 vs a 1440x900 recapture of the logged-in home, masks reported.
2. Task view: 1fr/1fr split, panel header/body/footer per visual-qa fixes 6–10. Accept: SSIM >= 0.90 on the share page.
3. Demo fixture that replays the public share's events so content matches. Accept: task-view SSIM >= 0.98 path is possible.
4. Fix measure.js bug (one-line fix in visual-qa.md) and extract computer-panel computed styles.
5. ~~Restart backend on the new code; add UI for browser_frame, search results, subagent, preview events + e2e tests.~~ **DONE 08:3x** — `handoff/frontend.md` §0b: Browser live frame → `screenshot_url`, `WebCard` (search list + fetch card, chat + panel Web tab), `SubagentGroup` under the spawn chip, Preview iframe tab + "Open preview" button, `model_selected` → header pill/agent badge + session `model_id` on later chats. `qa/e2e_test.py` 16/16. Remaining from it: a real keyed model still needs `litellm` (the key path is exercised with the provider check stubbed for `E2ETEST` keys).
6. Mobile layout (390x844). Accept: no horizontal overflow, SSIM >= 0.9.
7. Real model test with Ollama lfm3:1.7b; if 17 tools are too many, add tool routing. Accept: a real 3-step task completes.
8. Build images via GitHub Actions; apply `deploy/openshift/` with `setup.sh` on Developer Sandbox. Verify RoleBinding, Routes, pod cleanup, Chromium in 500m/1Gi.
9. ~~Live view (noVNC), replay/share tokens, slides/docs, image gen.~~ **DONE 16:3x** — share links (`POST/DELETE /api/v1/sessions/{sid}/share`, no-auth `GET /api/v1/share/{token}`, masked log, share-scoped files) + `#/share/<token>` read-only replay with a playback bar; `GET /api/v1/sandbox/{sid}/vnc` + `POST .../input` (noVNC Route in k8s, screenshot+input take-control locally) and the panel's `Take control`; `generate_image` (local SVG chart/diagram/poster, optional free API) and `create_slides_doc` (HTML deck/doc) with `image_generated`/`artifact` cards and Image/Deck panel tabs. pytest 378/8 (385/1 with Chromium libs), e2e 19/19. Also: the instant ack is Korean for Korean input and every model-authored bubble is sanitized (`app/agent/reply.py`). Details: `PROGRESS.md` 15:4x entry, `frontend/API_CONTRACT.md` 16:30 section. NOT verified on a real cluster (noVNC Route/websockify).
10. ~~Fix leaks: temp sandbox dirs in /tmp not deleted; one stray browser process after tests.~~ **DONE 07:5x** — `LocalSandbox.stop()` removes the workdir and kills the daemon/Chromium (`handoff/backend.md` §4c.1); verified: full suite leaves no `/tmp/mc-*` and no browserd process.

## 4. Pitfalls
- Manus treats the owner's Google sign-in as a NEW account with no tasks, so there is no logged-in task view to copy; use public share pages for the task view.
- Plain pixel % is inflated by the shared flat background; always report SSIM too.
- Fonts: live UI uses the system font stack; only the greeting is a serif (Libre Baskerville-like, self-hosted, OFL).
- Developer Sandbox: no root, arbitrary UID, ~3 CPU total, apps idle after ~12 h; Route needs a WebSocket timeout annotation.
- Never put API keys in chat or code; the backend stores them encrypted.
- Alexa has no ko-KR TTS voice: answers go out as `<audio src="{PUBLIC_BASE_URL}/api/v1/alexa/audio/<id>.mp3">`. If the base is http or `ALEXA_SPEECH_AUDIO=0` it falls back to PlainText (Korean then reads badly on the device). Synthesis failure still serves a 0.5 s chime MP3 so the skill never errors.
- `auto_signup_service` must stop at captcha / OTP / phone / card / OAuth-only and emit `needs_user_action`; never type a guessed code. Generated passwords live encrypted in `signup_accounts`, found API keys in `api_keys` (both Fernet).
