# API contract (backend v0, protocol v2 envelope from ai-manus, MIT)

Auth: if `APP_TOKEN` is set, send `Authorization: Bearer <token>` or cookie `mc_token=<token>` (WS too; close code 4001 if missing).

## WebSocket `/api/v1/ws/chat`
Client frames (all except leave_session need `"version": 2`, else `{"type":"error","code":4000}`):
```json
{"id":"r1","version":2,"type":"chat","session_id":"s1","message":"Build a snake game","model_id":"builtin","last_event_id":null}
{"id":"r2","version":2,"type":"join_session","session_id":"s1","last_event_id":"1765041000000-6"}
{"id":"r3","version":2,"type":"stop_session","session_id":"s1"}
{"type":"leave_session","session_id":"s1"}
```
`chat` while a task runs = mid-task steering: queued and folded in at the next agent turn (echoed as a `message` role=user event).
Server frames: `joined`, `ack{op:"chat",ok}`, `event`, `stream_end` (after status_update completed/error/waiting), `stopped`, `left`, `ping` (20 s idle), `error{error,code}`.

### `event` frames: `{"type":"event","session_id":"s1","event":<name>,"data":{...}}`
Every `data` has `event_id` ("<ms>-<seq>", resume cursor), `timestamp` (unix s), `ts_ms`.
| event | data | example |
|---|---|---|
| status_update | agent_status: pending/running/waiting/completed/error | `{"agent_status":"running"}` |
| message | role, content | `{"role":"assistant","content":"Got it — planning now."}` (instant ack, no LLM) |
| model_selected | model | `{"model":"ollama_chat/lfm3:1.7b"}` |
| sandbox | state, mode, pod? | `{"state":"running","mode":"kubernetes","pod":"sbx-ab12-9f3c"}` |
| thinking | step_id (null before plan), text | `{"step_id":"1","text":"Writing the file"}` |
| intent | goals[], constraints[], edge_cases[], assumptions[] | |
| title | title | `{"title":"Snake game"}` |
| plan | steps[{id,description,status,result?}] | full snapshot each time |
| step | id, description, status running/completed/failed, result? | |
| tool | tool_call_id, name (shell/file/message/code/search/fetch/browser/preview/subagent/schedule — see tool table below), subagent_id? (set when a sub-agent made the call), function, args, brief, step_id, status calling/called, content?, duration_ms? | called shell: `content.console=[{command,output,exit_code}]`; file_write: `content={content,old_content}` |
| wait | {} | agent asked user; reply with `chat` |
| done | {} | |
| error | error | `{"error":"TimeoutError: sandbox pod not ready"}` |
Order of one run: status_update(running) → message(user) → message(ack) → model_selected → sandbox → thinking → intent → title → message → plan → [step(running) → plan → (thinking → tool calling → tool called)* → thinking → step(completed) → plan]* → message(summary) → done → status_update(completed) → stream_end.
Reserved (not emitted yet): terminal_update, file_update, artifact.

### ⚠ CHANGED 2026-12-07 (backend agent) — new events + new tool content shapes. Frontend: please match these.
New/now-emitted event types (added to the table semantics above):
| event | data | notes |
|---|---|---|
| browser_frame | tool_call_id, step_id, subagent_id (null on main), url, title, image (`data:image/jpeg;base64,...`) | **EPHEMERAL**: live only, NOT persisted/replayed, event_id ends in `.e`. One per browser_* call, emitted between `tool calling` and `tool called`. For replay use the `tool` event's `content.screenshot_url`. |
| preview | tool_call_id, step_id, port, mode `route`\|`proxy`, url, proxy_url? (route mode), route_error? | emitted by preview_port before its `tool called`. `url` is what to put in an iframe/new tab. In local mode url is relative (`/api/v1/preview/<sid>/<port>/`) unless PUBLIC_BASE_URL is set. |
| subagent | subagent_id ("<step>.<n>"), parent_tool_call_id, step_id, task, status running\|completed\|failed, result? | lifecycle of each parallel worker from spawn_subagents. Workers' `thinking` and `tool` events carry the same `subagent_id`. |

