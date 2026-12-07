import base64
import hashlib
import json
import logging
import time
from fastapi import Request
from fastapi.responses import JSONResponse

from . import store

log = logging.getLogger(__name__)
methods = {}
STATUS = {"unauthenticated": 401, "invalid_argument": 400, "not_found": 404,
          "permission_denied": 403, "rate_limited": 429, "internal": 500,
          "already_exists": 409, "resource_exhausted": 429}
COUNTERS = {"project.detail": "project.list", "project.update": "project.create",
            "project.addFile": "project.deleteFile"}


class Error(Exception):
    def __init__(self, code, message):
        self.code = code
        super().__init__(message)


def invalid(message):
    raise Error("invalid_argument", message)


def required(resource, label):
    if resource is None:
        raise Error("not_found", f"{label} not found")
    return resource


def method(name, http_method, limit=100):
    def decorate(handler):
        methods[name] = (http_method, limit, handler)
        return handler
    return decorate


def key_digest(key):
    return hashlib.sha256(key.encode()).hexdigest()


def identity():
    return store.settings_value("user", lambda: {"user_id": store.new_id("user"), "name": "Local user"})


def response(data=None, error=None):
    wrapper = {"ok": error is None, "request_id": store.new_id("req")}
    if error:
        wrapper["error"] = {"code": error.code, "message": str(error)}
        return JSONResponse(wrapper, STATUS[error.code], headers={"Cache-Control": "no-store"})
    return JSONResponse(wrapper | data, headers={"Cache-Control": "no-store"})


def enforce_rate(user, endpoint, limit):
    bucket = COUNTERS.get(endpoint, endpoint)
    now = time.time()
    db = store.db()
    db.x("""CREATE TABLE IF NOT EXISTS manus_rate_hits (user_id TEXT, bucket TEXT, occurred REAL)""")
    db.x("""CREATE INDEX IF NOT EXISTS manus_rate_window ON manus_rate_hits(user_id,bucket,occurred)""")
    db.x("DELETE FROM manus_rate_hits WHERE user_id=? AND bucket=? AND occurred<=?", (user, bucket, now - 60))
    accepted = db.x("""INSERT INTO manus_rate_hits SELECT ?,?,? WHERE
        (SELECT count(*) FROM manus_rate_hits WHERE user_id=? AND bucket=? AND occurred>?)<?
        RETURNING occurred""", (user, bucket, now, user, bucket, now - 60, limit))
    if not accepted:
        code = ("resource_exhausted" if endpoint in {"skill.upload", "project.addFile", "project.deleteFile"}
                else "rate_limited")
        raise Error(code, "Rate limit exceeded. Please retry after a short backoff.")


async def dispatch(name, request: Request):
    try:
        key = request.headers.get("x-manus-api-key")
        principal = store.get("api_key", key_digest(key)) if key else None
        if principal is None or request.headers.get("authorization"):
            raise Error("unauthenticated", "A valid x-manus-api-key is required")
        spec = methods.get(name)
        if spec is None:
            raise Error("not_found", "Method not found")
        http_method, limit, handler = spec
        if request.method != http_method:
            invalid(f"{name} requires {http_method}")
        user = identity()
        enforce_rate(user["user_id"], name, limit)
        if http_method == "POST":
            try:
                data = await request.json()
            except (ValueError, UnicodeError):
                invalid("Expected a JSON object")
            if not isinstance(data, dict):
                invalid("Expected a JSON object")
        else:
            data = dict(request.query_params)
            if "status" in data:
                data["status"] = request.query_params.getlist("status")
        return response(await handler(request, data, principal))
    except Error as exc:
        return response(error=exc)
    except Exception as exc:
        log.error("Manus v2 %s failed: %s", name if name in methods else "unknown", type(exc).__name__)
        return response(error=Error("internal", "Internal server error"))


def string(data, key, default=None, *, mandatory=False, choices=None, empty=False):
    if key not in data and not mandatory:
        return default
    value = data.get(key)
    if not isinstance(value, str) or (not empty and not value.strip()):
        invalid(f"{key} must be a {'nonempty ' if not empty else ''}string")
    if choices and value not in choices:
        invalid(f"Invalid {key}")
    return value


def flag(data, key, default=False, *, query=False):
    if key not in data:
        return default
    value = data[key]
    if isinstance(value, bool):
        return value
    if query and value in ("true", "false"):
        return value == "true"
    invalid(f"{key} must be a boolean")


def strings(data, key):
    value = data.get(key, [])
    if not isinstance(value, list) or not all(isinstance(x, str) and x.strip() for x in value):
        invalid(f"{key} must be an array of strings")
    return value


def obj(data, key, default=None):
    if key not in data:
        return default
    value = data[key]
    if not isinstance(value, dict):
        invalid(f"{key} must be an object")
    return value


def page(rows, data, *, key, scope, default=20, maximum=100, reverse=True):
    raw_limit = data.get("limit", str(default))
    if not raw_limit.isascii() or not raw_limit.isdecimal() or len(raw_limit) > 3:
        invalid("Invalid limit")
    limit = int(raw_limit)
    if not 1 <= limit <= maximum:
        invalid(f"limit must be between 1 and {maximum}")
    binding = hashlib.sha256(json.dumps([scope, reverse], sort_keys=True).encode()).hexdigest()[:20]
    rows = sorted(rows, key=key, reverse=reverse)
    if "cursor" in data:
        try:
            cursor = data["cursor"]
            if len(cursor) > 256:
                raise ValueError
            marker, values = json.loads(base64.b64decode(cursor + "=" * (-len(cursor) % 4),
                                                         altchars=b"-_", validate=True))
            if marker != binding or not isinstance(values, list):
                raise ValueError
            boundary = tuple(values)
            rows = [r for r in rows if (key(r) < boundary if reverse else key(r) > boundary)]
        except (ValueError, TypeError, UnicodeError):
            invalid("Invalid cursor")
    current = rows[:limit]
    more = len(rows) > limit
    result = {"has_more": more}
    if more:
        token = json.dumps([binding, key(current[-1])], separators=(",", ":")).encode()
        result["next_cursor"] = base64.urlsafe_b64encode(token).decode().rstrip("=")
    return current, result


def base_url(request):
    from ..config import settings
    return (settings.public_base_url or str(request.base_url)).rstrip("/")
