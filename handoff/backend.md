# Backend handoff: manus-clone (as of 2026-12-07 03:05 KST)

Scope owned by the backend agent: `backend/`, `sandbox/`, `deploy/`. The frontend agent owns `frontend/` (except `frontend/API_CONTRACT.md`, which both edit: backend edits are marked "CHANGED 2026-12-07").
Nothing has been built into images, deployed, or run against a cluster or a real LLM. Every claim below comes from local pytest runs on one Linux box (Python 3.12, Node 22, Playwright Chromium 1255).

## 1. Current state

### Tools the agent can call (`backend/app/agent/tools.py`)
| function | event `name` | runs where | status |
|---|---|---|---|
| shell_exec, file_read, file_write | shell / file | sandbox | pre-existing |
| code_exec {language python\|node, code, timeout≤120} | code | sandbox (`timeout -k 2 N python3/node file`) | new, tested |
| web_search {query, max_results≤20} | search | backend process (DDG html, then DDG lite, then optional `SEARXNG_URL`) | new; parsing tested on fixtures. **Live search never worked from this build host** (both DDG endpoints returned a bot challenge, HTTP 202; Mojeek returned 403) |
| web_fetch {url, max_chars≤50000} | fetch | backend process, SSRF guard (non-global IPs refused, checked on every redirect hop) | new, tested; live fetch of example.com worked |
| browser_navigate/click/type/extract/screenshot | browser | sandbox: `.mc/browserd.py` daemon (Playwright headless Chromium on 127.0.0.1:port), uploaded by the backend on first use | new, tested with real Chromium **in local mode only** |
| preview_port {port 1024–65535} | preview | local: backend reverse proxy `/api/v1/preview/{sid}/{port}/`; k8s: Service + Route owned by the pod, proxy to pod IP as fallback | new; local proxy tested for real; k8s path tested with fake API objects only |
| spawn_subagents {tasks[≤10]} | subagent | loop.py: N worker loops, `MAX_SUBAGENTS` concurrent, same sandbox, merged result | new, tested (mock LLM) |
| schedule_task {prompt, delay_seconds, interval_seconds 0 or ≥60} | schedule | `schedules` SQLite table + 15 s scheduler loop in the backend | new, tested (tick + REST) |
| message_notify / message_ask_user / step_complete | message / plan | loop | pre-existing |

Sub-agents cannot use spawn_subagents, message_ask_user or schedule_task (enforced in code and tested).

### Tests (`tests/`, mock LLM, local sandbox)
- **Final run 2026-12-07 ~03:03 KST: 86 passed, 1 skipped, 0 failed (87 collected).** The skip is `test_web_search_live_or_documented_block`: live DDG bot-challenged from this IP.
- The 13 original tests are in `tests/test_backend.py`. All still pass.
- 74 new tests are in `tests/test_tools.py`. They cover: timeouts (code_exec, process-group kill in shell), bad input (language, ports, schedule validation, empty query, bad schemes), network down (MockTransport ConnectError), sandbox crash (start raises; shell raises mid-run; browser daemon killed with -9 and auto-restarted), oversized output (2 MB stdout capped at 8000; 3 MB via WS), path traversal (`..`, absolute, symlink), command injection (code_exec, browser args, and the K8s write/read command strings executed in a real bash), SSRF (127/8, ::1, 169.254.169.254, 10/8, 0.0.0.0, redirect to an internal host), and full WebSocket runs: all tools, sub-agents with a concurrency cap, turn limit, replay excluding ephemeral frames.
- Coverage (`--cov=backend/app --cov-branch`): **82% total** (line-only: 84%). tools.py 97%, web.py 95%, base.py 88%, loop.py 87%, browserd.py 69% (in-process test only; subprocess runs are not measured), main.py 74%, providers.py 44%, crypto.py 35%.
- Flakiness seen: one browser failure under `--cov` while the frontend agent's Vite/e2e jobs were loading the CPU. Root cause: coverage/warning noise after the JSON line. Fixed with a `__MC_RESULT__` marker line. After the fix, 4 full runs with no failures (some runs only hit my own 28 s shell cap under load and did not fail).

