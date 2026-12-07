import asyncio
import re
from collections import defaultdict, deque
from pathlib import Path

from .. import share
from ..agent.loop import USER_CANCELLATION, runners
from ..db import get_db
from ..events import streams
from . import agents, files, messages, pending, projects, store, structured, webhooks
from .common import Error, base_url, flag, identity, invalid, method, obj, page, required, string, strings

_queued = defaultdict(deque)
_locks = {}
_monitors = set()
PROFILE = re.compile(r"(?:(?:manus-)?\d+(?:\.\d+)+(?:-([\w-]+))?|([\w-]+))")
MODES = {"standard": "balanced", "lite": "fast", "max": "deep", "max-medium": "deep",
         "max-high": "deep", "max-extra": "deep", "max-ultra": "deep"}


def profile(data, fallback="standard"):
    raw = string(data, "agent_profile", fallback, empty=True) or "standard"
    if raw == "flex":
        raise Error("permission_denied", "Manus Flex is unavailable on this installation")
    match = PROFILE.fullmatch(raw)
    canonical = next((m for m in match.groups() if m), "standard") if match else None
    if canonical not in MODES:
        invalid("Invalid agent_profile")
    return canonical


def task_id(data):
    identifier = string(data, "task_id", mandatory=True)
    return agents.default()["task_id"] if identifier == agents.DEFAULT_TASK else identifier


def get(identifier):
    sid = agents.default()["task_id"] if identifier == agents.DEFAULT_TASK else identifier
    return required(get_db().get_session(sid), "Task")


def meta_for(sid):
    return store.get("task", sid) or {}


def busy(sid):
    runner = runners.get(sid)
    return runner if runner and runner.task and not runner.task.done() else None


def lock(sid):
    loop = asyncio.get_running_loop()
    current = _locks.get(sid)
    if not current or current[0] is not loop:
        current = _locks[sid] = (loop, asyncio.Lock())
    return current[1]


def task_url(request, sid):
    return f"{base_url(request)}/#/task/{sid}"


def details(request, session):
    sid = session["id"]
    visibility = "public" if session.get("shared") else "private"
    result = {"task_id": sid, "task_title": session["title"], "task_url": task_url(request, sid),
              "share_visibility": visibility}
    if visibility == "public" and session.get("share_token"):
        result["share_url"] = base_url(request) + share.share_path(session["share_token"])
    return result


def status_for(session):
    if session.get("deleted_at"):
        return "deleted"
    return {"pending": "waiting", "completed": "stopped"}.get(session["status"], session["status"])


def task_show(request, session, meta):
    bits = details(request, session)
    owner = identity()
    sid = session["id"]
    result = {"id": sid, "status": status_for(session), "created_at": int(session["created"]),
              "updated_at": int(session["updated"]), "last_activity_at": int(session["updated"]),
              "title": session["title"], "task_type": "project" if meta.get("project_id") else "standard",
              "share_visibility": bits["share_visibility"], "task_url": bits["task_url"],
              "agent_profile": meta.get("agent_profile", "standard"), "is_archived": meta.get("is_archived", False),
              "has_running_background_jobs": bool(get_db().x(
                  "SELECT 1 FROM worker_jobs WHERE session_id=? AND status IN ('running','pending','queued','dispatched') LIMIT 1",
                  (sid,))),
              "is_unread": False, "owner": {"id": owner["user_id"], "name": owner["name"]}}
    for k in ("project_id", "created_by_api_key"):
        if meta.get(k):
            result[k] = meta[k]
    if session.get("deleted_at"):
        fields = ("id", "status", "created_at", "updated_at", "task_type", "task_url")
        return {k: result[k] for k in fields} | {"deleted_at": session["deleted_at"], "title": "",
                                                "share_visibility": ""}
    return result


def visibility(data, default=None):
    mode = string(data, "share_visibility", default, choices={"public", "private", "team"})
    if mode == "team":
        raise Error("permission_denied", "This account is not a team member")
    return mode


