"""FastAPI app: WS /api/v1/ws/chat (ai-manus protocol v2 envelope) + REST."""
from __future__ import annotations
import asyncio, json, re, time, uuid
import base64
import hashlib
import sqlite3
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from .config import settings
from .db import get_db
from .events import streams, envelope, parse_event_id
from .agent.loop import Runner, ToolCtx, runners
from .agent.media import DECK_JS
from .models.providers import detect, verify, BadKey
from .models import keychat, pool as poolmod, tiers as tiermod
from . import crypto, scheduler, alexa, personal, share as sharemod
from .sandbox.base import PREVIEWS, LIVE_SANDBOXES
from .agent.tools import live_input
from .workers import distributed as dw
from .workers import store as worker_store
from .workers.security import redact, verify_signature
from .manus_v2.router import router as manus_v2_router
from .ops import runtime as ops

app = FastAPI(title="manus-clone backend")
# Alexa custom skill (NUGU candle): no app token -- Alexa authenticates by skill id (ALEXA_SKILL_ID).
app.include_router(alexa.router)
app.include_router(manus_v2_router)
_DECK_SCRIPT_HASH = base64.b64encode(hashlib.sha256(DECK_JS.encode()).digest()).decode()
app.include_router(personal.router)
app.include_router(ops.router)
from . import uploads as uploadmod
app.include_router(uploadmod.router)


def _auth_ok(headers, cookies) -> bool:
    if not settings.app_token:
        return True
    h = headers.get("authorization", "")
    return h == f"Bearer {settings.app_token}" or cookies.get("mc_token") == settings.app_token


@app.middleware("http")
async def auth_mw(request: Request, call_next):
    path = request.url.path
    # Worker callbacks carry their own HMAC signature (checked in the handler), not the app token.
    callback = path.startswith("/api/v1/workers/callback/")
    # Alexa cannot send our token either; its own gate is ALEXA_SKILL_ID (see app/alexa.py).
    alexa_hook = path.startswith("/api/v1/alexa/")
    # A share link IS the credential (an unguessable token, read-only, revocable); the token is checked
    # in the handler and only that session's events/files are served.
    shared = path.startswith("/api/v1/share/")
    key_management = path == "/api/manus-v2/keys" or path.startswith("/api/manus-v2/keys/")
    if path.startswith("/api/") and path not in {"/api/health", "/api/readyz", "/api/session"} and not callback and not alexa_hook and not shared and not key_management and not _auth_ok(request.headers, request.cookies):
        return JSONResponse({"error": "unauthorized"}, 401)
    return await call_next(request)


@app.on_event("startup")
async def _start_scheduler():
    try:  # project context for FTS5 recall (no secrets); idempotent
        from .memory_seed import ensure_seeded
        ensure_seeded()
    except Exception:
        pass
    app.state.ops = asyncio.create_task(ops.loop()) if settings.ops_enabled else None
    app.state.sched = asyncio.create_task(scheduler.loop()) if scheduler.enabled() else None


@app.on_event("shutdown")
async def _stop_background():
    tasks = [task for task in (app.state.ops, app.state.sched) if task is not None]
    for task in tasks:
        task.cancel()
    await asyncio.gather(*tasks, return_exceptions=True)


@app.get("/api/v1/files/{fid}")
def get_file(fid: str, preview: bool = False):
    from fastapi.responses import FileResponse
    f = get_db().get_file(fid)
    if not f:
        raise HTTPException(404, "no such file")
    # inline, not attachment: images/decks are shown in place (a `download` link still downloads)
    headers = {"Content-Security-Policy": (
        "sandbox allow-scripts; default-src 'none'; style-src 'unsafe-inline'; "
        f"img-src data:; script-src 'sha256-{_DECK_SCRIPT_HASH}'; frame-ancestors 'self'"
    )} if preview else None
    return FileResponse(f["path"], media_type=f["mime"], filename=f["name"],
                        content_disposition_type="inline", headers=headers)


class AddSchedule(BaseModel):
    prompt: str
    interval_seconds: int = 0
    delay_seconds: int = 0
    model_id: str | None = None


@app.get("/api/v1/schedules")
def schedules_list():
    return scheduler.list_schedules()


