import shutil
import time

from . import files, store
from .common import Error, invalid, method, page, required, string, strings


def get(project_id):
    return required(store.get("project", project_id), "Project")


def resources(project_id):
    return [f for f in store.entries("project_file") if f["project_id"] == project_id]


@method("project.create", "POST", 40)
async def create(_request, data, _key):
    pid = store.new_id("proj")
    now = store.now()
    project = {"id": pid, "name": string(data, "name", mandatory=True),
               "instruction": string(data, "instruction", "", empty=True),
               "connector_ids": [], "skill_ids": [], "created_at": now, "updated_at": now}
    return {"project": store.put("project", pid, project)}


@method("project.list", "GET")
async def list_projects(_request, _data, _key):
    return {"data": sorted(store.entries("project"), key=lambda p: (p["created_at"], p["id"]), reverse=True)}


@method("project.detail", "GET")
async def detail(_request, data, _key):
    return {"project": get(string(data, "project_id", mandatory=True))}


@method("project.update", "POST", 40)
async def update(_request, data, _key):
    pid = string(data, "project_id", mandatory=True)
    project = get(pid)
    if not {"name", "instruction", "connector_ids", "skill_ids"} & data.keys():
        invalid("At least one updatable field is required")
    for key in ("name", "instruction"):
        if key in data:
            project[key] = string(data, key, empty=key == "instruction")
    if "connector_ids" in data and strings(data, "connector_ids"):
        raise Error("permission_denied", "Connectors are unavailable on this installation")
    if "skill_ids" in data:
        ids = strings(data, "skill_ids")
        for sid in ids:
            skill = required(store.get("skill", sid), "Skill")
            if skill["project_id"] not in (None, pid):
                raise Error("not_found", "Skill not found")
        project["skill_ids"] = ids
    project["updated_at"] = store.now()
    return {"project": store.put("project", pid, project)}


@method("project.addFile", "POST", 30)
async def add_file(_request, data, _key):
    pid = string(data, "project_id", mandatory=True)
    get(pid)
    source = files.uploaded(string(data, "file_id", mandatory=True))
    name = (files.filename(string(data, "filename"), extension=True)
            if "filename" in data else source["filename"])
    if len(resources(pid)) >= 199:
        raise Error("resource_exhausted", "A project may contain at most 199 resources")
    fid = store.new_id("pf")
    shutil.copyfile(files.filepath(source["id"]), files.filepath(fid))
    record = {"id": fid, "project_id": pid, "filename": name,
              "bytes": str(source["bytes"]), "created_at": str(store.now()), "added": time.time()}
    store.put("project_file", fid, record)
    return {"file": show_file(record)}


def show_file(record):
    return {k: record[k] for k in ("id", "filename", "bytes", "created_at")}


@method("project.listFiles", "GET")
async def list_files(_request, data, _key):
    pid = string(data, "project_id", mandatory=True)
    get(pid)
    rows, pagination = page(resources(pid), data, scope=["project.listFiles", pid],
                            key=lambda r: (r["added"], r["id"]), maximum=200)
    return {"data": [show_file(r) for r in rows]} | pagination


@method("project.deleteFile", "POST", 30)
async def delete_file(_request, data, _key):
    pid, fid = (string(data, k, mandatory=True) for k in ("project_id", "file_id"))
    get(pid)
    record = store.get("project_file", fid)
    if not record or record["project_id"] != pid:
        raise Error("not_found", "Project file not found")
    store.take("project_file", fid)
    files.filepath(fid).unlink(missing_ok=True)
    return {}
