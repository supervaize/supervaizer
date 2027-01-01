---
name: supervaizer-migrate
description: Use when a developer needs to upgrade an existing Python agent from the pre-2.0 Supervaizer V2-prefixed API (V2ActionRequest, build_v2_agent_registration, supervaizer_v2_registration, @server.v2_action) to the current names, or when registration fails because Studio expects the new wire keys.
---

# Supervaizer Migrate

Rewrite agent source from the pre-2.0 V2-prefixed Supervaizer API to the current public names.

## Rules

1. **Do not invent renames.** Run the migrate command. Review its diff. Apply only what it proposes, plus the manual removals it reports.
2. **`AgentMethod` / `methods=` are removed**, not renamed. The tool exits non-zero when it finds them. Delete that stack and declare `Agent(registration=...)` with `Server.action` / `Server.surface`.
3. **Studio compatibility:** Supervaizer 2.0.0 is supported on **Studio 1.23.0+**. **Studio 1.25.0+** refuses a controller below 2.0.0 with HTTP 400 and an instruction to upgrade, so the upgrade from 1.x is mandatory. Agent developers do not deploy Studio.

## Command

From a project that has this SDK installed (or a checkout of the SDK):

```bash
python -m supervaizer.migrate PATH
# or
supervaizer migrate PATH
```

Dry-run prints a diff. Apply with `--write`:

```bash
python -m supervaizer.migrate --write PATH
```

`PATH` is a file or directory of Python sources. The rewrite is token-based (identifiers and exact string literals). It does not edit comments.

## After the rewrite

1. Fix every `REMOVED AgentMethod` / `methods=` hit: replace with `build_agent_registration` + `@server.action` / `@server.surface`.
2. Confirm registration payload uses `"registration"` (not `"supervaizer_v2"`).
3. Confirm job events use `supervaizer.job.updated` / `supervaizer.job.refresh_requested`.
4. The agent card URL is `/.well-known/agents/{slug}_agent.json` (no `/v{version}/`).
5. Run the project's tests.

## Contract reference

Field shapes and action ids live in the Supervaizer guide and model reference, not in this skill. Prefer:

- SDK docs: `docs/2026_05_SUPERVAIZER.md`
- Public docs: https://docs.runwaize.com/docs/category/supervaizer-controller
- Hello World: https://github.com/supervaize/supervaize_hello_world

When a reference and this skill disagree, the reference is right.

## `job_end_report` (2.1.0)

`supervaizer migrate` prints advice for a registration that declares `job.start` without `job_end_report`. The exit code does not change. Set `"sdk"` when `start_job_run` or a final `job_state` answer ends each run. Set `"agent"` when the code of the agent pushes the end. 3.0.0 will refuse an agent without the value. The command sees only `build_agent_registration(...)` and `AgentCapabilities(...)` calls with a literal `"job.start"`: the warning at startup is the full check.