`tool` event `function` → `name` and `content` (status=called) per tool. On failure ANY tool's content is `{"error": "..."}`.
| function | name | content |
|---|---|---|
| shell_exec | shell | `{console:[{command,output,exit_code}]}` (output capped 8000 chars, last part kept) |
| file_read / file_write | file | `{content}` / `{content, old_content}` |
| code_exec | code | `{language:"python"\|"node", exit_code, timed_out, duration_ms, console:[{command,output,exit_code}]}` — same console shape as shell |
| web_search | search | `{query, engine:"duckduckgo-html"\|"duckduckgo-lite"\|"searxng", results:[{title,url,snippet}]}` |
| web_fetch | fetch | `{url, status, title, text, truncated}` |
| browser_navigate/click/type/extract/screenshot | browser | `{url, title, status? (navigate), text? (extract), screenshot_url:"/api/v1/files/<id>"}` |
| preview_port | preview | same as the `preview` event data (minus ids) |
| spawn_subagents | subagent | `{results:[{subagent_id,task,success,result}], merged, succeeded, total}` |
| schedule_task | schedule | `{schedule_id, prompt, interval_seconds, next_run}` |
Order inside a step is unchanged; spawn_subagents nests: `tool calling(spawn)` → [subagent running → (thinking → tool calling → tool called)* → subagent completed]×N (interleaved, ≤MAX_SUBAGENTS concurrent) → `tool called(spawn)`.

## REST
- (NEW 2026-12-07, workers) `GET /api/v1/workers` → `{mode, strategy, dispatch_subagents, nodes:[{id,kind,endpoint,max_concurrency,tags,healthy,inflight,circuit_open,latency_ms,total_jobs,total_failures,last_error,token:"tok_***abcd"}], errors, recent_jobs}` — tokens are always masked here. `GET /api/v1/workers?health=true` also probes.
- (NEW) `POST /api/v1/workers/health` → probes every node now. `POST /api/v1/workers/nodes` `{id,kind:github|http|ssh,endpoint|options{host,user,port,workflow,ref,runner_os,wait},token?,max_concurrency?,tags?,insecure?}` → registers a persistent node (token Fernet-encrypted); 400 if the endpoint is plain http and not marked insecure. `DELETE /api/v1/workers/nodes/{id}`.
- (NEW) `POST /api/v1/workers/dispatch` `{task|command, mode:agent|shell, wait?, timeout?}` → `{ok,status:completed|pending|failed,worker_id,kind,job_id,result,error,attempts,fallback,elapsed_ms}`. `GET /api/v1/workers/jobs/{id}`.
- (NEW, not app-token protected — HMAC only) `POST /api/v1/workers/callback/{job_id}` with header `X-MC-Signature: sha256=<hmac-sha256(body, WORKER_CALLBACK_SECRET)>`, body `{job_id,status:completed|failed,result,error,worker}` → `{ok,job_id,status}`; 503 when no secret is configured, 401 bad signature, 400 job_id mismatch, 404 unknown job, 200 `{duplicate:true}` on replay. The finished result is also emitted into the originating session as a `worker` event with `late:true`.
- (NEW) event `worker` (additive): `{status: dispatching|pending|completed|failed|fallback|dry_run, job_id, worker_id, kind, session_id, subagent_id, task?, wait?, result?, error?, reason?, candidates?, elapsed_ms?}`. Sub-agent events gain `worker_id`, `worker_kind`, `job_id`, `fallback`, `dispatch_status`; `spawn_subagents` content gains `distributed: bool`.
- (NEW 2026-12-07) `GET /api/v1/files/{id}` → file bytes (browser screenshots are `image/jpeg`). Needs auth like other /api routes (cookie works for `<img>`).
- (NEW) `ANY /api/v1/preview/{session_id}/{port}/{path}` → reverse proxy to a port the agent exposed with preview_port (404 if not exposed / sandbox ended, 502 if nothing listening). Plain HTTP only, no WebSocket upgrade; apps that use absolute `/` asset paths will break under this prefix (route mode has no such issue).
- (NEW) `GET /api/v1/schedules` → `[{id,prompt,interval_seconds,next_run,enabled,last_session_id,created}]`; `POST /api/v1/schedules` `{prompt, interval_seconds:0|>=60, delay_seconds}` → `{schedule_id,...}` (400 on bad interval, 422 missing prompt); `DELETE /api/v1/schedules/{id}`. A due schedule starts a NEW session (shows up in `GET /api/v1/sessions` titled `Scheduled: ...`).
- `GET /api/health` → `{"ok":true,"model":"ollama_chat/lfm3:1.7b","sandbox_mode":"kubernetes"}`
- `GET /api/v1/sessions` → `[{"id","title","status","model_id","created","updated"}]`
- `GET /api/v1/sessions/{id}/events?after=<event_id>` → `[{"event","data"}]` (replay/share)
- `POST /api/models` `{"api_key":"sk-ant-...","base_url":null,"model":null}` → `{"id","provider":"anthropic","key_last4","models":[...],"default_model"}`; 400 `{"detail":"Couldn't recognise this key"}`. Key stored Fernet-encrypted, never returned.
- `GET /api/models` → `[{"id":"builtin","provider":"ollama","label":"Local · basic",...}, {"id","provider","key_last4","default_model"}]`