def set_share(sid, value):
    db = get_db()
    if value == "private":
        db.clear_share_token(sid)
    if value == "public":
        s = db.get_session(sid)
        db.set_share_token(sid, s.get("share_token") or share.new_token())


def create_options(data):
    execution = obj(data, "execution_environment")
    if execution is not None:
        kind = string(execution, "kind", "device" if "device_id" in execution else "sandbox",
                      choices={"sandbox", "device"})
        if kind == "sandbox" and any(k in execution for k in ("device_id", "working_directory", "worktree")):
            invalid("Device options require a device execution environment")
        if kind == "device":
            string(execution, "device_id", mandatory=True)
            raise Error("permission_denied", "Device execution is unavailable on this installation")
    if obj(data, "website") is not None:
        raise Error("permission_denied", "Website integration is unavailable on this installation")
    if obj(data, "client_capabilities"):
        raise Error("permission_denied", "Addon capabilities are unavailable on this installation")
    flag(data, "clear_connectors")


def webhook_details(request, session):
    result = details(request, session)
    return {k: result[k] for k in ("task_id", "task_title", "task_url")}


def cleanup(turn):
    for path in turn["temporary"]:
        path.unlink(missing_ok=True)


def clear_queue(sid):
    for turn in _queued.pop(sid, ()):
        cleanup(turn)


def clear_inputs(sid):
    for _, source, _ in store.take("task_inputs", sid) or ():
        (files.attachment_dir() / source).unlink(missing_ok=True)


async def prepared_turn(request, sid, data, meta):
    text, attachments, temporary, skill_ids, references = await messages.parse(data)
    try:
        context, bundles = await asyncio.to_thread(messages.context, sid, meta, skill_ids, references, get)
        pid = meta.get("project_id")
        project_attachments = [(f["filename"], files.filepath(f["id"]), None)
                               for f in projects.resources(pid)] if pid else []
        return {"request": request, "text": text, "context": context, "attachments": attachments,
                "project_attachments": project_attachments, "bundles": bundles,
                "temporary": temporary, "meta": meta}
    except BaseException:
        for path in temporary:
            path.unlink(missing_ok=True)
        raise


def launch(sid, turn):
    from ..main import _start_run

    request, meta = turn["request"], turn["meta"]
    shape = meta.get("structured_output_schema")
    start_seq = get_db().max_seq(sid)
    previous = store.get("task_inputs", sid) or []
    staged = ([(name, files.retained_attachment_filepath(source), mime) for name, source, mime in previous]
              + turn["attachments"] + turn["project_attachments"])
    rows = [{"filename": name, "path": messages.attachment_path(i, name), "mime_type": mime}
            for i, (name, _path, mime) in enumerate(staged)]
    context = turn["context"]
    if rows:
        context += "\n\nFiles in the task workspace:\n" + "\n".join(row["path"] for row in rows)

    async def prepare(sandbox):
        await messages.stage(sandbox, staged)
        if turn["attachments"]:
            store.put("task_inputs", sid, previous + [
                [name, path.name, mime] for name, path, mime in turn["attachments"]
            ])
            turn["temporary"].clear()
        await messages.stage_skills(sandbox, turn["bundles"])

    async def extract(llm, summary):
        return await structured.extract(llm, summary, shape)

    session = get(sid)
    store.take("pending", sid)
    runner = _start_run(
        sid, turn["text"] or "Review the attached files.", session.get("model_id"), MODES[meta["agent_profile"]],
        context=context, prepare=prepare, extract=extract if shape is not None else None,
        explicit_title=meta.get("explicit_title"), attachments=rows[len(previous):],
        interactive=meta.get("interactive_mode", True),
    )
    get_db().update_session(sid, status="running")
    job = asyncio.create_task(monitor(sid, runner, turn, start_seq, request))
    _monitors.add(job)
    job.add_done_callback(_monitors.discard)