@app.post("/api/v1/schedules")
def schedules_add(body: AddSchedule):
    try:
        return scheduler.add_schedule(body.prompt, body.interval_seconds, body.delay_seconds, model_id=body.model_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/v1/schedules/{sid}")
def schedules_delete(sid: str):
    scheduler.delete_schedule(sid); return {"ok": True}


@app.get("/api/v1/schedules/status")
def schedules_status():
    return {"enabled": scheduler.enabled()}


@app.patch("/api/v1/schedules/{sid}")
def schedules_toggle(sid: str, body: personal.Enabled):
    try:
        row = scheduler.toggle_schedule(sid, body.enabled)
    except scheduler.ScheduleCompleted as e:
        raise HTTPException(409, str(e)) from None
    if not row:
        raise HTTPException(404, "no such schedule")
    return row


_HOP = {"connection", "keep-alive", "transfer-encoding", "te", "trailer", "upgrade", "proxy-authorization",
        "proxy-authenticate", "host", "content-length", "content-encoding", "authorization", "cookie"}


@app.api_route("/api/v1/preview/{sid}/{port}/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"])
async def preview_proxy(sid: str, port: int, path: str, request: Request):
    """Local-mode (and Route-less) preview: plain HTTP reverse proxy to a port the agent exposed. No WS upgrade."""
    import httpx
    from fastapi.responses import Response
    up = PREVIEWS.get(sid, {}).get(port)
    if not up:
        raise HTTPException(404, "port not exposed for this session")
    hdrs = {k: v for k, v in request.headers.items() if k.lower() not in _HOP}
    try:
        async with httpx.AsyncClient(timeout=30, trust_env=False) as c:  # upstream is in-cluster/loopback
            r = await c.request(request.method, f"{up}/{path}", params=request.query_params, headers=hdrs,
                                content=await request.body())
    except httpx.HTTPError as e:
        raise HTTPException(502, f"preview upstream unreachable: {type(e).__name__}")
    out = {k: v for k, v in r.headers.items() if k.lower() not in _HOP}
    return Response(r.content, r.status_code, out)


@app.get("/api/health")
def health():
    return {"ok": True, "model": settings.default_model, "sandbox_mode": settings.sandbox_mode,
            "worker_mode": settings.worker_mode}


@app.get("/api/v1/thinking")
def thinking_levels():
    """The five thinking depths a chat frame may send, so a client can render them without hard-coding."""
    from .agent import thinking as thinkingmod
    return {"default": thinkingmod.resolve(None).name, "modes": thinkingmod.catalogue()}


@app.get("/api/session")
def app_session(request: Request):
    requires_token = bool(settings.app_token)
    configured = (_auth_ok(request.headers, request.cookies) if requires_token
                  else request.cookies.get("mc_local_user") == "1")
    return JSONResponse({"configured": configured, "requires_token": requires_token},
                        headers={"Cache-Control": "no-store"})


@app.post("/api/session")
def enter_app_session(request: Request):
    if settings.app_token and not _auth_ok(request.headers, request.cookies):
        raise HTTPException(401, "unauthorized")
    response = JSONResponse({"configured": True}, headers={"Cache-Control": "no-store"})
    key, value = ("mc_token", settings.app_token) if settings.app_token else ("mc_local_user", "1")
    response.set_cookie(key, value, httponly=True, secure=request.url.scheme == "https",
                        samesite="strict", max_age=60 * 60 * 24 * 30)
    return response


# ---------------------------------------------------------------- distributed workers
class WorkerNodeBody(BaseModel):
    id: str
    kind: str = "http"
    endpoint: str = ""
    token: str = ""
    max_concurrency: int = 2
    tags: list[str] = []
    options: dict = {}
    insecure: bool = False
    allow_private: bool = False
    enabled: bool = True


class WorkerDispatchBody(BaseModel):
    task: str = ""
    mode: str = "agent"
    command: str = ""
    wait: bool | None = None
    timeout: float | None = None
    callback: bool = True
    runner_os: str = ""


@app.get("/api/v1/workers")
async def workers_status(health: bool = False):
    """Pool state and the last dispatches. Tokens are masked; nothing here is usable as a credential."""
    if health:
        await dw.get_pool().health_check(force=True)
    return dw.pool_status()


@app.post("/api/v1/workers/health")
async def workers_health():
    return await dw.get_pool().health_check(force=True)


@app.post("/api/v1/workers/nodes")
def workers_add_node(body: WorkerNodeBody):
    try:
        node = dw.WorkerNode.from_config(body.model_dump())
    except dw.WorkerConfigError as e:
        raise HTTPException(400, str(e))
    worker_store.save_node({"id": node.id, "kind": node.kind, "endpoint": node.endpoint, "token": node.token,
                            "max_concurrency": node.max_concurrency, "tags": list(node.tags),
                            "options": node.options, "insecure": node.insecure, "enabled": node.enabled})
    dw.reset()
    return {"ok": True, "node": node.public(), "pool": dw.get_pool().status()}


@app.delete("/api/v1/workers/nodes/{node_id}")
def workers_delete_node(node_id: str):
    worker_store.delete_node(node_id)
    dw.get_pool(refresh=True).remove(node_id)
    return {"ok": True}