## ⚠ CHANGED 2026-12-07 (backend: chat API keys + thinking depth) — frontend: match these

### 1. `chat` frames take `thinking_mode`
(The frontend now sends it: the composer's Thinking picker stores `localStorage.thinking_mode` — `fast`
default — and passes it on every `chat` frame from both `HomeView` and `TaskView`; `?demo=1` ignores it.)
`{"type":"chat","message":"...","model_id":"builtin","thinking_mode":"balanced"}` — `fast` | `balanced` | `deep`,
default `balanced`; an unknown value falls back to balanced. It applies to the run that frame starts (it is not stored).
| mode | what the backend does | description shown in the UI (IMG_6996) |
|---|---|---|
| fast | no intent expansion, shortest plan (≤3 steps), **no** self-check | Short plan, no self-check |
| balanced | intent expansion, plan, act, **one** self-check (one retry if it fails) | Plan, act, verify once |
| deep | intent expansion, plan **review** (steps may be revised), per-step reasoning pass, **two** self-checks | Reviews the plan, verifies twice, model thinks |

### 2. A pasted API key in `message` is handled before any task runs
The plaintext key never appears in an event, the event log/replay, or a model prompt. The echoed user message is
**masked**: first four + `...` + last four (`sk-a...x9ZZ`). Frame order for one key message:
`status_update(running)` → `message(user, masked)` → `message(assistant, "Checking that key…")` →
[`model_selected{model, model_id, provider, key_last4}` on success] → `message(assistant, result)` → `done` →
`status_update(completed)` → `stream_end`.
- success text: `Saved your anthropic key (sk-a...x9ZZ). I'll use anthropic/claude-… for this chat from now on.`
- failure text: `I didn't save that key (sk-a...x9ZZ): This looks like an anthropic key, but the provider rejected it.`
  (or `…couldn't reach the provider to check it…`, `…couldn't tell which provider it belongs to.`, `…Admin keys can't run models…`)
- the key is stored exactly like `POST /api/models` (Fernet) and the **session's `model_id`** is set. Send that
  `model_id` back in later `chat` frames, or omit `model_id` — the session's stored model is then used.
- if the message asked for something besides registering (`register <key> and then …`), that ask starts right after on
  the new model: a normal run (status/plan/step/…) follows inside the same session.
- a key pasted **while a task is running** is saved and reported (`model_selected` + `message`) without ending that
  task; the same text is steered into it masked.

### 3. New/changed event fields (additive only)
| event | new field | meaning |
|---|---|---|
| `plan` | `thinking_mode` | which mode this run uses (`fast`/`balanced`/`deep`) |
| `thinking` | `mode` | the mode, on plan/step thinking lines |
| `thinking` | `depth: "deep"`, `detail` | deep mode only: the model's reasoning line for the turn (the existing `text` stays the short thought) |
| `model_selected` | `model_id`, `provider`, `key_last4?` | present when the event follows a key registration |

## Frontend bindings — CHANGED 2026-12-07 (5단계: UI for the new events + e2e)