### Real bugs found by the tests and fixed
1. The browser client (urllib) honoured `HTTP(S)_PROXY` for 127.0.0.1 and got a 403 from the proxy. It now uses `ProxyHandler({})`. The preview proxy uses `httpx trust_env=False`.
2. Screenshots were sent over stdout, which is capped at 8000 chars, so the JSON got cut off. The daemon now writes `.mc/shots/<n%20>.jpg` and the backend reads it with the new `read_b64()` (uncapped exec on K8s).
3. `preview` wasn't in `EVENT_TYPES`, so `emit()` asserted inside a real run. It is registered now, and a test checks that every emitted event name is registered.
4. A JSON parse of the last output line broke on trailing stderr noise. Fixed with the marker line.
5. `navigate` prefixed `https://` onto `data:`/`about:` URLs. It now prefixes only when there is no scheme.
6. A shell timeout killed only `sh`, so children survived. It now uses `start_new_session` + `killpg`.

### Unverified (be explicit with anyone relying on this)
- sandbox/Dockerfile has **never been built**. Not checked: Playwright `--with-deps` on ubuntu:24.04, Chromium starting as arbitrary UID with `HOME=/home/agent`, `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright` permissions.
- K8sSandbox `expose()` / `read_b64()` / Route creation against a real OpenShift API, and whether Developer Sandbox lets the SA create Routes (rbac.yaml already grants services + routes). Also not checked: whether ownerReferences GC works there, and whether the router NetworkPolicy label `policy-group.network.openshift.io/ingress` matches that cluster.
- Chromium inside a 500m CPU / 1Gi pod: it may be slow or OOM. Not measured.
- Live web_search from any IP (blocked here). Without `SEARXNG_URL` it raises `SearchBlocked` with the reasons, and the model sees the error.
- Real LLMs driving 17 tools: the tool list in the prompt grew from 6 to 17 entries, and the 1.7B default model may cope badly. Untested.
- Scheduler with a real restart (next_run persistence works in SQLite; runs missed while the pod was down fire once on the next tick).
- Preview proxy: no WebSocket upgrade; apps using absolute `/` asset paths break under the prefix.