@app.post("/api/v1/workers/dispatch")
async def workers_dispatch(body: WorkerDispatchBody):
    if not body.task and not body.command:
        raise HTTPException(400, "task or command is required")
    payload = dw.build_payload(body.task, mode=body.mode, command=body.command, timeout_seconds=900,
                               callback=body.callback, runner_os=body.runner_os)
    res = await dw.get_dispatcher().dispatch(body.task or body.command, payload=payload, wait=body.wait,
                                             timeout=body.timeout)
    return res.to_dict()


@app.get("/api/v1/workers/jobs/{job_id}")
def workers_job(job_id: str):
    job = worker_store.get_job(job_id)
    if not job:
        raise HTTPException(404, "no such job")
    return redact(job)


@app.post("/api/v1/workers/callback/{job_id}")
async def workers_callback(job_id: str, request: Request):
    """Async result from a remote worker. Authenticated by HMAC over the raw body, not the app token."""
    secret = settings.worker_callback_secret
    if not secret:
        raise HTTPException(503, "worker callbacks are disabled (WORKER_CALLBACK_SECRET unset)")
    raw = await request.body()
    if len(raw) > 2_000_000:
        raise HTTPException(413, "result too large")
    if not verify_signature(raw, request.headers.get("x-mc-signature", ""), secret):
        raise HTTPException(401, "bad signature")
    try:
        dw.get_pool()  # registers configured worker tokens so they are masked out of the stored result
    except Exception:
        pass
    try:
        data = json.loads(raw)
    except ValueError:
        raise HTTPException(400, "body must be JSON")
    if not isinstance(data, dict) or str(data.get("job_id") or "") != job_id:
        raise HTTPException(400, "job_id mismatch")
    job = worker_store.get_job(job_id)
    if not job:
        raise HTTPException(404, "unknown job")
    if job["status"] in ("completed", "failed"):  # idempotent replay: do not emit a second time
        return {"ok": True, "job_id": job_id, "status": job["status"], "duplicate": True}
    status = "completed" if str(data.get("status")) == "completed" else "failed"
    result = redact(data.get("result", ""))
    error = redact(str(data.get("error", "")))[:2000]
    worker_store.update_job(job_id, status=status, result=result, error=error)
    if job["session_id"]:
        from .events import streams
        await streams.get(job["session_id"]).emit("worker", redact({
            "status": status, "job_id": job_id, "session_id": job["session_id"],
            "subagent_id": job.get("subagent_id", ""), "worker_id": data.get("worker", ""),
            "kind": job.get("kind", ""), "result": result, "error": error, "late": True}))
    return {"ok": True, "job_id": job_id, "status": status}


@app.get("/api/v1/sessions")
def sessions():
    return [_task_summary(s) for s in get_db().list_sessions()]


def _task_summary(session):
    return {k: session[k] for k in ("id", "title", "status", "model_id", "created", "updated",
                                     "project_id", "pinned", "favorite", "shared", "manual_title")}


class ProjectName(BaseModel):
    name: str = Field(max_length=120)


class SessionCreate(BaseModel):
    title: str = Field(default="New task", max_length=120)
    project_id: str | None = None


class SessionPatch(BaseModel):
    title: str = Field(default="", max_length=120)
    project_id: str | None = None
    pinned: bool = False
    favorite: bool = False


def _clean_name(name: str) -> str:
    clean = keychat.sanitize(name.strip())
    if not clean:
        raise HTTPException(422, "name is required")
    return clean


@app.get("/api/v1/projects")
def projects():
    return get_db().list_projects()


@app.post("/api/v1/projects", status_code=201)
def project_create(body: ProjectName):
    return get_db().create_project(_clean_name(body.name))


@app.patch("/api/v1/projects/{pid}")
def project_rename(pid: str, body: ProjectName):
    project = get_db().rename_project(pid, _clean_name(body.name))
    if not project:
        raise HTTPException(404, "no such project")
    return project


@app.delete("/api/v1/projects/{pid}", status_code=204)
def project_delete(pid: str):
    if not get_db().delete_project(pid):
        raise HTTPException(404, "no such project")


@app.post("/api/v1/sessions", status_code=201)
def session_create(body: SessionCreate):
    db = get_db()
    try:
        sid = db.create_session(title=_clean_name(body.title), project_id=body.project_id)
    except sqlite3.IntegrityError:
        raise HTTPException(404, "no such project")
    return _task_summary(db.get_session(sid))


@app.get("/api/v1/sessions/{sid}")
def session_get(sid: str):
    session = get_db().get_session(sid)
    if not session:
        raise HTTPException(404, "no such session")
    return _task_summary(session)


