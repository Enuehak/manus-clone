# Distributed workers (GitHub Actions · VPS · ssh) — 2026-12-07

Scope: `backend/app/workers/`, `.github/workflows/worker-dispatch.yml`, `deploy/worker/`, the
`spawn_subagents` hook in `backend/app/agent/loop.py`, REST + callback in `backend/app/main.py`,
`tests/test_distributed_workers.py`. `frontend/src/` untouched.

## 1. What it does

A sub-agent task (`spawn_subagents`) or an explicitly submitted job can run on a remote pool instead of
the local/K8s sandbox:

```
spawn_subagents(tasks)  →  Dispatcher.dispatch(task)
                            ├─ pick node   (least_busy | round_robin, healthy, circuit closed)
                            ├─ github      workflow_dispatch → poll run → download result artifact
                            ├─ http        POST {vps}/run → poll /jobs/{id}  (VPS worker server)
                            ├─ ssh         ssh host python3 …/entrypoint.py --stdin --result-stdout
                            └─ all failed  → local executor (current LocalSandbox / K8sSandbox)
```

`WORKER_MODE=off` (default) skips all of it: the sub-agent path is the old code unchanged.

### Fan-out is not capped by MAX_SUBAGENTS
`MAX_SUBAGENTS` guards **local pods** (SANDBOX quota). Remote work is bounded by the pool:
`fanout_limit()` = sum of enabled node `max_concurrency` (never below 10, hard ceiling 256), or
`DISTRIBUTED_MAX_WORKERS=N` to pin a concurrency cap. With a cap, extra tasks queue and start as slots
free (`Dispatcher` + a semaphore around remote dispatch only). The local fallback still takes the
`MAX_SUBAGENTS` semaphore, so a pool outage cannot exceed the pod budget.

The instant ack (`message "Got it — planning now."`) is emitted before planning and before any dispatch;
a test asserts its index precedes the first `worker` event.

### Async results
GitHub Actions queues for minutes, so when a callback is configured (`WORKER_CALLBACK_BASE` +
`WORKER_CALLBACK_SECRET`) a GitHub job is dispatched with `wait=False`, the step returns immediately
with `pending`, and the result arrives at
`POST /api/v1/workers/callback/{job_id}` (HMAC-signed) → `worker_jobs` row updated → a late `worker`
event is emitted into the originating session. Without a callback the client waits for the artifact
(synchronous). HTTP/ssh workers are synchronous by default; set `"wait": false` on the node (or in the
payload) for fire-and-forget with a callback.

## 2. Files

| path | purpose |
|---|---|
| `backend/app/workers/distributed.py` | `WorkerNode`, `WorkerPool` (selection, health, circuit breaker), `Dispatcher` (attempts, failover, local fallback, async collect), `build_payload`, `parse_pool`, `fanout_limit`, `pool_status`, registry |
| `backend/app/workers/github.py` | REST client: dispatch (`204`), match `run-name worker-<job_id>`, poll run, download `worker-result-<job_id>` zip, `runner_os` input (default `windows-latest`) |
| `backend/app/workers/http_worker.py` | VPS protocol client (`/health`, `/run`, `/jobs/{id}`), idempotency key, deadline |
| `backend/app/workers/ssh_worker.py` | fixed-argv ssh execution, payload on stdin, host/user/script validation |
| `backend/app/workers/vps_server.py` | FastAPI worker server for a VPS/container (bearer token, capacity 429, in-memory jobs, signed callback) |
| `backend/app/workers/agent_runner.py` | worker-side agent loop (`run_agent_task`) and `run_shell_task`; model from the worker's env, never from the payload |
| `backend/app/workers/entrypoint.py` | GitHub Actions / ssh entrypoint: payload in → `result.json` + `__MC_RESULT__` line + signed callback; self-bootstraps `sys.path` so `python3 …/entrypoint.py` works without PYTHONPATH |
| `backend/app/workers/store.py` | `worker_nodes` (token **Fernet-encrypted**) and `worker_jobs` (dispatch ledger, survives restarts) |
| `backend/app/workers/security.py` | masking/redaction, HMAC sign/verify, endpoint policy (https required unless a node is explicitly insecure) |
| `.github/workflows/worker-dispatch.yml` | `workflow_dispatch` worker; `runs-on: ${{ inputs.runner_os || 'windows-latest' }}`, `shell: pwsh`, setup-python, entrypoint, artifact upload |
| `deploy/worker/{Dockerfile,manus-worker.service,README.md}` | VPS worker image / systemd unit / env + registration guide |
| `tests/test_distributed_workers.py` | 47 tests |

## 3. Enabling it

```bash
# GitHub Actions only (zero config beyond a token with actions:write)
GITHUB_WORKER_REPO=owner/repo GITHUB_WORKER_TOKEN=ghp_… GITHUB_WORKER_RUNNER_OS=windows-latest \
WORKER_MODE=auto WORKER_CALLBACK_BASE=https://backend.example WORKER_CALLBACK_SECRET=<32+ bytes> \
DISTRIBUTED_MAX_WORKERS=0
# plus: repo secret WORKER_CALLBACK_SECRET, vars MC_WORKER_LLM_MODEL (agent mode)
```