async def monitor(sid, runner, turn, start_seq, request):
    try:
        await runner.task
    except asyncio.CancelledError:
        return
    finally:
        cleanup(turn)
    async with lock(sid):
        session = get_db().get_session(sid)
        if not session or runners.get(sid) is not runner:
            return
        current = session["status"]
        if current == "completed" and not _queued.get(sid):
            clear_inputs(sid)
        if current in ("completed", "waiting"):
            frames = get_db().events_after(sid, start_seq)
            assistant = next((e["data"] for e in reversed(frames)
                              if e["event"] == "message" and e["data"].get("role") == "assistant"), {})
            final = next((e["data"] for e in reversed(frames) if e["event"] == "done"), {})
            detail = webhook_details(request, session)
            detail |= {"message": assistant.get("content", ""), "stop_reason": "finish" if current == "completed" else "ask",
                       "attachments": [
                           {"file_name": f["name"], "size_bytes": f["size"],
                            "url": files.download_url(request, f["id"], f["name"], ttl=3600, filesystem=False)[0]}
                           for f in get_db().list_files(sid)]}
            if current == "waiting" and not store.get("pending", sid) and assistant.get("event_id"):
                detail["question_expectation"] = {"event_id": assistant["event_id"], "options": [],
                                                  "selection_mode": "single", "response_method": "send_message"}
            if "structured_output" in final:
                detail["structured_output"] = final["structured_output"]
            webhooks.emit("task_stopped", detail)
        if current in ("completed", "error") and _queued.get(sid):
            queue = _queued[sid]
            next_turn = queue.popleft()
            if not queue:
                _queued.pop(sid, None)
            next_turn["context"] += "\n\nPrevious task conversation:\n" + messages.transcript(sid)
            store.put("task", sid, next_turn["meta"])
            launch(sid, next_turn)


@method("task.create", "POST", 10)
async def create(request, data, key):
    create_options(data)
    sid = store.new_id("task")
    pid = string(data, "project_id")
    if pid:
        projects.get(pid)
    mode = visibility(data, "private")
    title = string(data, "title")
    if title:
        title = messages.clean_text(title)
    async_title = flag(data, "async_title")
    meta = {"created_by_api_key": {"id": key["id"], "name": key["name"]}, "project_id": pid,
            "hidden": flag(data, "hide_in_task_list"), "interactive_mode": flag(data, "interactive_mode", True),
            "locale": string(data, "locale"), "agent_profile": profile(data),
            "structured_output_schema": structured.schema(data), "explicit_title": title}
    turn = await prepared_turn(request, sid, data, meta)
    try:
        initial = title or ("New task" if async_title else turn["text"][:60].strip() or "New task")
        get_db().create_session(initial, sid=sid)
        store.put("task", sid, meta)
        set_share(sid, mode)
        session = get(sid)
        webhooks.emit("task_created", webhook_details(request, session))
        launch(sid, turn)
        return details(request, session)
    except BaseException:
        cleanup(turn)
        raise


@method("task.detail", "GET")
async def detail(request, data, _key):
    sid = task_id(data)
    return {"task": task_show(request, get(sid), meta_for(sid))}