@app.patch("/api/v1/sessions/{sid}")
async def session_patch(sid: str, body: SessionPatch):
    db = get_db()
    session_get(sid)
    changes = body.model_dump(exclude_unset=True)
    if "title" in changes:
        changes.update(title=_clean_name(changes["title"]), manual_title=True)
    try:
        db.update_session(sid, **changes)
    except sqlite3.IntegrityError:
        raise HTTPException(404, "no such project")
    if "title" in changes:
        await streams.get(sid).emit("title", {"title": changes["title"], "manual": True})
    return session_get(sid)


@app.delete("/api/v1/sessions/{sid}", status_code=204)
async def session_delete(sid: str):
    session_get(sid)
    get_db().delete_session(sid)
    runner = runners.pop(sid, None)
    if runner and runner.task and not runner.task.done():
        runner.task.cancel()
        await asyncio.gather(runner.task, return_exceptions=True)
    streams.drop(sid)


@app.get("/api/v1/search")
def search_tasks(q: str = Query(default="", max_length=200)):
    return get_db().search_sessions(q.strip()) if q.strip() else []


def _artifact_kind(row: dict) -> str:
    """slides | doc | website | video | image | file, for the Websites / Slides / Video views."""
    mime = (row.get("mime") or "").split(";")[0].strip().lower()
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("image/"):
        return "image"
    if mime != "text/html":
        return "file"
    try:
        path = get_db().get_file(row["id"])["path"]
        with open(path, encoding="utf-8", errors="ignore") as f:
            head = f.read(65536)
    except Exception:
        return "website"
    if '<section class="slide' in head:
        return "slides"
    if '<article class="page">' in head:
        return "doc"
    return "website"


@app.get("/api/v1/library")
def library_files():
    rows = get_db().library_files()
    for r in rows:
        r["artifact_kind"] = _artifact_kind(r)
    return rows


class FileFavorite(BaseModel):
    favorite: bool


@app.patch("/api/v1/library/{fid}")
def library_favorite(fid: str, body: FileFavorite):
    if not get_db().favorite_file(fid, body.favorite):
        raise HTTPException(404, "no such artifact")
    return {"favorite": body.favorite}


# ---------------------------------------------------------------- share links (read-only, no auth)
@app.post("/api/v1/sessions/{sid}/share")
def create_share(sid: str):
    """Mint (or return) this task's share token. Idempotent: the same token comes back until revoked,
    so re-pressing Share does not invalidate links already sent to someone."""
    db = get_db()
    s = db.get_session(sid)
    if not s:
        raise HTTPException(404, "no such session")
    tok = s.get("share_token") or sharemod.new_token()
    if not s.get("share_token"):
        db.set_share_token(sid, tok)
    path = sharemod.share_path(tok)
    base = settings.public_base_url.rstrip("/")
    return {"ok": True, "shared": True, "session_id": sid, "token": tok, "path": path,
            "url": (base + path) if base else path}


@app.delete("/api/v1/sessions/{sid}/share")
def revoke_share(sid: str):
    get_db().clear_share_token(sid)
    return {"ok": True, "shared": False, "session_id": sid}


@app.get("/api/v1/share/{token}")
def get_share(token: str):
    """Public, read-only task: masked event log + file handles. No sign-in; the token is the capability."""
    s = get_db().session_by_share_token(token)
    if not s:
        raise HTTPException(404, "share link not found or revoked")
    return sharemod.payload(s, token)


@app.get("/api/v1/share/{token}/files/{fid}")
def get_share_file(token: str, fid: str):
    from fastapi.responses import FileResponse
    s = get_db().session_by_share_token(token)
    if not s:
        raise HTTPException(404, "share link not found or revoked")
    f = get_db().get_file(fid)
    if not f or f["session_id"] != s["id"]:
        raise HTTPException(404, "no such file in this shared task")
    return FileResponse(f["path"], media_type=f["mime"], filename=f["name"], content_disposition_type="inline")


# ---------------------------------------------------------------- live view / take control
@app.get("/api/v1/sandbox/{sid}/vnc")
async def sandbox_vnc(sid: str):
    """How to watch (and drive) this task's machine right now.

    kubernetes: real noVNC over a Route (mode=novnc, url). local: no desktop exists, so mode=screenshot
    with an input_url the UI can post to. 404 when the task is not running (a sandbox lives only with it)."""
    sbx = LIVE_SANDBOXES.get(sid)
    if not sbx:
        raise HTTPException(404, "no live sandbox for this session (a computer exists only while the task runs)")
    async with personal.computer_use_lock:
        if not personal.computer_use_enabled():
            raise HTTPException(403, "Computer Use is disabled")
        runner = runners.get(sid)
        if runner and runner.takeover:
            return {"mode": "screenshot", "reason": "", "input_url": f"/api/v1/sandbox/{sid}/input"}
        return await sbx.vnc_info()


