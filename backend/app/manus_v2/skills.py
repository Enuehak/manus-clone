import asyncio
import shutil
import stat
import zipfile
from pathlib import PurePosixPath, PureWindowsPath

import yaml

from . import files, projects, store
from .common import Error, flag, identity, invalid, method, required, string

MAX_ARCHIVE = 8 * 1024**2
MAX_UNZIPPED = 32 * 1024**2


def checked_members(archive):
    members = archive.infolist()
    if not any(not e.is_dir() for e in members) or sum(e.file_size for e in members) > MAX_UNZIPPED:
        invalid("Invalid ZIP size or empty skill archive")
    for e in members:
        p = PurePosixPath(e.filename)
        if (p.is_absolute() or PureWindowsPath(e.filename).drive or "\\" in e.filename
                or ".." in p.parts or stat.S_ISLNK(e.external_attr >> 16)):
            invalid("Invalid skill archive entry path")
    return members


def metadata(path):
    try:
        with zipfile.ZipFile(path) as archive:
            members = checked_members(archive)
            manifest = next((e for e in members if not e.is_dir()
                             and PurePosixPath(e.filename).name == "SKILL.md"
                             and len(PurePosixPath(e.filename).parts) <= 2), None)
            if manifest is None:
                invalid("SKILL.md must be at the ZIP root or one directory deep")
            try:
                lines = archive.read(manifest).decode("utf-8").splitlines()
            except (UnicodeError, OSError, RuntimeError, zipfile.BadZipFile):
                raise Error("internal", "Unable to read SKILL.md") from None
    except zipfile.BadZipFile:
        invalid("Skill package must be a ZIP archive")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        invalid("SKILL.md requires YAML front matter")
    try:
        info = yaml.safe_load("\n".join(lines[1:lines.index("---", 1)]))
    except yaml.YAMLError:
        invalid("Invalid SKILL.md front matter")
    if not isinstance(info, dict):
        invalid("Invalid SKILL.md front matter")
    name = string(info, "name", mandatory=True).strip()
    if len(name) > 128:
        raise Error("internal", "SKILL.md name exceeds 128 characters")
    description = string(info, "description", "", empty=True)
    body = "\n".join(lines[lines.index("---", 1) + 1:]).strip()
    return name, description[:1000], body, PurePosixPath(manifest.filename).parent


def show(skill):
    return {k: skill[k] for k in ("id", "name", "description", "owner_type", "creator_info",
                                  "created_at", "updated_at")}


@method("skill.list", "GET")
async def list_skills(_request, data, _key):
    pid = string(data, "project_id")
    scope = string(data, "scope", choices={"team"})
    if scope and pid:
        invalid("scope and project_id cannot be combined")
    if scope:
        raise Error("permission_denied", "This account is not a team member")
    if pid:
        projects.get(pid)
    return {"data": [show(r) for r in store.entries("skill") if r["project_id"] in (None, pid)]}


@method("skill.detail", "GET")
async def detail(request, data, _key):
    skill = required(store.get("skill", string(data, "skill_id", mandatory=True)), "Skill")
    filename = skill["filename"]
    url, expires = files.download_url(request, skill["id"], filename)
    return {"skill": show(skill), "download_info": {"download_url": url, "filename": filename,
                                                     "expires_at": str(expires)}}


@method("skill.upload", "POST", 10)
async def upload(_request, data, _key):
    pid = string(data, "project_id")
    scope = string(data, "scope", "project" if pid else "personal",
                   choices={"personal", "project", "team"})
    if (scope == "project") != bool(pid):
        invalid("project_id is required only for project scope")
    if scope == "team":
        raise Error("permission_denied", "This account is not a team member")
    if pid:
        projects.get(pid)
    overwrite = flag(data, "overwrite")
    source = files.uploaded(string(data, "file_id", mandatory=True))
    if source["bytes"] > MAX_ARCHIVE:
        invalid("Skill package exceeds 8 MiB")
    path = files.filepath(source["id"])
    name, description, _, _ = await asyncio.to_thread(metadata, path)
    group = [s for s in store.entries("skill") if s["project_id"] == pid]
    existing = next((s for s in group if s["name"] == name), None)
    if existing and not overwrite:
        raise Error("already_exists", "A skill with this name already exists")
    if not existing and len(group) >= 500:
        raise Error("resource_exhausted", "This scope already contains 500 skills")
    sid = existing["id"] if existing else store.new_id("skill")
    dest = files.filepath(sid)
    if existing and path.read_bytes() == dest.read_bytes():
        return {"skill": show(existing), "created": False}
    shutil.copyfile(path, dest)
    now = store.now()
    skill = {"id": sid, "name": name, "description": description, "owner_type": scope,
             "project_id": pid, "filename": source["filename"], "creator_info": identity(),
             "created_at": existing["created_at"] if existing else now, "updated_at": now}
    return {"skill": show(store.put("skill", sid, skill)), "created": not existing}