```bash
# VPS pool (JSON, {"nodes":[...]}, or comma-separated URLs)
WORKER_POOL='[{"id":"vps-seoul","url":"https://worker-seoul.example","token":"…","max_concurrency":4},
              {"id":"ssh-fra","kind":"ssh","host":"203.0.113.10","user":"worker","port":22}]'
WORKER_MODE=auto WORKER_STRATEGY=least_busy
```

Nodes can also be registered at runtime (token encrypted at rest):
`POST /api/v1/workers/nodes`, `DELETE /api/v1/workers/nodes/{id}`, `GET /api/v1/workers` (masked),
`POST /api/v1/workers/health`, `POST /api/v1/workers/dispatch`, `GET /api/v1/workers/jobs/{id}`.

## 4. Security

- Payloads contain **no credentials**: `build_payload` has no key/token field, and agent mode reads
  `MC_WORKER_LLM_*` on the worker. A test asserts the token never appears in a payload, an event, a
  status response or a stored result.
- Tokens: `worker_nodes.token_enc` is Fernet ciphertext; `GET /api/v1/workers` shows `tok_***abcd`.
  Every token the process holds is registered in `security._KNOWN` and masked wherever it appears —
  including inside a remote worker's stdout/error text and inside a callback result.
- Callbacks: `X-MC-Signature: sha256=HMAC(secret, raw body)`, `hmac.compare_digest`, disabled when the
  secret is unset (503), replay of a finished job is idempotent (no second `worker` event), 2 MB cap.
  The callback route is exempt from the app bearer token because it carries its own signature.
- Endpoints must be `https://` (loopback excepted); a plain-http LAN node needs `"insecure": true`.
  `ssh` hosts/users/ports/scripts are regex-validated against option injection; the payload travels on
  stdin, never in argv.
- Failure semantics: an attempt fails on a transport error, HTTP >= 300, a non-`completed` result, or a
  deadline. After `WORKER_MAX_FAILURES` consecutive failures the node's circuit opens for
  `WORKER_CIRCUIT_SECONDS`; if every candidate fails, the job runs locally (unless no executor exists,
  in which case the failure is reported, never faked).

## 5. Tests — actual output

```
python -m pytest -q tests/test_distributed_workers.py    → 47 passed in 4.7 s
python -m pytest -q tests -k "not browser and not localhost"
                                                        → 173 passed, 2 failed, 8 deselected in 72 s
```

The 2 failures are pre-existing environment gaps in `tests/test_tools.py`, not this change:
`test_code_exec_python_and_node` (`node` is not installed in this container) and
`test_ws_full_run_all_tools` (Chromium cannot start: `libnspr4.so: cannot open shared object file`).
The 8 deselected are the browser suite (same missing Chromium libs) plus
`test_web_fetch_ssrf_blocked[http://localhost/]` (`localhost` does not resolve here; no `/etc/hosts`).
Verified independently: `python -c "import socket; socket.getaddrinfo('localhost',80)"` →
`gaierror`, and the daemon log `/tmp/mc-browserd.log` shows the shared-library error.

What the 47 cover: pool parsing (JSON/list/URL, bad kind, plain-http refusal, duplicates), selection
(least-busy, round-robin, unhealthy, circuit, preference), health checks, HTTP dispatch
(complete/poll/timeout/failover/all-fail→local/no-executor), concurrent dispatch across two workers,
circuit breaker, dry-run, mode-off isolation, GitHub dispatch→run→artifact (success, missing run,
failed conclusion, artifact error, 401 health, missing token), async GitHub dispatch with callback,
ssh stdin-only payload + injection refusal + missing marker, token masking (events/status/DB),
Fernet at rest, REST endpoints, callback HMAC (503/401/400/200/duplicate/unknown), `collect`,
VPS server (401/503/404, idempotency, capacity 429, shell job), entrypoint (shell result, failure exit,
signed callback to a real local HTTP server), WS integration (remote fan-out, distributed flag, ack
ordering, `MAX_SUBAGENTS` bypass, `DISTRIBUTED_MAX_WORKERS` cap), pending-merge text, and `runner_os`
default/override. Manual checks outside pytest: `printf … | python3 backend/app/workers/entrypoint.py
--stdin --result-stdout` in shell mode returned `__MC_RESULT__{status:completed}`, and agent mode with
`MC_WORKER_LLM_MODEL=mock` completed (this caught a real `KeyError` from an unescaped brace in the
worker prompt, now fixed and covered by a test).

## 6. Unverified — do not claim otherwise

- No real GitHub Actions run was dispatched from here (no token, and this host cannot reach GitHub).
  The `worker-dispatch.yml` steps are copied from the documented API surface; **the Windows runner path
  has never executed**, only been parsed (`yaml.safe_load`) and unit-tested through the client.
- No real VPS/ssh worker was contacted. `vps_server` is tested in-process via ASGI; `deploy/worker/`
  images/units were not built.
- Agent mode on a GitHub runner needs a real LLM (`MC_WORKER_LLM_MODEL` + key) and was not run.
  The default `ollama_chat/lfm3:1.7b` will fail on a runner without Ollama — shell mode needs no model.
- `LocalSandbox` on a Windows runner: `shell_exec` uses `asyncio.create_subprocess_shell` with bash
  commands from the model, so agent-mode tools are Linux-centric. Shell mode is the safe Windows path;
  agent mode on Windows is untested and likely needs a shell wrapper.
- Android/iOS frontends do not render the `worker` event yet (additive, safe to ignore).
