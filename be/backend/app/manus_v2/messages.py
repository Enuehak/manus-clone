import asyncio
import base64
import json
import mimetypes
import re
import shlex
import shutil
import zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit

import httpx

from ..db import get_db
from ..models.keychat import sanitize
from ..sandbox.base import K8sSandbox, LocalSandbox
from . import files, outbound, projects, skills, store
from .common import Error, invalid, obj, required, string, strings

MAX_EMBEDDED_FILE = 20_000_000


def clean_text(text):
    return re.sub(r"mc_v2_[A-Za-z0-9_-]{43}(?![A-Za-z0-9_-])", "mc_v2_[redacted]", sanitize(text))


async def remote_file(url, path):
    try:
        target, headers, extensions = await asyncio.wait_for(outbound.target(url, https_only=False), 10)
        async with asyncio.timeout(30), httpx.AsyncClient(trust_env=False, follow_redirects=False) as client:
            async with client.stream("GET", target, headers=headers, extensions=extensions) as result:
                result.raise_for_status()
                size = 0
                with path.open("xb", buffering=0) as output:
                    async for chunk in result.aiter_bytes():
                        size += len(chunk)
                        if size > MAX_EMBEDDED_FILE:
                            invalid("Attachment exceeds the file size limit")
                        files.check_storage(len(chunk), purge_expired=True)
                        if output.write(chunk) != len(chunk):
                            raise Error("internal", "Could not save attachment")
    except (httpx.HTTPError, TimeoutError):
        invalid("Could not download attachment")


async def parse(data):
    message = obj(data, "message")
    if not message or "content" not in message:
        invalid("message.content is required")
    if strings(message, "connectors"):
        raise Error("permission_denied", "Connectors are unavailable on this installation")
    skill_ids = list(dict.fromkeys(strings(message, "enable_skills") + strings(message, "force_skills")))
    references = strings(message, "task_references")
    if len(references) > 20:
        invalid("At most 20 task references are allowed")
    content = message["content"]
    if isinstance(content, str):
        content = [{"type": "text", "text": content}]
    if not isinstance(content, list) or not content:
        invalid("message.content must be text or an array of content parts")
    parts, attachments, temporary = [], [], []
    try:
        for part in content:
            if not isinstance(part, dict):
                invalid("Invalid message content part")
            kind = string(part, "type", mandatory=True, choices={"text", "file", "voice"})
            visibility = string(part, "visibility", "visible", choices={"visible", "hidden"})
            if visibility == "hidden":
                if kind == "text":
                    raise Error("permission_denied", "Hidden context requires a trusted OAuth client")
                invalid("Attachments must be visible")
            if kind == "text":
                parts.append(clean_text(string(part, "text", mandatory=True, empty=True)))
                continue
            if kind == "voice":
                raise Error("permission_denied", "Voice transcription is unavailable on this installation")
            fields = {"file_id", "file_url", "file_data"} & part.keys()
            if len(fields) != 1:
                invalid("Provide exactly one of file_id, file_url, or file_data")
            source = fields.pop()
            value = string(part, source, mandatory=True)
            guessed_mime = None
            if source == "file_id":
                upload = files.uploaded(value)
                name = files.filename(string(part, "filename", upload["filename"]))
                path = files.attachment_filepath(store.new_id("attachment"))
                temporary.append(path)
                with files.filepath(upload["id"]).open("rb") as input_file:
                    files.check_storage(upload["bytes"], purge_expired=True)
                    with path.open("xb") as output:
                        output.truncate(upload["bytes"])
                        await asyncio.to_thread(shutil.copyfileobj, input_file, output)
            else:
                if source == "file_url":
                    outbound.checked_url(value, https_only=False)
                fallback = Path(urlsplit(value).path).name if source == "file_url" else ""
                name = files.filename(string(part, "filename", fallback or "attachment.bin"))
                path = files.attachment_filepath(store.new_id("attachment"))
                temporary.append(path)
                if source == "file_url":
                    await remote_file(value, path)
                else:
                    header, sep, value = value.partition(",")
                    if not sep or not header.startswith("data:") or not header.endswith(";base64"):
                        invalid("Invalid attachment data URL")
                    guessed_mime = header[5:-7]
                    if len(value) > (MAX_EMBEDDED_FILE + 2) // 3 * 4:
                        invalid("Attachment exceeds the file size limit")
                    try:
                        binary = base64.b64decode(value, validate=True)
                    except ValueError:
                        invalid("Invalid base64 attachment")
                    if len(binary) > MAX_EMBEDDED_FILE:
                        invalid("Attachment exceeds the file size limit")
                    files.check_storage(len(binary), purge_expired=True)
                    path.write_bytes(binary)
            mime = string(part, "mime_type", guessed_mime or mimetypes.guess_type(name)[0] or "application/octet-stream")
            attachments.append((name, path, mime))
        text = "\n".join(parts)
        if not text.strip() and not attachments:
            invalid("message.content must contain text or an attachment")
        return text, attachments, temporary, skill_ids, references
    except BaseException:
        for path in temporary:
            path.unlink(missing_ok=True)
        raise


