# Supervaizer 2.0.0 release notes

**Breaking for agent source** (Python API and controller wire). Upgrade your agent with `supervaizer migrate` before you adopt this SDK. You do not control Studio deployment.

Companion PR: [#209](https://github.com/supervaize/supervaizer/pull/209).

## What changed

The public Python API and the Studio wire no longer use a `v2` name. 2.0 removes the method-based job API. Jobs start and stop through `POST /a2a`.

| Was (1.x) | Now (2.0) |
| --- | --- |
| `V2ActionRequest`, `build_v2_agent_registration`, `Agent.supervaizer_v2_registration`, `@server.v2_action` / `@server.v2_surface` | `ActionRequest`, `build_agent_registration`, `Agent.registration`, `@server.action` / `@server.surface` |
| `server.register_v2_action` / `server.register_v2_surface` | `server.register_action` / `server.register_surface` |
| Registration payload field `supervaizer_v2` | `registration` |
| Agent card nested under `supervaizer.v2` | Flat object under `supervaizer` |
| Events `supervaizer.v2.job.*` | `supervaizer.job.updated`, `supervaizer.job.refresh_requested` |
| Agent card URLs with `/v{version}/` | `/.well-known/agents/{slug}_agent.json` only |
| `AgentMethod` / `methods=` / `POST .../jobs` | `registration` + `POST /a2a` |
| Registration `endpoints` advertising job start/stop/custom/validate-method-fields | Controller contract **1.1** — only mounted routes (agents, parameters, case update, data resources, health, contract, registration refresh, `GET_JOB_STATUS`) |

## Upgrade path

1. **Rewrite identifiers**

   ```bash
   supervaizer migrate PATH          # dry-run diff
   supervaizer migrate --write PATH  # apply
   ```

   Or `python -m supervaizer.migrate`. The tool renames V2-prefixed symbols and wire string literals. It exits with a non-zero status when it finds a removed API. Replace that code with `Agent(registration=...)` and `@server.action` or `@server.surface` as needed.

2. **Follow the coding-agent skills**

   - [`skills/supervaizer-migrate/`](https://github.com/supervaize/supervaizer/tree/main/skills/supervaizer-migrate/) — upgrade an existing Python agent from the pre-2.0 API
   - [`skills/supervaizer-integration/`](https://github.com/supervaize/supervaizer/tree/main/skills/supervaizer-integration/) — new or incomplete Studio integrations (upgrade mode runs migrate first)

3. **Confirm the wire**

   - Registration payload uses `"registration"`, not `"supervaizer_v2"`
   - Job events use `supervaizer.job.updated` / `supervaizer.job.refresh_requested`
   - Agent card URL is `/.well-known/agents/{slug}_agent.json`
   - Job start goes through `POST /a2a` (`supervaizer/action.invoke`, action `job.start`)

4. **Read the contract**

   - [`docs/2026_05_SUPERVAIZER.md`](2026_05_SUPERVAIZER.md) — registration, surfaces, actions, presentation
   - [`docs/2026_05_PROTOCOLS.md`](2026_05_PROTOCOLS.md) — A2A / A2UI layering
   - [`docs/product/feature-map.md`](product/feature-map.md) — workflows and pytest evidence
   - Public guides: [Supervaizer Controller](https://docs.runwaize.com/docs/category/supervaizer-controller)
   - Example: [supervaize/supervaize_hello_world](https://github.com/supervaize/supervaize_hello_world)

## Other changes in 2.0.0

- **Scheduled steps** — A due `scheduled_method` that matches a declared `ActionMethod` runs through `Agent.execute_action_method` with an `ActionRequest` (`scheduled_params` → `input`). Workbench **Execute now** uses the same allow-list. Workbench Start/Stop controls are removed; start jobs with `POST /a2a`.
- **Workbench** — Inspect and follow jobs locally; do not start them from `/manage`.

## Studio support

Agent developers do not deploy Studio. Compatibility you need to know:

| Supervaizer | Studio |
| --- | --- |
| **2.0.0** | Supported on **Studio 1.23.0** and later (dual-reads the new wire keys). |
| **&lt; 2.0** (1.x) | At the release of 2.0.0: still supported. Since **Studio 1.25.0**: refused with HTTP 400 and an instruction to upgrade. |

At the release of 2.0.0, 1.x controllers could still run against Studio. This is no longer true: Studio 1.25.0 and later refuses a controller below 2.0.0 with HTTP 400 and an instruction to upgrade. Upgrade each 1.x controller to the latest 2.x release.

## Check before you upgrade

- For agents that use the 1.x job API, declare `registration` and start jobs through `POST /a2a` before you adopt 2.0.
- Registration no longer advertises removed job REST endpoints; start jobs with `POST /a2a`.
- Re-run agent tests after `supervaizer migrate --write`. Fix every `REMOVED` hit the tool prints.
