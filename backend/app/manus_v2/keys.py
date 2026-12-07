import secrets

from fastapi import APIRouter, Request

from ..config import settings
from . import store
from .common import Error, key_digest, response, string

router = APIRouter(prefix="/api/manus-v2/keys")


def authorize(request):
    token = settings.app_token
    if not token:
        raise Error("permission_denied", "Configure APP_TOKEN before managing API keys")
    supplied = request.headers.get("authorization") or f"Bearer {request.cookies.get('mc_token', '')}"
    if not secrets.compare_digest(supplied.encode(), f"Bearer {token}".encode()):
        raise Error("unauthenticated", "App authentication required")
    origin = request.headers.get("origin")
    expected = settings.public_base_url or str(request.base_url)
    if origin and origin.rstrip("/") != expected.rstrip("/"):
        raise Error("permission_denied", "Cross-origin key management is not allowed")


@router.post("")
async def create_key(request: Request):
    try:
        authorize(request)
        try:
            data = await request.json()
        except (ValueError, UnicodeError):
            raise Error("invalid_argument", "Expected a JSON object") from None
        if not isinstance(data, dict):
            raise Error("invalid_argument", "Expected a JSON object")
        name = string(data, "name", mandatory=True)
        if len(name) > 100:
            raise Error("invalid_argument", "Key name must be at most 100 characters")
        if len(store.entries("api_key")) >= 50:
            raise Error("invalid_argument", "At most 50 API keys are allowed")
        key = "mc_v2_" + secrets.token_urlsafe(32)
        metadata = {"id": store.new_id("key"), "name": name, "created_at": store.now()}
        store.put("api_key", key_digest(key), metadata)
        return response({"key": key, "api_key": metadata})
    except Error as exc:
        return response(error=exc)


@router.get("")
async def list_keys(request: Request):
    try:
        authorize(request)
        return response({"data": store.entries("api_key")})
    except Error as exc:
        return response(error=exc)


@router.delete("/{key_id}")
async def revoke_key(key_id: str, request: Request):
    try:
        authorize(request)
        store.db().x("DELETE FROM manus_resources WHERE kind='api_key' AND json_extract(data,'$.id')=?",
                     (key_id,))
        return response({})
    except Error as exc:
        return response(error=exc)