def transcript(sid):
    return "\n".join(
        f"{frame['data']['role']}: {frame['data'].get('content', '')[:2000]}"
        for frame in get_db().events_after(sid, 0)[-80:]
        if frame["event"] == "message" and frame["data"].get("role") in ("user", "assistant")
    )[-12000:]


def context(sid, meta, skill_ids, references, get_task):
    items = []
    bundles = []
    if previous := transcript(sid):
        items.append(f"Previous task conversation:\n{previous}")
    pid = meta.get("project_id")
    if pid:
        project = projects.get(pid)
        skill_ids = list(dict.fromkeys(project["skill_ids"] + skill_ids))
        if project["instruction"]:
            items.append("Project instructions:\n" + clean_text(project["instruction"]))
    for identifier in skill_ids:
        skill = required(store.get("skill", identifier), "Skill")
        if skill["project_id"] not in (None, pid):
            raise Error("not_found", "Skill not found")
        source = files.filepath(identifier)
        name, _, body, manifest_dir = skills.metadata(source)
        destination = PurePosixPath("skills", identifier)
        bundles.append((source, destination))
        items.append(f"Skill {name} (files: {destination / manifest_dir}/):\n{clean_text(body[:12000])}")
    for identifier in references:
        task = get_task(identifier)
        items.append(f"Referenced task {task['title']}:\n{transcript(task['id'])}")
    if not meta.get("interactive_mode", True):
        items.append("Non-interactive mode: do not ask the user questions; use reasonable assumptions.")
    if meta.get("locale"):
        items.append(f"Preferred locale: {meta['locale']}")
    return "\n\n".join(items), bundles


def attachment_path(index, filename):
    return f"attachments/{index}/{filename}"


async def stage(sandbox, attachments):
    for index, (name, source, _mime) in enumerate(attachments):
        with source.open("rb") as stream:
            await stage_file(sandbox, attachment_path(index, name), stream)


def backend_workspace(sandbox):
    return isinstance(sandbox, LocalSandbox) and not isinstance(sandbox, K8sSandbox)


async def stage_directory(sandbox, relative):
    if backend_workspace(sandbox):
        (Path(sandbox.workdir) / relative).mkdir(parents=True, exist_ok=True)
    elif (await sandbox.shell(f"mkdir -p {shlex.quote(str(relative))}"))["exit_code"] != 0:
        raise OSError("Could not create directory in sandbox")


async def stage_file(sandbox, relative, stream):
    if backend_workspace(sandbox):
        destination = Path(sandbox.workdir) / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("wb") as output:
            await asyncio.to_thread(shutil.copyfileobj, stream, output)
        return
    target = shlex.quote(str(relative))
    prefix = shlex.quote(str(PurePosixPath(relative).parent))
    result = await sandbox.shell(f"mkdir -p {prefix} && : > {target}")
    if result["exit_code"] != 0:
        raise OSError("Could not prepare file in sandbox")
    while block := stream.read(8192):
        encoded = base64.b64encode(block).decode()
        result = await sandbox.shell(f"printf %s {encoded} | base64 -d >> {target}")
        if result["exit_code"] != 0:
            raise OSError("Could not stage file in sandbox")


