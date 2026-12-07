import base64
import hmac
import json
import logging
import os
import secrets
import shutil
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response

from ..config import settings
from . import store
from .common import Error, base_url, invalid, key_digest, method, response, string

router = APIRouter(prefix="/v2")
log = logging.getLogger(__name__)
MAX_FILE = 512_000_000
MAX_STORAGE = 10_000_000_000
BLOCKED = {".exe", ".sh", ".bat", ".dmg", ".cmd", ".ps1", ".msi", ".com", ".scr",
           ".vbs", ".js", ".jar", ".app", ".apk", ".dll", ".so", ".py", ".php", ".rb"}


def filename(value, *, extension=False):
    ext = Path(value).suffix.lower()
    if (not 1 <= len(value) <= 255 or value in {".", ".."}
            or any(c in "/\\?#" or ord(c) < 32 or ord(c) == 127 for c in value)
            or ext in BLOCKED or (extension and not ext)):
        invalid("Invalid filename or prohibited file type")
    return value


def storage_dir():
    return Path(settings.data_dir) / "manus-v2-files"


def private_storage_dir(directory):
    root = storage_dir()
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    if directory != root:
        directory.mkdir(mode=0o700, exist_ok=True)
    return directory


def filepath(identifier):
    return private_storage_dir(storage_dir()) / identifier


def attachment_dir():
    namespace = store.settings_value("attachment_namespace", lambda: store.new_id("db"))
    return storage_dir() / namespace


def attachment_filepath(identifier):
    return private_storage_dir(attachment_dir()) / identifier


def retained_attachment_filepath(identifier, *, directory=None):
    namespaced = (attachment_dir() if directory is None else directory) / identifier
    legacy = storage_dir() / identifier
    return legacy if not namespaced.exists() and legacy.is_file() else namespaced


def retained_attachment_ids():
    return {source for inputs in store.entries("task_inputs") for _, source, _ in inputs}


def uploaded(fid):
    record = store.get("upload", fid)
    if not record or record["status"] != "uploaded" or record["expires"] <= store.now():
        invalid("file_id must reference an uploaded, unexpired file")
    return record


def migrate_attachment(legacy, destination):
    try:
        os.link(legacy, destination)
        return
    except OSError:
        pass
    with NamedTemporaryFile(dir=destination.parent, prefix="attachment_migration_", delete=False) as output:
        temporary = Path(output.name)
    try:
        shutil.copyfile(legacy, temporary)
        temporary.replace(destination)
    finally:
        temporary.unlink(missing_ok=True)


def remove_orphaned_attachments():
    root = storage_dir()
    if not root.is_dir():
        return
    directory = attachment_dir()
    retained = retained_attachment_ids()
    for source in retained:
        legacy = root / source
        try:
            if legacy.is_file() and not (directory / source).exists():
                migrate_attachment(legacy, attachment_filepath(source))
        except OSError as exc:
            log.warning("Could not migrate legacy attachment %s (errno %s)", legacy.name, exc.errno)
    for path in directory.glob("attachment_*"):
        if path.name not in retained:
            try:
                path.unlink(missing_ok=True)
            except OSError as exc:
                log.warning("Could not remove orphaned attachment %s (errno %s)", path.name, exc.errno)


def check_storage(additional_bytes, *, purge_expired=False):
    now = store.now()
    active = 0
    for record in store.entries("upload"):
        if record["status"] != "uploaded":
            continue
        if purge_expired and record["expires"] <= now:
            filepath(record["id"]).unlink(missing_ok=True)
            store.take("upload", record["id"])
        else:
            active += record["bytes"]
    directory = attachment_dir()
    paths = set(directory.glob("attachment_*"))
    paths.update(retained_attachment_filepath(source, directory=directory) for source in retained_attachment_ids())
    for path in paths:
        try:
            active += path.stat().st_size
        except FileNotFoundError:
            continue
    if active + additional_bytes > MAX_STORAGE:
        raise Error("resource_exhausted", "Account upload quota exceeded")


def public_file(record):
    return {k: record[k] for k in ("id", "filename", "status", "created_at")}


@method("file.upload", "POST", 40)
async def upload(request, data, _key):
    name = filename(string(data, "filename", mandatory=True))
    fid = store.new_id("file")
    secret = secrets.token_urlsafe(32)
    now = store.now()
    record = store.put("upload", fid, {"id": fid, "filename": name, "status": "pending",
                                       "created_at": str(now), "expires": now + 180,
                                       "token_hash": key_digest(secret)})
    return {"file": public_file(record), "upload_url": f"{base_url(request)}/v2/upload/{fid}/{secret}",
            "upload_expires_at": str(record["expires"])}


@router.put("/upload/{fid}/{token}")
async def put_content(fid: str, token: str, request: Request):
    request.scope["path"] = "/v2/upload/[redacted]"
    record = store.get("upload", fid)
    if (not record or record["status"] != "pending" or record["expires"] <= store.now()
            or not secrets.compare_digest(key_digest(token), record["token_hash"])):
        return response(error=Error("permission_denied", "Invalid or expired upload URL"))
    path = filepath(fid)
    try:
        output = path.open("xb")
    except FileExistsError:
        return response(error=Error("invalid_argument", "Upload is already in progress"))
    total = 0
    try:
        with output:
            async for chunk in request.stream():
                total += len(chunk)
                if total > MAX_FILE:
                    invalid("File exceeds the upload size limit")
                output.write(chunk)
        now = store.now()
        check_storage(total, purge_expired=True)
        record.update(status="uploaded", bytes=total, expires=now + 48 * 3600)
        del record["token_hash"]
        store.put("upload", fid, record)
    except Error as exc:
        path.unlink(missing_ok=True)
        return response(error=exc)
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    return Response(status_code=200)


def download_key():
    return bytes.fromhex(store.settings_value("download_key", lambda: secrets.token_hex(32)))


def download_url(request, key, name, *, ttl=180, filesystem=True):
    expires = store.now() + ttl
    payload = json.dumps([key, name, expires, filesystem], separators=(",", ":")).encode()
    token = base64.urlsafe_b64encode(payload + hmac.digest(download_key(), payload, "sha256")).decode().rstrip("=")
    return f"{base_url(request)}/v2/download/{token}", expires


@router.get("/download/{token}")
def get_content(token: str, request: Request):
    from ..db import get_db
    request.scope["path"] = "/v2/download/[redacted]"
    try:
        if len(token) > 3300:
            raise ValueError
        decoded = base64.b64decode(token + "=" * (-len(token) % 4), altchars=b"-_", validate=True)
        payload, signature = decoded[:-32], decoded[-32:]
        if not hmac.compare_digest(signature, hmac.digest(download_key(), payload, "sha256")):
            raise ValueError
        key, name, expires, filesystem = json.loads(payload)
        if expires <= store.now():
            raise ValueError
    except (ValueError, UnicodeError):
        return response(error=Error("not_found", "Download not found or expired"))
    if filesystem:
        path = filepath(key)
    else:
        artifact = get_db().get_file(key)
        path = Path(artifact["path"]) if artifact else None
    if path is None or not path.is_file():
        return response(error=Error("not_found", "File not found"))
    return FileResponse(path, filename=name, media_type="application/octet-stream",
                        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"})