class InputBody(BaseModel):
    action: str = "screenshot"
    x: float | None = None
    y: float | None = None
    nx: float | None = None
    ny: float | None = None
    text: str | None = None
    key: str | None = None
    dy: float | None = None
    url: str | None = None


@app.post("/api/v1/sandbox/{sid}/input")
async def sandbox_input(sid: str, body: InputBody):
    """Take-control input on the live page (click / type / key / scroll / navigate / back / reload) for the
    screenshot mode. Returns the fresh screenshot so the caller can repaint immediately."""
    sbx = LIVE_SANDBOXES.get(sid)
    if not sbx:
        raise HTTPException(404, "no live sandbox for this session")
    if not personal.computer_use_enabled():
        raise HTTPException(403, "Computer Use is disabled")
    args = {k: v for k, v in body.model_dump().items() if v is not None}
    try:
        runner = runners.get(sid)
        gate = runner.takeover if runner else None
        result = await live_input(sbx, args, ToolCtx(streams.get(sid), sid, "live", None), takeover=bool(gate))
        if gate and (reason := result.get("requires_user")):
            await runner.update_takeover_reason(gate, reason)
        return result
    except (ValueError, RuntimeError) as e:
        raise HTTPException(400, str(e)[:400])


@app.post("/api/v1/sandbox/{sid}/resume")
async def sandbox_resume(sid: str):
    sbx, runner = LIVE_SANDBOXES.get(sid), runners.get(sid)
    if not sbx or not runner:
        raise HTTPException(404, "no live sandbox for this session")
    if not personal.computer_use_enabled():
        raise HTTPException(403, "Computer Use is disabled")
    try:
        ready = await runner.resume_browser(sbx)
    except RuntimeError:
        raise HTTPException(409, "could not verify the live browser state") from None
    if not ready:
        raise HTTPException(409, "human verification is still pending or no takeover is active")
    return {"ok": True}


@app.get("/api/v1/sessions/{sid}/events")
def session_events(sid: str, after: str = ""):
    return get_db().events_after(sid, parse_event_id(after))


class AddModel(BaseModel):
    api_key: str
    base_url: str | None = None
    model: str | None = None


@app.post("/api/models")
async def add_model(body: AddModel):
    try:
        cands = detect(body.api_key, body.base_url)
        prov, models = await verify(body.api_key, cands, body.base_url)
    except BadKey as e:
        raise HTTPException(400, str(e))
    try:
        rec = keychat.store_key(body.api_key, prov, models, base_url=body.base_url, model=body.model)
    except poolmod.PoolFull as e:
        raise HTTPException(409, str(e))
    return {"id": rec["id"], "provider": prov, "key_last4": rec["key_last4"], "models": rec["models"],
            "default_model": rec["default_model"]}


def _builtin_row() -> dict:
    """The model a run without a stored key really calls (config, or the managed pair when its keys are set)."""
    from .llm import managed_agent_models
    from .models import catalog
    model = managed_agent_models()[1] or settings.default_model
    prefix, _, name = model.partition("/")
    provider = "ollama" if prefix.startswith("ollama") else (prefix if name else "local")
    return {"id": "builtin", "provider": provider, "default_model": model, "label": "Local · basic",
            "name": name or model, "info": catalog.info(provider, name or model)}


@app.get("/api/models")
def list_models():
    rows = get_db().x("SELECT id,provider,base_url,key_last4,default_model,verified_at,tiers,models FROM api_keys "
                      "ORDER BY provider, created, id")
    out = [_builtin_row()]
    status = {k["id"]: k for k in poolmod.describe()}
    for r in rows:
        d = {k: r[k] for k in ("id", "provider", "key_last4", "default_model", "verified_at")}
        d["tiers"] = tiermod.row_tiers(r) or None
        d.update({k: status[r["id"]][k] for k in ("status", "last_error", "uses", "cooldown_seconds")})
        d["pool"] = poolmod.summary(r["provider"], r["base_url"])
        # pools are per endpoint; the address itself stays server-side
        d["group"] = r["provider"] + ("|" + hashlib.sha256(r["base_url"].encode()).hexdigest()[:8] if r["base_url"] else "")
        out.append(d)
    return out


@app.get("/api/models/keys")
def list_model_keys():
    """Every stored key with its pool status (last four characters only, never the key)."""
    return {"max_per_provider": poolmod.MAX_KEYS, "keys": poolmod.describe()}


@app.delete("/api/models/{model_id}")
def delete_model_key(model_id: str):
    d = poolmod.delete(model_id)
    if not d:
        raise HTTPException(404, "no such model")
    return d


class TierBody(BaseModel):
    fast: str | None = None
    balanced: str | None = None
    deep: str | None = None
    session_id: str | None = None   # the chat whose picker card this answers (so a reload shows it saved)