async def stage_skills(sandbox, bundles):
    for source, destination in bundles:
        with zipfile.ZipFile(source) as archive:
            for entry in skills.checked_members(archive):
                relative = destination / entry.filename
                if entry.is_dir():
                    await stage_directory(sandbox, relative)
                else:
                    with archive.open(entry) as stream:
                        await stage_file(sandbox, relative, stream)
                    if entry.create_system == 3 and (unix_mode := entry.external_attr >> 16):
                        mode = unix_mode & 0o777
                        if backend_workspace(sandbox):
                            (Path(sandbox.workdir) / relative).chmod(mode)
                        else:
                            result = await sandbox.shell(f"chmod {mode:03o} -- {shlex.quote(str(relative))}")
                            if result["exit_code"] != 0:
                                raise OSError("Could not set skill file permissions in sandbox")


def attachments_for_event(request, manifest, *, user):
    result = []
    for record in manifest:
        name, mime = record["filename"], record.get("mime_type")
        attachment = {"type": "image" if mime and mime.startswith("image/") else "file", "filename": name}
        if mime:
            attachment["content_type"] = mime
        if user:
            attachment["path"] = record["path"]
        else:
            attachment["url"], _ = files.download_url(request, record["id"], name, ttl=3600, filesystem=False)
            attachment["file_uid"] = record["id"]
        result.append(attachment)
    return result


def project_events(request, sid, frames, verbose):
    projected = []
    files_pending = []
    for frame in frames:
        data = frame["data"]
        name = frame["event"]
        value = None
        if name == "message":
            name = "user_message" if data.get("role") == "user" else "assistant_message"
            value = {"content": data.get("content", "")}
            if name == "user_message":
                value["message_type"] = "text"
                if data.get("attachments"):
                    value["attachments"] = attachments_for_event(request, data["attachments"], user=True)
            elif files_pending:
                value["attachments"] = attachments_for_event(request, files_pending, user=False)
                files_pending.clear()
        elif name in ("file_update", "artifact", "image_generated"):
            fid = data.get("file_id") or (data.get("url") or "").split("/api/v1/files/")[-1]
            artifact = get_db().get_file(fid) if fid else None
            if artifact and artifact["session_id"] == sid and not any(f["id"] == fid for f in files_pending):
                files_pending.append({"id": fid, "filename": artifact["name"], "mime_type": artifact["mime"]})
        elif name == "error":
            name, value = "error_message", {"error_type": "internal", "content": "The task could not be completed"}
        elif name == "status_update":
            status = data["agent_status"]
            status = {"completed": "stopped", "pending": "waiting"}.get(status, status)
            if data.get("user_stop"):
                projected.append({"id": data["event_id"] + "_stop", "type": "user_stop", "timestamp": data["timestamp"]})
            value = {"agent_status": status}
            if data.get("status_detail"):
                value["status_detail"] = data["status_detail"]
        elif name == "done" and "structured_output" in data:
            name, value = "structured_output_result", data["structured_output"]
        elif verbose and name == "plan":
            name, value = "plan_update", {"steps": [
                {"status": {"pending": "todo", "running": "doing", "completed": "done", "failed": "failed"}
                 .get(step["status"], "todo"), "title": step["description"], "started_at": None, "end_at": None}
                for step in data.get("steps", [])]}
        elif verbose and name == "tool":
            name, value = "tool_used", {"action_id": data["tool_call_id"], "tool": data["function"],
                                        "status": "error" if data.get("content", {}).get("error") else "success",
                                        "brief": data.get("brief", "")}
            if data["status"] == "calling":
                value = None
        elif verbose and name == "thinking":
            name, value = "explanation", {"content": data.get("text", "")}
        if value is not None:
            projected.append({"id": data["event_id"], "type": name, "timestamp": data["timestamp"], name: value})
    return projected
