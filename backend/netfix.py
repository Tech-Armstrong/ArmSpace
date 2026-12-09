"""Try IPv4 addresses before IPv6 for every outgoing connection (Cloudflare D1, Composio, Google, Azure OpenAI).

On networks where IPv6 is advertised but doesn't actually work, Python tries the IPv6 address first and waits for the
full timeout before moving on (browsers and curl switch quickly; Python doesn't). With D1 that made every database
call take up to 2 minutes and the server looked dead at startup ("Waiting for application startup."). Putting IPv4
first fixes that; IPv6 addresses stay in the list as a fallback, so IPv6-only hosts still work.

Imported first by db.py and server.py. Set PREFER_IPV4=false in .env to turn it off.
"""
import os
import socket

_original = socket.getaddrinfo


def _ipv4_first(*args, **kwargs):
    results = _original(*args, **kwargs)
    return sorted(results, key=lambda r: r[0] != socket.AF_INET)  # stable: keeps the resolver's order otherwise


if os.getenv("PREFER_IPV4", "true").strip().lower() not in {"0", "false", "no", "off"} \
        and getattr(socket.getaddrinfo, "__name__", "") != "_ipv4_first":
    socket.getaddrinfo = _ipv4_first
