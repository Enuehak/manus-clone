import asyncio
import ipaddress
import socket
from urllib.parse import urlsplit

import httpx

from .common import invalid


def checked_url(url, *, https_only=True):
    try:
        u = urlsplit(url)
        schemes = ("https",) if https_only else ("http", "https")
        if (u.scheme not in schemes or not u.hostname or u.username is not None or u.fragment
                or u.port == 0 or any(ord(c) <= 32 or ord(c) == 127 for c in url)):
            raise ValueError
        return httpx.URL(url)
    except (ValueError, httpx.InvalidURL):
        scheme = "HTTPS" if https_only else "HTTP(S)"
        invalid(f"A public {scheme} URL without credentials or fragments is required")


async def target(url, *, https_only=True):
    u = checked_url(url, https_only=https_only)
    try:
        port = u.port or (443 if u.scheme == "https" else 80)
        results = await asyncio.get_running_loop().getaddrinfo(u.raw_host.decode(), port,
                                                              type=socket.SOCK_STREAM)
        addresses = [ipaddress.ip_address(row[4][0]) for row in results]
    except (OSError, ValueError):
        invalid("URL host could not be resolved")
    if not addresses or any(not ip.is_global or ip.is_multicast for ip in addresses):
        invalid("URL must resolve to a public address")
    return u.copy_with(host=str(addresses[0])), {"Host": u.netloc.decode()}, {
        "sni_hostname": u.raw_host.decode()
    }
