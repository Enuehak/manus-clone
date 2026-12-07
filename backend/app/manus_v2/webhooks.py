import asyncio
import base64
import hashlib
import json

import httpx
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from .. import crypto
from . import outbound, store
from .common import Error, invalid, method, required, string

_jobs = set()


def signing_key():
    def create():
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        pem = key.private_bytes(serialization.Encoding.PEM,
                                serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        return crypto.enc(pem.decode()).decode()

    encrypted = store.settings_value("webhook_key", create)
    return serialization.load_pem_private_key(crypto.dec(encrypted.encode()).encode(), password=None)


def sign(url, body):
    timestamp = str(store.now())
    digest = hashlib.sha256(body).hexdigest()
    signature = signing_key().sign(f"{timestamp}.{url}.{digest}".encode(), padding.PKCS1v15(),
                                   hashes.SHA256())
    return {"X-Webhook-Timestamp": timestamp,
            "X-Webhook-Signature": base64.b64encode(signature).decode(),
            "Content-Type": "application/json"}


async def send(url, payload):
    outgoing, host, extensions = await outbound.target(url)
    body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
    async with httpx.AsyncClient(timeout=10, trust_env=False, follow_redirects=False) as client:
        async with client.stream("POST", outgoing, content=body, headers=sign(url, body) | host,
                                 extensions=extensions) as result:
            return result.is_success


async def _deliver(wid, url, payload):
    for delay in (0, 2, 8):
        if delay:
            await asyncio.sleep(delay)
        if not store.get("webhook", wid):
            return
        try:
            if await asyncio.wait_for(send(url, payload), 10):
                return
        except (Error, httpx.HTTPError, TimeoutError):
            continue


def emit(event_type, detail, event_id=None):
    payload = {"event_id": event_id or store.new_id(event_type), "event_type": event_type,
               "task_detail": detail}
    for hook in store.entries("webhook"):
        if hook["status"] == "active":
            job = asyncio.create_task(_deliver(hook["id"], hook["url"], payload))
            _jobs.add(job)
            job.add_done_callback(_jobs.discard)


@method("webhook.create", "POST", 40)
async def register(_request, data, _key):
    url = string(data, "url", mandatory=True)
    if len(url) > 2048:
        invalid("Webhook URL is too long")
    outbound.checked_url(url)
    try:
        ok = await asyncio.wait_for(send(url, {"event_id": store.new_id("ping"), "event_type": "ping"}), 10)
    except (httpx.HTTPError, TimeoutError):
        ok = False
    if not ok:
        invalid("Webhook endpoint must respond with HTTP 2xx")
    wid = store.new_id("wh")
    hook = store.put("webhook", wid, {"id": wid, "url": url, "status": "active", "created_at": store.now()})
    return {"webhook": hook}


@method("webhook.list", "GET")
async def list_hooks(_request, _data, _key):
    return {"data": store.entries("webhook")}


@method("webhook.delete", "POST", 40)
async def delete(_request, data, _key):
    required(store.take("webhook", string(data, "webhook_id", mandatory=True)), "Webhook")
    return {}


@method("webhook.publicKey", "GET")
async def public_key(_request, _data, _key):
    key = signing_key().public_key().public_bytes(serialization.Encoding.PEM,
                                                  serialization.PublicFormat.SubjectPublicKeyInfo)
    return {"public_key": key.decode(), "algorithm": "RSA-SHA256"}
