# Distributed workers — VPS / container side

Two ways to make a machine a worker. Both use the same job payload and the same result envelope as
GitHub Actions, so the backend does not care which one finishes a job.

## A. HTTP worker (recommended: works through NAT/firewall, allows async callbacks)

```bash
docker build -f deploy/worker/Dockerfile -t manus-worker .
docker run -d --name manus-worker --restart unless-stopped \
  -p 8088:8088 \
  -e WORKER_TOKEN='<32+ random bytes>' \
  -e WORKER_NAME=vps-seoul \
  -e WORKER_MAX_CONCURRENT=2 \
  -e MC_WORKER_LLM_MODEL='openai/gpt-4o-mini' \
  -e MC_WORKER_LLM_API_KEY='<worker's own key>' \
  -e WORKER_CALLBACK_SECRET='<same value as the backend>' \
  manus-worker
```

Protocol (client: `backend/app/workers/http_worker.py`):

| call | auth | result |
|---|---|---|
| `GET /health` | none | `{"ok":true,"name","inflight","max_concurrent"}` |
| `POST /run` | `Authorization: Bearer <WORKER_TOKEN>` | `202 {"job_id","status":"accepted"}`, `200` if the job already exists (idempotent) |
| `GET /jobs/{id}` | Bearer | `{"job_id","status":"running\|completed\|failed","result","error"}` |

`429` means the worker is at `WORKER_MAX_CONCURRENT`; the dispatcher marks the attempt failed and tries
the next node. Without `WORKER_TOKEN` the server refuses every job (503) — it never runs unauthenticated.

Put TLS in front (Caddy/nginx or a Cloudflare tunnel). The backend only accepts `https://` endpoints
unless the node is marked `"insecure": true` for a trusted LAN.

Register it (token is encrypted at rest in `worker_nodes`):

```bash
curl -sS -X POST https://<backend>/api/v1/workers/nodes \
  -H "Authorization: Bearer $APP_TOKEN" -H 'content-type: application/json' \
  -d '{"id":"vps-seoul","kind":"http","endpoint":"https://worker-seoul.example","token":"<WORKER_TOKEN>","max_concurrency":2}'
curl -sS https://<backend>/api/v1/workers          # masked status only
```

## B. ssh worker (no exposed service)

On the VPS, copy the repo to `/opt/manus-clone` and make the entrypoint executable by the ssh user:

```
python3 /opt/manus-clone/backend/app/workers/entrypoint.py --stdin --result-stdout
```

(the script puts its own backend root at the front of `sys.path`, so no PYTHONPATH is required; do not
add `-I`/`-s`, the worker needs its installed dependencies from the interpreter's site-packages).
Key-based auth only (`BatchMode=yes`), the backend pins the host key on first use.

```bash
curl -sS -X POST https://<backend>/api/v1/workers/nodes \
  -H "Authorization: Bearer $APP_TOKEN" -H 'content-type: application/json' \
  -d '{"id":"vps-fra","kind":"ssh","options":{"host":"203.0.113.10","user":"worker","port":22}}'
```

## Environment (backend side)

| variable | meaning |
|---|---|
| `WORKER_MODE` | `off` (default) · `dry_run` (decide + log, always local) · `auto` |
| `WORKER_POOL` / `VPS_WORKERS` | JSON array, `{"nodes":[...]}`, or comma-separated URLs |
| `WORKER_STRATEGY` | `least_busy` (default) or `round_robin` |
| `WORKER_DISPATCH_SUBAGENTS` | `1` (default) to send `spawn_subagents` work to the pool |
| `DISTRIBUTED_MAX_WORKERS` | cap on simultaneous remote dispatches; `0` (default) = pool capacity, no fixed cap |
| `WORKER_DISPATCH_TIMEOUT` | seconds a synchronous remote job may take (default 120) |
| `WORKER_GITHUB_TIMEOUT` | seconds to wait for a GitHub run + artifact (default 900) |
| `WORKER_MAX_FAILURES` / `WORKER_CIRCUIT_SECONDS` | circuit breaker (default 3 / 120) |
| `GITHUB_WORKER_TOKEN` / `GITHUB_WORKER_REPO` | GitHub Actions pool (repo `owner/repo`; needs `actions:write`) |
| `GITHUB_WORKER_WORKFLOW` / `GITHUB_WORKER_REF` | defaults `worker-dispatch.yml` / `main` |
| `GITHUB_WORKER_RUNNER_OS` | `runs-on` label sent to the workflow; default `windows-latest` (`ubuntu-latest` also works) |
| `WORKER_CALLBACK_BASE` | public backend URL; enables signed result callbacks |
| `WORKER_CALLBACK_SECRET` | HMAC key shared with workers; unset = callbacks refused |

GitHub Actions also needs `MC_WORKER_LLM_MODEL` (+ `MC_WORKER_LLM_API_KEY` secret) for agent-mode jobs;
shell-mode jobs (`mode: "shell"`) need no model at all. `WORKER_CALLBACK_SECRET` must be set as a
repository secret too, or the run only reports through its artifact.

On the worker, `MC_WORKER_LLM_MODEL` (when set) wins over the model name in the payload: the operator's
model is the one the worker has a key for. Without it the payload's model is used with the worker's own
`MC_WORKER_LLM_API_KEY`/`_API_BASE`. The payload never carries a key.
