# Product feature map

> **Updated:** 2026-12-17

Compact index of what a person is trying to do with Supervaizer. Each entry names the workflow, where it starts, who can use it, what should happen, and where the code and pytest evidence live.

This is not a screen catalog. Page filters, form fields, and click-by-click steps stay in the linked doc or test. There is no screenshot catalog and no browser end-to-end suite; verification links are pytest modules. When a workflow, route, or access rule changes, update the entry in the same change.

Protocol and model detail stays in [Supervaizer](../2026_05_SUPERVAIZER.md) and [Protocols](../2026_05_PROTOCOLS.md). The admin page table stays in [Admin interface](../2025_08_ADMIN_README.md).

## Run the controller locally

- Purpose: See a controller on this machine without Studio.
- Entry points:
  - `supervaizer start --local`
  - No control file: Hello World alone. With `supervaizer_control.py`: that server plus Hello World.
- Access: API key `local-dev` unless `SUPERVAIZER_API_KEY` is set. `--host 0.0.0.0`, `--host ::`, and an empty host bind `127.0.0.1`. Any other `--host` is kept and overrides the control script's `Server.host`. The start output shows `local-dev` in clear and masks any other key: `********` and the last 4 characters, or no character for a key of 8 characters or fewer. Read a configured key from `SUPERVAIZER_API_KEY` or `.env`.
- Preconditions: None. `SUPERVAIZER_DISABLE_HELLO_WORLD=true` skips the built-in agent.
- Main flow:
  1. Start in local mode.
  2. Open `/docs` on the bound host, or `POST /a2a` with `X-API-Key: local-dev`.
