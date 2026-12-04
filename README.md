# DevOps Automation & Infrastructure Management Platform
Category: Software Engineering

Live: https://devops-automation-and-infrastructure.onrender.com/

A service that takes a declarative description of your infrastructure, shows what would change, applies it in dependency order, checks health, reports drift, and runs deployment pipelines with automatic rollback.

## What it does
- **Desired state:** describe hosts, services, databases and queues as JSON, with `depends_on` links.
- **Plan:** `POST /plan` compares the spec with the recorded state and returns create, update, delete and noop actions. Creates and updates follow dependency order; deletes run last, in reverse order. Cycles, unknown dependencies and duplicate names are rejected.
- **Apply:** `POST /apply` records each resource (with a version number), runs its HTTP or TCP health check, and skips anything whose dependency failed its check. Applying the same spec twice changes nothing.
- **Drift:** `GET /drift` re-runs every recorded check and lists the failing resources.
- **Pipelines:** `POST /pipelines/run` runs ordered stages and, if one fails, runs the rollback stages. Stages are built-in actions only (`echo`, `wait`, `http_get`, `tcp_check`, `fail`). There is no shell access, so a submitted pipeline cannot run commands on the host.
- **Export:** `GET /inventory` renders an Ansible-readable INI inventory. `GET /metrics` serves Prometheus-format text. `GET /history` lists past applies and pipeline runs. A dashboard at `/` drives all of it.

## Measured
- 13 automated tests cover ordering, cycle detection, plan diffs, idempotent apply, version bumps, dependency skipping, drift against a real local HTTP server (up, then shut down), pipeline rollback, rejection of shell-like actions, __ORIGIN__ substitution, and the inventory, metrics and dashboard endpoints.
- GitHub Actions runs the tests, then builds the Docker image with Compose and drives plan, apply, drift and inventory against the running container.

## Limits
- It manages its own recorded state. It does not call cloud provider APIs and does not run Terraform, Ansible, Jenkins or Kubernetes; the inventory export is the only link to Ansible.
- State is SQLite. On the free Render instance the disk is ephemeral and the service sleeps after 15 minutes idle, so state resets.
- No authentication yet, so do not expose it with real infrastructure details.

## Run
```
docker compose up --build        # http://localhost:8080
pip install -r requirements-dev.txt && python -m pytest -q
```

## Stack
Python, FastAPI, SQLite, Docker, GitHub Actions.

## Future development
- Authentication and per-environment state.
- Real providers (Docker Engine API first), then cloud providers.
- Terraform plan import and a Kubernetes manifest check.
