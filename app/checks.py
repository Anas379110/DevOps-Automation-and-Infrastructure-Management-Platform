"""Health checks: real HTTP and TCP probes with timeouts."""
import socket
import time
import urllib.request
from urllib.parse import urlparse


def http_check(url: str, expect: int = 200, timeout: float = 3.0) -> dict:
    t0 = time.monotonic()
    try:
        with urllib.request.urlopen(url, timeout=timeout) as r:
            code = r.status
    except urllib.error.HTTPError as e:
        code = e.code
    except Exception as e:
        return {"ok": False, "detail": f"{type(e).__name__}", "ms": round((time.monotonic() - t0) * 1000)}
    return {"ok": code == expect, "detail": f"status {code}", "ms": round((time.monotonic() - t0) * 1000)}


def tcp_check(target: str, timeout: float = 3.0) -> dict:
    t0 = time.monotonic()
    u = urlparse("//" + target)
    try:
        with socket.create_connection((u.hostname, u.port), timeout=timeout):
            pass
    except Exception as e:
        return {"ok": False, "detail": f"{type(e).__name__}", "ms": round((time.monotonic() - t0) * 1000)}
    return {"ok": True, "detail": "connected", "ms": round((time.monotonic() - t0) * 1000)}


def run_check(check: dict | None) -> dict:
    if not check:
        return {"ok": True, "detail": "no check defined", "ms": 0}
    t = check.get("type")
    if t == "http":
        return http_check(check.get("target", ""), int(check.get("expect", 200)))
    if t == "tcp":
        return tcp_check(check.get("target", ""))
    return {"ok": False, "detail": f"unknown check type {t}", "ms": 0}