@app.get("/api/models/{model_id}/tiers")
def get_model_tiers(model_id: str):
    """What the picker shows for one stored key: chat models, the recommended and the saved placement."""
    d = tiermod.get(model_id)
    if not d:
        raise HTTPException(404, "no such model")
    return d


@app.put("/api/models/{model_id}/tiers")
async def put_model_tiers(model_id: str, body: TierBody):
    """Place a model on each thinking depth. With `session_id`, a `model_tiers` event is appended to that
    session so the picker card replays as saved and the header follows."""
    try:
        d = tiermod.save(model_id, body.model_dump())
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not d:
        raise HTTPException(404, "no such model")
    if body.session_id and get_db().get_session(body.session_id):
        await streams.get(body.session_id).emit("model_tiers", {
            "model_id": d["model_id"], "provider": d["provider"], "key_last4": d["key_last4"],
            "tiers": d["tiers"] or {}, "default_model": d["default_model"]})
    return d


def _ollama_up() -> bool:
    """Is the built-in local model actually running? Cached for a few seconds: one probe per run burst."""
    global _ollama_probe
    now = time.time()
    if _ollama_probe and now - _ollama_probe[0] < 20:
        return _ollama_probe[1]
    up = False
    try:
        import httpx
        with httpx.Client(trust_env=False, timeout=1.5) as c:
            up = c.get(f"{settings.ollama_base_url.rstrip('/')}/api/tags").status_code == 200
    except Exception:
        up = False
    _ollama_probe = (now, up)
    return up


_ollama_probe: tuple[float, bool] | None = None


def _builtin_substitute(thinking_mode: str | None):
    """A registered key to stand in for the local model while it is not running (scaled to 0 / booting).

    Without this, a chat that keeps the default "Local · basic" model gets three unusable replies and dies,
    which is what a scaled-down Ollama deployment looked like from the browser. Gemini-shaped keys win ties
    because the free tier answers in about a second.
    """
    if not settings.builtin_auto_route or settings.default_model == "mock":
        return None
    try:
        rows = get_db().x("SELECT * FROM api_keys WHERE default_model IS NOT NULL AND default_model != ''")
    except Exception:
        return None
    live = [r for r in rows if (poolmod.key_status(r) if hasattr(poolmod, "key_status") else "ok") == "ok"] or rows
    from .agent import thinking
    depth = thinking.resolve(thinking_mode).name
    # Speed order measured 2026-12-08 (work/fast-inference-benchmark-2026-12-08.md): Groq qwen 0.2s,
    # Cohere r7b 0.6-1.2s, the free Hoody proxy 1.9s, Gemini flash-lite 0.7s but often out of quota.
    rank = {"groq": 0, "cohere": 1, "openai_compatible": 2, "openai": 3, "gemini": 4, "openrouter": 5}
    live.sort(key=lambda r: (rank.get(r["provider"], 6), r["uses"] or 0))
    for r in live:
        model = tiermod.model_for(r, depth) or r["default_model"]
        if not model:
            continue
        return keychat.llm_model_name(r["provider"], model), {
            "api_key": crypto.dec(r["key_enc"]), "api_base": r["base_url"], "key_pool": r["provider"]}, r
    return None


def _llm_for(model_id: str | None, thinking_mode: str | None = None):
    """(LiteLLM model string, kwargs) for a stored key at this thinking depth; (None, {}) = built-in model."""
    if not model_id or model_id == "builtin":
        if not _ollama_up():
            sub = _builtin_substitute(thinking_mode)
            if sub:
                return sub[0], sub[1]
        return None, {}
    r = get_db().x("SELECT * FROM api_keys WHERE id=?", (model_id,))
    if not r:
        return None, {}
    r = r[0]
    from .agent import thinking
    model = tiermod.model_for(r, thinking.resolve(thinking_mode).name)
    # the provider's stored keys take turns per call (models/pool.py)
    return keychat.llm_model_name(r["provider"], model), {
        "api_key": crypto.dec(r["key_enc"]), "api_base": r["base_url"], "key_pool": r["provider"]}


async def _announce_key(s, sid: str, res, last4: bool = True):
    """After a key is stored: the session switches to it and the picker gets its models (never the key)."""
    get_db().update_session(sid, model_id=res.model_id)
    ev = {"model": res.model, "model_id": res.model_id, "provider": res.provider}
    if last4:
        ev["key_last4"] = res.masked[-4:]
    await s.emit("model_selected", ev)
    d = tiermod.get(res.model_id)
    if d and d["models"]:
        # a key that joined a pool starts with the pool's placement: the picker still opens once, pre-filled
        await s.emit("model_choices", {**d, "inherited": bool(d.get("tiers"))})