@method("task.list", "GET")
async def list_tasks(request, data, _key):
    sort = string(data, "sort", "created_at", choices={"created_at", "last_activity"})
    order = string(data, "order", "desc", choices={"asc", "desc"})
    if sort == "last_activity" and order != "desc":
        invalid("last_activity requires descending order")
    scope = string(data, "scope", "all", choices={"all", "standard", "project", "agent_subtask"})
    project_id = string(data, "project_id")
    agent_id = string(data, "agent_id")
    if scope == "agent_subtask":
        agents.get(string(data, "agent_id", mandatory=True))
    elif agent_id:
        invalid("agent_id requires scope=agent_subtask")
    if scope == "project" and not project_id:
        invalid("project_id requires a value for scope=project")
    activity_filters = {"status", "owner_ids", "owned_only", "participant_id", "keyword", "is_favorite", "is_shared"}
    if sort != "last_activity" and data.keys() & activity_filters:
        invalid("These filters require sort=last_activity")
    statuses = strings(data, "status")
    if not set(statuses) <= {"waiting", "running", "stopped", "error"}:
        invalid("Invalid task status")
    options = {key: flag(data, key, None, query=True)
               for key in ("include_deleted", "is_archived", "owned_only", "is_shared", "is_favorite")}
    keyword = string(data, "keyword", "", empty=True).casefold()
    oauth = string(data, "oauth_client_id")
    key_id = string(data, "api_key_id")
    if oauth and key_id:
        invalid("oauth_client_id and api_key_id cannot be combined")
    owner_ids = request.query_params.getlist("owner_ids")
    participant = string(data, "participant_id")
    rows = []
    if scope != "agent_subtask" and not oauth and not options["is_favorite"]:
        sessions = [dict(r) for r in get_db().x("SELECT * FROM sessions")]
        if options["include_deleted"]:
            sessions += store.entries("deleted_task")
        local_id = identity()["user_id"]
        for session in sessions:
            meta = session.get("meta", meta_for(session["id"]))
            if sort == "created_at" and not meta.get("created_by_api_key"):
                continue
            if meta.get("hidden") and sort == "last_activity" and not session.get("deleted_at"):
                continue
            kind = "project" if meta.get("project_id") else "standard"
            if scope not in ("all", kind) or (project_id and meta.get("project_id") != project_id):
                continue
            if owner_ids and local_id not in owner_ids or participant and participant != local_id:
                continue
            if key_id and meta.get("created_by_api_key", {}).get("id") != key_id:
                continue
            if statuses and status_for(session) not in statuses:
                continue
            if options["is_shared"] is not None and bool(session["shared"]) != options["is_shared"]:
                continue
            archive_filter = options["is_archived"]
            if archive_filter is None and sort == "last_activity":
                archive_filter = False
            if archive_filter is not None and meta.get("is_archived", False) != archive_filter:
                continue
            if keyword and keyword not in session["title"].casefold():
                continue
            rows.append((session, meta))
    field = "updated" if sort == "last_activity" else "created"
    scope_key = ["task.list", sorted((k, v) for k, v in request.query_params.multi_items()
                                     if k not in ("limit", "cursor", "order"))]
    batch, pagination = page(rows, data, key=lambda item: (item[0][field], item[0]["id"]),
                             scope=scope_key, reverse=order == "desc")
    return {"data": [task_show(request, session, meta) for session, meta in batch]} | pagination


async def cancel(sid):
    runner = busy(sid)
    if runner:
        runner.task.cancel(USER_CANCELLATION)
        await asyncio.gather(runner.task, return_exceptions=True)


@method("task.stop", "POST", 40)
async def stop(_request, data, _key):
    sid = task_id(data)
    async with lock(sid):
        session = get(sid)
        if busy(sid) or session["status"] in ("pending", "running", "waiting"):
            await cancel(sid)
            clear_queue(sid)
            store.take("pending", sid)
            get_db().update_session(sid, status="stopped")
            await streams.get(sid).emit("done", {})
            await streams.get(sid).emit("status_update", {"agent_status": "completed", "user_stop": True})
    return {}


@method("task.update", "POST", 40)
async def update(request, data, _key):
    sid = task_id(data)
    get(sid)
    meta = meta_for(sid)
    mode = visibility(data)
    if not any(k in data for k in ("title", "share_visibility", "enable_visible_in_task_list", "is_archived")):
        invalid("At least one updatable field is required")
    title = string(data, "title")
    if "enable_visible_in_task_list" in data:
        meta["hidden"] = not flag(data, "enable_visible_in_task_list")
    if "is_archived" in data:
        meta["is_archived"] = flag(data, "is_archived")
    if title:
        meta["explicit_title"] = messages.clean_text(title)
        get_db().update_session(sid, title=meta["explicit_title"])
        await streams.get(sid).emit("title", {"title": meta["explicit_title"]})
    store.put("task", sid, meta)
    set_share(sid, mode)
    return details(request, get(sid))


