"""Desired-state planner: validate a spec, order it by dependencies, diff it against recorded state."""
from __future__ import annotations

import json
from collections import deque

KINDS = {"host", "service", "database", "queue"}


class SpecError(ValueError):
    pass


def validate(spec: dict) -> list[dict]:
    if not isinstance(spec, dict) or not isinstance(spec.get("resources"), list):
        raise SpecError("spec must be an object with a 'resources' list")
    seen, out = set(), []
    for r in spec["resources"]:
        if not isinstance(r, dict) or not r.get("name"):
            raise SpecError("every resource needs a name")
        name = r["name"]
        if name in seen:
            raise SpecError(f"duplicate resource name: {name}")
        seen.add(name)
        kind = r.get("kind", "service")
        if kind not in KINDS:
            raise SpecError(f"{name}: kind must be one of {sorted(KINDS)}")
        deps = r.get("depends_on", [])
        if not isinstance(deps, list):
            raise SpecError(f"{name}: depends_on must be a list")
        out.append({"name": name, "kind": kind, "depends_on": list(deps),
                    "config": r.get("config", {}), "check": r.get("check")})
    for r in out:
        for d in r["depends_on"]:
            if d not in seen:
                raise SpecError(f"{r['name']} depends on unknown resource {d}")
            if d == r["name"]:
                raise SpecError(f"{r['name']} depends on itself")
    order(out)
    return out


def order(resources: list[dict]) -> list[str]:
    """Topological order (Kahn). Raises SpecError on a cycle."""
    indeg = {r["name"]: len(r["depends_on"]) for r in resources}
    users: dict[str, list[str]] = {r["name"]: [] for r in resources}
    for r in resources:
        for d in r["depends_on"]:
            users[d].append(r["name"])
    q = deque(sorted(n for n, k in indeg.items() if k == 0))
    result = []
    while q:
        n = q.popleft()
        result.append(n)
        for u in sorted(users[n]):
            indeg[u] -= 1
            if indeg[u] == 0:
                q.append(u)
    if len(result) != len(resources):
        cyc = sorted(n for n, k in indeg.items() if k > 0)
        raise SpecError("dependency cycle among: " + ", ".join(cyc))
    return result


def _sig(r: dict) -> str:
    return json.dumps({"kind": r["kind"], "depends_on": sorted(r["depends_on"]),
                       "config": r["config"], "check": r["check"]}, sort_keys=True)


def plan(desired: list[dict], current: dict[str, dict]) -> list[dict]:
    """Return ordered actions: create / update / delete / noop.
    Creates and updates follow dependency order; deletes run last in reverse dependency order."""
    by_name = {r["name"]: r for r in desired}
    actions = []
    for n in order(desired):
        r = by_name[n]
        cur = current.get(n)
        if cur is None:
            actions.append({"action": "create", "name": n, "kind": r["kind"]})
        elif _sig(r) != _sig(cur):
            changed = [k for k in ("kind", "depends_on", "config", "check") if
                       json.dumps(r[k], sort_keys=True) != json.dumps(cur.get(k), sort_keys=True)]
            actions.append({"action": "update", "name": n, "kind": r["kind"], "changed": changed})
        else:
            actions.append({"action": "noop", "name": n, "kind": r["kind"]})
    stale = [n for n in current if n not in by_name]
    if stale:
        cur_res = [{"name": n, "depends_on": [d for d in current[n].get("depends_on", []) if d in stale]} for n in stale]
        for n in reversed(order(cur_res)):
            actions.append({"action": "delete", "name": n, "kind": current[n].get("kind", "service")})
    return actions


def to_ansible_inventory(resources: list[dict]) -> str:
    """Render hosts and services as an INI inventory that Ansible can read."""
    groups: dict[str, list[str]] = {}
    for r in resources:
        groups.setdefault(r["kind"] + "s", []).append(r["name"])
    lines = []
    for g in sorted(groups):
        lines.append(f"[{g}]")
        for n in sorted(groups[g]):
            lines.append(n)
        lines.append("")
    return "\n".join(lines)
