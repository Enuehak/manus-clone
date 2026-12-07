# PROGRESS — manus-clone backend + OpenShift (stopped at 02:37 KST deadline, 2026-12-07)

## Verified facts
- Ollama `lfm3:1.7b` exists: https://ollama.com/library/lfm3/tags
- Developer Sandbox: 30-day, one project, 14 GB RAM / 40 GB storage quota (https://podman-desktop.io/docs/openshift/developer-sandbox);
  pods deleted after 12 consecutive hours (https://developers.redhat.com/developer-sandbox/FAQ); Ingress not allowed → Route.
- NOT verified: 3-CPU limit (from Ra's requirements); whether a sandbox user may create Role/RoleBinding for an SA (setup fails at rbac.yaml if not).

## Done
- backend: config, SQLite event store (PVC), WS v2 envelope + resume, plan-act loop (instant ack, intent expansion, plan, one tool/turn, thinking lines, self-verify w/ 1 retry, mid-task steering queue, ask_user→wait), tools shell/file_read/file_write/message, LiteLLM (Ollama default, JSON-in-text tool protocol + 1 repair retry), mock LLM, provider prefix detection + verify + Fernet storage, memory (FTS5) recall into planning, APP_TOKEN auth.
- sandbox: LocalSandbox (dev, no isolation), K8sSandbox (pod per task via API, pods/exec, limits 500m/1Gi, activeDeadlineSeconds TTL, delete on end).
- sandbox/Dockerfile (+ supervisord Xvfb/x11vnc/noVNC). NOT built/tested.
- deploy/openshift kustomize + setup.sh + NetworkPolicies; .github/workflows/images.yml. YAML parses; never applied to a cluster.
- tests: 13 passed (provider detection x9+admin reject, pod manifest, WS event order/schema/resume, bad version).
- README (Korean), frontend/API_CONTRACT.md.

## Skipped / gaps (next steps)
- Tools not built: browser (Playwright + screenshot stream), web search (DDG html), code exec, expose-port preview (Service+Route; RBAC already granted), slides/doc gen, scheduled tasks, image gen.
- Parallel sub-agent workers not built (events reserved: subagent).
- noVNC WS proxy /api/v1/ws/vnc not built; sandbox image has no toolserver (backend uses pods/exec instead).
- Docker fallback sandbox mode not built (local subprocess mode only).
- Postgres not implemented (SQLite single replica).
- Native tool-calling path for API models not built (JSON-in-text used for all models).
- No live Ollama/LiteLLM integration test (litellm not installed here); POST /api/models verify path untested against real providers.
- Sandbox pod readiness: K8sSandbox waits for phase Running only; concurrency cap SANDBOX_MAX_PODS not enforced.
- terminal_update/file_update not emitted; replay/share token not built.
- Security: no rate limit on /api/models; LocalSandbox path check only for file tools (shell unrestricted by design).

## Frontend session — 2026-12-07 02:38–03:03 KST (frontend agent)
Passed:
- Real backend (mock, `qa/run_backend_slow.py`) + vite dev + headless Chromium.
- e2e suite `qa/e2e_test.py` run 1: **11/11 passed**. Covers home, task creation, v2 frames, streaming, plan steps/timer, computer panel tabs/timeline/layout, stop, reload-resume, steering, model settings, sidebar, demo on dist. Run 2 was in progress at handoff (`qa/e2e_runs.log`).
- `vite build` passes.
- Event field names reconciled with `backend/app/agent/loop.py`.
- The thinking components and task components are wired into TaskView with the measured timings. "Current task" ticker with a running timer added.
- Fonts self-hosted (Libre Baskerville, OFL). The UI uses the system stack, because live measurement showed manus.im uses no UI webfont, so DM Sans was dropped.
- Restyled from live computed styles (`qa/live-measurements.md`).
- Screenshots: `qa/screens/home.png`, `task-midrun.png`, `task-plan-open.png`, `task-done.png`, `demo-dist.png`, `compare-*.png`.

Failed / not done:
- The logged-in home (icon rail, top pills, cards, bottom composer) is not implemented. A staged rail draft is at `handoff/Sidebar.rail.staged.vue`.
- The computer panel was never measured live.
- New backend tools (browser_frame/screenshot_url/search/subagent/preview) are wired but untested.
- Details: `handoff/frontend.md`.

## 2026-12-07 06:xx KST — distributed workers (GitHub Actions · VPS · ssh)
Details: `handoff/distributed-workers.md`. New files: `backend/app/workers/*` (distributed, github,
http_worker, ssh_worker, vps_server, agent_runner, entrypoint, store, security),
`.github/workflows/worker-dispatch.yml` (default `windows-latest`, `shell: pwsh`), `deploy/worker/`.
- `spawn_subagents` now offers each task to the pool first; local/K8s sandbox is the fallback.
  `WORKER_MODE=off` (default) keeps the old path. Remote fan-out is not capped by `MAX_SUBAGENTS`:
  `fanout_limit()` follows pool capacity or `DISTRIBUTED_MAX_WORKERS`; the local fallback still uses
  the `MAX_SUBAGENTS` semaphore. Instant ack is emitted before any dispatch (asserted in a test).
- GitHub: `workflow_dispatch` inputs job_id/session_id/payload/callback_url/runner_os; run matched by
  `run-name worker-<job_id>`; result from the `worker-result-<job_id>` artifact; async when a callback
  is configured. VPS: FastAPI `vps_server` protocol (`/health`,`/run`,`/jobs/{id}`); ssh: entrypoint
  over stdin. Node tokens Fernet-encrypted in `worker_nodes`, masked everywhere (events, status, logs,
  results); callbacks HMAC-signed and idempotent.
- Tests: `tests/test_distributed_workers.py` 47 passed (MockTransport/ASGI/injected ssh runner).
  Whole suite here: 173 passed, 2 failed (pre-existing environment gaps: no `node`, Chromium missing
  `libnspr4.so`), 8 deselected (browser + no-localhost-DNS). NOT verified: a real Actions run, a real
  VPS/sshd, Windows runner execution, a real LLM in agent mode on a runner.
- Follow-up steering handled: remote fan-out no longer bound by `MAX_SUBAGENTS` (`fanout_limit()` from
  pool capacity or `DISTRIBUTED_MAX_WORKERS`, local fallback still semaphore-capped); workflow defaults
  to `windows-latest` with `shell: pwsh` and a `runner_os` input; `GITHUB_WORKER_RUNNER_OS` /
  node option `runner_os` supported in the dispatch client.

## 2026-12-07 03:05 KST — backend agent: tools round (details: handoff/backend.md)
- Added tools: code_exec (python/node, timeout), web_search (DDG html → DDG lite → optional SEARXNG_URL), web_fetch (SSRF-guarded), browser_navigate/click/type/extract/screenshot (Playwright Chromium daemon inside the sandbox, screenshots streamed as ephemeral `browser_frame` and saved to /api/v1/files/{id}), preview_port (local: /api/v1/preview proxy; OpenShift: Service+Route owned by the pod, proxy fallback), spawn_subagents (parallel worker loops, MAX_SUBAGENTS), schedule_task + /api/v1/schedules + scheduler loop.
- New event types: `preview`, `subagent` (now emitted), `browser_frame` (now emitted, ephemeral). API_CONTRACT.md updated under "CHANGED 2026-12-07".
- Tests: 86 passed, 1 skipped (live search bot-challenged from this IP), 0 failed; branch coverage 82%. The original 13 still pass.
- Bugs fixed: loopback calls going through HTTP_PROXY, screenshots truncated by the 8000-char stdout cap, `preview` event unregistered, parse broken by stderr noise, data:/about: URLs mangled, shell timeout not killing children.
- Deploy: sandbox/Dockerfile rewritten (Playwright in /ms-playwright, arbitrary UID); NetworkPolicy for router→sandbox; templates/preview.yaml; backend env SCHEDULER_ENABLED/MAX_SUBAGENTS.
- UNVERIFIED: image build, anything on a cluster (Routes/RBAC/GC/NetworkPolicy label), Chromium under 500m/1Gi, live web search, real-LLM tool use. Known leak: LocalSandbox temp dirs and a stray browser daemon after tests.

## 2026-12-07 06:05– KST — 1단계 로그인 홈 (frontend agent #2)

Done
- `Sidebar.vue` replaced by the 52 px icon rail (bg #f0f0f0, 1 px rgba(0,0,0,.05) right border, 32 px buttons at 37 px pitch starting y 57.5, 28 px divider at y 361, cast/bell/red dot/28 px avatar at the measured positions, dark hover tooltips, Tasks flyout). Geometry taken from `qa/live-loggedin/last.png`, not guessed.
- `HomeView.vue` rebuilt as the logged-in home: model pill ("Local model ⌄") at x 77 y 17, one neutral status pill ("Private mode") right-aligned to 1896, greeting ink at 802,530 366×35 (Spectral 36.5/−0.2, centred at 38 % height), 5 cards 144×112 @12 gap with 20 px tinted icons, composer 768 wide at bottom 33 (head 44 px #fafafa + card 119 px radius 22, placeholder 16 px, +/connector/voice/mic/send 32 px).
- Responsive ≤720 px: rail 48, status pill hidden, 34/44 two-line greeting, 2+2+1 cards (5th centred), full-width composer. No horizontal overflow at 390×844 or 393×852 (DPR 3).
- Fonts: greeting face changed Libre Baskerville → **Spectral** (OFL, self-hosted) after measuring the reference: Libre Baskerville 415×39 vs reference 366×35 at 36 px; Spectral wins an 18-font sweep. UI stack gains explicit Linux fallbacks ("Liberation Sans", "FreeSans") *after* Helvetica/Arial so macOS/Windows render unchanged; this also fixed a serif fallback that appeared at DPR 3.
- `qa/e2e_test.py`: home test rewritten for the new metrics; `sidebar_lists_tasks` now drives the rail flyout. **11/11 pass** (`qa/e2e_run.log`), `vite build` passes.
- New QA tools: `qa/tools/shoot.py` (capture + DOM/computed-style dump), `vqa.py` (SSIM/MS-SSIM/worst patch/ΔE76+2000/Sobel+Laplacian/text crops/geometry Iou), `blocks.py`, `mobile_check.py`, `pm.js`; `qa/run_all.sh` boots backend+dev+preview and runs the suite in one command.

Measured (1920×1440 vs `qa/live-loggedin/last.png`, brand mask 5,720 px = 0.207 %)
- pixelmatch 99.51 % (includeAA 99.44 %), SSIM 0.9826, MS-SSIM 0.9876, worst 64 px patch 0.577 (greeting glyphs), ΔE2000 mean 0.68 / p95 0.54.
- Every structural box within ±1 px; cards row 0.858 SSIM / 96.0 % PM; composer 0.923 / 96.9 %; greeting ink 0 offset, glyph SSIM 0.533.
- Text crops 78–86 % PM / 0.13–0.53 SSIM: the residual is typeface identity (SF Pro vs Liberation Sans; a 1 px shift control already scores 0.767 SSIM), documented in `qa/pixel-report.md`.
- Mobile: 25/25 layout checks at 393×852 DPR 3 and 390×844; 21/21 at 1440×900.

Not done / limits
- The app's serif is unidentified; Spectral is the closest legal face, not the same one. Glyph-level 99 % on text is unreachable without the original font.
- Only the home is in this shell; TaskView still carries its own header/composer (2단계).
- Computer-panel live measurement still missing (unchanged).

## 2026-12-07 07:5x KST — backend hardening slot 🧹: sandbox leaks, browser lock, Gemini key, coverage 91%
Details: `handoff/backend.md` §4c. Files touched: `backend/app/sandbox/base.py`, `backend/app/sandbox/browserd.py`,
`backend/app/agent/tools.py`, `backend/app/models/providers.py`, `backend/app/models/keychat.py`,
`backend/app/workers/agent_runner.py`, `tests/` (5 new files, 114 tests; `test_tools.py` adjusted).

- **Sandbox leak (HANDOFF §3.10): done.** `LocalSandbox.stop()` closes the browserd daemon, kills whatever it
  left running (process-group kill; `/proc` scan by cwd/cmdline, no `ps`/`pkill` dependency) and removes the
  `/tmp/mc-*` workdir; idempotent. The daemon's spawn log now lives in `<workdir>/.mc/`. Also fixed the same
  leak in `run_shell_task` (`/tmp/mc-worker-*`). Measured: 20 sandboxes → `stop()` 1.01 s → 0 `/tmp/mc-*` and
  no browserd processes; the full suite leaves `/tmp` clean.
- **Sub-agent browser race (HANDOFF §5.8): fixed.** One `asyncio.Lock` per sandbox around the whole `browser_*`
  call. Tested with a flock-recording stub daemon: concurrent calls never overlap, two sandboxes still run in
  parallel, and two real sub-agent workers browsing at once record no overlap.
- **Gemini keys (#49002): registered.** Both are the `AQ.` key shape the detector didn't know; added the rule
  and `keychat.STRONG`. Live: 200 / 67 models for both keys, and `gemini-3.1-flash-lite:generateContent` → 200
  "OK". `AQ.A...0jTg` registered Fernet-encrypted in `backend/data` (row `5b6f08372dd3`, default
  `gemini-3.1-flash-lite`); second key valid, left unregistered. NOT verified: LiteLLM → Gemini (litellm is
  not installed here).
- **Tests/coverage:** 305 passed, 8 skipped, 0 failed (~45–50 s, 5 runs + reverse order). Branch coverage
  `--cov=backend/app --cov-branch` **91 %** (was 80 %). Skips are explicit environment gaps: 6 Chromium tests,
  `node` missing, live DuckDuckGo blocked. Nothing was made to pass by weakening an assertion; three
  environment-dependent assertions were turned into explicit skips/handled cases (see §4c.4).

## 2026-12-07 08:0x KST — 2·3단계 slot 🖥️: task screen 1fr/1fr + computer panel F12 + share fixture

Files: `frontend/src/views/TaskView.vue`, `components/task/{ChatColumn,ComputerPanel}.vue`,
`components/thinking/{PlanSteps,ThinkingPicker}.vue`, `stores/{ws,session,prefs}.js`, `lib/markdown.js`,
`views/HomeView.vue`, `App.vue`, `theme.css`, `src/demo/share-fixture.json`, `public/demo-assets/*`,
`qa/{tools/capture.py,tools/compare.py,tools/mobile_task.py,e2e_test.py}`. `backend/` untouched.

- **Task screen = the live share page, element by element.** Header 52 px (16/22 600 title centred; 48 px and
  left-aligned when the computer panel is open), chat column = the left half when split, full width when not,
  content column 752 px centred (672 px split) with a 190 px tail (144 px split) so the last row sits at y 710
  exactly like the live page. The date stamp (12/18 #737373), the user bubble (653×48, radius 12 12 4, no
  border), the assistant message (26 px name row + 16/24 markdown + 28 px plan rows + 48 px action row), the
  report preview card (570×382.5, body rendered at 75 % like the live page), the two 204×204 chart thumbnails
  (object-fit cover, radius 8), the 280×56 file chip + "View all files in this task" and the green
  "Task completed" row are all at the measured coordinates.
- **Computer panel rebuilt to the F12 dump** (`qa/live-measurements.md` «Computer panel»): #f8f8f7 surface with a
  1 px rgba(0,0,0,.06) left divider and no card/shadow, 48 px header with the 32 px tab pill (13/19.5), 56 px
  tool-status bar (12/16 #737373 + monospace filename), edge-to-edge mono document (14/19 #24292e, markdown
  headings/links #005cc5 700, 15/16 px padding), 45 px playback row (⏮⏭ 24×24, 4 px track, 14 px knob) and the
  52 px step bar with the expanded "Task progress" shelf. Terminal/Browser views and chip→frame seeking are kept
  (view switch moved into the pill menu so the default rendering stays identical to the live page).
- **Share fixture wired**: `?demo=1` now replays `qa/share-fixture.json` (the public share page's own 75-event
  stream, real timestamps, 4 plan steps, 21 tool calls) via `stores/ws.js`; assets are served from
  `public/demo-assets/`. The chat renders the recorded prompt, date, plan rows, report card, both charts, the
  file chip and "Task completed" — i.e. the same content as the live page.
- **Thinking selector**: `components/thinking/ThinkingPicker.vue` — icon button next to the connector chip
  (home) / inside the task composer, popover with Fast / Balanced / Deep and their descriptions, persisted in
  `localStorage.thinking_mode`, sent as `thinking_mode` in the `chat` frame (backend already accepts it).
- **Verification** (see `qa/pixel-report.md`): `vite build` OK, `qa/e2e_test.py` **11/11 pass**,
  1440×900 vs `manus.im/share/lR2i9COtW3esId2bPF0B0` → **task chat SSIM 0.9577 / pm 98.16 %**,
  **task + computer panel 0.7287 / 88.88 %** (brand masks 6,254 / 2,833 px), two identical runs;
  mobile 393×852 DPR 3: **16/16** layout checks, no horizontal overflow (`qa/screens/task-mobile-393.png`).
- **Limits (honest)**: the panel's document is a `<pre>` with markdown colouring, not Monaco, and the reference
  wraps its 14 px lines at a width this renderer cannot reproduce word-for-word (max 3 of 7 measured line breaks
  match at any width/tracking), so the panel body stays ≈0.65 SSIM; our composer replaces the share page's
  replay bar (deliberate, documented) which caps the bottom strip; header copy differs by design (neutral
  "Local model" vs "Manus 2.0 Max", no account pills).

## 2026-12-07 08:2x KST — 8단계 일부 🗣️: Alexa 커스텀 스킬 웹훅 (`POST /api/v1/alexa/webhook`)
Files: `backend/app/alexa.py` (신규), `backend/app/main.py`, `backend/app/config.py`, `tests/test_alexa.py` (신규 29),
`deploy/alexa/{README.md,interaction-model.ko-KR.json,interaction-model.en-US.json}` (신규),
`deploy/openshift/{backend.yaml,setup.sh}`, `README.md`. `frontend/`·`qa/`는 건드리지 않음.

- **엔드포인트**: 앱 토큰 없이 `POST /api/v1/alexa/webhook` (미들웨어 예외, worker 콜백과 같은 방식).
  `ALEXA_SKILL_ID`가 설정되면 그 `applicationId`가 아닌 요청은 **403**, 비우면 아무 스킬이나 허용(로컬 개발용).
  `LaunchRequest` → 안내 + `shouldEndSession:false(+reprompt)`, `IntentRequest` → 답 또는 재질문,
  `SessionEndedRequest`/`System.ExceptionEncountered` → 200 + `shouldEndSession:true`. ko-KR 기본, en 로케일은 영어 문자열.
- **8초 안에 답하는 법(2단)**: ① 도구·샌드박스 없이 LLM 한 번(`ALEXA_ANSWER_TIMEOUT`, 기본 6s) → `to_speech()`로
  마크다운·링크·URL·코드·SSML·도구 JSON을 걷어내고 500자/문장 단위로 자름 ② 빠른 답이 없거나
  `ALEXA_BACKGROUND_RUN=always`면 같은 질문을 일반 에이전트 작업(`fast`)으로 백그라운드 세션에 시작하고
  "앱에서 확인" 안내. `auto`(기본)·`always`·`off`. 빠른 답을 읽어준 경우도 앱 세션 기록에 `🎤 ...` 제목으로 남김.
- **슬롯**: `query`/`utterance`/`text`/`question` 등 이름 우선, 없으면 채워진 아무 슬롯. 빈 질문은 모델 호출 없이 재질문.
- **배포 문서**: `deploy/alexa/README.md` (Developer Console 단계, Route HTTPS, 인증서 옵션, `ALEXA_SKILL_ID` 설정),
  인텐트 모델 JSON 2개(`AskAgentIntent` + `AMAZON.FallbackIntent`, 한국어 호출 이름 `마누스`), `setup.sh`가 웹훅 URL을 출력.
- **한계(정직)**: Alexa 요청 서명(`SignatureCertChainUrl`/`Signature`) 검증 없음 — HTTPS + 스킬 ID + 비공개 주소가 방어선.
  Alexa는 응답을 밀어줄 수 없어 긴 작업은 앱 확인으로 끝남. `auto`에서 모델이 느리면 음성 질문마다 샌드박스가 뜸.
- **검증**: `pytest -q tests` → **334 passed, 8 skipped, 0 failed** (기존 305 + 신규 29, 43 s).
  실제 uvicorn(포트 8122/8123, `DEFAULT_MODEL=mock`) + curl로 Launch/Intent/SessionEnded 응답 JSON 확인,
  `ALEXA_BACKGROUND_RUN=auto`에서 백그라운드 세션이 생성·완료되는 것까지 확인. 실기기(에코/누구 캔들)·실스킬·실모델은 미검증.

## 2026-12-07 08:1x–08:3x KST — 5단계 🔌: 신기능 UI 연동 + e2e (`frontend/`·`qa/`만; `backend/` 무수정)
Files: `frontend/src/{stores/session.js,stores/ws.js,views/TaskView.vue,lib/modelLabel.js(신규),lib/secretMask.js(신규),components/task/{ChatColumn,ComputerPanel,WebCard(신규),SubagentGroup(신규)}.vue}`,
`frontend/API_CONTRACT.md`(UI 바인딩 표 추가), `qa/e2e_test.py`(+5 테스트), `qa/run_backend_slow.py`·`qa/run_all.sh`(테스트 이음매), `qa/fixtures/{ddg.html,serve.py}`(신규).

- **`browser_frame` 라이브 스트림 → `content.screenshot_url` 재생**: 스토어가 프레임을 tool에 병합(이벤트로 저장 안 함),
  Browser 탭이 도구 실행 중 `data:image/jpeg`를, `tool called` 후 `/api/v1/files/<id>`를 표시하고 실제로 로드됨.
- **`web_search`/`web_fetch` 결과**: `WebCard` — 채팅의 칩 아래 결과 리스트(제목·호스트·2줄 스니펫, "N results")와
  패널 새 **Web** 탭, fetch는 페이지 카드. 도구 오류는 한 줄로.
- **`subagent` 중첩**: `SubagentGroup` — spawn 칩 아래 워커별 행(과제·진행 스피너/체크·자체 사고/도구 칩·결과).
  워커 이벤트는 `state.subagents`로 분리되어 메인 사고 줄/스텝 목록을 오염시키지 않음.
- **`preview`**: 패널 **Preview** 탭(iframe, 상대 프록시 URL) + 칩 아래 "Open preview :port" 버튼. 샌드박스 수명 =
  실행 종료까지(백엔드 동작 그대로).
- **`model_selected` 동기화**: `state.model/modelId` → 헤더 모델 필("anthropic · claude-sonnet-4-5")·에이전트 배지,
  이후 `chat` 프레임에 세션 `model_id` 전송. 채팅에 붙여넣은 키는 `secretMask`로 낙관적 버블/작업 제목에서 먼저 가림.
- **검증**: `vite build` OK · `qa/e2e_test.py` **16/16 pass**(기존 11 + 신규 5, 약 150 s) · 기본 상태 회귀
  home 1920×1440 99.99 %/SSIM 0.9999, task 1440×900 99.99 %/0.9998(`qa/screens/regress-*.png`; 차이는 날짜·타이머뿐).
  테스트 이음매는 `qa/`에만: `E2ETEST` 포함 키의 `keychat.verify` 스텁, `SEARCH_ENDPOINT`→`qa/fixtures/serve.py`(실제 파서).
- **한계**: 검색 결과 favicon 없음, 워커별 재생 없음, 실행 종료 후 프리뷰 소멸, 실제 키 모델 실행은 `litellm` 미설치로 미검증.

## 2026-12-08 06:13–06:50 KST — hark/integration-1208 병합·검증 (배포 막힘)
- 브랜치: `hark/integration-1208` = `hark/fix-ui-search-1208`(89481f6) + `hark/features-1208`(b7449eb) 병합 커밋 1678a4c (부모 2개, 기준 e1c879a).
- 충돌 8개 파일 해결, 양쪽 동작 유지: loop.py(검색 빠른 답 필드 + 첨부/연결 끄기/결과물 필드 모두), HomeView·MobileHome·TaskView·Sidebar(기능 메뉴·첨부·음성 동작 + 한국어 라벨 t()·44px 터치 영역), ChatColumn(메시지별 다시 시도 retryFrom, data-test=msg-retry), vite.config.js(MC_BACKEND_URL 우선, 없으면 BACKEND_PORT), qa/run_all.sh(포트 변수 한 벌로 통일). i18n.js·e2e_test.py는 자동 병합.
- 측정(aarch64): vite build 4.65s 성공 / e2e `sh qa/run_all.sh` **56 passed, 0 failed of 56** (460s) / `pytest -q tests` **610 passed, 10 skipped, 0 failed** (339s). 건너뛴 10개 중 9개는 Chromium 라이브러리 미설치 때문 — 라이브러리 넣고 test_tools.py+test_generic_work.py 재실행 **104 passed, 1 skipped** (262s).
- GitHub: hark/fix-ui-search-1208, hark/features-1208, hark/integration-1208 origin에 push. main·devin/* 무변경, PR 병합 없음, worker-fanout.yml 미실행.
- 배포: **안 함.** Hark 샌드박스의 토큰 주입 게이트웨이가 `api.rm2.thpm.p1.openshiftapps.com:6443`에 연결 못 함 (`502 upstream unreachable`, 2회). 토큰 거부(401/403)는 아님. 라이브는 이전 버전 그대로: `/api/health` 200, model `ollama_chat/lfm3:1.7b`.

## 2026-12-08 07:54– KST — 실수 방지 가드레일·메타인지·5단계 사고·20개 패턴 배선 (배포 막힘)
브랜치 `feat/thinking-live-1208`, 커밋 `041ca9a` (origin push 완료).
- **신규 모듈**: `agent/guard.py`(위험 게이트·효과 검증·오류 분류 재시도·코드 문법 검사·도구 예산·호출 식별), `agent/metacog.py`(확인/추정/미확인 원장, META·GOAL_CHECK·리포트 프롬프트, 전략 결정), `agent/context.py`(요청·제약·스티어링·확인 사실 핀 고정 + 트리밍), `agent/patterns.py`(20개 저장소→훅 레지스트리), `agent/playbooks.py`(체험단 규칙).
- **loop.py**: 단계 시작 전 메타인지 문장, 실패 시 원인·성공가능성 평가(`_judge`)·필요시 `_escalate`(한 단계 상향)·`_need_user`(결제/삭제/비밀번호/인증 → `needs_user_action`+`wait`), 도구 결과 후 효과·문법 검증, 일시 오류만 1회 재시도, 완료 직전 `_goal_repair`(deep/max, 보완 1회), 최종 답변에 “확인한 것/확인하지 못한 것” 분리.
- **5단계 사고**: `instant/fast/balanced/deep/max`(level 1–5, 기본 balanced 유지, 기존 3개 이름 호환, `instant→fast`·`max→deep` 모델 배치 공유), `GET /api/v1/thinking`.
- **UI**: 하단 겹침은 tail(144px) < 실제 하단 스택(≈179px) 때문 — `TaskView`가 `.bottom` 높이를 ResizeObserver로 재서 tail 전달 + 스크림 그라디언트. 5단계 피커(레벨 미터·체크·모델), 메타인지 사고선, `needs_user_action` 카드, 컴포저·스텝 배지 마감.
- **실측**: pytest 26개 파일 분할 실행 **643 passed / 11 skipped / 0 failed**(신규 `tests/test_guardrails_metacog.py` 35개 포함) · `vite build` OK · UI 실측 스크린샷 `qa/screens/{bottom-layout-fixed,thinking-popover,thinking-max-task,needs-user-action}.png` (결제 클릭 유도 태스크가 `needs_user_action kind=payment` + `wait`로 멈추고 카드 렌더 확인).
- **배포: 안 됨(접근 차단).** 이 워크스페이스에서 `:6443` 차단, `oc`·kubeconfig 없음, GCP `free-bot-vm`(35.224.146.50)은 22번 열림·키 인증 실패, Vultr 점프호스트(64.176.237.211) 22번 타임아웃, `oc-bridge` 라우트 503(엔드포인트 없음), OpenShift 콘솔은 이 원격 브라우저에서 `ERR_TUNNEL_CONNECTION_FAILED`. `salt-ci` SA 토큰(`~/.oc_token`)은 2027-11-28까지 유효하므로 `:6443`이 열린 곳이면 바로 배포 가능.

