"""Deployment pipelines. Steps are built-in actions only, never shell commands, so a pipeline
submitted over the API cannot run arbitrary code on the host."""
import time

from .checks import http_check, tcp_check

MAX_WAIT = 5.0


def _step(action: str, args: dict) -> tuple[bool, str]:
    if action == "echo":
        return True, str(args.get("message", ""))[:200]
    if action == "wait":
        s = min(float(args.get("seconds", 0)), MAX_WAIT)
        time.sleep(s)
        return True, f"waited {s}s"
    if action == "http_get":
        r = http_check(str(args.get("url", "")), int(args.get("expect", 200)), 3.0)
        return r["ok"], r["detail"]
    if action == "tcp_check":
        r = tcp_check(str(args.get("target", "")), 3.0)
        return r["ok"], r["detail"]
    if action == "fail":
        return False, str(args.get("message", "forced failure"))[:200]
    return False, f"unknown action {action}"


ACTIONS = {"echo", "wait", "http_get", "tcp_check", "fail"}


def validate(p: dict) -> None:
    if not isinstance(p.get("stages"), list) or not p["stages"]:
        raise ValueError("pipeline needs a non-empty 'stages' list")
    for s in p["stages"] + p.get("rollback", []):
        if s.get("action") not in ACTIONS:
            raise ValueError(f"unknown action {s.get('action')}; allowed: {sorted(ACTIONS)}")


def run(p: dict) -> dict:
    validate(p)
    log, status = [], "succeeded"
    failed_stage = None
    for s in p["stages"]:
        t0 = time.monotonic()
        ok, detail = _step(s["action"], s.get("args", {}))
        log.append({"stage": s.get("name", s["action"]), "ok": ok, "detail": detail,
                    "ms": round((time.monotonic() - t0) * 1000)})
        if not ok:
            status, failed_stage = "failed", s.get("name", s["action"])
            break
    if status == "failed":
        for s in p.get("rollback", []):
            ok, detail = _step(s["action"], s.get("args", {}))
            log.append({"stage": "rollback:" + s.get("name", s["action"]), "ok": ok, "detail": detail, "ms": 0})
        if p.get("rollback"):
            status = "rolled_back"
    return {"status": status, "failed_stage": failed_stage, "log": log}