Which element renders each event (contract above is the backend's; this table is the UI side), and the
`qa/e2e_test.py` test that proves it. Nothing here changes the wire format.

| event / content (status=called) | UI |
|---|---|
| `browser_frame` `{tool_call_id, step_id, subagent_id, url, title, image}` | merged into the tool in `stores/session.js` (not pushed as an event), so the ComputerPanel Browser tab shows the live `data:image/jpeg` between `tool calling` and `tool called`; the next `tool called` puts `content.screenshot_url` (`/api/v1/files/<id>`, same-site cookie for `<img>`) in front of it. Which tool is previewed follows the running tool (Auto). Test `browser_frame_live_then_screenshot`. |
| `web_search` `{query, engine, results:[{title,url,snippet}]}` | `components/task/WebCard.vue`: result list under the tool chip in the chat (`.step__items [data-test=search-results]`, one `[data-test=search-result]` link per result with title / host / 2-line snippet) and the same card in the panel's **Web** tab (`[data-test=pc-web]`). Falls back to `content {error}` as a quiet line. Test `search_results_and_fetch_card`. |
| `web_fetch` `{url, status, title, text, truncated}` | same card, page form (`[data-test=fetch-card]`): title, host link, first 560 chars of `text`. |
| `subagent` `{subagent_id, parent_tool_call_id, task, status, result}` + worker `thinking`/`tool` (their `subagent_id`) | `components/task/SubagentGroup.vue` nested under the `spawn_subagents` chip: header "N sub-agents" + "done/total", one row per worker with its own narration lines and tool chips (worker items go to `state.subagents[id].items`, never the main step list) and its `result` line. Test `subagent_nested_group`. |
| `preview` `{tool_call_id, port, mode, url, proxy_url?, route_error?}` | "Open preview :port" button under the chip (`[data-test=open-preview]`, selects the tool) and the panel's **Preview** tab: `<iframe src=url>` (`[data-test=pc-iframe]`), shown automatically while `preview_port` is the current tool. Local proxy urls are relative (`/api/v1/preview/<sid>/<port>/`) and ride the app origin, so dev server / Route both work. The sandbox (and the preview) ends with the run. Test `preview_port_button_and_iframe`. |
| `model_selected` `{model, model_id?, provider?, key_last4?}` | `stores/session.js` keeps `state.model` and `state.modelId`; the header pill (`lib/modelLabel.js`, e.g. "anthropic · claude-sonnet-4-5") and the agent badge ("anthropic") follow immediately; later `chat` frames in that session carry the session's `model_id` (contract §2: send it back or omit it). A plain run-start event (`{model}` only, e.g. `mock`) keeps the neutral "Local model" / "Local". Test `chat_key_model_selected_syncs_ui`. |
| pasted key in `chat.message` | `lib/secretMask.js` masks key-shaped tokens before the optimistic bubble or the task title reaches the DOM/localStorage; the server echo (already masked) replaces the bubble. Test asserts the plaintext never appears in the page or localStorage. |

### e2e seams (qa/, test-only, documented)
- `qa/run_backend_slow.py` stubs `keychat.verify` **only** for a key containing `E2ETEST` (returns
  `anthropic` + two model ids) so the real registration path — detect, mask, Fernet store, `model_selected`,
  `model` update — can be driven without a live provider. Real keys still go to the network.
- `SEARCH_ENDPOINT` (set by `qa/run_all.sh`) points `web_search` at `qa/fixtures/serve.py` serving
  `qa/fixtures/ddg.html`; the real `parse_ddg()` runs, DuckDuckGo's bot check is not part of the test.

## NEW 2026-12-07 (~16:30 KST) — 9단계: share links, live view (noVNC / take control), images, slides & docs

### REST — share (no app token; the token IS the credential)
| method | path | body / result |
|---|---|---|
| POST | `/api/v1/sessions/{sid}/share` | (auth) mints or returns the session's token. `{ok, shared:true, session_id, token, path:"/#/share/<token>", url}` — `url` is absolute when `PUBLIC_BASE_URL` is set. **Idempotent**: re-pressing Share never invalidates a link already sent. 404 for an unknown session. |
| DELETE | `/api/v1/sessions/{sid}/share` | (auth) `{ok, shared:false}` — clears the token; every old link then 404s. |
| GET | `/api/v1/share/{token}` | **no auth** — `{shared, token, created, session:{id,title,status,created,updated}, events:[{event,data}], files:[{id,name,mime,size,url}], count}`. The whole persisted event log, `redact()`-ed (secret-named keys and `sk-…`/`ghp_…`/`AIza…`/Bearer strings masked), with `/api/v1/files/<id>` rewritten to `/api/v1/share/<token>/files/<id>`. 404 when unknown/revoked. |
| GET | `/api/v1/share/{token}/files/{id}` | **no auth** — inline bytes, only for files belonging to THAT shared session (any other file id → 404). |
`GET /api/v1/files/{id}` is now served `Content-Disposition: inline` (images/decks render in place; a `download` link still downloads).

### REST — live view / take control
| method | path | result |
|---|---|---|
| GET | `/api/v1/sandbox/{sid}/vnc` | (auth) how to watch the machine **now**. `mode:"novnc"` (kubernetes: Service+Route on port 6080) → `{mode, kind:"novnc", interactive, url:"https://<route>/vnc.html?autoconnect=1&resize=scale&path=websockify", host, port, input_url, viewport}`. `mode:"local"` (no X display) → `{mode:"local", kind:"screenshot", interactive:true, input_url:"/api/v1/sandbox/{sid}/input", viewport:{width:1280,height:800}, reason}`. Route creation failing → `mode:"screenshot"` + `reason` (never a fake live view). 404 when the task is not running (a sandbox lives only with its run). |
| POST | `/api/v1/sandbox/{sid}/input` | (auth) `{action: click\|type\|key\|scroll\|navigate\|back\|reload\|screenshot, x?,y? \| nx?,ny? (0..1 of 1280x800), text?, key?, dy?, url?}` → `{ok, url, title, screenshot_url}` (fresh `/api/v1/files/<id>` so the caller repaints at once). 400 on a bad action / missing coordinates, 404 when the sandbox is gone. |

### Events (additive)
| event | data | UI |
|---|---|---|
| `image_generated` | `{tool_call_id, step_id, subagent_id, url:"/api/v1/files/<id>", file_id, filename, bytes, mime:"image/svg+xml"\|"image/png", width, height, kind:"chart"\|"diagram"\|"poster"\|"image", title, prompt, caption, source:"local"\|"api"}` | `components/task/ChatColumn.vue`: an image card in the message (`[data-test=generated-images]`, `[data-test=gen-image]`, `[data-test=gen-image-<kind>]`) that opens the file. The panel adds an **Image** tab (`[data-test=pc-image]`). |
| `artifact` | `{tool_call_id, step_id, subagent_id, kind:"slides"\|"doc", title, url, file_id, filename, bytes, mime:"text/html", slides:<n>, preview:{title, bullets:[…3]}}` | a deck/document card (`[data-test=deck-card]`, `[data-test=deck-sub]` = "2 slides · HTML") with a first-slide peek rendered from `preview`; opens the deck in a new tab. The panel adds a **Deck** tab (`[data-test=pc-deck]`, iframe). |
| `message` (assistant) | unchanged shape | text is now passed through `app/agent/{reply.py}`: raw tool-call JSON, `<tool_call>` blocks, fenced tool JSON and chat-template tokens (`<|im_end|>` …) never reach a bubble. The instant ack is `네~ 바로 확인해서 진행해 볼게요!` for Korean input, the previous English line otherwise. |

### Tools (19 now)
| tool | args → content |
|---|---|
| `generate_image` | `{prompt, title?, subtitle?, kind?: auto\|chart\|diagram\|poster, data?:{labels[],values[],chart?:bar\|line\|donut}, steps?:[], width?, height?}` → the file handle above. Draws the SVG itself (no key, no package); if `IMAGE_API_URL` is configured a free text-to-image endpoint is tried first and any failure falls back to the SVG. `kind` auto-picks chart (data) / diagram (steps) / poster. |
| `create_slides_doc` | `{title, kind?: slides\|doc, slides?:[{title,bullets[]}], content?: markdown (## or --- starts a slide)}` → one self-contained HTML deck (arrow keys / click, counter, print CSS) or an A4 document, saved as a task file. |
Both appear in the chat as tool chips (`Creating image`, `Building slides` / `Writing document`) and in routing groups `image` / `deck`.

### Frontend routes
`#/share/<token>` → `views/ShareView.vue`: read-only replay (no rail, no composer, no share button), a replay bar (`[data-test=replay-bar]`: back / play / next, draggable track, `n / total`, 1×/2×/4×, End) that reveals the recorded events through the same reducer as the live task, and the ComputerPanel for the selected tool. The task header's `Share` button (`[data-test=share-btn]`) POSTs the share endpoint, copies `location.origin + /#/share/<token>` and shows `[data-test=share-toast]`.