def _last_per_provider(results) -> list:
    """One announcement per pool: the keys of one provider share their models, so one picker is enough."""
    last = {}
    for res in results:
        if res.ok:
            last[res.provider] = res
    return list(last.values())


def _key_request(provider: str) -> dict:
    """The key form a chat shows: which provider was asked for, where a key is issued, room left in its pool."""
    d = {"provider": provider or None, "url": keychat.KEY_PAGES.get(provider), "max": poolmod.MAX_KEYS}
    if provider:
        d["pool"] = poolmod.summary(provider)
    return d


class AddKeys(BaseModel):
    text: str                        # one key or several (one per line); read once, never stored as written
    session_id: str | None = None    # the chat whose key form this answers


@app.post("/api/models/keys")
async def add_model_keys(body: AddKeys):
    """Check and store every key in `text` (up to MAX_KEYS). The reply and the chat events carry masks only."""
    keys = keychat.find_keys(body.text, explicit=True, limit=poolmod.MAX_KEYS)
    if not keys:
        raise HTTPException(400, "no API key found in that text")
    results = [await keychat.register(k) for k in keys]
    good = _last_per_provider(results)
    sid = body.session_id if body.session_id and get_db().get_session(body.session_id) else None
    if sid:
        s = streams.get(sid)
        for res in good:
            await _announce_key(s, sid, res)
        await s.emit("message", {"role": "assistant", "content": "\n".join(r.message for r in results)})
    return {"results": [{"ok": r.ok, "masked": r.masked, "provider": r.provider, "reason": r.reason,
                         "message": r.message, "model_id": r.model_id} for r in results],
            "model_id": good[-1].model_id if good else None,
            "pools": [poolmod.summary(r.provider) for r in good]}


async def _pump(ws: WebSocket, sid: str, last: int):
    s = streams.get(sid)
    q = s.subscribe()
    try:
        for f in get_db().events_after(sid, last):
            await ws.send_json(envelope(sid, f)); last = parse_event_id(f["data"]["event_id"])
        while True:
            try:
                f = await asyncio.wait_for(q.get(), 20)
            except asyncio.TimeoutError:
                await ws.send_json({"type": "ping"}); continue
            if f["event"] != "browser_frame" and parse_event_id(f["data"]["event_id"]) <= last:
                continue
            await ws.send_json(envelope(sid, f))
            if f["event"] == "status_update" and f["data"]["agent_status"] in ("completed", "error", "waiting"):
                await ws.send_json({"type": "stream_end", "session_id": sid})
    finally:
        s.unsubscribe(q)


def _start_run(sid: str, text: str, model_id: str | None, thinking_mode: str | None, *,
               files: list | None = None, disabled_tools=None, **options) -> Runner:
    model, kw = _llm_for(model_id, thinking_mode)
    r = runners[sid] = Runner(sid, model, kw, thinking_mode=thinking_mode)
    r.disabled_tools = _disabled(disabled_tools)
    if files:  # composer attachments: copied into the computer first, then named to the agent
        options["attachments"] = [uploadmod.describe(f) for f in files]
        options["context"] = "\n\n".join(x for x in (options.get("context"), uploadmod.agent_note(files)) if x)
        options["prepare"] = lambda sbx: uploadmod.stage(sbx, files)
    if model_id is not None:
        get_db().update_session(sid, model_id=model_id)
    r.task = asyncio.create_task(r.run(text, **options))
    return r


def _disabled(names) -> set[str]:
    """Tools the user switched off in the composer's connector menu (never the ones a step needs to finish)."""
    keep = {"step_complete", "message_notify", "message_ask_user", "file_read", "file_write", "shell_exec"}
    return {str(n) for n in (names or []) if isinstance(n, str)} - keep


