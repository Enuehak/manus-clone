# HANDOFF — Manus-style agent clone (current: 2026-12-08 KST, branch `devin/22-integration-all`)

## A. Start here (state at hand-off)
- **Live:** https://openbot.ink (OpenShift Developer Sandbox, project `enuehak-dev`, route `mc-frontend-enuehak-dev.apps.rm2.thpm.p1.openshiftapps.com`). `GET /api/health` -> `{"ok":true,"model":"ollama_chat/lfm3:1.7b","sandbox_mode":"kubernetes","worker_mode":"off"}`.
- **Deploy:** `bash deploy/openshift/redeploy.sh` (needs `oc login`; Node on PATH). The sandbox caps ReplicaSets: the script sets `revisionHistoryLimit: 0` and rolls `mc-backend` then `mc-frontend` one at a time. Touch only `mc-*` resources; the project holds other people's/old deployments.
- **Tests (HEAD of the integration branch):** `python -m pytest tests -q` -> 593 passed, 2 skipped (before the last browserd/tools commit; re-run). `cd frontend && npx vite build` passes. `sh qa/run_all.sh` (e2e) last measured 44/46 before the ack-wording fix in `qa/e2e_test.py`; re-run it.
- **Merged into the integration branch:** key pool (up to 10 keys per provider, rotation on 429) + Poe-style model picker with provider icons (branch `devin/27-key-pool-picker`, PR #25); dynamic instant ack; Korean status text; search queries kept in the user's script; Naver + Google News search sources; unrelated-result skipping.
- **Open PRs not yet merged here:** #27 (Claude-style chat blend, `devin/25-agent-chat-polish`), #26 (hard problems), self-improve branch `devin/25-self-improve`, agent patterns `devin/24-agent-patterns-on-int`, share parity `devin/23-share-parity-on-int`. Merge each into `devin/22-integration-all`, run pytest + build + e2e, redeploy.

## A2. Search chain (2026-12-08, `backend/app/agent/tools.py` `web_search_chain`)
- Order: real sandbox browser Google results page -> Bing results page (`browserd.py` action `serp`, `probe` flag) -> keyless HTTP engines in `web.py` (Naver, Google News, DDG, Wikipedia, SearXNG) -> `web.github_search` (GitHub repos, then issues). The model's `source` is ignored for the browser step (lfm3 picks `google-news` at random); `source="github"` goes straight to GitHub.
- Live measurement: Google from the OpenShift IP returns a captcha (`/sorry/`). The search now leaves the captcha page (`about:blank`, `probe`) and tries Bing; this fix is deployed but its live run is not measured yet.
- Memory: task results are stored only when every step completed and the summary has no failure wording (`_FAILED_NOTE` in `loop.py`); such rows are also never injected. Two poisoned "아이브 리즈" rows were deleted from the live DB.

## B. Known defects (live, measured)
0. Live "아이브 리즈 나이" (2026-12-08 01:02 KST): Korean ack, Korean plan, correct Korean query, relevant news results; then lfm3 opened an opaque `news.google.com/rss/articles/...` link, hit the captcha state, triggered takeover, no final answer. ~75s before the first tool call. Next fix: when search snippets answer a short factual question, force the final answer instead of browsing; resolve or avoid Google News RSS links.
1. Built-in model `lfm3:1.7b` is weak: on "아이브 리즈 나이" it searched correctly (Korean query, relevant news) but then called a nonexistent `browser_open_url` and `browser_navigate` with no URL, and gave up. Fix ideas: alias `browser_open_url` -> `browser_navigate`; when the model has search snippets that answer, force a final answer step; evaluate `qwen2.5:3b` / `gemma3:4b` with `qa/eval_model.py` (OpenShift limit: 3 CPU, 6Gi for Ollama, 5Gi PVC, no GPU).
2. Model picks `source="google-news"` for fact questions; for Korean facts `naver` gives the answer in the snippet. Consider preferring `naver` when the language is Korean regardless of the model's source.
3. Mobile SSIM vs Manus captures: home ~0.956, drawer ~0.945, model menu ~0.938 (target 0.98).

## C. Rules from the owner (Korean speaker; reply in Korean)
- GitHub workers (`worker-fanout.yml`, 36 jobs) run ONLY when the owner asks: `workflow_dispatch` or a deliberate `worker-run/**` push. No schedule/cron.
- Never push to `main`, never merge PRs without the owner saying so. Never commit secrets. Do not copy Manus/Claude/Poe code, logos or icons; rebuild layout and behaviour.
- Report only measured numbers.

---

# Older hand-off (2026-12-07 03:05 KST)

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
| Backend | 17 tools incl. code_exec, web_search/fetch, browser_*, preview_port, spawn_subagents, schedule_task, Alexa skill webhook | pytest **334 pass / 8 skip / 0 fail**, branch cov **91%** (mock model; skips = Chromium/node/live-search env gaps — `handoff/backend.md` §4c) |
| Frontend task UI | Runs end-to-end vs real backend (mock model); all 5 `5단계` events have UI (browser frame→screenshot, search/fetch cards, nested sub-agents, preview iframe, `model_selected` pill) | playwright e2e **16/16** pass (`qa/e2e_test.py`); default-state regression home 0.9999 / task 0.9998 SSIM |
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
9. Live view (noVNC), replay/share tokens, slides/docs, image gen.
10. ~~Fix leaks: temp sandbox dirs in /tmp not deleted; one stray browser process after tests.~~ **DONE 07:5x** — `LocalSandbox.stop()` removes the workdir and kills the daemon/Chromium (`handoff/backend.md` §4c.1); verified: full suite leaves no `/tmp/mc-*` and no browserd process.

## 4. Pitfalls
- Manus treats the owner's Google sign-in as a NEW account with no tasks, so there is no logged-in task view to copy; use public share pages for the task view.
- Plain pixel % is inflated by the shared flat background; always report SSIM too.
- Fonts: live UI uses the system font stack; only the greeting is a serif (Libre Baskerville-like, self-hosted, OFL).
- Developer Sandbox: no root, arbitrary UID, ~3 CPU total, apps idle after ~12 h; Route needs a WebSocket timeout annotation.
- Never put API keys in chat or code; the backend stores them encrypted.
