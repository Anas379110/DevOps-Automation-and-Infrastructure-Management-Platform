import os
import threading
import time

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse, PlainTextResponse

from . import pipeline, planner
from .checks import run_check
from .store import Store

store = Store(os.environ.get("DB_PATH", ":memory:"))
apply_lock = threading.Lock()
app = FastAPI(title="DevOps Automation and Infrastructure Management Platform")
STARTED = time.time()
COUNTERS = {"plans": 0, "applies": 0, "pipelines_run": 0, "pipelines_failed": 0}


def _desired(spec: dict) -> list[dict]:
    try:
        return planner.validate(spec)
    except planner.SpecError as e:
        raise HTTPException(422, str(e))


def _substitute_origin(spec: dict, request: Request) -> dict:
    """Replace the __ORIGIN__ placeholder in check targets with this server's origin."""
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme)
    origin = f"{scheme}://{request.url.netloc}"
    for r in spec.get("resources", []):
        c = r.get("check")
        if isinstance(c, dict) and isinstance(c.get("target"), str):
            c["target"] = c["target"].replace("__ORIGIN__", origin)
    return spec


@app.get("/health")
def health():
    return {"status": "ok", "uptime_s": round(time.time() - STARTED, 1)}


@app.post("/plan")
def make_plan(spec: dict, request: Request):
    spec = _substitute_origin(spec, request)
    COUNTERS["plans"] += 1
    actions = planner.plan(_desired(spec), store.current())
    summary = {a: sum(1 for x in actions if x["action"] == a) for a in ("create", "update", "delete", "noop")}
    return {"summary": summary, "actions": actions}


@app.post("/apply")
def apply(spec: dict, request: Request):
    """Apply the plan in dependency order. A resource whose dependency failed its check is skipped."""
    spec = _substitute_origin(spec, request)
    desired = _desired(spec)
    with apply_lock:
        actions = planner.plan(desired, store.current())
        by_name = {r["name"]: r for r in desired}
        results, failed = [], set()
        for a in actions:
            n = a["name"]
            if a["action"] == "noop":
                results.append({**a, "result": "unchanged"})
                continue
            if a["action"] == "delete":
                store.delete(n)
                results.append({**a, "result": "deleted"})
                continue
            r = by_name[n]
            if any(d in failed for d in r["depends_on"]):
                failed.add(n)
                results.append({**a, "result": "skipped", "reason": "a dependency failed its check"})
                continue
            store.put(r)
            chk = run_check(r["check"])
            if not chk["ok"]:
                failed.add(n)
            results.append({**a, "result": "applied" if chk["ok"] else "check_failed", "check": chk})
        COUNTERS["applies"] += 1
        store.record("apply", {"results": results})
    return {"results": results}


@app.get("/state")
def state():
    cur, ver = store.current(), store.versions()
    return {"resources": [{**v, "version": ver.get(k, 1)} for k, v in sorted(cur.items())]}


@app.get("/drift")
def drift():
    """Run each resource's check now and report the ones that fail."""
    out = []
    for n, r in sorted(store.current().items()):
        c = run_check(r.get("check"))
        out.append({"name": n, "kind": r["kind"], **c})
    return {"drifted": [o["name"] for o in out if not o["ok"]], "checks": out}


@app.get("/inventory", response_class=PlainTextResponse)
def inventory():
    cur = list(store.current().values())
    return planner.to_ansible_inventory(cur)


@app.post("/pipelines/run")
def run_pipeline(p: dict):
    try:
        res = pipeline.run(p)
    except ValueError as e:
        raise HTTPException(422, str(e))
    COUNTERS["pipelines_run"] += 1
    if res["status"] != "succeeded":
        COUNTERS["pipelines_failed"] += 1
    store.record("pipeline", {"name": p.get("name", "unnamed"), **res})
    return res


@app.get("/history")
def history(limit: int = 20):
    return {"events": store.history(min(max(limit, 1), 100))}


@app.get("/metrics", response_class=PlainTextResponse)
def metrics():
    lines = [f"devops_resources {len(store.current())}"]
    lines += [f"devops_{k}_total {v}" for k, v in COUNTERS.items()]
    lines.append(f"devops_uptime_seconds {round(time.time() - STARTED, 1)}")
    return "\n".join(lines) + "\n"


@app.get("/", response_class=HTMLResponse)
def dashboard(request: Request):
    origin = f"{request.url.scheme}://{request.url.netloc}"
    return DASH.replace("__ORIGIN__", origin)


DASH = """<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>DevOps Automation Platform</title>
<style>body{font:15px system-ui,sans-serif;margin:0;background:#0f1419;color:#e6edf3}main{max-width:980px;margin:0 auto;padding:20px}
h1{font-size:20px}h2{font-size:15px;margin:22px 0 8px;color:#9fb3c8}textarea{width:100%;box-sizing:border-box;height:190px;background:#161b22;color:#e6edf3;border:1px solid #30363d;border-radius:6px;padding:8px;font:13px ui-monospace,monospace}
button{background:#238636;color:#fff;border:0;border-radius:6px;padding:8px 14px;margin:6px 6px 0 0;font-size:14px}button.s{background:#30363d}
pre{background:#161b22;border:1px solid #30363d;border-radius:6px;padding:10px;overflow:auto;max-height:300px;font-size:12.5px}
.row{display:flex;gap:8px;flex-wrap:wrap}.k{background:#161b22;border:1px solid #30363d;border-radius:6px;padding:8px 12px}</style></head><body><main>
<h1>DevOps Automation and Infrastructure Management</h1>
<div class="row" id="kp"></div>
<h2>Desired state (JSON)</h2><textarea id="spec">{"resources":[
 {"name":"db","kind":"database","config":{"engine":"sqlite"}},
 {"name":"api","kind":"service","depends_on":["db"],"config":{"port":8080},"check":{"type":"http","target":"__ORIGIN__/health"}},
 {"name":"worker","kind":"service","depends_on":["db","api"],"config":{"replicas":2}}
]}</textarea>
<button id="bp">Plan</button><button id="ba">Apply</button><button class="s" id="bd">Check drift</button><button class="s" id="bi">Inventory</button><button class="s" id="bs">State</button>
<h2>Result</h2><pre id="out">Press Plan to see what would change.</pre>
<script>
const $=id=>document.getElementById(id);
async function call(m,u,b){const r=await fetch(u,{method:m,headers:{'content-type':'application/json'},body:b});const t=await r.text();try{return JSON.stringify(JSON.parse(t),null,2)}catch(e){return t}}
const spec=()=>$('spec').value;
$('bp').onclick=async()=>{$('out').textContent=await call('POST','/plan',spec())};
$('ba').onclick=async()=>{$('out').textContent=await call('POST','/apply',spec());kp()};
$('bd').onclick=async()=>{$('out').textContent=await call('GET','/drift')};
$('bi').onclick=async()=>{$('out').textContent=await call('GET','/inventory')};
$('bs').onclick=async()=>{$('out').textContent=await call('GET','/state')};
async function kp(){const m=await (await fetch('/metrics')).text();$('kp').innerHTML=m.trim().split('\\n').map(l=>{const[a,b]=l.split(' ');return '<div class="k">'+a.replace('devops_','')+': <b>'+b+'</b></div>'}).join('')}
kp();
</script></main></body></html>"""