async def _chat_message(sid: str, raw: str, model_id: str | None, thinking_mode: str | None,
                        running: Runner | None, files: list | None = None, disabled_tools=None):
    """One `chat` frame: a pasted API key is found, verified and stored before anything else runs.

    The plaintext key is never emitted, persisted or handed to a model -- only `sk-a...x9ZZ`.
      * no key        -> steer the running task, or start one with the requested thinking mode.
      * key, running  -> save/report it without ending that task; the same text is steered in masked.
      * key, idle     -> status/message/model_selected/done around it; any remaining ask then runs on the
                         newly stored model.
    """
    s, db = streams.get(sid), get_db()
    clean, keys = keychat.sanitize(raw), keychat.find_keys(raw)
    want = keychat.registration_intent(raw) if not keys else None
    if want is not None:  # "register a Gemini key": show the key form; nothing is sent to a model
        idle = running is None
        if idle:
            await s.emit("status_update", {"agent_status": "running"})
            db.update_session(sid, status="running")
        await s.emit("message", {"role": "user", "content": clean})
        await s.emit("message", {"role": "assistant", "content": (
            "아래에 키를 붙여넣으시면 확인한 뒤 저장하겠습니다." if re.search("[가-힣]", raw)
            else "Paste your key below and I'll check and save it.")})
        await s.emit("key_request", _key_request(want))
        if idle:
            await s.emit("done", {})
            await s.emit("status_update", {"agent_status": "completed"})
            db.update_session(sid, status="completed")
        return
    if not keys:
        if running is not None:
            if files:  # attachments sent while the task runs: in the computer before the note arrives
                sbx = getattr(running, "sbx", None)
                if sbx is not None:
                    await uploadmod.stage(sbx, files)
                await running.inbox.put({"text": clean, "note": uploadmod.agent_note(files),
                                         "attachments": [uploadmod.describe(f) for f in files]})
                return
            await running.inbox.put(clean)  # mid-task steering
        else:
            _start_run(sid, clean, model_id, thinking_mode, files=files, disabled_tools=disabled_tools)
        return
    if running is not None:
        await running.inbox.put(clean)
        results = await keychat.maybe_register(raw) or []
        for res in _last_per_provider(results):
            await _announce_key(s, sid, res, last4=False)
        text = "\n".join(r.message for r in results)
        if text:
            await s.emit("message", {"role": "assistant", "content": text})
        return
    await s.emit("status_update", {"agent_status": "running"})
    await s.emit("message", {"role": "user", "content": clean})
    db.update_session(sid, status="running")
    await s.emit("message", {"role": "assistant", "content": "Checking that key…"})
    results = await keychat.maybe_register(raw) or []
    saved = None
    for res in _last_per_provider(results):
        saved = res
        await _announce_key(s, sid, res)
    await s.emit("message", {"role": "assistant", "content": "\n".join(r.message for r in results)})
    ask = keychat.residual(raw)
    if saved and ask:  # the message also asked for something: do it on the key that was just saved
        _start_run(sid, ask, saved.model_id, thinking_mode)
        return
    await s.emit("done", {})
    await s.emit("status_update", {"agent_status": "completed"})
    db.update_session(sid, status="completed")


@app.websocket("/api/v1/ws/chat")
async def chat_ws(ws: WebSocket):
    if not _auth_ok(ws.headers, ws.cookies):
        await ws.close(code=4001); return
    await ws.accept()
    pumps: dict[str, asyncio.Task] = {}
    try:
        while True:
            m = await ws.receive_json()
            t, rid = m.get("type"), m.get("id")
            if t != "leave_session" and m.get("version") != 2:
                await ws.send_json({"type": "error", "error": "version must be 2", "code": 4000}); continue
            db = get_db()
            sid = m.get("session_id")
            if t in ("join_session", "chat"):
                sid = db.create_session(sid=sid)
                if not db.get_session(sid):
                    await ws.send_json({"type": "error", "error": "no such session", "code": 404})
                    continue
            last = parse_event_id(m.get("last_event_id"))
            if t in ("join_session", "chat") and sid not in pumps:
                pumps[sid] = asyncio.create_task(_pump(ws, sid, last))
            if t == "join_session":
                await ws.send_json({"type": "joined", "session_id": sid, "request_id": rid})
            elif t == "chat":
                await ws.send_json({"type": "ack", "request_id": rid, "op": "chat", "session_id": sid, "ok": True})
                r = runners.get(sid)
                busy = r if (r and r.task and not r.task.done()) else None
                model_id = m.get("model_id")
                # a replayed selection can name a key that was deleted since: the chat's own row was moved on
                if not model_id or (model_id != "builtin"
                                    and not get_db().x("SELECT 1 FROM api_keys WHERE id=?", (model_id,))):
                    model_id = (get_db().get_session(sid) or {}).get("model_id")
                files = uploadmod.resolve(sid, m.get("attachments") or [])
                await _chat_message(sid, str(m.get("message", "") or ""), model_id,
                                    m.get("thinking_mode"), busy, files=files,
                                    disabled_tools=m.get("disabled_tools"))
            elif t == "stop_session":
                r = runners.get(sid)
                if r and r.task and not r.task.done() and not r.cleaning_up:
                    r.task.cancel()
                    get_db().update_session(sid, status="completed")
                    await streams.get(sid).emit("done", {}); await streams.get(sid).emit("status_update", {"agent_status": "completed"})
                    db.update_session(sid, status="completed")
                await ws.send_json({"type": "stopped", "session_id": sid})
            elif t == "leave_session":
                p = pumps.pop(sid, None)
                if p: p.cancel()
                await ws.send_json({"type": "left", "session_id": sid})
    except WebSocketDisconnect:
        pass
    finally:
        for p in pumps.values():
            p.cancel()
