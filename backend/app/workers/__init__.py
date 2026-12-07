"""Distributed worker layer: GitHub Actions, HTTP/VPS and ssh workers with a safe local fallback.

Import surface used elsewhere:
    from app.workers import distributed as dw
    dw.dispatch_enabled(), dw.get_dispatcher(), dw.build_payload(), dw.pool_status()
The transports (github, http_worker, ssh_worker) and the worker-side server (vps_server) are imported
lazily so the backend never needs `uvicorn`/`fastapi` extras that a VPS worker has.
"""
from .distributed import (  # noqa: F401
    Dispatcher, DispatchResult, WorkerNode, WorkerPool, build_payload, build_pool, dispatch_enabled,
    get_dispatcher, get_pool, parse_pool, pool_status, reset,
)
from .errors import WorkerConfigError, WorkerError, WorkerTimeout  # noqa: F401
from .security import mask_secret, redact, sign_body, verify_signature  # noqa: F401

__all__ = ["Dispatcher", "DispatchResult", "WorkerNode", "WorkerPool", "build_payload", "build_pool",
           "dispatch_enabled", "get_dispatcher", "get_pool", "parse_pool", "pool_status", "reset",
           "WorkerError", "WorkerTimeout", "WorkerConfigError", "mask_secret", "redact",
           "sign_body", "verify_signature"]