- Expected result: Studio registration is skipped. `/a2a` actions and surfaces run without a workspace token while the bypass below is on.
- Important states: The bypass is off when the server has a `supervisor_account`, when workspace auth is enabled, or when issuer, audience, public key, or JWKS URL is nonempty. `SUPERVAIZER_WORKSPACE_AUTH_LEEWAY_SECONDS` does not count. `SUPERVAIZER_WORKSPACE_AUTH_REQUIRED=false` leaves the bypass on. A JWKS key is fetched again after 5 minutes; when the fetch fails it serves until it is 20 minutes old, then each request tries a fetch and is refused (`workspace_authorization_jwks_unavailable`) until one works. After an answer without the asked key id, ids that it did not hold are refused for 30 seconds with no fetch. With the verifier enabled, a missing token is JSON-RPC `-32030` and `error.data.code` `workspace_authorization_missing`. With no enabled verifier, `error.data.code` is `workspace_authorization_not_configured`.
- Source: `src/supervaizer/cli.py`, `src/supervaizer/examples/local_server.py`, `src/supervaizer/workspace_authorization.py`
- Verification: `tests/test_local_mode_a2a.py`, `tests/test_cli.py`, `tests/test_cli_workflow_characterization.py`
- Known caveats: The bypass covers `/a2a` actions and surfaces only. Data-resource routes never bypass. Do not expose the port: the key is well known, and a non-loopback `--host` publishes it. The public [supervaize_hello_world](https://github.com/supervaize/supervaize_hello_world) repo follows the registration + action/surface contract.

## Log in to Studio from the terminal

- Purpose: Get the Studio credentials of a workspace with no key to copy, for a new or an existing Studio account.
- Entry points:
  - `supervaizer login`
  - `supervaizer start --env-file <file>`
- Access: A Studio account with Developer access. The approval is in the browser, with the Studio sign-in (Google included).
- Preconditions: A Studio that has the device login endpoints (`/api/v1/cli/device/`).
- Main flow:
  1. Run `supervaizer login`. Open the printed page, check the code, choose the workspace, approve.
  2. Run `supervaizer start --env-file .env` with a public URL.
  3. Open the agent page that the start log shows, and accept the workspace authorization there.
- Expected result: The environment file holds the three `SUPERVAIZE_*` variables and the three `SUPERVAIZER_WORKSPACE_AUTH_*` variables. The registration succeeds and the log shows the Studio page of each agent.
- Important states: A denied or expired code writes nothing. The code is valid for one login. An older Studio answers 404 and the command says to create the key on the Developer page.
- Source: `src/supervaizer/studio_login.py`, `src/supervaizer/cli.py`, `src/supervaizer/studio_handshake.py`
- Verification: `tests/test_studio_login.py`
- Known caveats: The command never prints a value; it prints variable names. The environment file must stay out of git. `start` loads an environment file only with `--env-file` or `--local`. With `--env-file`, values already in the shell stay; explicit flags override the file; other file values override command defaults.

## Chat agents

- Purpose: An agent that talks with people shows in Studio as a chat. One thread is one job, with no artificial steps.
- Entry points:
  - Declare `capabilities.chat` with `build_agent_registration(..., chat=ChatCapability(...))`.
  - Actions `job.start` (first message), `job.message` (later messages) and optional `job.message.stop` (stop a turn).
  - Events `supervaizer.chat.delta` and `supervaizer.chat.message` with `ChatReply`, `Account.push_chat_delta` and `Account.push_chat_message`. They go to the workspace of the job when the code passes `workspace=account.job_workspace(request)`; an outbound controller must pass it.
  - Optional `usage` of a turn (`ChatUsage`) on the `supervaizer.chat.message` that ends the turn, for every status; refused with `awaiting_reply` true.
- Access: The workspace token needs the scope of each action (`job.message`, `job.message.stop`).
- Preconditions: The registration declares `job.start` and `job.message`, and `job_end_report="agent"`.
- Main flow:
  1. Studio sends `job.start` with `input.message = {"id", "text"}`. The agent answers `ok`.
  2. The agent streams `supervaizer.chat.delta` events and ends the turn with one `supervaizer.chat.message`.
  3. Studio sends each later message with `job.message`. The agent answers `ok` at once, or `chat.busy` while a turn is open.
- Expected result: The person sees the streamed answer. Studio stores the final message of each turn.
- Important states: A turn is open until a chat message with `awaiting_reply` false. A repeat of a message (same `idempotency_key`) starts no second turn.
- Source: `src/supervaizer/chat.py`, `src/supervaizer/contracts.py`, `src/supervaizer/event.py`, `src/supervaizer/account.py`, `src/supervaizer/channel/calls.py`, `docs/2026_12_CHAT_AGENTS.md`
- Verification: `tests/test_chat_contract.py`, `tests/test_chat_events.py`, `tests/test_chat_reply.py`, `tests/test_chat_routing.py`, `tests/test_chat_example.py`, `tests/test_channel_dedupe.py`
- Known caveats: Studio and the plugin do not use this yet. A chat event for a job that has ended gets `job_final`: this answer is not proven against Studio. The SDK does not redact text.

## Integrate an agent with the coding-agent skill

- Purpose: Wire an existing Python agent to Supervaizer and production Studio using the bundled integration skill and CLI helper (for humans and coding agents).
- Entry points:
  - Skill: `skills/supervaizer-integration/SKILL.md` (plugin id `supervaizer-integration@supervaizer`)
  - Helper: `python skills/supervaizer-integration/scripts/supervaize_cli_helper.py` (`analyze-agent`, `spec-template`, `scaffold-integration`, `env-status`, `discover-controller`, `load-surface`, `invoke-action`)
- Access: Local project and controller; Studio credentials via `supervaizer login` (Developer access).
- Preconditions: SDK installed in the agent project (`supervaizer` on PATH, project venv, or `uv run supervaizer`). Contract shapes come from docs and Hello World, not from the skill text.
- Main flow:
  1. Pick integration mode: **greenfield** (full interview), **upgrade** (existing control script; one design pass), or **recs-accepted** (same as upgrade after delegating mapping).
  2. `analyze-agent` → interview or consolidated design → `integration_spec.json` → `scaffold-integration`.
  3. Build topics from the spec checklist; smoke with `load-surface` / `invoke-action` (`--surface` required on invoke).
  4. `env-status` (optional `--probe-jwks`); `supervaizer login` → start with `--env-file` → registration → workspace grant acceptance in Studio.
- Expected result: Controller registers; workspace authorization is accepted; jobs start from Studio.
- Important states: `scaffold-integration` resolves the CLI from PATH, `.venv` / `.venv-sv` / `venv`, or `uv run`. `env-status` prints names and URL hostnames only; `workspace_auth_configured` requires `SUPERVAIZER_WORKSPACE_AUTH_REQUIRED=true` plus issuer and JWKS or public key. Re-accept the workspace grant after surfaces or actions change.
- Source: `skills/supervaizer-integration/`
- Verification: `tests/test_integration_skill_helper.py`
- Known caveats: The skill is not shipped in the wheel. Skill process only; field names and payloads remain in the controller docs and Hello World.

## Scaffold a v2 control file

- Purpose: Generate a minimal controller you can edit.
- Entry points:
  - `supervaizer scaffold`
  - `supervaizer scaffold instructions`
  - `supervaizer scaffold refresh-instructions`
- Access: Local filesystem. No server auth.
- Preconditions: Write access to the output path. `--force` (or `SUPERVAIZER_FORCE_INSTALL=true`) overwrites.
- Main flow:
  1. Run `supervaizer scaffold`.
  2. Run `supervaizer start --local`.
  3. Invoke the scaffolded `job.start` action.
- Expected result: `supervaizer_control.py` declares one registration, one `job.start` surface, and one `job.start` action. `supervaize_instructions.html` is the instructions page.
- Important states: Existing files are left in place unless `--force` is set.
- Source: `src/supervaizer/cli.py`
- Verification: `tests/test_cli.py`
- Known caveats: The scaffold builds an `Account` from `SUPERVAIZE_*` environment variables. Local mode ignores that account. `agent_slug` must equal the slugified agent name.

## Preview and migrate Python source

- Purpose: Update supported legacy Supervaizer symbols and identify removed APIs.
- Entry point: `supervaizer migrate <path>`; add `--write` to save changes.
- Access: Local filesystem; writing requires file permissions.
- Expected result: The preview shows the complete rewritten line for each detected change. Removed APIs require manual changes.
- Source: `src/supervaizer/migrate.py`
- Verification: `tests/test_migrate.py`

## Discover agents

- Purpose: List the agents on a controller and read one Agent Card.
- Entry points:
  - `GET /.well-known/agents.json`
  - `GET /.well-known/agents/{agent_slug}_agent.json`
  - `GET /.well-known/health`
- Access: Public. No API key.
- Preconditions: The server is running. Per-agent cards exist only for agents registered on that server.
- Main flow:
  1. Fetch `/.well-known/agents.json`.
  2. Fetch the card URL for one slug.
- Expected result: The list names every agent. A card includes the `supervaizer` extension with the registration object. `api_endpoints[].url` points at `/api/supervaizer/agents/{agent_slug}`. `human_url` is that agent's instructions page. The authentication description identifies the API key and workspace-token requirements.
- Important states: `version_info.changelog_url` is present only when the agent sets `release_notes_url`. There is no logo route and no `/changelog/{slug}` route.
- Source: `src/supervaizer/protocol/a2a/routes.py`, `src/supervaizer/protocol/a2a/model.py`
- Verification: `tests/test_a2a.py`, `tests/test_registration_only_agents.py`
- Known caveats: The card is Supervaizer's `schema_version: a2a_2023_v1` document, not the upstream A2A AgentCard schema. The instructions page is under `/api` and needs `X-API-Key`.

## Invoke an action

- Purpose: Run a declared action such as `job.start` or `step.awaiting.submit`.
- Entry points:
  - Direct route: `POST /a2a`
  - JSON-RPC method: `supervaizer/action.invoke`
- Access: `X-API-Key` with write scope. Outside the local-mode bypass, also `X-Supervaize-Workspace-Authorization: Bearer <token>`.
- Preconditions: The agent declares the action and a handler is registered for that `agent_slug`. `POST /a2a` is mounted when `a2a_endpoints` is true, which is the default, including a standalone server with no Studio account and local mode off. `/api` is mounted only when a Studio account is set or local mode is on. Either of those forces `a2a_endpoints` back to true.
- Main flow:
  1. Send `supervaizer/action.invoke` with `agent_slug`, `action`, and `input`. Studio can add `mission` (`id`, `name`, `metadata`): the Studio `Mission.metadata`, passed to the handler on `request.mission` without changes.
  2. Read `effects` and optional `job_state`.
- Expected result: The registered handler runs and the JSON-RPC result carries its effects. `job.start`, `job.stop` and `job.complete` can carry `job_run`; a handler answers a call of a run that is over with `ActionResult.stale()` (see [Run number and stale runs](../2026_05_SUPERVAIZER.md#run-number-and-stale-runs)). The SDK does not do this for the handler.
- Important states: Unknown action `-32010`. Missing handler for a declared action fails the same way. Unknown agent is rejected. Workspace auth failures are JSON-RPC `-32030`. `error.data.code` is `workspace_authorization_missing` when the verifier is enabled and the header is absent, and `workspace_authorization_not_configured` when no verifier is enabled. `workspace_authorization_server_id_missing` is for a `Controller` that has no `server_id` when the audience or a local-mode context needs one. `supervaizer/surface.load` uses the same auth codes. Bootstrap actions `workspace_binding.options` and `workspace_binding.create` do not need a workspace token. An invalid request is `-32602`, for example when `mission.id` differs from `mission_id` or `mission.metadata` is not a JSON object.
- Source: `src/supervaizer/protocol/a2a/routes.py`, `src/supervaizer/protocol/a2a/controller.py`
- Verification: `tests/test_local_mode_a2a.py`, `tests/test_a2a.py`, `tests/test_job_run.py`
- Known caveats: `Server` keeps its handlers in `server.controller`; a program with no FastAPI builds a `Controller` and passes it to `dispatch_json_rpc` (see `docs/2026_12_EMBEDDABLE_CORE.md`). Pass `agent_slug` on every handler. A controller can dial out with `OutboundChannel` (see `docs/2026_12_OUTBOUND_CHANNEL.md`). Local mode adds Hello World, so a multi-agent server cannot infer the slug. A bare action id defaults to `mutating=True, scope="job"`. In a manifest-only copy, `configure_controller_logging` and the `protocol.a2a` names whose module is not copied raise a clear error.

## Receive encrypted Studio Agent Parameters on job start

- Entry point: `encrypted_job_parameters=True` on `build_agent_registration()` and declared `Agent.parameters_setup`.
- Access: An authenticated `job.start` action with a Studio workspace grant. The local-mode token bypass cannot receive encrypted parameters.
- Expected result: The handler reads configured parameters from `request.agent_parameters` as request-scoped `SecretStr` values. Parameters stay out of process environment, job state, and action input.
- Important states: Invalid or mismatched envelopes fail before the handler runs. Keep `SUPERVAIZER_PRIVATE_KEY` stable across controller replicas and restarts.
- Source: `src/supervaizer/protocol/a2a/job_parameters.py`, [contract](../2026_05_SUPERVAIZER.md#studio-parameters-at-job-start).
- Verification: `tests/test_a2a.py`, `tests/test_local_mode_a2a.py`, `tests/test_contracts.py`.

## Allow Studio to start a job on a schedule

- Purpose: Let Studio offer a schedule for an agent that accepts scheduled starts.
- Entry point: `scheduled_start=True` on `build_agent_registration()`.
- Access: Studio invokes the existing `job.start` action with its normal workspace authorization.
- Preconditions: The agent declares `job.start` and honors `idempotency_key` for each occurrence.
- Main flow: The agent advertises `capabilities.scheduled_start: true`; Studio owns the clock and invokes `job.start` when due.
- Expected result: A retry with the same key returns the original job. A manual start can arrive while a scheduled job runs.
- Important states: The default and explicit `False` omit the key. `scheduled_start=True` without a declared `job.start` fails validation. Removing the capability pauses schedules until a mission manager resumes them.
- Source: `src/supervaizer/contracts.py`, `docs/2026_10_SCHEDULED_START.md`
- Verification: `tests/test_contracts.py::test_v2_scheduled_start_registration_round_trip`
- Known caveats: Agents without `job.start` cannot advertise this capability. The agent does not parse cron or declare `job.schedule`.

## Load a surface

- Purpose: Fetch the A2UI document for a named surface such as `job.start` or `case.step.awaiting`.
- Entry points:
  - Direct route: `POST /a2a`
  - JSON-RPC method: `supervaizer/surface.load`
- Access: Same as invoking an action (write scope, plus a workspace token outside the local-mode bypass).
- Preconditions: The surface is declared and a handler is registered.
- Main flow:
  1. Send `supervaizer/surface.load` with `agent_slug` and the surface id. `mission` is optional, as for an action.
  2. Render the returned A2UI document in Studio. Supervaizer does not render it.
- Expected result: The handler's document is returned for that surface.
- Important states: Missing surface handler answers `-32011`. The `workspace_binding.create` surface is in the bootstrap set and does not need a workspace token. An invalid request, such as a `mission.id` mismatch, is `-32602`.
- Source: `src/supervaizer/protocol/a2a/controller.py`
- Verification: `tests/test_local_mode_a2a.py`, `tests/test_a2a.py`
- Known caveats: A2UI version and `a2ui_catalog_version` are pinned on the registration. Incompatible versions should fail in Studio, not be best-effort rendered.

## Describe an agent's Studio presentation

- Purpose: Let an agent name its work and select the Basic surfaces, case collection views, and individual case step layouts Studio may show.
- Entry point: `presentation=` on `build_agent_registration()`.
- Access: Agent developers declare the block. Studio checks participant permissions and guardrails when it renders or runs actions.
- Preconditions: Every `presentation.basic` surface is present in `surfaces=`. A selected default is listed in the matching available views or layouts.
- Expected result: The registration includes labels, collection controls, case step layouts, and Basic surface ids. Existing agents omit the block and retain Studio defaults.
- Case layouts: One allowed layout hides the selector. When users open a case, Studio uses the agent default if one exists. Users can sort the steps.
- Important states: Case and step `tags` omit on a snapshot leaves stored tags unchanged. An empty list clears them. Studio owns any tag-based visibility decision.
- Source: `src/supervaizer/contracts.py`, [contract](../2026_05_SUPERVAIZER.md#agent-presentation).
- Verification: `tests/test_contracts.py::test_v2_registration_agent_presentation_round_trips`, `tests/test_contracts.py::test_v2_case_presentation_round_trips`, `tests/test_contracts.py::test_v2_case_presentation_rejects_unavailable_default`, `tests/test_contracts.py::test_v2_snapshot_tags_omit_or_clear_explicitly`.

## Declare a graph and metric catalog

- Purpose: Name the graphs, tables, and metrics an agent can send, so Studio can list them and store a show or hide choice.
- Entry point: `dashboards=` on `build_agent_registration()`.
- Access: Agent developers declare the widgets. Studio stores the choice and filters the runtime Dashboard. Supervaizer does not render that choice.
- Preconditions: Dashboard ids are unique in the registration. On one surface, a `kind` and a widget id are unique together. An omitted `kind` counts as `chart`.
- Expected result: A widget may carry `description`, `kind` (`chart`, `table`, `metric`), and `default_visible`. Unset fields are omitted from the payload. Studio reads an absent `kind` as `chart` and an absent `default_visible` as visible.
- Important states: A duplicate dashboard id, or a duplicate surface + kind + widget id, fails when the registration is built. The same widget id on another surface is a different choice. The same id with another `kind` on one surface is a different choice.
- Source: `src/supervaizer/contracts.py`, [contract](../2026_05_SUPERVAIZER.md#graph-and-metric-catalog).
- Verification: `tests/test_contracts.py::test_v2_dashboard_widget_omits_unset_catalog_fields`, `tests/test_contracts.py::test_v2_dashboard_rejects_duplicate_widget_ids`, `tests/test_contracts.py::test_v2_registration_rejects_duplicate_catalog_key_on_one_surface`.

## Watch v2 effects

- Purpose: Follow action effects as they happen.
- Entry points:
  - Direct route: `GET /a2a/events`
- Access: `X-API-Key` with read scope. `write` implies `read`.
- Preconditions: A2A endpoints are on (default, and forced on when a Studio account or local mode is set).
- Main flow:
  1. Open the SSE stream.
  2. Invoke an action on `POST /a2a`.
  3. Read the effect events.
- Expected result: The stream emits Supervaizer effects for observers.
- Important states: A key without read scope gets HTTP 403.
- Source: `src/supervaizer/protocol/a2a/routes.py`, `src/supervaizer/protocol/a2a/events.py`
- Verification: `tests/test_a2a.py`
- Known caveats: Push notifications are not implemented and are not advertised. AG-UI is metadata only (`ag_ui_version`); it is not a live runtime.

## Register the controller with Studio

- Purpose: Make Studio aware of this server and its agents.
- Entry points:
  - `supervaizer start` with `supervisor_account` set on `Server`
  - Admin: Server page → register, `POST /manage/api/server/register`
  - `POST /api/supervaizer/registration/refresh`
- Access: Launch uses the agent-to-Studio key (`SUPERVAIZE_API_KEY` on the `Account`). The admin register button is Tailscale-gated (loopback in local mode) and uses no API key.
- Preconditions: The control script passes `SUPERVAIZE_WORKSPACE_ID`, `SUPERVAIZE_API_KEY`, and `SUPERVAIZE_API_URL` into `Account`. With A2A enabled on production Studio, the SDK sets the workspace authorization defaults from the account. For other Studio deployments, set `SUPERVAIZER_WORKSPACE_AUTH_REQUIRED=true`, the issuer, and the public key or JWKS URL.
- Main flow:
  1. Build `Account` and pass it as `supervisor_account`.
  2. Start the server.
  3. Confirm registration on `/manage/server`.
- Expected result: Studio receives `server.register`. `details.server_id` is the server identity; it is stable only when `SUPERVAIZER_SERVER_ID` (or `Server(server_id=...)`) sets it. `details.url` is `public_url`. When the SDK made the id, `launch` logs one warning per process that names the variable.
- Important states: Missing workspace-auth trust material aborts launch with `Studio-registered Supervaizer v2 A2A requires workspace authorization`. Conflicting Studio agent IDs for one slug fail registration. A workspace id that does not match the API key's workspace can make `SERVER_REGISTER` return HTTP 403. Local mode skips registration.
- Source: `src/supervaizer/account.py`, `src/supervaizer/server.py`, `src/supervaizer/studio_handshake.py`
- Verification: `tests/test_server.py`, `tests/test_admin_routes.py`, `tests/test_routes.py`
- Known caveats: `--local` is exempt from the launch check and ignores `supervisor_account`. Nothing stores the server id or the private key. Set `SUPERVAIZER_SERVER_ID` and `SUPERVAIZER_PRIVATE_KEY` to keep the identity across restarts and processes. Without the id, Studio finds the server record again only by its URL, and two controllers of one workspace that register from the same address can end on one server record.

## Serve Studio over an outbound channel

- Purpose: Answer Studio requests from a controller that has no public URL.
- Entry points: `pair(api_url, code)`, `await OutboundChannel(controller).run()`
- Access: The controller credential from pairing. Each request also needs a workspace token, also a repeat of a request id or `job.start` key.
- Expected result: `channel.connected` is `True` after the welcome of Studio. `await channel.wait_connected()` returns then, and raises `ChannelError` when `run()` ends first. `set_state("degraded", reason)` takes a text or an exception and sends at most 500 characters.
- Important states: `OutboundChannel(...)` raises `ValueError` when the `hello` frame is above 64 KiB or `environment` is above 255 characters.
- Source: `src/supervaizer/channel/`, contract details in [Outbound channel](../2026_12_OUTBOUND_CHANNEL.md)
- Verification: `tests/test_channel.py`, `tests/test_channel_authorization.py`, `tests/test_channel_connected.py`, `tests/test_channel_frame_bounds.py`

## Push v2 job progress to Studio

- Purpose: Show the progress of a running v2 job in Studio without a manual update.
- Entry points:
  - `Account.push_job_update` / `push_job_update_sync` (event `supervaizer.job.updated`)
  - `Account.request_job_refresh` / `request_job_refresh_sync` (event `supervaizer.job.refresh_requested`)
- Access: The Studio account API key, as for all controller events.
- Preconditions: The agent has the Studio job id (`ActionRequest.job_id`). The agent also has the slug of the workspace of the job (`Account.job_workspace(request)`, from `request.workspace.slug`). An outbound controller must pass it; an HTTP controller gets None only for a request that names no workspace.
- Main flow:
  1. Return `status="in_progress"` from `job.start` and create the case with one `in_progress` step.
  2. Call `push_job_update` at each phase with the job patch and the changed cases.
  3. Send `awaiting` when a human must act.
- Expected result: Studio applies the patch and updates the open job page. After `request_job_refresh`, Studio calls `job.sync`.
- Important states: A blank job id raises `ValueError`. Local mode sends nothing. `stopped` means "not started". An outbound controller must pass `revision`, an increasing integer per job; without it the SDK raises `ValueError`. `Account.next_job_revision(job_id)` gives it: one counter per job of a process, at least the time in milliseconds, raised by a `stale_revision` answer. Studio 409 `job_final` raises `JobFinalError` (stop the run), also from `request_job_refresh`; 409 `stale_revision` returns `StaleRevisionResult` (drop the push, keep the run). Neither is sent again. An outbound controller must pass `workspace=`, the slug of the workspace of the job, to each job, case and chat post; the address, the `workspace` header and the body `workspace` then name it. The value must be a Studio workspace slug (letters, digits, `-`, `_`, at most 50 characters), not the number of the workspace: a value of only digits is refused for every controller. Without it, or with a blank value or a value of another form, the SDK raises `JobWorkspaceError` (a `ValueError`) and sends nothing; the job end that the SDK reports logs an ERROR and does not push instead. A controller with a public URL may omit it; then the post goes to the account workspace. `start_job_run`, the job end that the SDK reports and the rule checkpoint use `job_workspace(request)` for it. Registration, effect events, context reads, agent reads and telemetry stay on the account workspace.
- Source: `src/supervaizer/event.py`, `src/supervaizer/account.py`, `src/supervaizer/account_service.py`, `src/supervaizer/job_push.py`
- Verification: `tests/test_job_events.py`, `tests/test_job_revision.py`, `tests/test_job_revision_counter.py`, `tests/test_job_push_rejections.py`, `tests/test_job_workspace.py`, `tests/test_job_workspace_flows.py`, `tests/test_job_workspace_checks.py`, `tests/test_job_workspace_http.py`, `tests/test_workspace_number.py`
- Known caveats: Studio does not poll. An agent on an older SDK release shows no live progress.

## Report the end of a job run

- Actors: Agent controller developer
- Entry point: `start_job_run(controller, request, work)` in a `job.start` handler, or a final `job_state` answer, with `capabilities.job_end_report="sdk"`
- Steps:
  1. Declare `job_end_report`: `"sdk"`, or `"agent"` when the agent code pushes the end.
  2. For work in the background, return the answer of `start_job_run` from the handler, and push cases and steps from `work`.
  3. For work that ends in the request, return the final `job_state`.
  4. In `job.stop`, stop the work, push the last case state and return the final `job_state`.
- Expected result: When the work ends, Studio gets one job push with `completed`, or `failed` when the work raises. For `"sdk"`, a final `job_state` of a `job.start` or `step.awaiting.submit` answer is pushed after the answer with its job fields, cases, removed cases and `finished_at`.
- Important states: With no value, an agent with `job.start` starts with a warning; 3.0.0 will refuse it. A `"sdk"` start that reports nothing logs one error per agent; no account logs one warning. `start_job_run` raises `ValueError` with no account, no `job_id` or another action. A newer accepted start, or an `ok` stop or complete, ends the run with no push; a refused or repeated start does not. A stale push is sent again at most 3 times. `job_final` ends the run.
- Source: `src/supervaizer/protocol/a2a/job_run.py`, `src/supervaizer/protocol/a2a/job_report.py`, `src/supervaizer/controller_registry.py`, `src/supervaizer/examples/job_run_example.py`
- Verification: `tests/test_job_run_helper.py`, `tests/test_job_end_report.py`, `tests/test_migrate.py`
- Known caveats: Runs and pushes are kept in memory. A process that dies pushes nothing. A failed final push is logged and not sent again. A push carries no run number, so a push on the wire can reach a newer run. Studio has not confirmed that a push plus the same final answer is harmless.

## Show agent cases and steps in Studio

- Purpose: Let a job author record each unit of work and its steps, and ask a person for input.
- Entry point: `Case.start`, `update`, `patch_step`, `request_human_input`, `receive_human_input` and `close`, each also as `_sync`.
- Access: The account of the controller, in its workspace.
- Preconditions: `job_id` is the Studio job id. To receive an answer, the agent declares and handles `step.awaiting.submit`.
- Expected result: Studio shows the case, its steps, its status and the form of a step that waits.
- Important states: Each push holds the complete case. A refused push of a closed job raises `JobFinalError`.
- Source: `src/supervaizer/case.py`, `src/supervaizer/case_snapshot.py`, [contract](../2026_05_SUPERVAIZER.md#cases-sent-with-the-case-api).
- Verification: `tests/test_case_events.py`.
- Known caveats: Concurrent updates of one case are not safe. After a restart, pushes overwrite steps by position.

## Report billable consumption to Studio

- Purpose: Let an agent bill a workspace for the work it did, per SKU.
- Entry points:
  - `Agent(billing_catalog=[...])` at registration
  - `Account.report_consumption(records, agent_slug=..., workspace_id=None)` and `report_consumption_sync(...)`, which `POST {api_url}/w/<workspace>/api/v1/billing/consumption/`
- Access: The agent-to-Studio key (`SUPERVAIZE_API_KEY` on the `Account`). Its user must belong to the agent's owner workspace while the target workspace holds an accepted grant, or to the target workspace for its own agent.
- Preconditions: The SKU is in the registered catalog and the owner workspace has priced it. Studio has workspace credits on for the target workspace.
- Main flow:
  1. Declare the catalog and register.
  2. After the work is final, build one `BillableConsumption` per SKU with a stable `idempotency_key`.
  3. Report the batch (1 to 200 records) to the workspace that ran the jobs.
- Expected result: One receipt per record, in order: `accepted`, `duplicate` (seen before, nothing booked twice), or `rejected` with a reason (final, do not resend).
- Important states: `403` (key may not act for this agent in this workspace) and `400` (bad body) raise the httpx error for the whole batch and are final. `404` with `code` `workspace_credits_off` (credits off for the workspace) and connection failures also raise; resend those later with the same keys. A `workspace_id` of only digits (the number of a workspace, not its slug) raises `JobWorkspaceError` before any request; pass `account.job_workspace(request)`. Local mode answers `accepted` for every record without HTTP. Without a catalog the registration payload is unchanged.
- Source: `src/supervaizer/contracts.py`, `src/supervaizer/account.py`, `src/supervaizer/account_service.py`, `docs/2026_10_BILLABLE_CONSUMPTION.md`
- Verification: `tests/test_report_consumption.py`, `tests/test_workspace_number.py`, `tests/test_billing_contracts.py`, `tests/test_registration_compat.py`
- Known caveats: The SDK carries no prices and does not retry; the agent keeps failed records (for example in an outbox) and resends them.

## Call a shared agent with a workspace grant

- Purpose: Let Studio authorize one workspace's use of an agent without the controller storing grants.
- Entry points:
  - Header: `X-Supervaize-Workspace-Authorization: Bearer <token>` on `POST /a2a` and on data-resource routes
- Access: Studio mints the token. The controller only verifies it.
- Preconditions: Issuer plus a public key or JWKS URL. `SUPERVAIZER_WORKSPACE_AUTH_REQUIRED` is what a Studio-registered launch demands; any single trust setting is enough to disable the local-mode bypass.
- Main flow:
  1. Studio sends the token with the controller call.
  2. The controller verifies issuer, signature, and claims before the handler runs.
- Expected result: The handler receives a verified workspace context. Bootstrap binding calls skip the token.
- Important states: Token missing or verifier not configured: `-32030`. The verifier rejects a token when the current time reaches `exp` plus the configured leeway. A configured verifier still checks tokens in local mode, and those tokens need `agent.server_agent_id`, which exists only after Studio registration, so they cannot succeed in local mode.
- Source: `src/supervaizer/workspace_authorization.py`, `docs/2026_05_WORKSPACE_AGENT_GRANTS.md`
- Verification: `tests/test_local_mode_a2a.py`, `tests/test_routes.py`
- Known caveats: Workspace and tenant slugs are routing hints, not authorization.

## Expose records through a data resource

- Purpose: Let Studio list, read, and edit agent-owned records over REST.
- Entry points:
  - `GET /api/agents/{slug}/data/{name}/`
  - `GET /api/agents/{slug}/data/{name}/{item_id}`
  - `POST /api/agents/{slug}/data/{name}/`
  - `PUT /api/agents/{slug}/data/{name}/{item_id}`
  - `DELETE /api/agents/{slug}/data/{name}/{item_id}`
  - `POST /api/agents/{slug}/data/{name}/import/`
- Access: `X-API-Key`. Creates, updates, deletes, and imports also need write scope. Every call needs a workspace authorization token.
- Preconditions: The agent sets `data_resources`. A route exists only when that callback is set (`on_list`, `on_get`, `on_create`, `on_update`, `on_delete`, `on_import`). The `/api` router is mounted only with a Studio account or local mode. `name` must match `^[a-z0-9][a-z0-9_-]*$`.
- Main flow:
  1. Declare a `DataResource` on the agent.
  2. Studio calls the generated route with the API key and a workspace token.
  3. The callback receives a `DataResourceContext`. In a mission scope, Studio can also send `X-Supervaize-Mission-Id` and `X-Supervaize-Mission-Metadata` (base64url JSON object, 4096 bytes max). The callback then gets `context.mission` with the uninterpreted `Mission.metadata`.
- Expected result: The callback's records are returned. Registration info includes the resource.
- Important states: HTTP 403. No enabled verifier: the detail says workspace authorization is not configured. Verifier on and no token: the detail names the missing header. A callback `PermissionError` is also HTTP 403. Update or delete callbacks that report a missing item become HTTP 404. Create must return an id. HTTP 400 when `X-Supervaize-Mission-Metadata` has no `X-Supervaize-Mission-Id`, does not decode to a JSON object, or is too large; the callback is not called.
- Source: `src/supervaizer/data_resource.py`, `src/supervaizer/data_routes.py`, `src/supervaizer/routers/api.py`
- Verification: `tests/test_data_resource.py`, `tests/test_routes.py`, `tests/test_agent.py`
- Known caveats: This is not a v2 `resources=[...]` declaration. That path derives `resource.<id>.<operation>` actions invoked through `POST /a2a`. Data-resource routes are a separate CRUD surface, they are not under `/api/supervaizer`, and local mode does not bypass their workspace check. Names must be unique per agent. The mission metadata header is not signed: use it to scope results, not as an access boundary.

## Declare a v2 resource

- Purpose: Publish agent-owned business objects that Studio operates through A2A actions.
- Entry points:
  - Registration field `resources=[...]` on `build_agent_registration`
  - Invoke `resource.<id>.<operation>` via `POST /a2a`
- Access: Same as [Invoke an action](#invoke-an-action).
- Preconditions: Handlers are registered for the derived actions. Local mode requires an explicit `agent_slug` when Hello World is also loaded.
- Main flow:
  1. Declare the resource on the v2 registration.
  2. Register a handler per derived action.
  3. Studio invokes the action and renders the result.
- Expected result: The SDK adds `resource.<id>.<operation>` actions to the contract. Studio does not need a custom UI.
- Important states: A missing handler answers `-32010`.
- Source: `src/supervaizer/contracts.py`, `src/supervaizer/examples/hello_world_agent.py`
- Verification: `tests/test_contracts.py`, `tests/test_agent.py`
- Known caveats: Hello World exposes `resource.hello_messages.list` this way. Do not confuse it with [Expose records through a data resource](#expose-records-through-a-data-resource).

## Inspect jobs and cases

- Purpose: See what the controller has stored and update or delete a record.
- Entry points:
  - Admin home → Jobs or Cases
  - Direct routes: `/manage/`, `/manage/jobs`, `/manage/cases`, `/manage/agents`, `/manage/server`
- Access: Client IP in `100.64.0.0/10`, or loopback when `SUPERVAIZER_LOCAL_MODE=true`. No API key. `X-Forwarded-For` counts only when the peer is in `TRUSTED_PROXIES`.
- Preconditions: `admin_interface=True` (the default) and the server has an API key, which it always does (`SUPERVAIZER_API_KEY`, a generated key, or `local-dev`).
- Main flow:
  1. Open `/manage/`.
  2. Open Jobs or Cases and filter the list.
  3. Update a status or delete a row from the list.
- Expected result: The dashboard shows counts and the last five jobs and cases. Lists refresh on their own. Status updates and deletes hit `/manage/api/...`.
- Important states: HTTP 403 when the IP is not allowed. HTTP 404 when `admin_interface=False`. Empty lists after a restart when persistence is off.
- Source: `src/supervaizer/admin/routes.py`, `src/supervaizer/routers/private.py`
- Verification: `tests/test_admin_routes.py`
- Known caveats: Jobs are not created from the job list. `/admin` and `ADMIN_ALLOWED_IPS` are gone. The API key on the server is what allows the UI to be mounted; requests to `/manage` do not send it.

## Open the workbench for an agent

- Purpose: Inspect local jobs and parameters for an agent from `/manage` without Studio.
- Entry points:
  - Agents → an agent → Workbench
  - Direct route: `/manage/agents/{slug}/workbench`
  - Live updates: `GET /manage/agents/{slug}/workbench/jobs/{job_id}/ws`
- Access: Same Tailscale or local-loopback rule as the rest of `/manage`.
- Preconditions: The agent declares `registration`. Jobs are started with `POST /a2a`, not the workbench.
- Main flow:
  1. Start a job with `POST /a2a` (`supervaizer/action.invoke`, action `job.start`).
  2. Open the workbench for the agent and follow the job, cancel or run a scheduled step, or read the console.
- Expected result: The job view updates over the WebSocket (`monitor`, `console`, `jobs`, `terminal`).
- Important states: Workbench Start/Stop controls are removed. `POST .../workbench/start` and `/stop` are gone (HTTP 404).
- Source: `src/supervaizer/admin/workbench_routes.py`
- Verification: `tests/test_workbench_monitor.py`, `tests/test_registration_only_agents.py`
- Known caveats: The workbench does not talk to Studio. Local smoke: `supervaizer start --local`, open `/docs`, invoke `job.start`, then `/manage/agents/{slug}/workbench`.

## Schedule a follow-up step inside a case

- Purpose: Defer a declared agent action until a time (retry, call later, follow-up) without waiting in the request thread.
- Entry points:
  - Agent code appends a `CaseNodeUpdate` with `scheduled_at`, `scheduled_method` (dotted path of a declared `ActionMethod`), and optional `scheduled_params`
  - Background poll every 60s (`scheduled_steps._run_scheduled_step_loop`)
  - Workbench: Execute now / Cancel / reschedule on a pending scheduled step
- Access: Same process as the controller. Workbench controls need `/manage` access.
- Preconditions: The owning job resolves to one agent. `scheduled_method` must match exactly one action on that agent. Handlers receive an `ActionRequest` (`scheduled_params` → `input`).
- Main flow:
  1. During a job, create a step with `scheduled_at` in the future.
  2. Wait for the poll loop, or click Execute now in the workbench.
  3. The step is stored as `executing` before the handler runs, and stays so until the handler returns or raises an error.
- Expected result: The declared action runs with job/case context filled on the `ActionRequest`.
- Queue changes: The scheduler checks each step's status and due time again before it runs the step. A step that starts more than 120 seconds after its time gives a warning in the log with the delay.
- Storage: Each change of the status, a cancellation and a new time are stored. Only the steps of the case are written, so a change from an admin page stays. When `executing` cannot be stored, the action does not run and the step stays `pending`: the scheduler tries again in the next pass, and Execute now answers HTTP 500. The steps of a case that was deleted in the admin pages do not run, and the workbench controls answer HTTP 404.
- After a restart with file persistence: A waiting step runs once, also when its time is in the past. A step that the restart interrupted becomes `failed` and does not run again. A step stored by 2.2.2 or earlier becomes `failed` when its time is in the past, and runs at its time when that is in the future.
- Time zone: `scheduled_at` needs a time zone. The workbench refuses a new time without one (HTTP 400). Such a time from agent code or from a file sets the step to `failed`; the other steps run.
- Important states: A missing owner, a disallowed or ambiguous path, an exception, or an error result sets the step to `failed`. A successful action sets it to `completed`. Plain kwargs callables still work only when the path is allow-listed and is not an `ActionMethod` (test doubles).
- Source: `src/supervaizer/scheduled_steps.py`, `src/supervaizer/case.py`, `src/supervaizer/admin/workbench_routes.py`
- Verification: `tests/test_scheduled_loop_characterization.py`, `tests/test_scheduled_step_storage.py`, `tests/test_restart_scheduled_steps.py`, `tests/test_restored_case_steps.py`, `tests/test_restored_entities.py`
- Known caveats: After a restart, `job.agent_parameters` is `None`, and the owning job must still be running. This is not Studio cron `capabilities.scheduled_start` (that re-invokes `job.start` via `/a2a`). Do not confuse the two.

## Watch server logs

- Purpose: Read the controller log while it runs.
- Entry points:
  - Admin → Console, `/manage/console`
  - Stream: `GET /manage/log-stream`
  - Per-agent console: `/manage/agents/{slug}/workbench/console`
- Access: Same as `/manage`.
- Preconditions: Admin interface is mounted.
- Main flow:
  1. Open `/manage/console`.
  2. Leave it open while traffic hits the server.
- Expected result: The page shows log lines from the SSE stream.
- Important states: `POST /manage/api/console/execute` runs a console command. `/manage/test-log`, `/manage/test-loguru`, and `/manage/debug-queue` are development helpers.
- Source: `src/supervaizer/admin/routes.py`
- Verification: `tests/test_admin_routes.py`
- Known caveats: The server-wide console is SSE. The per-job workbench channel is the WebSocket above. They are different streams.

## Persist jobs across restarts

- Purpose: Keep jobs, cases, and server info after the process exits.
- Entry points:
  - `supervaizer start --persist`
  - `SUPERVAIZER_PERSISTENCE=true` and `DATA_STORAGE_PATH` (default `./data`)
- Access: Local process. The file is `DATA_STORAGE_PATH/entities.json`.
- Preconditions: Set the variables before `supervaizer.storage` is imported. The CLI applies `--persist` before it loads the control script.
- Main flow:
  1. Start with persistence on.
  2. Create a job.
  3. Restart and open `/manage/jobs`.
- Expected result: Jobs and cases in `IN_PROGRESS`, `CANCELLING`, or `AWAITING` are loaded back with their normal types, and accept the same calls as before. A case of the workspace and Studio address of the controller uses the live account, so a new API key works. `ServerInfo` is written when the admin interface is on.
- Important states: Persistence off: lists are empty after restart. A record that does not validate is skipped and stays unchanged; the log names its id and field, not its values. A second `Server` in one process keeps the jobs and cases that are in memory. `StorageManager(db_path=...)` after import does nothing; the first singleton wins.
- Source: `src/supervaizer/storage.py`
- Verification: `tests/test_storage.py`, `tests/test_restored_entities.py`, `tests/test_restart_scheduled_steps.py`
- Known caveats: Decrypted `agent_parameters` are not written. Old rows can still contain them because upsert merges. Locks are process-local. There is no caching middleware and no migration. Serverless disks should leave this off. Set `SUPERVAIZER_PRIVATE_KEY` and `SUPERVAIZER_SERVER_ID` separately; they are not in the file.

## Validate agent parameters

- Purpose: Check declared agent parameters before a job uses them.
- Entry points:
  - `POST /api/supervaizer/agents/{agent_slug}/validate-agent-parameters`
- Access: `X-API-Key` with write scope. Mounted only with a Studio account or local mode.
- Preconditions: `Parameter` setup on the agent. Action handlers validate their own inputs.
- Main flow:
  1. Post the encrypted agent parameters.
  2. Read `valid`, `errors`, and `invalid_parameters`.
- Expected result: HTTP 200 either way. `valid` is false when a required value is missing or null, or a type does not match.
- Important states: An agent with no parameter setup returns `valid: true`. The old `validate-method-fields` route is gone with `Agent.methods`.
- Source: `src/supervaizer/routes.py`, `docs/2025_08_PARAMETER_VALIDATION.md`
- Verification: `tests/test_route_factory_characterization.py`
- Known caveats: String type labels such as `"str"` are not type-checked. `True` passes an `int` check.

## Smoke-test the container

- Purpose: Run the image that `deploy up` ships, on this machine.
- Entry points:
  - `supervaizer deploy local --name my-agent`
- Access: Docker Compose v2. The published port binds `127.0.0.1` only.
- Preconditions: The `deploy` extra, Docker, and a `pyproject.toml` in the current directory or up to three parents. `--name` is required or the CLI prompts.
- Main flow:
  1. Run `supervaizer deploy local --name my-agent --generate-api-key`.
  2. Hit the health URL the command prints.
- Expected result: The container comes up with the same environment shape as a cloud deploy. The service information shows the selected environment.
- Important states: Day-to-day development stays on `supervaizer start --local`. This command is the image smoke test. When called without a name, the Python API derives the service name from the source directory, including the current directory by default.
- Source: `src/supervaizer/deploy/commands/local.py`, `docs/2025_10_LOCAL_TESTING.md`
- Verification: `tests/test_deploy_local_testing.py`, `tests/test_deploy_wiring.py`
- Known caveats: Requires `docker compose`, not `supervaizer start`.

## Deploy to a cloud platform

- Purpose: Build the controller image, push it, and run it on Cloud Run, App Runner, or DigitalOcean App Platform.
- Entry points:
  - `supervaizer deploy plan`
  - `supervaizer deploy up`
  - `supervaizer deploy status`
  - `supervaizer deploy down`
  - `supervaizer deploy clean`
- Access: The platform CLI credentials (`gcloud`, AWS, or `doctl`). `--name` is required on every command except `clean`.
- Preconditions: `pip install "supervaizer[deploy]"`, Docker running, `pyproject.toml` nearby. Cloud Run also needs `--project-id`.
- Main flow:
  1. `deploy plan` to preview.
  2. `deploy up` to build, push, and create or update the service.
  3. `deploy status` to read the URL. `deploy down` tears the service down.
- Expected result: The image is pushed to the platform registry. With `--generate-api-key` and `--generate-rsa`, `SUPERVAIZER_API_KEY` and `SUPERVAIZER_PRIVATE_KEY` are stored as platform secrets under those names. `SUPERVAIZER_PUBLIC_URL` is set from the service URL once the revision is ready.
- Important states: `--image` accepts `name[:tag]` only; a `/` is rejected. Unsupported platforms and failed prerequisites print an error and return. `deploy up` prints failures and still exits `0`.
- Source: `src/supervaizer/deploy/commands/up.py`, `src/supervaizer/deploy/cli.py`, `docs/2025_08_CLI.md`
- Verification: `tests/test_deploy_commands.py`, `tests/test_deploy_driver_registry.py`, `tests/test_deploy_wiring.py`
- Known caveats: Cloud Run services start private, and the runtime service account needs `secretAccessor` on each secret. App Runner sets no ECR access role and no instance role; treat that platform as experimental. Without the generate flags, each instance makes its own key. The image holds no credentials, only `SUPERVAIZER_PORT`.

## Keeping this current

- Add or update an entry when a workflow, route, navigation label, or access rule changes. Link the pytest that fails if the behavior regresses.
- Prefer the path and the command or button name. Do not record CSS selectors.
- Leave request bodies and error matrices in the existing contract docs. This file should stay short enough to scan.
- If a browser suite is added later, link the spec from the entry. Do not generate a second inventory of DOM snapshots.
- Agents that change a workflow should report the route, the journey, the expected result, and the pytest they ran.
