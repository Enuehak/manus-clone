"""Secret handling for distributed workers.

Rules this module enforces:
  * no worker credential ever reaches a log line, an event payload or an API response unmasked;
  * tokens are stored encrypted (Fernet, see app.crypto) and only decrypted in memory when a request
    is actually made to that worker;
  * worker -> backend callbacks are authenticated with an HMAC-SHA256 over the raw body, compared in
    constant time, so a leaked job id alone grants nothing.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import re
from typing import Any
from urllib.parse import urlsplit, urlunsplit

MASK = "***"

# Keys whose values must never be echoed back.
SECRET_KEYS = {"token", "api_key", "apikey", "secret", "password", "authorization", "auth", "cookie",
               "worker_callback_secret", "github_token", "key", "key_enc", "client_secret"}
# Value shapes that look like credentials wherever they appear (even inside free text).
SECRET_VALUE_PATTERNS = [
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{16,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{8,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{12,}"),
]


def mask_secret(value: Any, keep: int = 4) -> str:
    """'ghp_abcdefghijklmnop' -> 'ghp_***mnop'. Never raises, never returns the input unchanged
    unless it is too short to be a usable secret (short values are fully masked)."""
    if value is None:
        return ""
    s = str(value)
    if not s:
        return ""
    if len(s) <= keep + 2:
        return MASK
    prefix = ""
    m = re.match(r"^(gh[pousr]_|github_pat_|sk-|xox[abprs]-|AIza)", s)
    if m:
        prefix = m.group(1)
    body = s[len(prefix):]
    tail = body[-keep:] if len(body) > keep else ""
    return f"{prefix}{MASK}{tail}"


def redact_text(text: str) -> str:
    if not isinstance(text, str):
        return text
    for pat in SECRET_VALUE_PATTERNS:
        text = pat.sub(lambda m: mask_secret(m.group(0)), text)
    for s in list(_KNOWN):
        if s and s in text:
            text = text.replace(s, mask_secret(s))
    return text


# Values the process already holds as credentials. Registered by WorkerNode.from_config / build_pool so
# that a token echoed back by a remote worker (stdout, an error string, a result) is masked too, not
# only values sitting under a key named "token".
_KNOWN: "set[str]" = set()


def register_secret(value: Any) -> None:
    s = str(value or "")
    if len(s) < 8:
        return
    _KNOWN.add(s)
    while len(_KNOWN) > 200:  # bounded: these live for the process lifetime
        _KNOWN.pop()


def forget_secrets() -> None:
    _KNOWN.clear()


def redact(obj: Any, _depth: int = 0) -> Any:
    """Recursively scrub a JSON-able structure. Values under secret-looking keys become a mask;
    credential-shaped strings anywhere are masked in place."""
    if _depth > 8:
        return MASK
    if isinstance(obj, dict):
        out = {}
        for k, v in obj.items():
            if str(k).lower() in SECRET_KEYS:
                out[k] = mask_secret(v) if v else ""
            else:
                out[k] = redact(v, _depth + 1)
        return out
    if isinstance(obj, (list, tuple)):
        return [redact(v, _depth + 1) for v in obj]
    if isinstance(obj, str):
        return redact_text(obj)
    if isinstance(obj, bytes):
        return MASK
    return obj


def dumps_redacted(obj: Any) -> str:
    return json.dumps(redact(obj), ensure_ascii=False, default=str)


# ------------------------------------------------------------------ callback signatures
def sign_body(body: bytes, secret: str) -> str:
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def verify_signature(body: bytes, header: str, secret: str) -> bool:
    if not secret or not header:
        return False
    h = header.strip()
    expected = sign_body(body, secret)
    return hmac.compare_digest(h, expected)


# ------------------------------------------------------------------ endpoint policy
def endpoint_allowed(url: str, allow_insecure: bool = False, allow_private: bool = False) -> bool:
    """Worker endpoints come from operator config, not from the model. Still: credentials travel to
    them, so https is required unless the operator explicitly marks the node insecure (a LAN/tailnet
    address behind a firewall) or it is loopback."""
    try:
        u = urlsplit(url)
    except ValueError:
        return False
    if u.scheme not in ("http", "https") or not u.hostname:
        return False
    if u.scheme == "https":
        return True
    host = u.hostname.lower()
    if host in ("localhost", "127.0.0.1", "::1"):
        return True
    if allow_insecure:
        return True
    return allow_private and _is_private_host(host)


def _is_private_host(host: str) -> bool:
    import ipaddress
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private or ip.is_loopback or ip.is_link_local


def public_endpoint(url: str) -> str:
    """Endpoint without credentials/query/fragment, for logging and status responses."""
    try:
        u = urlsplit(url)
    except ValueError:
        return MASK
    host = u.hostname or ""
    if u.port:
        host = f"{host}:{u.port}"
    return urlunsplit((u.scheme, host, u.path.rstrip("/"), "", ""))


def callback_url_for(job_id: str) -> str:
    base = (settings_callback_base() or "").rstrip("/")
    if not base:
        return ""
    if not endpoint_allowed(base + "/x", allow_insecure=False):
        return ""
    return f"{base}/api/v1/workers/callback/{job_id}"


def settings_callback_base() -> str:
    from ..config import settings
    return settings.worker_callback_base or settings.public_base_url
