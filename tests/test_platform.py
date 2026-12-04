import http.server
import threading

import pytest
from fastapi.testclient import TestClient

from app import planner, pipeline
from app.main import app, store

client = TestClient(app)


@pytest.fixture(autouse=True)
def clean():
    for n in list(store.current()):
        store.delete(n)
    yield


def res(name, deps=(), **kw):
    return {"name": name, "kind": kw.pop("kind", "service"), "depends_on": list(deps), **kw}


def test_topological_order_respects_dependencies():
    r = planner.validate({"resources": [res("web", ["api"]), res("api", ["db"]), res("db", kind="database")]})
    assert planner.order(r) == ["db", "api", "web"]


def test_cycle_is_rejected():
    with pytest.raises(planner.SpecError, match="cycle"):
        planner.validate({"resources": [res("a", ["b"]), res("b", ["a"])]})


def test_unknown_dependency_and_duplicates_rejected():
    with pytest.raises(planner.SpecError, match="unknown"):
        planner.validate({"resources": [res("a", ["zzz"])]})
    with pytest.raises(planner.SpecError, match="duplicate"):
        planner.validate({"resources": [res("a"), res("a")]})


def test_plan_create_update_delete_noop():
    d1 = planner.validate({"resources": [res("db", kind="database"), res("api", ["db"], config={"port": 1})]})
    cur = {r["name"]: r for r in d1}
    d2 = planner.validate({"resources": [res("db", kind="database"), res("api", ["db"], config={"port": 2}), res("new")]})
    acts = {a["name"]: a for a in planner.plan(d2, cur)}
    assert acts["db"]["action"] == "noop"
    assert acts["api"]["action"] == "update" and acts["api"]["changed"] == ["config"]
    assert acts["new"]["action"] == "create"
    d3 = planner.validate({"resources": [res("db", kind="database")]})
    assert [a["action"] for a in planner.plan(d3, cur) if a["name"] == "api"] == ["delete"]


def test_deletes_run_in_reverse_dependency_order():
    cur = {r["name"]: r for r in planner.validate({"resources": [res("db", kind="database"), res("api", ["db"]), res("web", ["api"])]})}
    acts = planner.plan([], cur)
    assert [a["name"] for a in acts] == ["web", "api", "db"]


def test_api_plan_apply_is_idempotent():
    spec = {"resources": [res("db", kind="database"), res("api", ["db"], config={"port": 9})]}
    p = client.post("/plan", json=spec).json()
    assert p["summary"]["create"] == 2
    a = client.post("/apply", json=spec).json()
    assert [r["result"] for r in a["results"]] == ["applied", "applied"]
    p2 = client.post("/plan", json=spec).json()
    assert p2["summary"] == {"create": 0, "update": 0, "delete": 0, "noop": 2}
    st = client.get("/state").json()["resources"]
    assert {r["name"]: r["version"] for r in st} == {"db": 1, "api": 1}
    spec["resources"][1]["config"]["port"] = 10
    client.post("/apply", json=spec)
    assert {r["name"]: r["version"] for r in client.get("/state").json()["resources"]}["api"] == 2


def test_failed_check_skips_dependents_and_drift_reports_it():
    spec = {"resources": [
        res("up", check={"type": "tcp", "target": "127.0.0.1:1"}),
        res("child", ["up"]),
    ]}
    out = client.post("/apply", json=spec).json()["results"]
    assert out[0]["result"] == "check_failed"
    assert out[1]["result"] == "skipped"
    assert client.get("/drift").json()["drifted"] == ["up"]


def test_http_check_against_real_server_and_drift_clears():
    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b"ok")
        def log_message(self, *a): pass
    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}/"
    spec = {"resources": [res("svc", check={"type": "http", "target": url})]}
    assert client.post("/apply", json=spec).json()["results"][0]["result"] == "applied"
    assert client.get("/drift").json()["drifted"] == []
    srv.shutdown(); srv.server_close()
    assert client.get("/drift").json()["drifted"] == ["svc"]


def test_pipeline_success_and_rollback():
    ok = client.post("/pipelines/run", json={"name": "ok", "stages": [{"action": "echo", "args": {"message": "hi"}}]}).json()
    assert ok["status"] == "succeeded"
    bad = client.post("/pipelines/run", json={"stages": [
        {"name": "build", "action": "echo"}, {"name": "deploy", "action": "fail"}, {"name": "never", "action": "echo"}],
        "rollback": [{"name": "restore", "action": "echo", "args": {"message": "restored"}}]}).json()
    assert bad["status"] == "rolled_back" and bad["failed_stage"] == "deploy"
    assert [s["stage"] for s in bad["log"]] == ["build", "deploy", "rollback:restore"]


def test_pipeline_rejects_shell_like_actions():
    r = client.post("/pipelines/run", json={"stages": [{"action": "shell", "args": {"cmd": "id"}}]})
    assert r.status_code == 422


def test_inventory_and_metrics_and_dashboard():
    client.post("/apply", json={"resources": [res("h1", kind="host"), res("s1"), res("s2")]})
    inv = client.get("/inventory").text
    assert "[hosts]\nh1" in inv and "[services]\ns1\ns2" in inv
    m = client.get("/metrics").text
    assert "devops_resources 3" in m and "devops_applies_total" in m
    assert "DevOps Automation" in client.get("/").text
    assert client.get("/health").json()["status"] == "ok"
    assert client.get("/history").json()["events"][0]["kind"] == "apply"


def test_dashboard_default_check_targets_its_own_origin():
    html = client.get("/").text
    assert "__ORIGIN__" not in html and "http://testserver/health" in html


def test_origin_placeholder_substituted():
    """__ORIGIN__ in a check target is replaced with the request origin in plan and apply."""
    spec = {"resources": [{"name": "api2", "kind": "service", "check": {"type": "http", "target": "__ORIGIN__/health"}}]}
    assert client.post("/plan", json=spec).status_code == 200
    r = client.post("/apply", json=spec)
    assert r.status_code == 200
    st = client.get("/state").json()["resources"]
    tgt = [x for x in st if x["name"] == "api2"][0]["check"]["target"]
    assert "__ORIGIN__" not in tgt and tgt.endswith("/health")