## 2. File map
| path | purpose |
|---|---|
| backend/app/main.py | FastAPI app: WS `/api/v1/ws/chat`, sessions/events REST, model keys, **new:** `/api/v1/files/{id}`, `/api/v1/preview/{sid}/{port}/{path}` proxy, `/api/v1/schedules` CRUD, scheduler startup hook |
| backend/app/agent/loop.py | Plan-act Runner. `_act()` is the generic worker loop (main step or sub-agent), `_subagents()` fans out and merges, `ToolCtx` gives tools sid + emit |
| backend/app/agent/tools.py | Tool registry (`TOOLS`, `TOOLKIT`, `SUBAGENT_TOOLS`), `run_tool()`, code_exec, browser bridge, preview, schedule, `observation()` (what the model sees; no blobs) |
| backend/app/agent/web.py | web_search (DDG html/lite/SearXNG, challenge detection), web_fetch (SSRF guard, HTML→text). `_transport`/`_resolve` are test seams |
| backend/app/sandbox/base.py | LocalSandbox (temp dir, no isolation), K8sSandbox (pod per task, pods/exec), `PREVIEWS` registry, `expose()`, `read_b64()`, pod/Service/Route manifests |
| backend/app/sandbox/browserd.py | Runs **inside the sandbox**. `call` (client, auto-starts the daemon) and `serve` (Playwright daemon). Uploaded by the backend to `.mc/browserd.py`, also COPYed into the sandbox image at /opt/mc |
| backend/app/scheduler.py | add/list/delete schedules, `tick()`, `loop()`; `SCHEDULER_ENABLED` |
| backend/app/events.py | Event registry (+`preview`), seq/event_id, ephemeral `browser_frame` |
| backend/app/llm.py | LiteLLM wrapper + MockLLM. **New:** `MOCK_SCRIPT: [[tool,args],...]` in the user message drives scripted tool runs; "You are worker" handles sub-agent tasks |
| backend/app/db.py, config.py, crypto.py, models/providers.py | unchanged this session |
| backend/requirements.txt / requirements-dev.txt | runtime deps (unchanged) / pytest, pytest-cov, playwright for tests |
| sandbox/Dockerfile | rewritten: Playwright Chromium in /ms-playwright, group-0 perms, USER 1001, no snap chromium |
| sandbox/supervisord.conf | Xvfb + x11vnc + noVNC (unchanged) |
| deploy/openshift/*.yaml | kustomize set. backend.yaml gains SCHEDULER_ENABLED, MAX_SUBAGENTS=2, commented SEARXNG_URL. networkpolicy.yaml gains `sandbox-ingress-from-router` |
| deploy/openshift/templates/preview.yaml | reference only (not in kustomization): what preview_port creates |
| tests/conftest.py | env for tests (mock model, local sandbox, scheduler off, 3 s browser timeout) |
| tests/test_backend.py / tests/test_tools.py | original 13 / new 74 |

## 3. Commands
Local dev and tests (from the repo root):
```bash
pip install -r backend/requirements.txt -r backend/requirements-dev.txt
python -m playwright install chromium          # real-browser tests; skipped automatically if playwright is missing
python -m pytest -q tests                      # expect 86 passed, 1 skipped (skip = live search blocked)
python -m pytest -q tests --cov=backend/app --cov-branch --cov-report=term-missing
cd backend && DATA_DIR=./data SANDBOX_MODE=local DEFAULT_MODEL=mock SCHEDULER_ENABLED=0 uvicorn app.main:app --port 8000
```
If the machine has HTTP(S)_PROXY set, loopback traffic is already exempted in code.

OpenShift Developer Sandbox (not yet executed by anyone):
1. Push the repo to GitHub. `.github/workflows/images.yml` builds `ghcr.io/<owner>/manus-clone-backend` and `-sandbox`. Make both packages Public (or add a pull secret).
2. Console → "Copy login command" → `oc login --token=... --server=...`.
3. `OWNER=<github-user-lowercase> ./deploy/openshift/setup.sh` (creates the manus-secrets Secret, applies kustomize, pulls the Ollama model, waits for rollouts).
4. Check: `curl https://$(oc get route backend -o jsonpath='{.spec.host}')/api/health`; token: `oc get secret manus-secrets -o jsonpath='{.data.APP_TOKEN}' | base64 -d`.
5. Smoke-test the new tools: `oc auth can-i create routes.route.openshift.io --as=system:serviceaccount:$(oc project -q):manus-backend`; run a task that calls preview_port and check `oc get svc,route -l app=manus-preview`, and that they disappear when the pod is deleted.

## 4. Event types emitted (full list in frontend/API_CONTRACT.md)
status_update, message, model_selected, sandbox, thinking (+subagent_id), intent, title, plan, step, tool (+subagent_id, new names code/search/fetch/browser/preview/subagent/schedule), wait, done, error, **browser_frame** (ephemeral: never persisted; replay uses `tool.content.screenshot_url`), **preview**, **subagent**. Still reserved and not emitted: terminal_update, file_update, artifact.

## 5. Next 10 tasks (priority order)
1. **Build the sandbox image and smoke-test it as an arbitrary UID.** Accept when `docker/podman run --user 1000770000:0 <img> python3 /opt/mc/browserd.py call '{"action":"navigate","url":"https://example.com"}'` prints `__MC_RESULT__{...title "Example Domain"...}` and a screenshot file appears under `.mc/shots`.
2. **Deploy to Developer Sandbox and run one task per new tool.** Accept when a preview_port Route serves the app over HTTPS, the Service and Route are gone after the pod is deleted, a browser_frame reaches the UI, and the backend logs show no RBAC 403.
3. **Measure Chromium under the 500m/1Gi limits.** Accept when navigate + screenshot p95 < 10 s and there is no OOMKill over 20 calls; otherwise raise the limits and record the quota impact (≈2 concurrent pods assumed under a 3-CPU cap, which is also unverified).
4. **Fix web search reachability.** Deploy SearXNG (or another keyless source) in the namespace and set `SEARXNG_URL`. Accept when web_search returns ≥3 results from the cluster's egress IP and `test_web_search_live_or_documented_block` passes there instead of skipping.
5. **Real-LLM tool-use evaluation.** Run 10 scripted prompts with lfm3:1.7b and one API model. Accept when the tool-call JSON parse rate is ≥90% for the API model, results are recorded, and the tool list is trimmed per model if the small model fails (e.g. expose only a core tool set).
6. **Clean up the local sandbox.** LocalSandbox never deletes its temp dir (1015 `/tmp/mc-*` dirs accumulated during these test runs), and one browserd daemon was left running after the suite. Accept when stop() removes the workdir and kills the daemon, and a test asserts both.
7. **WebSocket support in the preview proxy plus a path-prefix fix** (inject `<base href>` or use a subdomain-style route). Accept when a Vite dev server with HMR works through the proxy URL.
8. **Concurrency safety for sub-agents.** Workers share one sandbox and one browser page, so concurrent browser_* calls race. Accept when browser calls are serialized per sandbox (asyncio.Lock) or each worker gets its own page, with a test of two workers browsing at once.
9. **Scheduler hardening.** Add a per-schedule model_id, a cap on concurrent scheduled runs (`SANDBOX_MAX_PODS` is still not enforced), and a guard against a single-replica double-fire. Accept with tests for the cap and for missed-run catch-up firing once.
10. **Raise coverage on untested paths:** providers.py verify (mock httpx), crypto.py, the main.py stop_session/leave_session/auth paths, and browserd subprocess coverage via `COVERAGE_PROCESS_START`. Accept at ≥90% branch coverage with the suite still green 5 runs in a row.

## 6. Known pitfalls
- **Arbitrary UID (OpenShift restricted-v2):** the container runs as a random UID in group 0. Anything written at runtime must be under a group-0-writable dir (`/home/agent`, `/tmp`). Never install browsers into `~/.cache` at build time as root; they are invisible to that UID (hence `PLAYWRIGHT_BROWSERS_PATH=/ms-playwright`). Chromium needs `--no-sandbox` (no setuid or user namespaces). No ports < 1024.
- **CPU and memory:** sandbox pods are 500m/1Gi and the backend is 400m/1Gi. Chromium + Xvfb + noVNC + a user dev server in one 1Gi pod is tight. Sub-agents add no pods but share that CPU (`MAX_SUBAGENTS=2` in backend.yaml). The 3-CPU namespace limit is from Ra's requirements and unverified.
- **Developer Sandbox:** pods are deleted after 12 h; one project; no Ingress (Routes only); RBAC for Role/RoleBinding creation is unverified (setup fails at rbac.yaml if not allowed).
- **Network policies:** sandbox ingress is allowed only from the backend, plus (new) the router namespace on ports ≥1024. Egress is unrestricted, so sandbox code can reach the internet and, unless further policies are added, in-cluster services that have no ingress policy.
- **SSRF:** web_fetch runs in the backend pod (which holds the SA token and reaches Ollama); keep the IP guard. The browser runs in the sandbox and has no such guard by design.
- **HTTP proxies:** environments that set HTTP(S)_PROXY break loopback calls unless the proxy is bypassed (both bypasses are already in code).
- **Output caps:** shell output keeps the last 8000 chars and file_read the first 20000; observations to the model are capped at 4000. Binary data must go through `read_b64()`, never stdout.
- **SQLite single replica:** the scheduler and preview registry (`PREVIEWS`, in-memory) assume one backend replica. Preview proxy mappings are lost on a backend restart.
- **Tests and CPU contention:** the full suite takes about 17–25 s idle and over 70 s when the frontend agent's e2e jobs run. Don't put tight wall-clock timeouts around it.

## 4b. 2026-12-07 07:0x KST — chat API keys + thinking modes + agent-quality pass (backend slot 🔑)

**Chat API keys (`backend/app/models/keychat.py`, wired in `main._chat_message`)**
- A key pasted into a `chat` frame is found by scanning tokens (provider prefixes first; bare 32+-char
  shapes only when the message asks for a key; SHA-256/512 digests and UUID-like tokens excluded),
  provider-guessed (prefix `providers.detect` then, only for weak prefixes, the built-in model — prefix +
  length only, never the key), verified with the same `providers.verify()` as `POST /api/models`
  (which now raises `BadKey(reason=admin|rejected|unreachable|unknown, provider=...)`), and stored
  Fernet-encrypted through `keychat.store_key` (re-pasting the same key updates its row).
- The plaintext key never reaches an event, the event log/replay, or a model prompt: the echoed user
  message is masked `sk-a...x9ZZ` (first 4 + ... + last 4). Verified by asserting the raw key is absent
  from the WS frames and from `GET /api/v1/sessions/{id}/events`.
- Success → `model_selected{model, model_id, provider}` + session `model_id` set; failure → the exact
  IMG_6997-style line ("I didn't save that key (...x9ZZ): This looks like an anthropic key, but the
  provider rejected it."). A key sent while a task runs is saved/reported without ending that task;
  if the message also asked for work ("register X and then …"), that work runs next on the new model.
- `POST /api/models` now shares `store_key`, so chat and REST cannot diverge.

**Thinking modes (`backend/app/agent/thinking.py`, `Runner(thinking_mode=...)`)**
- `chat` frame field `thinking_mode`: fast | balanced (default) | deep; unknown → balanced; env default
  `THINKING_MODE`. fast = no intent expansion, shortest plan (≤3 steps), no self-check; balanced = intent,
  plan, one self-check (1 retry); deep = intent, plan-review pass (steps may be revised), per-step
  reasoning pass, two self-checks, `thinking` events with `depth:"deep"`/`detail`, `plan` events carry
  `thinking_mode`.

**Agent quality (steering from the owner)**
- `exec_sys` now states plainly that the agent owns a Linux computer (bash, files, Python/Node, headless
  Chromium, port preview, sub-agents) and that only tool results are evidence ("never answer from memory").
- Tool routing (`tools.tools_for_task`): essentials + the group the step text points at, ≤9 tools instead
  of 17 (a 1.7B model's failure rate drops with a shorter tool list); routing is advisory — any real tool
  still runs, and an unknown tool still produces the error `tool` event plus a corrective message.
- `llm.py`: provider-agnostic normalisation (think/reasoning tags incl. zero-width spaces, BOM, markdown
  fences, "Here's the JSON" preambles), string-aware balanced-brace extraction, trailing-comma/comment/
  single-quote repair, `tool: x / args: {...}` fallback, `clean_messages()` (no empty messages, system
  first), one repair round-trip only when deterministic repair fails. No change for any provider beyond
  passing `drop_params=True`.
- Self-verify now sees the last three tool observations and the intent's `success_criteria`; a failed
  check sends the step back and re-arms the rounds. Garbled plan/intent replies degrade to "do the
  message directly" instead of failing the run; a garbled tool reply is retried up to 3 times.
- `memory_seed.py`: 3 secret-free project rows (own computer, evidence rules, keys are encrypted)
  seeded idempotently at startup. `ensure_seeded()` returns how many were added.

**Generic multi-domain work + assistant conduct (same session, later steering)**
- The loop prompt now carries the general-assistant conduct the owner asked for: short/casual instructions get their hidden intent expanded (`intent.implied_goal`), the work is done and verified on the agent's own computer, and `message_ask_user`/`wait` is reserved for what only the user can do or consent to (password, QR, SMS/email code, paying or authorizing money, accepting terms, sending something in their name); everything else is finished without asking. It also forbids echoing credentials or the instructions. No product-internal or secret text is in it.
- `tests/test_generic_work.py` runs one real session per cell of {fast, balanced, deep} x {built-in model, model switched to by a stored API key} where the scripted model does all six domains through the real runner/sandbox: code_exec (42), file_write + file_read, web_fetch, browser_navigate, spawn_subagents (2 workers, merged), schedule_task (real row, deleted afterwards). It asserts every `tool called` has no error, sub-agent lifecycle, the schedule row, step and session completion, the switched model string + decrypted key reaching the LLM, the key never appearing in events, and deep/balanced/fast self-check counts (0 / steps+workers / 2x). It also covers a one-line Korean instruction and the consent wording in the prompt.

**Tests here (this sandbox, not the 03:05 box)**: `tests/test_chat_keys.py` (23) + `tests/test_thinking_and_quality.py` (29) + `tests/test_generic_work.py` (11 + 1 skip) = 64 new.
Full suite `pytest -q tests -k "not browser"`: **187 passed, 3 failed, 8 deselected** (74 s; 190 collected in that selection). The 3 failures are
environmental on this machine and were failing before this change too: `node` is not installed
(`test_code_exec_python_and_node`, `test_ws_full_run_all_tools` → KeyError 'title' from the browser step),
`localhost` does not resolve (`test_web_fetch_ssrf_blocked[http://localhost/]`). The browser tests were
deselected because Playwright's Chromium cannot start here ("browser daemon did not start"); they hang
rather than fail, so they were excluded from the timing run; `test_real_browser_driver_is_not_available_in_this_sandbox` records that explicitly as a skip. For the record, the browser family run with `--timeout=25` gives 6 failed / 2 passed, all on "browser daemon did not start" or a driver that never answers — a Chromium-in-this-sandbox problem, present before these changes. Real web_fetch does work from here (example.com, HTTP 200). Coverage (pytest-cov 7.1.0, branch):
llm.py 91%, keychat.py 89%, thinking.py 100%, loop.py 87%, main.py 76%, memory_seed.py 94%, total ≈80%.
`frontend/API_CONTRACT.md` gained a backend section "CHANGED 2026-12-07 (backend: chat API keys + thinking depth)".

## 4c. 2026-12-07 07:5x KST — sandbox leaks, browser lock, Gemini key, coverage 91% (backend slot 🧹)

**1. `LocalSandbox.stop()` now tears everything down (HANDOFF §3.10 / §5.6)**
- `stop()` pops the preview mapping, sends the daemon its `close` action (20 s cap), then
  `kill_leftover_processes()` and `shutil.rmtree(workdir, ignore_errors=True)`. It is idempotent
  (`_stopped`), so `stop()` twice (a test that stops, then the fixture teardown) is a no-op.
- `kill_leftover_processes()` walks `/proc` for pids whose cwd is inside the workdir or whose command
  line names it. For a pid that leads its own process group (browserd starts its daemon with
  `start_new_session`, so Chromium lives in that group) it `killpg`s the group; otherwise it kills the
  pid. It waits up to 2 s for them to disappear. `ps`/`pkill` are not assumed to exist.
- browserd's spawn log moved from `/tmp/mc-browserd.log` to `<cwd>/.mc/browserd.log` (TMPDIR only as a
  fallback), i.e. next to the daemon's `.mc/shots`, so it is deleted with the workdir.
- Same leak in `workers/agent_runner.run_shell_task`: a scratch dir it created (`/tmp/mc-worker-*`) is now
  removed in `finally`; a caller-supplied `cwd` is left alone (streams/artifacts are not in the result anyway).
- Measured: 20 sandboxes each with a fake daemon → `stop()` over all 20 in **1.01 s**, `0` `/tmp/mc-*`
  entries afterwards, no `browserd.py` process left. Full suite leaves `/tmp` clean.

**2. Per-sandbox browser lock (HANDOFF §5.8 / backend.md §5.8)**
- `LocalSandbox.browser_lock()` returns one `asyncio.Lock` per sandbox, recreated per event loop so it can
  never be bound to a loop that has closed. `K8sSandbox` carries the same attribute (and the method tolerates
  instances built with `__new__`).
- `tools.browser()` wraps the whole call — `_ensure_browserd()` (the upload) *and* the daemon call — in
  `_browser_guard(sbx)`; a sandbox without the attribute keeps the old behaviour (`nullcontext`). So parallel
  sub-agent workers on one sandbox now run browser calls one at a time instead of interleaving clicks and
  screenshots on the single page.
- Tests (`tests/test_sandbox_lifecycle.py`): a stub daemon holds `flock` during each call and writes
  `OVERLAP` if two calls are ever inside at once — two concurrent calls on one sandbox record no overlap
  (≥0.75 s for 2×0.4 s); the same scenario with the guard disabled records OVERLAP (proof the check has
  teeth); two different sandboxes do overlap (one lock per sandbox, not global); and a runner-level test with
  two sub-agents both calling `browser_navigate` records two navigations from `1.1`/`1.2` with no overlap,
  then the daemon is still closed by `stop()`.

**3. Existing Gemini keys (`#49002`) — verified and registered**
- Both keys are AI Studio's newer `AQ.` shape (53 chars) and the old `^AIza[0-9A-Za-z_\-]{35}$` rule never
  matched them. Added `^AQ\.[A-Za-z0-9_\-]{40,}$` → `gemini` (0.9) to `providers.RULES` and `AQ.` to
  `keychat.STRONG` (so a pasted key is recognised in chat too).
- Live evidence (key never printed anywhere; only `AQ.A...last4`): `GET /v1beta/openai/models` → **200, 67
  models** for both `AQ.A...0jTg` (`/workspace/.secrets/llm-keys-20261205.env`) and `AQ.A...VlIQ`
  (`/workspace/hf-cluster/.env.credits`); `models/gemini-3.1-flash-lite:generateContent` → **200,
  finishReason=STOP, text "OK"**. `gemini-2.5-flash`/`gemini-2.0-flash` answer 404 ("no longer available to
  new users"); `gemini-3.8-flash`/`gemini-flash-latest` answered 503 (Google-side demand).
- Registered through the app's own path (`keychat.register` → `providers.verify` → Fernet `store_key`) into
  `backend/data/manus.db` (`DATA_DIR=…/backend/data`): row `5b6f08372dd3`, provider `gemini`, key_last4
  `0jTg`, default_model `gemini-3.1-flash-lite` (`gemini/gemini-3.1-flash-lite` for LiteLLM), 67 models.
  `.fernet.key` is 0600; the stored blob is 164 bytes, decrypts to the key, and contains no plaintext.
  `GET /api/models` on the real `DATA_DIR` lists it.
- **Not verified:** LiteLLM is not installed on this box, so app → LiteLLM → Gemini was never executed. The
  second key (`...VlIQ`) is valid but was left unregistered (one default is enough; a spare can be added the
  same way).

**4. Tests and coverage (HANDOFF §5.10 / backend.md §5.10)**
- `python -m pytest -q tests` → **305 passed, 8 skipped, 0 failed** (~45–50 s), five consecutive runs plus a
  reverse-file-order run, all identical.
- Skips, each with its reason in `-rs`: 6 browser tests (`Playwright's Chromium cannot start in this
  environment` — `needs_chromium` probes it in a child process so a failed launch cannot poison the test
  process's event loop), 1 `node is not installed`, 1 live DuckDuckGo search blocked from this IP.
- Coverage `--cov=backend/app --cov-branch`: **91 % total** (was 80 %). main 94 %, providers 97 %, crypto
  100 %, browserd 92 %, scheduler 100 %, http_worker 100 %, security 100 %, keychat 98 %, store 99 %,
  agent_runner 97 %, db 94 %, base 91 %, loop 87 %, distributed 85 %, github 81 %, ssh_worker 72 %.
- New test files (114 tests): `test_sandbox_lifecycle.py` (9), `test_hardening_coverage.py` (35 — providers.verify
  through MockTransport incl. 401/403/network-down/unknown/base_url, crypto key handling, auth middleware and
  WS close 4001, files/schedules/models, every worker REST endpoint, HMAC callbacks incl. duplicate replay,
  stop_session/leave_session, startup hook), `test_browserd_unit.py` (10 — the daemon driven through a fake
  Playwright, screenshot ring, close), `test_worker_modules.py` (32 — http_worker client, agent_runner, and the
  VPS worker app over TestClient), `test_coverage_fill.py` (28 — db/keychat/security/store edges, sandbox
  process helpers, scheduler loop, GitHub-Actions/ssh entrypoint incl. a real HMAC callback to a local server).
- `tests/test_tools.py`: a `needs_chromium` probe (importing playwright is not enough), node split out of
  `test_code_exec_python_and_node` into a `needs_node` test, and the `localhost` SSRF case handled explicitly
  (a box that cannot resolve `localhost` refuses with the resolver error; no request is made either way).
- Remaining gaps: `distributed.py` 85 % (pool/failover error branches), `ssh_worker.py` 72 %, `github.py` 81 %,
  `loop.py` 87 %. `K8sSandbox.__init__`/`_exec` (14 lines) are unreachable here: the `kubernetes` package is
  not installed.

## 4d. 2026-12-07 08:2x KST — Alexa 커스텀 스킬 웹훅 (8단계 일부)
- `POST /api/v1/alexa/webhook` (`backend/app/alexa.py`, `main.py`에서 `include_router`, `config.py`에 3개 설정).
  앱 토큰 예외 경로, `ALEXA_SKILL_ID` 게이트(403), Launch/Intent/SessionEnded 처리, 슬롯 `query|utterance|text|question`.
- 응답 예산: quick answer = `ALEXA_ANSWER_TIMEOUT`(기본 6 s) 한 번의 완성 → `to_speech()`(마크다운/URL/JSON/SSML 제거, 500자)
  → 실패·시간초과 시 `ALEXA_BACKGROUND_RUN=auto|always|off`에 따라 같은 질문을 `fast` 에이전트 세션으로 시작.
  음성 Q&A는 앱 세션에 `🎤 ...` 제목으로 기록된다. `start_run`은 main의 `_start_run`을 주입(순환 import 회피).
- 연결 문서: `deploy/alexa/README.md` + 인텐트 모델 JSON(ko-KR `마누스`, en-US `manus clone`),
  `deploy/openshift/backend.yaml` 주석 환경변수, `setup.sh`가 웹훅 URL 출력.
- 검증: `tests/test_alexa.py` 29개, 전체 `334 passed / 8 skipped / 0 failed`. 실기기·실스킬·실모델은 미검증.
- 미구현: Alexa 요청 서명 검증(SignatureCertChainUrl/Signature), Proactive Events(늦은 결과 밀어주기), 대화 다중 턴 세션 매핑.