@method("task.delete", "POST", 40)
async def delete(request, data, _key):
    sid = task_id(data)
    async with lock(sid):
        session = get(sid)
        if busy(sid) or session["status"] == "running":
            invalid("Stop the task before deleting it")
        default = store.get("settings", "default_agent")
        if default and sid == default["task_id"]:
            raise Error("permission_denied", "An agent's main task cannot be deleted")
        meta = meta_for(sid)
        store.put("deleted_task", sid, session | {"deleted_at": store.now(), "meta": meta})
        clear_queue(sid)
        clear_inputs(sid)
        store.take("pending", sid)
        store.take("task", sid)
        db = get_db()
        for f in db.list_files(sid):
            artifact = db.get_file(f["id"])
            Path(artifact["path"]).unlink(missing_ok=True)
        db.delete_session(sid)
        streams.drop(sid)
        runners.pop(sid, None)
        if meta.get("created_by_api_key"):
            webhooks.emit("task_deleted", webhook_details(request, session))
    return {"id": sid, "deleted": True}


@method("task.sendMessage", "POST", 10)
async def send(request, data, _key):
    sid = task_id(data)
    get(sid)
    delivery = string(data, "delivery_mode", "interrupt", choices={"interrupt", "steer", "queue"})
    flag(data, "clear_connectors")
    async with lock(sid):
        get(sid)
        meta = meta_for(sid)
        meta["agent_profile"] = profile(data, meta.get("agent_profile", "standard"))
        meta["structured_output_schema"] = structured.schema(data, meta.get("structured_output_schema"))
        turn = await prepared_turn(request, sid, data, meta)
        try:
            runner = busy(sid)
            if runner and delivery == "queue":
                if len(_queued[sid]) >= 5:
                    invalid("The task message queue is full")
                _queued[sid].append(turn)
            elif runner and delivery == "steer" and not (
                turn["attachments"] or turn["project_attachments"]
                or {"agent_profile", "structured_output_schema"} & data.keys()
                or {"enable_skills", "force_skills", "task_references"} & data["message"].keys()
            ):
                await runner.inbox.put(turn["text"])
                store.put("task", sid, meta)
                cleanup(turn)
            else:
                if runner:
                    delivery = "interrupt"
                    await cancel(sid)
                    clear_queue(sid)
                store.put("task", sid, meta)
                launch(sid, turn)
        except BaseException:
            cleanup(turn)
            raise
    return {"task_id": sid, "delivery_mode": delivery, "status": "delivered"}


@method("task.listMessages", "GET")
async def list_messages(request, data, _key):
    sid = task_id(data)
    get(sid)
    order = string(data, "order", "desc", choices={"desc", "asc"})
    verbose = flag(data, "verbose", query=True)
    start = string(data, "start_event_id")
    string(data, "slides_format", choices={"html", "pptx"})
    string(data, "markdown_format", choices={"markdown", "pdf", "docx"})
    flag(data, "include_cover", query=True)
    if data.get("slides_format") == "pptx" or data.get("markdown_format") in ("pdf", "docx") or data.get("include_cover") == "true":
        raise Error("permission_denied", "Requested attachment conversion is unavailable")
    if start and "cursor" in data:
        invalid("start_event_id cannot be combined with cursor")
    frames = get_db().events_after(sid, 0)
    events = messages.project_events(request, sid, frames, verbose)
    sequence = {e["id"]: i for i, e in enumerate(events)}
    if start:
        if start not in sequence:
            raise Error("not_found", "Event not found")
        position = sequence[start]
        events = events[position:] if order == "asc" else events[:position + 1]
    batch, pagination = page(events, data, scope=["task.listMessages", sid, verbose], default=50,
                             maximum=200, key=lambda e: (sequence[e["id"]], e["id"]), reverse=order == "desc")
    return {"task_id": sid, "messages": batch} | pagination


@method("task.confirmAction", "POST", 40)
async def confirm(request, data, _key):
    sid = task_id(data)
    event = string(data, "event_id", mandatory=True)
    decision = obj(data, "input", {})
    async with lock(sid):
        get(sid)
        text = pending.consume(sid, event, decision)
        meta = meta_for(sid)
        meta.setdefault("agent_profile", "standard")
        await cancel(sid)
        turn = await prepared_turn(request, sid, {"message": {"content": text}}, meta)
        launch(sid, turn)
    return {"task_id": sid, "confirmed": True}
