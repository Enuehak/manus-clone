from fastapi import APIRouter, Request

from . import agents, files, keys, projects, skills, tasks, webhooks
from .common import dispatch, identity, method, methods

router = APIRouter(on_startup=[files.remove_orphaned_attachments])
router.include_router(keys.router)
router.include_router(files.router)


@method("user.me", "GET")
async def me(_request, _data, _key):
    return identity()


def endpoint(name):
    async def handler(request: Request):
        return await dispatch(name, request)
    return handler


for name, (http_method, _, _) in methods.items():
    router.add_api_route(f"/v2/{name}", endpoint(name), methods=[http_method], name=name)


@router.api_route("/v2/{name}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
async def unknown(name: str, request: Request):
    return await dispatch(name, request)
