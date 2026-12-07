# manus-clone — live deployment on Red Hat OpenShift Developer Sandbox

Deployed 2026-12-07 16:xx KST on `enuehak-dev` (ROSA Developer Sandbox, API `https://api.rm2.thpm.p1.openshiftapps.com:6443`).

## Live URLs
| Purpose | URL |
|---|---|
| App (custom domain) | https://openbot.ink/ |
| App (OpenShift default route) | https://mc-frontend-enuehak-dev.apps.rm2.thpm.p1.openshiftapps.com/ |
| Health | `/api/health` on either host → `{"ok":true,"model":"ollama_chat/lfm3:1.7b","sandbox_mode":"kubernetes","worker_mode":"off"}` |
| Alexa webhook | `POST https://openbot.ink/api/v1/alexa/webhook` (same handler as before, skill-id gate off) |
| WebSocket | `wss://<host>/api/v1/ws/chat` (Route annotation `haproxy.router.openshift.io/timeout: 3600s`) |

`openbot.ink` used to point at `manus-frontend` (the earlier ai-manus deployment, scaled to 0 → 503).
It now points at `mc-frontend`; the custom Let's Encrypt certificate on the Route was kept. To roll back:
`oc patch route openbot-ink --type=merge -p '{"spec":{"to":{"kind":"Service","name":"manus-frontend","weight":100}}}'`

## Resources (all `mc-*`, none of the previous `manus-*`/`companyos-*` objects were deleted)
| Kind | Name | Notes |
|---|---|---|
| Deployment | `mc-backend` | 1 replica, `image-registry.../enuehak-dev/mc-backend:latest`, 200m/512Mi → 800m/1500Mi, PVC `mc-data:/data` |
| Deployment | `mc-frontend` | 1 replica, nginx serves `frontend/dist`, proxies `/api` (incl. WS) to `mc-backend.enuehak-dev.svc.cluster.local:8000` |
| Deployment | `mc-ollama` | `docker.io/ollama/ollama:latest`, model `lfm3:1.7b` on PVC `mc-ollama-models`, 500m/2Gi → 3 CPU/6Gi |
| Service/Route | `mc-frontend` | Route `mc-frontend` (auto host) + `openbot-ink` (openbot.ink, cert kept) |
| PVC | `mc-data` (2Gi), `mc-ollama-models` (5Gi) | RWO, gp3 |
| Secret | `mc-secrets` | `SECRET_KEY` = the Fernet key that decrypts the seeded Gemini key in `manus.db` |

The backend runs **as the `salt-ci` service account**: the Developer Sandbox account cannot create
Role/RoleBinding objects, and `salt-ci` already has pods, pods/exec, services and routes
(`oc auth can-i` verified). Sandbox pods are therefore created by the backend with that identity.

## Images (in-cluster binary builds, no registry login)
```bash
oc new-build --binary --strategy=docker --name=mc-backend   # once
oc start-build mc-backend   --from-dir=<ctx>/backend  --follow   # Dockerfile at ctx root + backend/
oc start-build mc-frontend  --from-dir=<ctx>/frontend --follow   # Dockerfile + dist/ + nginx.conf + docker-entrypoint.sh
oc start-build mc-sandbox   --from-dir=<ctx>/sandbox  --follow   # Dockerfile + sandbox/ + backend/app/sandbox/browserd.py
```
`frontend` context Dockerfile: `nginx:stable-alpine`, `USER 1001`, listens 8080, `BACKEND_URL` env → `/tmp/nginx.conf`
through `envsubst`. `sandbox` context needed `libatomic1 libgomp1` added to the apt line (playwright's bundled
node failed with `libatomic.so.1` otherwise) — the fix is in `sandbox/Dockerfile` of the repo.

## Data
`manus.db` (with the encrypted Gemini key, `key_last4 0jTg`, default `gemini-3.1-flash-lite`) was copied into
the `mc-data` PVC before the backend started; `SECRET_KEY` in `mc-secrets` is the matching Fernet key.
The DB holds every task/event, so it is the only state to back up (`oc cp` from a pod that mounts `mc-data`).

## Known limits (measured 2026-12-07)
- **No app token**: `APP_TOKEN` is empty, so the UI needs no login (`mc_token`) — anyone with the URL can run tasks
  and spend the cluster quota / the Gemini key's quota. Setting `APP_TOKEN` would break the UI until a login screen exists.
- **ReplicaSet object quota is full** (`30/30`). Deploying a new revision needs a free slot: delete the old RS
  (`oc delete rs <deploy>-<hash>`) or trim dormant deployments (`companyos-*`, old `manus-*` = 20 RS).
- **1 replica, SQLite on RWO PVC** → rolling updates use `Recreate`; expect a few seconds of downtime.
- **Local model is slow**: `lfm3:1.7b` on 3 CPU ≈ 13.6 tok/s → a 1-step task takes ~10–13 min. The seeded
  Gemini key (`gemini-3.1-flash-lite`) finishes the same task in under a minute.
- Developer Sandbox: applications can be idled after ~12 h idle; the sandbox itself expires **2026-12-28**.
- Sandbox pods: 100m/384Mi request, 500m/1Gi limit, `activeDeadlineSeconds` 3600, max 2 concurrent (`MAX_SUBAGENTS=2`).
- Deploy quota used after this rollout: requests.cpu 0.91/3, requests.memory 3.2Gi/30Gi, limits.cpu 6/30, PVC 9/10, storage 21Gi/80Gi.

## Verified live (2026-12-07)
- `GET /` 200 (home renders, screenshot `browser/mc-live-home-*.png`), `/api/health` 200, `/api/v1/alexa/webhook` 200 + LaunchRequest → Korean `outputSpeech`.
- `wss://…/api/v1/ws/chat` join + chat: full run with `gemini-3.1-flash-lite` — sandbox pod `sbx-*` created, `shell` tool ran, `step completed`, `done`, `stream_end`.
- Built-in `lfm3:1.7b` run created `hello.txt` inside the sandbox pod (`hello from sandbox`) and completed.
- Frontend task view at `openbot.ink/#/task/...` shows the split layout, model pill and "Agent's computer" panel.
