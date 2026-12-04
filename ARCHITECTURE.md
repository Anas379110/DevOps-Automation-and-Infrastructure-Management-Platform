# Architecture

## Components
- `app/planner.py`: validates a spec, orders resources with Kahn's algorithm (cycle detection), diffs desired against recorded state, renders the Ansible inventory.
- `app/checks.py`: HTTP and TCP probes with timeouts.
- `app/pipeline.py`: runs stages from a fixed set of built-in actions, then rollback stages on failure.
- `app/store.py`: SQLite tables for resources (with version) and history, guarded by a lock.
- `app/main.py`: FastAPI routes, metrics and the dashboard. Applies are serialized by a lock.

## Data flow
Spec in, `validate`, `plan` against `store.current()`, apply loop in order (put or delete, run check, skip dependents of failures), record history, return per-resource results.
