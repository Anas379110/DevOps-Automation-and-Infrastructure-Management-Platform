# Decisions

1. **Own planner instead of wrapping Terraform.** Terraform needs a provider and credentials, which the free-tools rule rules out. The planner gives the same plan/apply review loop for the resource model it supports, and says so in the README.
2. **Pipelines run built-in actions only.** The service is reachable over HTTP, so executing submitted shell commands would be remote code execution. A fixed action set keeps pipelines safe to host.
3. **SQLite for state.** One file, no extra service. The cost is that the free host resets it.
4. **Idempotent apply.** The plan compares a stable signature of kind, dependencies, config and check, so re-applying the same spec reports noop for every resource.
