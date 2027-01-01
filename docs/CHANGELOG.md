# Supervaizer Changelog

All notable changes to this project will be documented in this file.

> The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Fixed

- **The links on the GitHub release pages work** (PR #287). `just ship-reconcile` copied the changelog and the release notes with links that are relative to `docs/`, so they were broken on the release page. `tools/release_notes.py` now makes them absolute at the tag of the release. A link that points outside the repository stops the script with an error. The links on the 2.x release pages are corrected.

### Tests

`uv run just test-cov -p no:sugar -q`

TOTAL    10643    281    97%

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 3644  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 165s  |
| Coverage   | 97%   |



## [2.3.0] - 2027-01-01

Cases work again after a controller restart. What to check and how to upgrade: [`docs/release_notes_v2_3_0.md`](release_notes_v2_3_0.md).

### Fixed

- **Jobs and cases from before a restart have their normal types** (PR #283). Before, `status` was text, and `job_context`, the account, the steps and the responses were dicts. So an update, a close or a human input of such a case, and some workbench pages, raised an error. A record that does not validate is now skipped and stays unchanged; the log names its id and the field, not the value.
- **The scheduled steps of cases from before a restart run** (PR #283). Affected: controllers with file persistence (`--persist` or `SUPERVAIZER_PERSISTENCE=true`). Before, these steps never ran.
  - A waiting step runs once. When its time is in the past, it runs in the first pass of the scheduler.
  - A step that the restart interrupted (`executing`) becomes `failed` with a reason. It does not run again.
  - A waiting step stored by 2.2.2 or earlier becomes `failed` when its time is in the past, because it possibly ran before. When its time is in the future, it runs at its time.
  - Before you upgrade: 2.2.2 and earlier did not store a cancellation, a new time or a run with Execute now. Such a step can still be `pending` in the file, and then runs at the time in the file. See [Upgrade from 2.2](release_notes_v2_3_0.md#upgrade-from-22).
  - A step that starts more than 120 seconds after its time gives a warning in the log with the delay.
  - What to check: an action that runs late, or after a restart. `job.agent_parameters` is `None` on a reloaded job. See [Scheduled steps after a restart](2025_08_PERSISTENCE.md#scheduled-steps-after-a-restart).
- **One scheduled step with a time without a time zone no longer stops the scheduled steps of all cases** (PR #283). The step becomes `failed` with the reason in its `error` and in the log, and the others run. What to do: pass a `datetime` with a time zone, for example `datetime.now(UTC) + timedelta(hours=1)`.
- **The number of a workspace is refused where the SDK needs its slug** (PR #278). An integer or a text of only digits (`42`, `"42"`) now raises `JobWorkspaceError` (a `ValueError`) before any request, in every call that takes a workspace. The message names the correct source, `account.job_workspace(request)`. Before, the SDK sent the request and Studio refused it.
  - `report_consumption(workspace_id=...)`; `workspace=` of the job, case and chat posts, `send_event`, `Case.start`, `ChatReply` and `RuleCheckpointGate`; `Case.workspace`; `workspace_headers`; `expected_workspace_id` of the context reads; and their `_sync` forms.
  - `Account.job_workspace(request)` refuses a `workspace.slug` of only digits too.
  - A slug with some digits, such as `team-2027`, and a call without a workspace work as before. `Account.workspace_id` is not checked. The SDK does not convert a number.
  - What to do: pass `account.job_workspace(request)`, not `request.workspace.id`. See [Workspace of a job](2026_05_SUPERVAIZER.md#workspace-of-a-job).
- **The documents no longer say that Studio accepts 1.x controllers** (PR #277). Studio 1.25.0 and later refuses a controller below 2.0.0 with HTTP 400 and an instruction to upgrade.

### Changed

- **The state of a scheduled step is stored** (PR #282). Before, a run, a cancellation or a new time changed only the memory, and the storage file still said `pending`.
  - The scheduler and Execute now in the workbench store `executing` before the action, then `completed` or `failed`. When the first save fails, the action does not run and the step stays `pending`. The scheduler tries again in the next pass; the workbench answers HTTP 500.
  - Cancel and a new time in the workbench, and `Case.cancel_scheduled_steps()`, are stored too. `Case.cancel_scheduled_steps()` now raises the error of the store when the file cannot be written.
  - Only the steps of the case are stored. A status that an admin page changed stays.
  - The scheduled steps of a case that an admin page deleted no longer run, and the save does not add the case again. The workbench answers HTTP 404 for them.
- **A case from before a restart uses the live account of the controller** (PR #283), when the workspace and the Studio address are the same. So a changed API key works for it. Other cases keep their stored account.
- **A second `Server` in one process keeps the running jobs and cases that are in memory** (PR #283). Before, it replaced them with copies from the store.
- **The workbench refuses a new time without a time zone** (PR #283): HTTP 400, `scheduled_at needs a time zone`.
- **Only the latest 2.x release gets security fixes** (PR #277). `SECURITY.md` named 1.x.

### Added

- **`schedule_tracked` on a stored scheduled step** (PR #282). It is true when this release or a later one made the step. A step stored by 2.2.2 or earlier does not have it, and reads as false until the first start of this release. The SDK sets it: do not pass it. It is not sent to Studio, and an ordinary step is stored without it.
  - Downgrade: 2.2.2 starts with a file of this release. But `create_case_repository()` of 2.2.2 raises `TypeError` (`unexpected keyword argument 'schedule_tracked'`) for a case with a scheduled step. See [Persistence](2025_08_PERSISTENCE.md#downgrade).
- **`StorageManager.update_object(type, obj_id, fields)`** (PR #282). It replaces only the given fields of a stored record. It returns False, and adds nothing, when the record does not exist.

### Tests

`uv run just test-cov -p no:sugar -q`

TOTAL    10643    281    97%

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 3604  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 125s  |

## [2.2.2] - 2026-12-31

**Who must upgrade:** a controller on 2.2.1 with file persistence (`--persist` or `SUPERVAIZER_PERSISTENCE=true`). For all other controllers, this release changes no behavior.

### Fixed

- **A case from before a restart no longer stops the scheduled steps of all cases** (PR #276). Affected: 2.2.1 with file persistence (`--persist` or `SUPERVAIZER_PERSISTENCE=true`), after a restart, when a stored running case has a step of any type. Each pass of the loop logged `[Scheduled step loop] Error: 'dict' object has no attribute 'scheduled_at'`, and no scheduled step of any case ran. `Case.cancel_scheduled_steps()` raised the same error for such a case. The loop now skips the steps of a case from before the restart and runs the due steps of the other cases. Not changed: the scheduled steps of cases from before the restart still do not run, as in earlier releases.
- **Documentation: the input of `job.start.preview`** (PR #275). The contract said that Studio adds the job name to the preview input as `name`. It is at `input.job.input.name`, and all the answers of a preview are at `input.job.input`, one level deeper than in `job.start`. The format does not change. See [Preview input and start input](2026_05_SUPERVAIZER.md#preview-input-and-start-input).
- **Documentation: the input of a scheduled start** (PR #275). Two texts said that it is the same as for a manual start. For an agent that declares a setup plan, Studio does not add the job name as `input.name` to a scheduled start. The behavior does not change. See [Scheduled start](2026_10_SCHEDULED_START.md#what-a-firing-looks-like).

### Changed

- **Repository housekeeping** (PR #270). `AGENTS.md` has a shorter GitNexus section, and the 2.1.0 section of this file has its test results. No package change.

### Tests

`uv run just test-cov -p no:sugar -q`

TOTAL    10475    327    97%

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 3206  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 421s  |

## [2.2.1] - 2026-12-25

### Fixed

- **An HTTP controller posts the events of a guest job to the workspace of the job** (PR #261). `Account.job_workspace(request)` now returns the checked `request.workspace.slug` for a controller with a public URL too, not None. So `start_job_run`, the job end that the SDK reports and `RuleCheckpointGate.from_job_start` post to the workspace of the job, and so do `Case.start` and `ChatReply` when the code passes `workspace=account.job_workspace(request)`. Before, these posts went to the workspace of the account, and Studio refused them for a job of a guest workspace (404 for job, case and step events; 409 `job_final` for chat on newer Studio versions, which stopped the run).

### Changed

- **`Account.job_workspace` on an HTTP controller** (PR #261). In 2.2.0 it returned None for every controller with a public URL. Affected: controllers with a public URL whose agents run jobs of a guest workspace. Outbound controllers do not change. No signature changes.
  - When the slug of the request equals the workspace of the account, the requests do not change (the same address, headers and body).
  - When the request names no workspace (no `workspace.slug`, or a blank one), it returns None, and the posts go to the account workspace, as before.
  - A `workspace.slug` that is not a slug raises `JobWorkspaceError`, and nothing is sent. Before, an HTTP controller did not read it.
  - Code that already passes `workspace=account.job_workspace(request)` needs no change: its posts now go to the workspace of the job.
  - Not repaired: code that calls `Case.start`, `ChatReply` or a `push_*` method without `workspace=` still posts the cases and the chat of a guest job to the account workspace. The rule checkpoint of such a job then fails too (404): Studio looks up its case in the workspace of the job.
  - What to do: pass `workspace=account.job_workspace(request)` to `Case.start`, `ChatReply`, `push_job_update`, `request_job_refresh`, `push_chat_delta`, `push_chat_message` and their `_sync` forms. Set `Case.workspace` on a `Case` that you build yourself. See [Workspace of a job](2026_05_SUPERVAIZER.md#workspace-of-a-job). When all jobs run in the workspace of the account, you need no change.
- **Source cleanup without a change of the documented API** (PR #265). Dead code, repeated code, narrating comments and double license headers are gone from `src/`. The admin pages no longer show placeholder values (agent type, status, model settings and the debug box) or agent filters that did nothing, and `supervaizer deploy` prints a shorter message when `pyproject.toml` is missing. The server no longer logs its public key at start. The validator methods `ActionDefinition.strip_display_text` and `SurfaceDefinition.strip_display_text` are gone; the fields are checked as before.
- **Repository housekeeping** (PRs #262, #263, #264, #266). Dead tools and settings, stale documentation and repeated tests are gone, and the integration and migration skills link to the Hello World example that exists. The file list of the wheel differs from 2.2.0 by two templates (PR #265): an unused deploy template is gone and an admin template is new.

### Tests

`uv run just test-cov -p no:sugar -q`

TOTAL    10474    330    97%

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 3203  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 186s  |

## [2.2.0] - 2026-12-24

What changed and how to upgrade: [`docs/release_notes_v2_2_0.md`](release_notes_v2_2_0.md).

### Added

- **The workspace of a job for job, case and chat posts** (PR #257). `push_job_update`, `request_job_refresh`, `push_chat_delta`, `push_chat_message`, their `_sync` forms, `send_start_case` and `send_update_case` take the keyword `workspace=`, the slug of the workspace of the job. The address, the `workspace` header and the body `workspace` then name it. New names: `Account.job_workspace(request)` (reads `request.workspace.slug`), `Account.workspace_headers(slug)`, `Case.start(..., workspace=)` (keyword only) and `Case.workspace`, `ChatReply(..., workspace=)`, `RuleCheckpointGate(..., workspace=)`, and `JobWorkspaceError`, a `ValueError`. The SDK accepts only the form of a Studio workspace slug: letters, digits, `-` and `_`, at most 50 characters. `start_job_run`, the job end that the SDK reports and `RuleCheckpointGate.from_job_start` pass the slug on. See [Workspace of a job](2026_05_SUPERVAIZER.md#workspace-of-a-job).

### Changed

- **Breaking for an outbound host: every job, case and chat post needs `workspace=`** (PR #257). An outbound host is an application that runs the SDK with an outbound account, such as a plugin. It must store the workspace slug of each job at `job.start` and pass it on. On an outbound account, a post without it, with a blank value or with a value that is not a slug raises `JobWorkspaceError` (a `ValueError`) and sends nothing. No setting turns this off.
  - Pass `workspace=` to `push_job_update`, `request_job_refresh`, `push_chat_delta`, `push_chat_message`, `send_start_case`, `send_update_case` and `send_event` (job, case and chat events), to their `_sync` forms, to `Case.start` and `Case.start_sync`, and to `ChatReply` and `RuleCheckpointGate`. A `Case` that you build yourself, or that an older version stored, needs its `workspace` set.
  - `Account.job_workspace` raises the same error for a request without a valid `workspace.slug`.
  - An override of `send_event` or `send_event_sync` with the old two arguments fails on an outbound account and fails the mypy override check.
  - A controller with a public URL that omits `workspace=` sends the same requests as before. Registration, effect events, context reads, agent reads and telemetry stay on the account workspace.
  - See [Upgrade an outbound host](2026_05_SUPERVAIZER.md#upgrade-an-outbound-host).

### Fixed

- **Studio no longer refuses with 403 the job and chat events of a guest job** sent by an outbound controller that passes `workspace=` (PR #257). They went to the owner workspace.

### Tests

`uv run just test-cov -p no:sugar -q`

TOTAL    10727    354    97%

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 3394  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 64s   |

## [2.1.1] - 2026-12-23

### Changed

- **`orjson` is no longer a dependency** (PR #253). The SDK did not import it. `orjson` 3.11.9 has three open advisories with no fixed version (PYSEC-2026-4403, PYSEC-2026-4405, PYSEC-2026-4406), which made the security scan of `develop` fail. If your own code imports `orjson`, or uses the `ORJSONResponse` of FastAPI, add `orjson` to your own dependencies.
- **Dependencies** — GitHub Actions: `softprops/action-gh-release` 3.0.6 (PR #247). No runtime change.
- **Repository housekeeping** (PR #246) — `AGENTS.md` names the weekly session review, and the tracked `.agentsroom` files are gone. No package change.

### Fixed

- **A write to `MemoryDedupeStore` no longer scans the whole store** (PR #253). Near the bound of 100,000 entries each write took about 7 ms on the event loop of the channel; it now takes a few microseconds, whatever the size. Expiry, the bound, the order of eviction and the warning do not change.

## [2.1.0] - 2026-12-23

What changed and how to upgrade: [`docs/release_notes_v2_1_0.md`](release_notes_v2_1_0.md).

### Added

- **Chat agents: one thread is one job** (PR #248). An agent that declares `capabilities.chat` (`ChatCapability`: `max_message_chars`, `streams`) shows in Studio as a chat. The registration is refused without the declared actions `job.start` and `job.message`. New generic actions: `job.message` (a later message: `input.message = {"id", "text"}`, `idempotency_key` `msg:<message id>`, answer `ok` at once, `chat.busy` while a turn is open) and the optional `job.message.stop` (stop a turn). New events `supervaizer.chat.delta` and `supervaizer.chat.message` (`EventType.CHAT_DELTA`, `CHAT_MESSAGE`), sent with `Account.push_chat_delta`, `push_chat_message` and their `_sync` forms, or with `ChatReply`, which orders, limits and batches the deltas. New helpers `read_chat_message`, `read_chat_stop` and `chat_busy_result`, the example `examples/chat_agent_example.py` and the new core module `chat.py`. `build_agent_registration` takes `chat=`. The contract version stays 2: an agent with no `chat` registers and behaves as before, and its registration holds no `chat` key. See [Chat agents](2026_12_CHAT_AGENTS.md).
- **`ActionResult.errors`** (PR #248). A declared, optional list for the reasons of a `status: "error"` answer, such as `{"code": "chat.busy", "message": ...}` or the `idempotency_conflict` of a `job.start`. It is left out of the JSON when empty and takes items of any shape, so the answers that agents sent with an undeclared `errors` field do not change on the wire. `stale_run` is unchanged: a top-level field of the answer.
- **The outbound channel deduplicates `job.message`** (PR #248). It keeps the answer of a `job.message` with status `ok` for 24 hours by `idempotency_key`, with the workspace and the agent. The key of a `job.start` is unchanged. A 409 `job_final` on a chat event raises `JobFinalError`. A `supervaizer.chat.delta` does not log a success line.
- **The optional `usage` of a chat turn** (PR #249). `ChatMessageDetails` gets one optional field `usage` (`ChatUsage`: `case_id`, and `models`, a list of `ChatModelUsage` with `provider`, `model`, `input_tokens`, `output_tokens`, optional `cache_read_tokens` and `cache_write_tokens`, and optional `amount` with `currency`, only together). It goes only on the message that ends a turn (`awaiting_reply` false), for every status; the SDK refuses it with `awaiting_reply` true before it sends. `amount` travels as the text of a decimal, as the billing amounts do. `ChatReply.finish`, `Account.push_chat_message` and `push_chat_message_sync` take `usage=`. A message without `usage` keeps its wire form (no `usage` key), and the contract version stays 2. See [Usage of a turn](2026_12_CHAT_AGENTS.md#usage-of-a-turn).
- **`capabilities.job_end_report`: how Studio learns that a run ended** (PR #243). Optional, `"sdk"` or `"agent"`. For `"sdk"` the SDK also pushes a final `job_state` that a `job.start` or `step.awaiting.submit` handler answers, and logs a start that reports nothing. An agent with `job.start` and no value starts with a warning. Studio will require a version with this capability later. `supervaizer migrate` prints advice and keeps its exit code. See [Report the end of a run](2026_05_SUPERVAIZER.md#report-the-end-of-a-run).
- **`start_job_run`: the SDK reports the end of a run** (PR #241). A `job.start` handler returns `start_job_run(controller, request, work)`. The SDK runs the work and pushes `completed`, or `failed` when it raises. It drops that push after a `job.stop` or `job.complete` that answered `ok`, and it never asks for a refresh. See [Report the end of a run](2026_05_SUPERVAIZER.md#report-the-end-of-a-run).
- **`Account.next_job_revision(job_id)`** (PR #239). It returns the `revision` for the next push of one job, from one counter per job of the process. A revision is at least the time in milliseconds, so the host needs no counter of its own, and a `stale_revision` answer raises the counter. See [Job revision](2026_05_SUPERVAIZER.md#job-revision).
- **Run number of a job call and the stale run answer** (PR #236). `ActionRequest.job_run` numbers the run on `job.start`, `job.stop` and `job.complete`; `ActionResult.stale()` answers a call of a run that is over; `supervaizer.contracts.job_run_is_stale` decides. The SDK does not apply it for you: see [the rules](2026_05_SUPERVAIZER.md#run-number-and-stale-runs).
- **Embeddable core manifest** (PR #222). `src/supervaizer/core_manifest.toml` lists the modules that import with only `pydantic`, `httpx`, `cryptography` and `websockets`, with relative imports, so another package can vendor them. `tests/test_core_manifest.py` imports them in a subprocess without FastAPI, loguru, demjson3 and the other server libraries. See [`docs/2026_12_EMBEDDABLE_CORE.md`](2026_12_EMBEDDABLE_CORE.md).
- **Core logging interface** (PR #222). `supervaizer.logging_interface` holds `CoreLogger`, `StdlibLogger` and `set_log_backend`. Core modules log through it. `supervaizer.common.log` is unchanged for callers.

- **`Controller`: A2A dispatch without FastAPI** (PR #223). `supervaizer.Controller` holds the agents, the account, the action and surface handlers, `server_id`, `private_key`, the workspace authorization settings and an event sink. Register handlers with `@controller.action` and `@controller.surface`, then call `dispatch_json_rpc(controller, body, workspace_authorization_token=...)`. `supervaizer.controller_registry` is in the core manifest. `SubscriberEventSink` and the `EventSink` protocol let a controller receive effect events; a controller with no sink drops them, counts them in `dropped_event_count` and logs once. See [`docs/2026_12_EMBEDDABLE_CORE.md`](2026_12_EMBEDDABLE_CORE.md).

- **`revision` on job pushes** (PR #227). `Account.push_job_update` and `push_job_update_sync` accept `revision`, an integer that increases per job, and send it in `details.revision`. An outbound controller must pass it: without it the SDK raises `ValueError`. A process that builds its own `Account` for an outbound controller calls the new `Account.require_job_revision()`.
- **`OutboundChannel.wait_connected()`** (PR #231). It returns when the channel is connected and welcomed, and raises `ChannelError` when `run()` ends first. The channel doc now describes it with the `connected` property.
- **Outbound controller channel** (PR #225). `await OutboundChannel(controller).run()` dials out to Studio over a WebSocket, with no web server: controller channel contract version 1, with dedupe by request id and by `job.start` idempotency key, responses that survive a reconnect, the close codes `1012`, `4401`, `4409` and `4426`, and a pluggable `DedupeStore`. `websockets>=15.0` ships as the optional `channel` extra. Studio does not serve the channel yet. See [`docs/2026_12_OUTBOUND_CHANNEL.md`](2026_12_OUTBOUND_CHANNEL.md).
- **Pairing client and Studio event sink** (PR #225). `pair()` exchanges a one-time code for a controller credential. `StudioEventSink` posts the events of a `Controller` to `ctrl-events`. `EventType.EFFECT` (`supervaizer.effect`) is new. The channel modules and `studio_handshake` are in the core manifest.

### Changed

- **`MemoryDedupeStore` is bounded** (PR #248). It holds at most `max_entries` entries (default 100,000). At the bound it drops the entries that were written first and logs one warning for the store; a repeat of a dropped key runs again. Before, it had no bound. Pass a durable `DedupeStore` if that is not acceptable.
- **`start --local` no longer shows a configured API key** (PR #235). The console prints a mask and the last 4 characters of `SUPERVAIZER_API_KEY`, and no character for a key of 8 characters or fewer. If you copied the key from that output, read it now from your configuration: the environment variable or `.env`. The default key `local-dev` still shows.

- **Warning for a generated server id** (PR #230). When the SDK made the server id itself, `Server.launch()` logs one warning per process before it registers with Studio: the id is new at each start, what that causes, and how to set `SUPERVAIZER_SERVER_ID`. A controller with a configured or paired id logs nothing. The texts that called the id persisted or stable are corrected: nothing stores it.

- **`Server` owns a `Controller`** (PR #223). `server.controller` holds the handler registries and what dispatch reads. `Server(...)`, `@server.action`, `@server.surface`, `register_action` and `register_surface` keep their signatures. `register_action_handler`, `register_surface_handler`, `dispatch_json_rpc`, `publish_event`, `subscribe_events` and `stream_events` also accept a `Controller`. `app.state.action_handlers`, `surface_handlers` and `event_subscribers` are the same objects as before.
- **No import side effects in the core** (PR #223). `account_service` and `context` build their shared `httpx` clients and register their exit hook on first use, not at import. `account_service` sets the `httpx` logger to `DEBUG` at import only in a server install (`logging_interface.is_server_install()`, set by `import supervaizer`). An embedded copy never sets it. Server installs see the same logs.
- **Workspace authorization names the missing `server_id`** (PR #223). When the audience or a local-mode context needs a `server_id` and the controller has none, dispatch answers `workspace_authorization_server_id_missing`. A `Server` always has one.
- **`ApiSuccess` decodes a string detail with standard JSON** (PR #222). Number types in `ApiSuccess.detail` now follow standard JSON: a value such as `0.30000000000000004` is a `float` and no longer a `Decimal`, and `1e2` is `100.0` and no longer `100`. A string that is not strict JSON, such as a body with single quotes, unquoted keys, a trailing comma or a comment, now raises `json.JSONDecodeError`. Before, `demjson3` accepted it. The SDK no longer depends on `demjson3`; remove it from your environment if only the SDK needed it.
- **No new behaviour for server installs** (PR #222). Importing `supervaizer` installs the loguru backend, so log output is the same. `supervaizer.protocol.a2a` loads `create_routes`, `create_controller_routes` and the agent card helpers on first access. Importing `supervaizer.protocol.a2a.controller` no longer loads the routes. `stream_events` accepts any object with `is_disconnected()`, such as a FastAPI `Request`.

- **A cached JWKS key has an age limit** (PR #231). Affected: every controller that uses a JWKS URL, the HTTP controllers of today included. Before, a fetched key was kept until the process stopped. Now the SDK fetches it again after 5 minutes, so a key that Studio removes stops working without a restart. **The agent now needs to reach the JWKS address of Studio at least every 20 minutes.** If it cannot, it refuses every action and surface with `workspace_authorization_jwks_unavailable` until a fetch works; no restart is needed. Inside those 20 minutes a failed fetch keeps the old key, logs a warning and waits 30 seconds. Past them each request tries a fetch, and the SDK logs one line when the refusals start and then at most one line every 30 seconds. A token with an unknown key id no longer fetches for each request: after an answer without the id, other ids that the answer did not hold are refused for 30 seconds with no fetch, so a key that Studio publishes in that time is accepted when the 30 seconds end. A JSON answer with no `keys` member now counts as a failed fetch.
- **A refused job event is no longer a plain HTTP error** (PR #231). Affected: hosts that call `push_job_update`, `push_job_update_sync`, `request_job_refresh` or `request_job_refresh_sync`. When Studio answers 409 with `code: "job_final"`, the call raises `JobFinalError`, which is not an `httpx.HTTPError`: stop the run of that job. A push that gets 409 with `code: "stale_revision"` returns `StaleRevisionResult`, an `ApiError`, and raises nothing: drop that push and continue. Code that reads the HTTP error of these two answers must change. Studio sends them with Studio pull request 1352: `job_final` only to a controller that paired over the outbound channel, and `stale_revision` also to an HTTP controller that sends a `revision`. The new module `job_push.py` is in the core manifest.

### Fixed

- **A workspace token is refused at its expiry second** (PR #216). The check is now `exp + leeway <= now`; before, a token was still accepted during that one second.
- **The agent card names the workspace token header** (PR #216). The authentication description now says that most `/a2a` actions and surfaces also need `X-Supervaize-Workspace-Authorization`, with the bootstrap and local-mode exceptions.
- **Deployment and migration output** (PR #216). An AWS App Runner service that reports a failed status now fails the deployment at once; before, the error was logged at debug level and the deployment waited for the timeout. The local Docker deployment takes its service name from the directory also when the source is `.`, and shows the selected environment in place of `dev`. The `supervaizer migrate` preview shows the whole rewritten line when a line has more than one change.
- **Two more log lines hold no free text of Studio, and the revision map is bounded** (PR #244). The success line of an event (`POST Event JOB_UPDATED sent : <id>`) gives the `id` only when it is a token of at most 80 characters from `A-Z`, `a-z`, `0-9`, `.`, `_`, `:` and `-`, else `<id_chars=<length>>`; `ApiSuccess.id` is unchanged. The failed-send line of an HTTP error that is neither a status error nor a connect or timeout error (for example `RemoteProtocolError`) gives `message_chars=<length>` in place of up to 300 characters of its text. `job_push._revisions` now keeps at most 1024 jobs (the job used longest ago goes first) and drops a job when Studio answers `job_final`; the revision counter does not change.
- **Free text of Studio stays out of three log lines** (PR #242). The `job_final` line gives `final_status` only when it is a word of at most 32 characters from `a-z`, `0-9` and `_`, else `final_status_chars=<length>`. The lines of a refused send and of a refused consumption report no longer hold the message of an `httpx.HTTPStatusError`, which carries the reason phrase of the answer: they give the status and the error type. They write `X-Request-ID` only when it holds at most 64 characters from `A-Z`, `a-z`, `0-9`, `.`, `_` and `-`, else `request_id_chars=<length>`. Raised errors and return values do not change.
- **The `Case` API works with Studio** (PR #240). `Case.start`, `update`, `patch_step`, `request_human_input`, `receive_human_input` and `close` sent `agent.case.start` and `agent.case.update`, which Studio refuses with 400. They now send `supervaizer.job.updated` with the complete case. `CaseStartEvent` and `CaseUpdateEvent` keep their names and are now `JobUpdatedEvent` subclasses, so `event.type` is `JOB_UPDATED`. `close` now adds its final step to `case.updates`, `Case.finished_at` is in UTC, `Case.started_at` and `CaseNodeUpdate.awaiting_input` are new, `close` completes a case that still waits for input, `patch_step` raises `ValueError` for a step number that would leave a gap, and `request_human_input` raises `ValueError` for a `supervaizer_form` without valid `answer.fields`. See [the rules and limits](2026_05_SUPERVAIZER.md#cases-sent-with-the-case-api).

- **A failed send does not write the event payload to the log** (PR #237). The SDK logs the event type, the ids, the HTTP status, the request id, the Studio error code, the exception class (and, for a transport error, its message), and the payload size. It no longer logs the payload or the answer of Studio. Case and step log lines give sizes in place of text, an invalid channel frame and an invalid action or surface result are logged by error type and place (the traceback of a handler exception stays, with its message), and `str(ApiError)` holds `payload_bytes` in place of the payload and the response body. `ApiError.payload`, `.dict` and `.json_return` are unchanged. A copy of the embeddable core must also hold the new `send_log.py`: copy the manifest again.
- **`debug_env.py` masks more secrets** (PR #235). It now masks the password in a URL that holds a user name and a password, variables whose name holds `_PASSWD`, and secret names in any letter case.
- **Secrets stay out of the SDK log** (PR #233). A parameter that the agent does not declare is now logged and reported by its name only; before, the log line and the error held its value. A traceback in the text log no longer prints the values of variables, so a workspace token cannot appear there. A rejected request body (422) is logged by error type and place only. The `debug_env.py` deployment script masks variables whose name holds `TOKEN`. A host with its own loguru sink must set `diagnose=False` on it, and a host that keeps the loguru default sink must replace it.
- **Keys and tokens are not in the text of SDK models** (PR #231). `repr()` and `str()` no longer show `Account.api_key`, `Server.api_key`, `Server.private_key`, `Parameter.value`, `RequestFrame.workspace_authorization`, `RuleCheckpointSnapshot.checkpoint_token` or `DeploymentPlan.target_secrets`. Before, a logged traceback could print them. The fields keep their values.
- **Errors in a copy of the embeddable core** (PR #228). In a copy that holds only the manifest modules, `protocol.a2a.create_routes` and the other names whose module is not copied now raise `ModuleNotFoundError` that names the module and says that it is not part of the embeddable core. `configure_controller_logging` is server only: with the standard library backend it raises `RuntimeError` instead of `AttributeError`, and changes nothing. Server installs behave as before.
- **Channel: the token check comes before stored answers** (PR #231). The channel checks the workspace token of each request before it reads the dedupe store or joins a running call. Before, a repeat of a known request id or `job.start` idempotency key got the answer without a check. A stored answer is now bound to the request id, method, workspace id, agent slug and action or surface, so the store key of a request changed. `prepare_json_rpc` is new: it validates and authorizes a request without running it.
- **A late JWKS answer does not bring a removed key back** (PR #234). When two fetches ran at the same time and the older answer arrived last, the SDK stored it, and a key that Studio had removed worked for 5 more minutes. An answer now counts from the start of its fetch: the SDK does not store it when a later fetch did not find a key, or holds a newer copy of this one.
- **Channel: a long degraded reason no longer closes the connection** (PR #238). Studio closes a socket on a frame above 64 KiB that is not a response. `set_state` now cuts the reason at 500 characters and accepts an exception, and `OutboundChannel` raises `ValueError` for a `hello` above 64 KiB or an `environment` above 255 characters.

### Tests

`uv run just test-cov -p no:sugar -q`

TOTAL    10617    354    97%

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 3167  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 76s   |

## [2.0.1] - 2026-12-08

### Changed

- **SDK docs for the docs site** (PR #215). The reference docs use the 2.0 API names. The release bump now updates the version line in `docs/model_reference/*.md`.

### Fixed

- **Workspace authorization default for production Studio** (PR #214). A `Server` with A2A endpoints and a `supervisor_account` on production Studio (`https://app.supervaize.com`) now enables workspace authorization by default. It derives the issuer and the workspace JWKS URL from the account. Before this fix, such a server did not start until you set the `SUPERVAIZER_WORKSPACE_AUTH_*` variables. Explicit `workspace_authorization` settings and those variables take precedence. Other Studio deployments must still supply their own settings.

## [2.0.0] - 2026-12-08

What's new, with examples: [`docs/release_notes_v2_0_0.md`](release_notes_v2_0_0.md).

> **2.0.0 breaking release** for agent source. Ship with `just ship major`. **Studio 1.23.0+** supports Supervaizer 2.0.0. At this release, Studio still supported Supervaizer **&lt; 2.0**. This is no longer true: Studio 1.25.0 and later refuses a controller below 2.0.0 with HTTP 400 and an instruction to upgrade. See [`docs/release_notes_v2_0_0.md`](release_notes_v2_0_0.md).

### Breaking

- **Drop the V2-prefixed public API and wire keys** — Pre-2.0 Python names and wire keys are gone in this SDK. The `/jobs` / `AgentMethod` stack is removed; every agent must declare `registration` and run jobs through `POST /a2a`. Studio **1.23.0+** accepts the new keys; at this release, 1.x controllers still worked on that Studio. Studio 1.25.0 and later refuses a controller below 2.0.0 with HTTP 400 and an instruction to upgrade.
  - **Python renames:** `V2ActionRequest` → `ActionRequest`, `build_v2_agent_registration` → `build_agent_registration`, `Agent.supervaizer_v2_registration` → `registration`, `@server.v2_action` / `@server.v2_surface` → `@server.action` / `@server.surface`.
  - **Wire keys:** registration payload field `registration` (not `supervaizer_v2`); agent card puts the registration under flat `supervaizer` (no nested `v2`); job events `supervaizer.job.updated` / `supervaizer.job.refresh_requested`; agent card URL `/.well-known/agents/{slug}_agent.json` only.
  - **Required upgrade path:**
    1. Run `supervaizer migrate PATH` (or `python -m supervaizer.migrate PATH`); apply with `--write`, then delete any reported `AgentMethod` / `methods=` usage.
    2. Follow the coding-agent skill [`skills/supervaizer-migrate/`](https://github.com/supervaize/supervaizer/tree/main/skills/supervaizer-migrate/) (upgrade existing agents) and [`skills/supervaizer-integration/`](https://github.com/supervaize/supervaizer/tree/main/skills/supervaizer-integration/) (new or incomplete integrations).
    3. Contract and examples: [`docs/release_notes_v2_0_0.md`](release_notes_v2_0_0.md), [`docs/2026_05_SUPERVAIZER.md`](2026_05_SUPERVAIZER.md), [`docs/2026_05_PROTOCOLS.md`](2026_05_PROTOCOLS.md), [`docs/product/feature-map.md`](product/feature-map.md), public guides at [Supervaizer Controller](https://docs.runwaize.com/docs/category/supervaizer-controller), Hello World at [supervaize/supervaize_hello_world](https://github.com/supervaize/supervaize_hello_world).
- **Controller contract 1.1** — Registration `endpoints` no longer advertise removed job start/stop/custom/status/validate-method-fields URLs. Kept keys match mounted routes only. Job start/stop use `POST /a2a`.

### Changed

- **Scheduled steps use ActionRequest** — A due `scheduled_method` that matches a declared `ActionMethod` runs through `Agent.execute_action_method` with job/case context. Workbench Execute now uses the same allow-list. Start/Stop buttons are removed from the workbench UI (start jobs via `POST /a2a`).

### Fixed

- **Scheduled action results** (PR #209). The scheduler and Workbench Execute now wait for async handlers. They mark the step as failed if the handler raises or returns an error. They reject a method path shared by several actions before calling the handler.
- **Scheduled queue changes** (follow-up to PR #209). The scheduler rechecks each queued step before execution. It skips steps that an operator has cancelled, postponed, or already started.
- **Migration diagnostics** (PR #209). `supervaizer migrate` reports removed SDK symbols imported under aliases and exits with status 1.

### Tests

`uv run just test-cov -p no:sugar -q`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 1758  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 29s   |

---

Test coverage:

Name Stmts Miss Cover
TOTAL 8522 563 93%

---

just must run

⠦ 17024/17024 🎉 11490 🫥 577 ⏰ 7 🤔 0 🙁 4950 🔇 0

## [1.14.0] - 2026-12-02

What's new, with examples: `docs/release_notes_v1_14_0.md`.

### Added

- **Agent-defined Studio views** (PR #202) — Optional typed `presentation` on registration: labels, collection view and layout choices, Basic A2UI surface ids, and optional case and step tags with explicit omit and clear. Registrations without `presentation` serialize as before. Studio owns authorization and guardrail decisions for A2UI actions and tag visibility. See `docs/2026_05_SUPERVAIZER_v2.md`.
- **Graph and metric catalog** (PR #203) — Dashboard widgets accept optional `description`, `kind` (`chart`, `table`, `metric`) and `default_visible`, so Studio can list the graphs an agent sends and let the mission manager show or hide each one per mission. Unset fields are not sent; existing registrations are unchanged. See `docs/2026_05_SUPERVAIZER_v2.md`.

### Changed

- **Dashboard catalog keys** (PR #203, #204) — A registration fails when two dashboards share an id, or when two widgets share a surface, a `kind`, and an id. An omitted `kind` counts as `chart`. The same id on another surface, or with another `kind`, is a different choice. Studio keys visibility on that composite.
- **Parallel tests** — pytest runs on one worker per CPU (`pytest-xdist`, `-n auto`). `TEST_WORKERS` overrides `just test` (`0` stays in one process). Mutation runs stay on one worker.

### Tests

`uv run just test-cov -p no:sugar -q`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 1925  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 50s   |

## [1.13.0] - 2026-12-01

### Added

- **Encrypted workspace job parameters** (PR #197) — Agents that declare `job.start` and read `request.agent_parameters` opt in with `encrypted_job_parameters=True`. The controller authenticates the workspace before decrypting, binds the envelope to the authorized workspace, agent slug and job ID (RSA-OAEP + AES-GCM), rejects invalid envelopes, and redacts parameter material from protocol errors. Handlers see request-scoped `SecretStr` values. Existing registrations omit the opt-in; re-register after enabling. Requires the companion Studio change. See `docs/2026_05_SUPERVAIZER_v2.md`.

### Changed

- **Mutation testing** (PR #194) — Mutmut runs the suite in isolated processes (including a macOS proxy workaround). `just` recipes cover mutation runs and results. The default `uv` development group includes the `test` extra so a bare `uv sync` installs test dependencies. Generated mutation data stays local; three singleton modules and two incompatible tests are excluded.
- **Dependencies** — GitHub Actions: `trufflesecurity/trufflehog` 3.99.9 (PR #192), 3.100.1 (PR #195); `astral-sh/setup-uv` 10.4.0 (PR #196); `google/osv-scanner-action` reusable workflows 2.7.1 (PR #191, #193). No runtime change.

### Fixed

- **Access-denial logs redact API keys** (PR #194) — Short keys no longer appear in full in access-denial logs, and longer keys no longer expose a usable prefix.
- **Non-object JWKS payloads fail closed** (PR #194) — A JWKS response that is not a JSON object raises an authorization error instead of an internal server error.
- **Conflicting Studio agent identities are rejected** (PR #194) — Registration refuses conflicting Studio agent IDs for the same slug before applying bindings.

### Tests

- **Checkpoint recovery and token validation** (PR #198) — Missing recovery checkpoints and interrupted advancement cannot replay an effect. Malformed JWT header, claim, and signature segments return the workspace authorization error without invoking an action handler.
- **Controller reliability and contract coverage** (PR #199) — Health summaries cover unequal result counts and multi-endpoint API-key forwarding, timeouts, retries, backoff, and success thresholds. Checkpoint tests cover reordered fields, persisted context hashes, and date values. Job update/refresh helpers assert complete Studio payloads; mission-metadata tests cover the 4,096-byte boundary, URL-safe encoding, Unicode, nested fields, and invalid input.

`uv run just test-cov -p no:sugar -q`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 1905  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 83s   |

`just mutmut run`

⠹ 17719/17719 🎉 12365 🫥 98 ⏰ 0 🤔 0 🙁 5256 🔇 0 🧙 0

## [1.12.0] - 2026-11-16

### Added

- **Job progress events for v2 agents** (PR #185) — A v2 agent can push its progress to Studio; Studio does not poll a running job. `Account.push_job_update(job_id, job=, cases=, removed_cases=, reason=)` sends `supervaizer.v2.job.updated` with a job, case and step patch. `Account.request_job_refresh(job_id, input=, reason=)` sends `supervaizer.v2.job.refresh_requested`, and Studio then calls `job.sync`. Both have a `_sync` variant and put the Studio job id in `source.job`. New exports: `V2JobUpdatedEvent`, `V2JobRefreshRequestedEvent`; `EventType` gains `V2_JOB_UPDATED` and `V2_JOB_REFRESH_REQUESTED`. The `sender` argument of `send_event` accepts `None`. `docs/2026_05_SUPERVAIZER_v2.md` states the status contract: `stopped` means "not started"; a running job or case is `in_progress` or `awaiting`. `V2CaseSnapshot` gains optional `started_at` and `finished_at`; `V2StepSnapshot` gains optional `cost` and `is_final`. Studio reads them, and an unset field is not sent. The Step section of the doc now gives `in_progress` as the status of a running step. Requires a minor release.

### Changed

- **Dependencies** — `uv.lock`: `opentelemetry-api` 1.45.2 (PR #183). GitHub Actions: `softprops/action-gh-release` 3.0.4 (PR #184). No runtime change.

### Tests

`uv run just test-cov -p no:sugar -q`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 1614  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 61s   |

Name Stmts Miss Cover
TOTAL 8789 522 94%

Coverage HTML written to dir htmlcov
1614 passed in 122.43s (0:02:02)

## [1.11.1] - 2026-11-09

### Changed

- **Integration skill workflow and helper** (PR #177) — The skill adds **greenfield**, **upgrade**, and **recs-accepted** modes so existing agents skip redundant interview rounds when the mapping is already clear. Connect to Studio targets production Supervaize Studio only. `scaffold-integration` resolves `supervaizer` from the project venv or `uv run supervaizer`. `env-status` reports workspace-authorization variable presence and URL hostnames (never secret values), with optional `--probe-jwks`. The smoke path documents the required `surface` field on `supervaizer/action.invoke` and grant re-accept after registration changes. Skill and helper tests extended. Skill and tooling only; not part of the wheel.

## [1.11.0] - 2026-11-09

### Added

- **`supervaizer login`** (PR #166) — Logs a developer in to Studio from the terminal with a device authorization: the command prints an approval page and a code, the developer signs in or signs up in the browser (Google included) and approves, and the command writes the three `SUPERVAIZE_*` variables and the three `SUPERVAIZER_WORKSPACE_AUTH_*` variables to an environment file (`.env` by default). It prints variable names only, never a value. `supervaizer start --env-file <file>` loads such a file before the control script. After a registration, the start log shows the Studio page of each agent when Studio sends `studio_url` in the handshake agent entries. Needs a Studio with the `/api/v1/cli/device/` endpoints; an older Studio gets a clear error. Requires a minor release.
- **Integration skill in the SDK** (PR #165) — The Supervaizer integration skill for coding agents moves from `runwaize/runwaize_skills` to `skills/supervaizer-integration/` and ships with the repository. It interviews the developer about the mission, job, case and step mapping, then builds the integration topic by topic (parameters, fields, shared resources, cost, human in the loop, guardrail controls, Configure screen, analytics). It holds the process only and points to the guides at docs.runwaize.com, `supervaizer scaffold`, `docs/` and the Hello World example for the contract. `.claude-plugin/marketplace.json` lets Claude Code install it with `/plugin marketplace add supervaize/supervaizer`. The skill is not part of the wheel. `docs/2026_05_SUPERVAIZER_v2.md` documents the `job.configurator` and `job.analytics` surfaces, the `Dashboard` document and the job snapshot keys Studio reads. The skill also covers the Studio side (account, Developer access, API key, registration, workspace authorization, refused registrations), hosting and deployment, artifacts, scheduled start and the billing catalog.

### Changed

- **Integration skill helper and review fixes** (PR #166) — `env-status` prints variable names only. `invoke-action` and `load-surface` fail on a JSON-RPC error. Both commands forward the job, case, step and draft-session ids; `invoke-action` sends no made-up job id. `spec-template` keeps an existing spec file unless `--force`. The cost task is listed only when the spec has a cost. The helper path uses `${CLAUDE_SKILL_DIR}`; the SDK install step is first and the install id is `supervaizer-integration@supervaizer`.
- **Production Python refactors** (PR #163) — Agent lifecycle, CLI startup, contracts, authentication, REST routes, deployment, and example jobs use smaller functions. Shared helpers replace repeated decisions. Characterization tests preserve existing payloads, errors, logs, and execution order. All scored production Python functions have CRAP below 10. The documentation generator remains exempt.
- **Admin and workbench route factories split** (PR #163) — `create_admin_routes` (CRAP 1046) and `create_workbench_routes` (CRAP 1104) held every handler as a nested closure. Handlers are now `AdminHandlers` methods and module-level workbench functions, registered from route tables; the OpenAPI schema is unchanged. Shared helpers replace copied filter/sort/paginate, status-update, step-validation and error-to-500 code. `set_server_start_time`, `SERVER_START_TIME` and the `EntityFilter` model were unused and are removed. Internal module only, no public API change.
- **`just gitnexus-refresh`** (PR #169) — Refreshes the local GitNexus index with `analyze --index-only` so AGENTS.md, CLAUDE.md and the skills are not rewritten. Skips quietly when GitNexus is not installed. Tooling only, no package change.
- **Dependencies** — `uv.lock`: `pyasn1` 0.6.5 (PR #164). GitHub Actions: `actions/setup-python` 7.1.0 (PR #162), `astral-sh/setup-uv` 10.3.2 (PR #161), `trufflesecurity/trufflehog` 3.99.7 (PR #160), `pypa/gh-action-pypi-publish` 1.14.3 (PR #159). No runtime change.

### Fixed

- **Workbench job monitor returned 500** (PR #163) — `workbench_monitor.html` used `x is not none if x is defined else false`, which Jinja 3.1 parses as a test argument, so `GET /manage/agents/<slug>/workbench/jobs/<job_id>` raised `TemplateSyntaxError` for every existing job. The condition is now `x is defined and x is not none`; a test compiles every admin template.
- **Docs copied to docs.runwaize.com broke the site build** (PR #168) — `just generate-docs` copies `docs/` and the model reference into supervaize-doc; the site uses `onBrokenLinks: "throw"`. `tools/gen_model_docs.py` now rewrites in-repo links to sibling paths or `https://github.com/supervaize/supervaizer/blob/main/...` (tree for folders), and escapes `{`/`}` outside inline code in model field descriptions so MDX does not treat them as expressions. `tests/test_gen_model_docs.py` covers the transformations. `docs/2026_05_SUPERVAIZER_v2.md` documents `type: "file"` fields on case awaiting steps and in `job.configurator` `Form` components (Studio `useConfiguratorFileFields`). Tooling and docs only until the next `just generate-docs` at release.

### Tests

`uv run just test-cov -p no:sugar -q`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 1601  |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 65s   |

| Metric                   | Before (`5ad84c6`)                     | After (`97ea54f`)                      |
| ------------------------ | -------------------------------------- | -------------------------------------- |
| Tests                    | 1,003                                  | 1,559                                  |
| `src` + `tools` coverage | 74.4% (9,415 statements, 2,413 missed) | 85.4% (9,475 statements, 1,380 missed) |
| `src` only coverage      | 82.0% (1,541 missed)                   | 94.1% (508 missed)                     |
| `tools` only coverage    | 0% (872 statements)                    | 0% (872 statements)                    |

Coverage table (PR #169) compares the tree before and after the CRAP refactor (#163).

## [1.10.0] - 2026-10-30

### Added

- **Agent billable consumption** (PR #155) — `Agent(billing_catalog=[...])` and `AgentRegistrationContract.billing_catalog` (`BillingCatalogItem`: `sku` of 1 to 64 characters matching `^[a-z0-9_]+$` and unique in the list, `unit` of 1 to 32 characters, `description` of at most 255) are sent only when set, so an agent without a catalog registers with the same keys as before. `Account.report_consumption(records, *, agent_slug, workspace_id=None)` and `report_consumption_sync` post a `ConsumptionReport` (`agent_slug`, 1 to 200 `BillableConsumption` records) to `/w/<workspace>/api/v1/billing/consumption/` with the `workspace` header set to the same workspace, and return one `ConsumptionReceipt` (`accepted`, `duplicate`, or `rejected` with a `reason`) per record, in order, parsed through `ConsumptionReportResponse`. `quantity` and `agent_cost_usd` are `Decimal` values sent as strings; `occurred_at` must be timezone-aware. Transport errors and whole-batch `400`/`403` are re-raised like `send_event`; local mode accepts every record without HTTP. `HELLO_WORLD_BILLING_CATALOG` in the Hello World example shows a one-SKU catalog. See `docs/2026_10_BILLABLE_CONSUMPTION.md`. Requires a minor release.

### Changed

- **`just ship-reconcile` takes no arguments** (PR #156) — The recipe only forwarded its own defaults, so the script's repo argument and `--timeout-seconds`/`--poll-seconds` parser are gone. Override with environment variables: `TIMEOUT_SECONDS` (default 1800), `POLL_SECONDS` (default 15), e.g. `TIMEOUT_SECONDS=7200 just ship-reconcile`. The script refuses any argument (exit 2), so a stale command cannot run against a repo it did not name; the repo is fixed to `supervaize/supervaizer`. Tooling only, no package change.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 999   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 43s   |

## [1.9.0] - 2026-10-29

### Added

- **Agent full description** (PR #151) — `Agent(full_description=...)` and `AgentRegistrationContract.full_description` (`V2AgentFullDescription`: `format` is `markdown` (default) or `html`, `content` is 1 to 100,000 characters and not whitespace only) are sent only when set, so an agent without one registers with the same keys as before. The SDK types and bounds the content; Studio sanitizes it before rendering it on the agent detail page. Requires a minor release.

- **Guided setup contract** (freeze of 2026-10-28) (PR #149) — Typed, optional additions for chat-guided job setup. An unmodified v2 agent registers byte-for-byte as before; `tests/test_registration_compat.py` holds the golden payloads. `Agent(introduction=...)` and `AgentRegistrationContract.introduction` (`V2AgentIntroduction`: `tagline`, `summary`, `example_goals`, `avatar_url`) are sent only when set. `V2SetupFieldDefinition` with `V2FieldOption`, `V2FieldDependsOn` (wire key `in`), `V2FieldValidation` and `list` fields with `item_fields`; `V2AwaitingFieldDefinition` and `V2ResourceFieldDefinition` gain the same optional keys. Validators reject bare-string `options`, rules that do not fit the field type, `min_rows` without `multiline`, and nested `list` items. `V2JobSetupPolicy.plan` and `V2ActionResult.setup_plan` accept a `V2SetupPlan` (`confirmation_required`, `steps[]` of `V2SetupStep`, `cost_estimate`) or a dict that passes through untouched; a step's `help_actions` must be declared in `capabilities.actions` with `kind="help"`. `V2ActionDefinition.kind` (`command` or `help`; help actions must be `mutating=False`), `target_field` and `dry_run`; `V2ActionResult.draft` (`V2FieldDraft`, `V2Suggestion`) and `V2ActionResult.dry_run` (`V2DryRunOutcome`). `V2CostEstimate` is an `estimated` range or `unknown`. Confirm idempotency rules are documented in `docs/2026_05_SUPERVAIZER_v2.md`, with the conformance helper `assert_confirm_idempotent(handler, request)` in `supervaizer.testing`. Requires a minor release.

### Changed

- **A2UI file fields and Studio-stored artifacts** (PR #139) — `docs/2026_05_SUPERVAIZER_v2.md` documents `type: "file"` awaiting fields (`accept`, `max_bytes`, `storage`), the HITL answer shapes for `storage: "studio"` and `storage: "inline"`, the inline request-body limit, and artifact refs that point at Studio-held bytes (`"storage": "studio"` + `file_id`). File fields are case awaiting steps only for now.
- **`just ship-reconcile` opens a back-merge PR** (PR #137) — The script pushed `develop` directly, which passed only through an admin bypass of the `develop` PR rule. It now merges `origin/main` into a `chore/sync-main-<tag>` branch cut from `origin/develop`, pushes that branch, and opens a PR to `develop`; merge it with a merge commit. The `--mode` option (and the recipe's `mode` argument) is removed: `rebase` needed a non-fast-forward push to `develop`, which the ruleset blocks. `.claude/ship.md` records the release flow for agents.
- **Dependencies** — `uv.lock`: `opentelemetry-api` 1.45.1 (PR #150), `virtualenv` 21.14.13 (PR #146), `uv` 0.13.4 (PR #144), `certifi` 2026.10.19 (PR #145), `filelock` 4.2.1 (PR #147). GitHub Actions: `astral-sh/setup-uv` 10.3.0 (PR #142), `trufflesecurity/trufflehog` 3.99.3 (PR #138, #148), `google/osv-scanner-action` reusable workflows 2.7.0 (PR #140, #143). No runtime change.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 930   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 44s   |

## [1.8.0] - 2026-10-11

### Added

- **Scheduled start capability** (PR #132) — v2 agents opt in with `capabilities.scheduled_start: true`; the default and explicit `False` omit the field. Registration rejects the opt-in unless the final actions declare `job.start`. Studio owns the clock and invokes the existing action with a stable occurrence `idempotency_key`. See `docs/2026_10_SCHEDULED_START.md`.
- **Product feature map** (PR #131) — `docs/product/feature-map.md` indexes user workflows with routes, source, and pytest evidence. `AGENTS.md` and the README point at it. Update the map when a workflow, route, or access rule changes.
- **Mission context on v2 requests and DataResource calls** (PR #130) — New `V2MissionContext` (`id`, `name`, `metadata`) carries Studio `Mission.metadata` to the agent, uninterpreted. `V2SurfaceRequest`, `V2ActionRequest`, `DataResourceContext`, and `DataResourceContextContract` gain an optional `mission`; a model validator requires a non-blank `mission.id` equal to `mission_id`, and `metadata` accepts a JSON object only. New header `X-Supervaize-Mission-Metadata` (base64url UTF-8 JSON, 4096 bytes max) on DataResource proxy calls: `build_data_resource_context_headers(..., mission_metadata=...)` writes it, `encode_mission_metadata_header` / `decode_mission_metadata_header` are exported, and the data routes set `context.mission` or return HTTP 400 on a bad header or a header without a non-blank `X-Supervaize-Mission-Id`. Optional and additive: requests without `mission` behave as before. Requires a minor release.

### Changed

- **Ruff 0.16 default lint rules** (PR #133) — `pyproject.toml` drops the `select = ["E4", "E7", "E9", "F"]` pin from PR #123 and lints with the Ruff 0.16 defaults. No-op findings are fixed: import order, quoted annotations, explicit `subprocess.run(check=False)`, string `os.getenv` defaults, and similar rewrites. Rules whose fix would change runtime behavior are ignored with a reason in `pyproject.toml` (BLE001, S110, DTZ005, TRY004, RUF012, UP040/UP046/UP047, plus per-file ignores); B008 accepts FastAPI `Body`, `Depends`, and `Query` defaults. No runtime change. A temporary B023 ignore in `routes.py` marked a known bug in v1 custom-method routes; PR #134 fixes it and removes the ignore.
- **Dependencies** — `jaraco-context` 6.1.2 in `uv.lock` (`dev` extra, via hatch and keyring; fixes PYSEC-2026-1469 / GHSA-58pv-8j8x-9vj2) (PR #135); `astral-sh/setup-uv` 10.2.0 (PR #128); `softprops/action-gh-release` 3.0.3 (PR #126); `trufflesecurity/trufflehog` 3.97.9 (PR #129); `google/osv-scanner-action` reusable workflows 2.6.0 (PR #125, #127).

### Fixed

- **v1 custom-method routes ran the last registered method** (PR #134) — `POST /api/supervaizer/agents/{slug}/custom/{method}` now calls `service_job_custom` with its own method name, and the response message names that method. Before, every custom route ran the last method in `agent.methods.custom`. Route paths, operation names, and OpenAPI output do not change. The `B023` ignore from PR #133 is removed.
- **README deploy section** — `deploy up` builds the image, pushes it to the platform registry, and stores generated `SUPERVAIZER_API_KEY` and `SUPERVAIZER_PRIVATE_KEY` as platform secrets. The previous "experimental, does not push" note described an older command.
- **Workbench is v1-only** — `POST /manage/agents/{slug}/workbench/start` returns HTTP 400 for an agent with no v1 `methods` and does not create a job. v2-only agents run through `POST /a2a`.
- **Data-resource routes were undocumented** — CRUD lives at `/api/agents/{slug}/data/{name}/`, requires `X-API-Key` plus a workspace token, and is not covered by the local-mode `/a2a` bypass.
- **Local-mode host and workspace-auth docs** — Wildcard hosts (`0.0.0.0`, `::`, empty) bind `127.0.0.1`; an explicit `--host` is kept. The `/a2a` bypass ignores leeway and `SUPERVAIZER_WORKSPACE_AUTH_REQUIRED=false`. `POST /a2a` is mounted by default; only `/api` waits for a Studio account or local mode. JSON-RPC `-32030` uses `error.data.code` `workspace_authorization_missing` or `workspace_authorization_not_configured`.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 851   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 48s   |

## [1.7.0] - 2026-10-04

### Added

- **Local mode can invoke v2 actions and surfaces** (PR #117) — With `SUPERVAIZER_LOCAL_MODE=true`, no `supervisor_account`, and no `SUPERVAIZER_WORKSPACE_AUTH_*` trust setting, `POST /a2a` `supervaizer/action.invoke` and `supervaizer/surface.load` no longer answer `-32030 workspace_authorization_not_configured`. Handlers get an unverified workspace context with `grant_id="local-mode"` (`LOCAL_MODE_WORKSPACE_GRANT_ID`) and only the scopes the call needs, and startup logs a bypass warning. Any trust setting (even without `SUPERVAIZER_WORKSPACE_AUTH_REQUIRED=true`) or an attached Studio account keeps the fail-closed check, and data-resource routes never bypass.
- **Rule checkpoint gates** (PR #113) — V2 controllers can explicitly declare `before` and `after` rule-checkpoint support, including declared business-secret paths. `RuleCheckpointGate` and `Case.run_guarded_step()` request Studio authorization around a cooperative effect, persist the outcome for safe recovery, and receive approved pauses through the declared `rule.checkpoint.resume` action.
- **Optional label and description on surfaces and actions** (PR #103) — Additive v2 registration contract: `V2SurfaceDefinition(id, label, description)`, `V2AgentCapabilities.surface_definitions`, and optional `label` / `description` on `V2ActionDefinition`. Display text is trimmed and capped at 300 characters; blank counts as absent. Existing agents that omit the fields keep byte-identical cards (`capabilities.surfaces` stays a list of ids).

### Changed

- **Shorter v2 on-ramp** (PR #121) — `build_v2_agent_registration` needs only `agent_slug`, `display_name`, and `a2ui_catalog_version`. `agent_id` defaults to the slug, `controller_url` to `/a2a`, and `agent_card_url` to `/.well-known/agents/<slug>_agent.json` (the unversioned card route); explicit values keep their behavior. `supervaizer scaffold` generates a minimal Supervaizer v2 controller (one registration, one `job.start` surface, one `job.start` action) instead of the v1 `AgentMethod` template. `docs/api/openapi.json` is regenerated from it, so the v1 job routes of the old example leave the published reference; the SDK still serves them for v1 agents. The README quick start is a single short v2 agent.
- **v1 methods are optional for v2 agents** (PR #114) — `Server(agents=[agent])` no longer raises `Agent <name> has no methods defined` when the `/api` router is mounted (Studio account or `SUPERVAIZER_LOCAL_MODE=true`) and the agent declares only `supervaizer_v2_registration`. Such agents keep the agent-level routes (info, instructions, parameter validation, `/parameters`) but get no v1 job routes (`/jobs`, `/stop`, `/status`); Studio runs their jobs through `/a2a`. The registration payload is unchanged (`methods: {}`). An agent with neither `methods` nor a v2 registration still raises. The README v2 sample drops its placeholder `job_start` method.
- **Documentation audit** (PR #104) — README, AGENTS.md, CONTRIBUTING.md, SECURITY.md, and `docs/` verified against the 1.6.0 code. Fixed: admin UI path and access model (`/manage`, Tailscale-gated, `ADMIN_ALLOWED_IPS` removed), the README v2 sample (`mission_id`, explicit `V2ActionDefinition`), Studio connection (`Account` wiring and the `SUPERVAIZER_WORKSPACE_AUTH_*` launch requirement), CLI reference (actual `deploy` options, non-functional `--reload`/`--debug`), persistence (the singleton ignores `db_path`; no `CachingMiddleware`), workspace authorization (`WorkspaceAuthorizationClaims`, exact bootstrap ids, env vars), CONTRIBUTING (mypy path, 88 columns, gitmoji commits, PRs target `develop`), and SECURITY (supported versions, actual branch rulesets). `docs/2025_08_ADMIN_README.md` and `docs/2025_08_REST_API.md` rewritten; `docs/2025_10_LOCAL_TESTING.md` marked legacy; RFC statuses updated; `GEMINI.md` and `.cursorrules` now point to `AGENTS.md`.
- **Deploy credentials stay out of the image** (PR #111) — The generated Dockerfile no longer bakes `SUPERVAIZE_API_KEY` and the other host variables in as `ARG`/`ENV`; `up` passes them at runtime and stores `SUPERVAIZE_API_KEY` in the platform secret manager. `docker-compose.yml` and the DigitalOcean app spec are written with mode `600`, and `deploy local` publishes its port on `127.0.0.1` only.
- **`deploy up --image` takes `name[:tag]`** (PR #111) — `up` adds the platform registry and rejects a value that contains `/`.
- **DigitalOcean uses the account container registry** (PR #111) — `up` no longer creates a `{name}-{env}` registry and `down` no longer deletes it; DigitalOcean allows one registry per account.
- **Deployment drivers declare their registry** (PR #111) — `BaseDriver` gains `prepare_registry()` and an overridable `registry_auth()`. `prepare_registry()` is not abstract, so existing third-party driver subclasses still instantiate; `deploy up` raises `NotImplementedError` for a driver that does not implement it.
- **Agent Card points at real routes** (PR #115) — `api_endpoints[].url` and its examples now use `/api/supervaizer/agents/{slug}`, and `human_url` points at the agent's instructions page, which needs `X-API-Key` like every `/api/*` route. `authentication` declares the `X-API-Key` header instead of `none`. Behavior change for card consumers: `authentication.type` is now `apiKey`; `version_info.latest` (always equal to `current`), the dead `/changelog/{slug}` URL, and `logo_url` (no route served it) are removed; `version_info.changelog_url` appears only when the agent sets `release_notes_url`. Studio reads only the card's `supervaizer.v2` extension, so it is not affected.
- **Dependencies** — anyio 4.14.2 (PR #102); httpcore2 2.10.0 (PR #100); httpx2 2.12.0 (PR #101); urllib3 2.8.0 (PR #105); virtualenv 21.7.13 (PR #106); `actions/checkout` 7.0.1 (PR #97); `astral-sh/setup-uv` 10.0.1 (PR #96); `trufflesecurity/trufflehog` 3.97.1 (PR #98); `google/osv-scanner-action` reusable workflows 2.5.1 (PR #95, #99). Minimum versions raised (PR #122): `deploy` extra boto3 1.43.108, docker 7.2.0, google-cloud-artifact-registry 1.23.0, google-cloud-run 0.16.2, google-cloud-secret-manager 2.31.0; `dev` extra hatch 1.18.1, mypy 2.4.0, pre-commit 4.6.2, pytest-mock 3.16.0, ruff 0.16.10.

### Deprecated

- **`supervaizer start --debug` and `--reload`** (PR #111) — Both options still run but are hidden from `--help` and print a deprecation warning. `--debug` still sets `SUPERVAIZER_DEBUG` and turns on FastAPI debug mode in the no-script `--local` fallback; `Server` itself never reads the variable. `--reload` still sets `SUPERVAIZER_RELOAD`, but the fallback no longer passes it to uvicorn, where it crashed (`You must pass the application as an import string`). For debug mode, set `debug=True` on the `Server` in a control script. Restart after code changes.

### Removed

- **Stale docs and TODO block** (PR #104) — `docs/2025_04_API_REFERENCE.md` (v1 examples that no longer run), `docs/2025_08_PROTOCOLS.md` (subset of `2026_05_PROTOCOLS.md`), `docs/superpowers/` plans (shipped or removed features), and the CHANGELOG `TODO` block. `docs/2025_08_PARAMETER_VALIDATION_IMPLEMENTATION.md` trimmed to `docs/2025_08_PARAMETER_VALIDATION.md`.
- **Dead admin allowlist and `Server.verify_api_key`** (PR #112) — Deletes `admin/ip_allowlist.py` (`ADMIN_ALLOWED_IPS`, unused since 0.15.0), `Server.verify_api_key` / `Server.api_key_header` (API-key checks live on the router), and `tools/test_admin.py`.
- **Root-level smoke scripts** (PR #111) — `test_local.py` (it ran `python -m supervaizer`, which has no `__main__`; use `supervaizer deploy local`) and `test_dockerfile_generation.py` (license header only).
- **No-op deploy flags** (PR #111) — `deploy up --yes`, `deploy up --no-rollback`, and `--verbose` on `deploy plan`, `up`, `down`, and `status` did nothing. They now fail as unknown options. `deploy down --yes` and `--verbose` on `deploy local` and `clean` remain.

### Fixed

- **`/manage` pages no longer expose the API key** (PR #116) — Every admin page put the write-scope `SUPERVAIZER_API_KEY` in a `data-admin-key` attribute on `<body>`, and the workbench page also inlined it in its script. Anyone who could open `/manage` could read the key and call the write-scope `/api/*` routes with it. Since 0.15.0, `require_tailscale` gates `/manage` and its endpoints need no key, so the templates and `workbench-form.js` no longer receive or send it. The `/manage/job-start-test` page and `job-start-form.js` are removed: the page never loaded the script, and the script targeted an agent path that does not exist.
- **Job responses and storage no longer hold decrypted parameters** (PR #118) — `POST /api/supervaizer/agents/{slug}/jobs` returned the decrypted `agent_parameters` list, secret values included, and `Job.to_dict` wrote it to the job store. `AbstractJob.agent_parameters` is now excluded from serialization and `repr`; the agent method still gets the values at run time. `service_job_custom` passes its decrypted list to that run only (new `Agent.job_start` `agent_parameters` argument), because a job reloaded from storage no longer has it, and the `job_start` and `_execute` debug logs no longer print it. Job records saved before this release keep their parameters, because the store merges updates: after you upgrade, remove `agent_parameters` from the `Job` records in `$DATA_STORAGE_PATH/entities.json` (default `./data/entities.json`). Behavior change: `Job.to_dict`, the job start response, and the OpenAPI `Job` schema no longer include `agent_parameters`.
- **Valid empty registration parameter setup** (PR #109) — Agents without parameter definitions now send an empty list instead of `null`.
- **Safer HTTP error diagnostics** (PR #107, #108) — Diagnostic curl output masks authorization and API-key headers, serialized event details redact API keys and token fields, and HTTP errors log the remote status and request ID.
- **`just dev` starts the controller** (PR #111) — The recipe ran `uvicorn controller:app --reload`, but there is no `controller` module. `just dev` is now an alias of `just local` (`uv run supervaizer start --local`).
- **Correct refresh hint** (PR #111) — When `supervaize_instructions.html` already exists, the CLI now points to `supervaizer scaffold refresh-instructions` instead of the nonexistent `supervaizer refresh-instructions`.
- **Git hooks run the pre-commit checks** (PR #111) — `just install-hooks` installed the `.pre-commit-config.yaml` hooks in `.git/hooks` and then set `core.hooksPath=.githooks`, so Git ignored them, and `.githooks/pre-commit` only called a `pre-commit-user` script that did not exist. `.githooks/pre-commit` now runs the pre-commit stage (Ruff, mypy, license header) on the staged files and still refuses a plain `git commit` on `gitbutler/workspace`; the new `.githooks/commit-msg` runs the gitmoji and commitizen checks. `.githooks/post-commit` reads `src/supervaizer/__version__.py`, so a version-bump commit is tagged `vX.Y.Z` instead of `v`. `just install-hooks` only sets `core.hooksPath`. Removed the GitButler-managed `.githooks/post-checkout`, which deleted itself from the tree on each checkout away from `gitbutler/workspace`. `just ship` passes `--no-verify` to its release merge, because the commit-msg hook rejects the `[MINOR]` title. GitButler's `but commit` does not run Git hooks.
- **Post-commit hook tags release versions only** (PR #119) — A plain `git commit` of `just version-dev on` created a local `vX.Y.Z.dev0` tag, and `just version-dev off` failed with `tag 'vX.Y.Z' already exists` but still printed `Created tag`. The hook now calls `just tag-version`, which tags only `X.Y.Z` versions, skips an existing tag, and prints `Created tag` only when `git tag` succeeds.
- **`deploy up` pushes the image it deploys** (PR #111) — `up` now pushes the built image to the platform registry (Artifact Registry, ECR, or the account DigitalOcean registry, with short-lived credentials) and deploys that reference. Before, Cloud Run and App Runner pointed at an image that was never pushed, and DigitalOcean used a placeholder GitHub source. Cloud Run now deploys with `allow_missing` and waits for the operation; App Runner gets a string map in `RuntimeEnvironmentVariables` and secret ARNs in `RuntimeEnvironmentSecrets`; DigitalOcean `SECRET` envs carry their value.
- **Deployed containers get the variables the server reads** (PR #111) — Generated secrets arrive as `SUPERVAIZER_API_KEY` and `SUPERVAIZER_PRIVATE_KEY` (was `{name}-{env}-api-key`, `{name}-{env}-rsa-key`, and `SV_RSA_PRIVATE_KEY`), and the log level as `SUPERVAIZER_LOG_LEVEL` (was `SV_LOG_LEVEL`). `SUPERVAIZER_SERVER_ID` and the `SUPERVAIZER_WORKSPACE_AUTH_*` variables are forwarded, so a Studio-registered v2 controller starts in the container. `--port` now sets `SUPERVAIZER_PORT` as well as the container port.
- **`deploy local` health check and Compose** (PR #111) — The health check probes `/.well-known/health` (the `/agents/health` route no longer exists), commands use Docker Compose v2 (`docker compose`), the host `SUPERVAIZE_API_KEY` is no longer replaced by the controller test key, and multi-line values such as PEM keys are quoted in `docker-compose.yml`.
- **Launch stops when the Studio agent lookup fails** (PR #120) — `Agent.update_agent_from_server` used to log a failed `GET /agents/{id}` or `/agents/by-slug/{slug}` and return `None`, so `Server.launch` kept going without the agent's Studio status or parameters. It now raises `RuntimeError` naming the slug, `server_agent_id`, URL, and HTTP status. A 404 from Studio hid an `Agent ID mismatch` this way. Behavior change: a Studio-registered controller no longer starts while Studio cannot return its agent. Local mode (no Studio account) still returns `None`.
- **Parameter validation accepts the job-start payload** (PR #115) — `POST /api/supervaizer/agents/{slug}/validate-agent-parameters` turned the decrypted list of `{name, value}` objects that Studio sends into `param_0`, `param_1`, ... keys, which then failed as unknown. Job start (`Job.new`) only accepts that list, so an agent with required parameters had no payload that passed both. The route now reads the list by `name`, so one encrypted payload passes both. The `{NAME: value}` dict form stays accepted for validation only; job start still requires the list. A list item without a string `name` and a `value`, or a payload of another type, now fails with a clear error instead of being validated as empty.
- **Deploy home-page template links** (PR #115) — `deploy/templates/index.html` linked to `/admin` and `/console`; it now links to `/manage` and `/manage/console`.
- **Rule checkpoint recovery** (PR #113) — Early resume delivery wakes live waiters, resumed proposals retain step identity, and lost after responses retry only evaluation. Concurrent original execution and recovery cannot advance a step twice.
- **Ruff rule set is explicit** (PR #123) — Ruff 0.16 enlarged its default rule set, and the `pre-commit` check failed with 266 findings. `[tool.ruff.lint] select = ["E4", "E7", "E9", "F"]` keeps the rules that ran before. Ruff 0.16 also formats Python code blocks in Markdown, so three docs files are reformatted.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 808   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 43s   |

## [1.6.0] - 2026-08-30

### Added

- **Declared action scope and mutability (#92)** — `V2AgentCapabilities.actions` is now `list[V2ActionDefinition]` instead of an opaque `list[str]`. Each action declares `id`, `mutating` (does invoking it change agent-side state?), and `scope` (`workspace` / `mission` / `job`), so a consumer can authorize and group actions without pattern-matching the identifier. `id` is caller-supplied at invocation time, so deriving an authorization decision from it puts that decision in the caller's hands.

  Plain strings are still accepted everywhere a list of actions is taken — in `build_v2_agent_registration(actions=...)` and when validating a registration payload — and coerce to `mutating=True, scope="job"`, the fail-closed reading that matches today's behaviour. Only the serialized form changes: `capabilities.actions` now emits objects. Consumers must accept both, because agents pinned to older Supervaizer releases keep sending bare strings. No protocol version discriminates the two shapes: `versions.a2ui_version` and `versions.a2a_version` cover the surface catalog and the A2A protocol, not the registration payload.

  The builder derives the metadata from the definition each action comes from: resource actions take `V2ResourceDefinition.scope`, dataset queries are `mutating=False`, `V2JobSetupPolicy.preview_action` is `mutating=False`, and workspace binding actions are `workspace`-scoped. Resource operation ids are freeform, so operations stay `mutating=True` unless the agent declares otherwise.

  Metadata precedence is explicit > derived > bare: an explicit `V2ActionDefinition` in `actions=` overrides the derived metadata — that is how a job-scoped `resource.invoice.reconcile` on a workspace-scoped resource is declared — while a bare id string declares nothing and defers to the definition it was derived from. Precedence is about metadata, not position: an id declared both ways within `actions=` keeps the explicit metadata regardless of which form comes first, and the earlier mention still fixes the order.

- **`V2DatasetDefinition.scope`** — Mirrors `V2ResourceDefinition.scope` (`workspace` / `mission` / `job`, defaulting to `workspace`) so dataset query actions carry a declared scope rather than an assumed one.

- **`V2AwaitingState.reopenable`** — Declares whether an already-answered awaiting step may be reopened and resubmitted with edited values. Defaults to `False`; previously consumers inferred this from a substring of `surface`.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 698   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 67s   |

## [1.5.0] - 2026-08-28

### Added

- **Generic job setup contract** — New `V2JobSetupPolicy` on `V2JobPolicy.setup` lets an agent declare the actions Studio may use to preview, start, and submit a job setup (`preview_action`, `start_action`, `submit_action`, defaulting to `job.start.preview`, `job.start`, and `step.awaiting.submit`), the contexts those actions apply to (`action_scopes`), and an opaque `plan` payload. Declared actions are folded into the registration's capability action list. `V2ActionResult.setup_plan` carries the agent's plan back to Studio. `V2JobSetupPolicy` is exported at package level. Additive only; agents that omit `setup` are unaffected.

  `action_scopes` defaults to an empty list: an agent that opts in with `setup: {}` declares no scopes rather than claiming all of `workspace`, `job`, `case`, and `step`. This matches `V2JobSyncPolicy.supported_statuses` and avoids advertising context support the agent never configured. The three action ids are validated as non-blank, so a blank id is rejected at registration instead of being silently dropped from `capabilities.actions` while still appearing in the serialized `job_policy.setup`. The same validation was applied to `V2JobSyncPolicy.action`, which had the identical gap.

### Changed

- **Regenerated model reference and OpenAPI** — `docs/model_reference/` and `docs/api/openapi.json` were rebuilt from the current models, picking up the job setup contract along with accumulated drift since `0.20.1`. `V2JobSetupPolicy` is now declared before `V2JobPolicy` so the public reference renders the real type instead of a `ForwardRef`.

### Fixed

- **PyPI publish (Metadata 2.5)** — Pin `pypa/gh-action-pypi-publish` to v1.14.2 so hatchling ≥1.32 wheels upload. Skip version bump unless the triggering commit has `[MAJOR]`/`[MINOR]`/`[PATCH]`.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 691   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 65s   |

## [1.4.0] - 2026-07-07

### Added

- **Security & performance review summary** — Added `docs/2026_07_SECURITY_REVIEW.md`, a non-actionable high-level summary of a full-source security and performance/scalability review (posture, verified-sound controls, severity counts, and remediation themes). Per `SECURITY.md`, detailed findings (locations, attack scenarios, remediation specifics) are handled through the private vulnerability channel and are intentionally omitted from the public repository.

### Fixed

- **Hardened API-key checks** — API keys are compared in constant time.
- **Safer local test mode** — `supervaizer start --local` binds to loopback (`127.0.0.1`) by default instead of all interfaces; pass an explicit `--host` to override.
- **Baseline security response headers** — Responses now set `X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, and `Strict-Transport-Security` (streaming/SSE-safe).
- **Reduced sensitive data in logs** — Agent parameter values are no longer written to logs during parameter validation.
- **Scheduled-step execution hardening** — The scheduler only runs methods declared by the agent that owns the step's job.

### Tests

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 683   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 83s   |

## [1.3.1] - 2026-07-02

### Changed

- **`pyproject.toml` (since v1.3.0)** — Runtime lower bounds: FastAPI `>=0.139.0`, sse-starlette `>=3.4.5`, Typer `>=0.26.8`, Uvicorn `>=0.49.0`. **`deploy` extra:** boto3 `>=1.43.39`, google-cloud-run `>=0.16.1`, google-cloud-secret-manager `>=2.23.0`. **`dev` extra:** hatch `>=1.17.0`, pytest `>=9.1.1`, pytest-asyncio `>=1.4.0`, ruff `>=0.15.20`. Lock file refreshed via `uv lock`.

### Fixed

- **A2A event scope test** — `tests/test_a2a.py` now walks FastAPI included-router wrappers when locating `/a2a/events`, preserving the read-scope assertion under FastAPI `0.139.0`.

### Tests

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 683   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 56s   |

## [1.3.0] - 2026-07-02

### Added

- **`context.assign` contract** — New typed wire contract for assigning a frozen Studio context selection to a job: `V2ContextAssignment` (items, `mission_id`, `job_id`, `assigned_at`), `V2ContextAssignmentItem` (`ref`, `version`, `scope`, `title`), and the `V2_ACTION_CONTEXT_ASSIGN` action id in `supervaizer.contracts`, exported at package level. Additive only; dispatch uses the existing generic `Server.v2_action` machinery.

### Tests

- `tests/test_common.py` — structured JSON log output for API access-denial records
- `just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 677   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 65s   |

## [1.2.0] - 2026-05-27

### Changed

- **FastAPI lifespan cleanup** — Controller shutdown now cancels the scheduled-step background loop and waits briefly for it to stop.
- **Server module refactor** — Split server startup configuration, runtime server info persistence, Studio registration handshakes, and scheduled-step loop management out of `server.py` into focused modules while preserving the public `Server` behavior.
- **Supervaizer v2 agent methods** — SDK agents can now declare optional standard actions such as `agent.refresh` plus custom agent actions through the same `AgentMethods` structure used for job methods, and the A2A runtime registers those handlers automatically.

### Tests

- `tests/test_server.py` — scheduler task cancellation and bounded shutdown waiting during FastAPI lifespan shutdown.
- `tests/test_server_refactor_modules.py` — parity coverage for the extracted server configuration, server info, registration, handshake, and scheduled-step helpers.
- `tests/test_a2a.py` — standard and custom agent method dispatch through the v2 A2A controller.
- `tests/test_agent.py` — agent-level v2 method registration and contract validation.
- `tests/test_contracts.py` — typed agent method contract serialization.

### Tests

- `tests/test_common.py` — structured JSON log output for API access-denial records
- `just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 672   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 86s   |

## [1.1.1] - 2026-05-20

### Changed

- **Cloud Logging structured output** — `SUPERVAIZER_LOG_FORMAT=json` now switches controller stderr logs to newline-delimited JSON with Cloud Logging-compatible `severity` plus bound fields such as access-denial `path`, `reason`, and truncated `key_preview`; local text logging remains the default.

### Tests

- `tests/test_common.py` — structured JSON log output for API access-denial records
- `just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 658   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 92s   |

## [1.1.0] - 2026-05-19

### Added

- **Workspace agent authorization** — Studio-signed Ed25519 workspace authorization tokens on `X-Supervaize-Workspace-Authorization`; the SDK verifies JWKS-backed tokens and exposes `V2VerifiedWorkspaceContext` for handlers. Workspace and tenant slugs remain routing hints only.
- **Workspace binding rotocol** — Agents can declare optional `workspace_binding` metadata with bootstrap `workspace_binding.options`, `workspace_binding.create`, and the `workspace_binding.create` surface so Studio can bind an agent-side record before a Workspace Agent Grant exists.
- **Workspace authorization docs** — `docs/2026_05_WORKSPACE_AGENT_GRANTS.md` plus workspace authorization and binding bootstrap rules in `docs/2026_05_PROTOCOLS.md` and `docs/2026_05_SUPERVAIZER_v2.md`.

### Changed

- **Fail-closed Studio A2A** — Workspace-scoped v2 JSON-RPC actions and surfaces reject requests without a valid workspace authorization token when workspace authorization is enabled.
- **Workspace-scoped data resources** — Data resource routes require verified workspace context from the authorization token instead of trusting caller-supplied slugs alone.
- **Studio server audience handoff** — `server.register` handshakes can now supply the Studio-persisted server audience for workspace authorization tokens, and Supervaizer adopts that audience before serving protected v2 calls so workspace grants survive agent process restarts.
- **Controller version registration** — `server.register` now sends the Supervaizer controller package version directly as `controller_version`, so Studio no longer depends on OpenAPI scraping to refresh the server detail page version.

### Fixed

- **Workspace authorization validation** — Malformed or incomplete workspace authorization tokens and settings now fail with explicit `workspace_authorization_*` errors instead of ambiguous handler failures.

### Tests

- `tests/test_a2a.py` — workspace authorization accept/reject paths, JWKS verification, binding bootstrap exceptions, and protected action/surface enforcement.
- `tests/test_agent.py` — v2 registration carries workspace binding and authorization settings.
- `tests/test_contracts.py` — workspace binding and authorization contract models.
- `tests/test_routes.py` — data resource routes require verified workspace context.
- `tests/test_server.py` — registration handshake audience handoff, workspace authorization startup validation, and `controller_version` registration.

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 657   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 76s   |

## [1.0.1] - 2026-05-17

### Supervaizer v2 2️⃣

- **Supervaizer v2 case metadata** — `V2CaseSnapshot` now carries optional public `metadata` so agents can expose case-level business context such as contact interview links without adding agent-specific fields to the protocol.
- **Studio registration handshake validation** — After `server.register`, startup validates `supervaizer_handshake.controller_api_key_match` and fails when Studio persisted a different controller API key than the one this process is using (configured `SUPERVAIZER_API_KEY` or auto-generated key).
- **Controller API key reload stability** — Auto-generated controller keys are written to `SUPERVAIZER_API_KEY` before registration so Uvicorn reload keeps the same key; startup logs a short SHA-256 fingerprint instead of printing the full secret.

### Tests

- `tests/test_contracts.py` — `V2CaseSnapshot` accepts public `metadata`.
- `tests/test_server.py` — registration handshake accept/reject paths and generated API key export for reload.

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 645   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 77s   |

## [1.0.0] - 2026-05-17

### Supervaizer v2 2️⃣

- **Supervaizer v2 documentation** — Added `docs/2026_05_SUPERVAIZER_v2.md` and updated the README/protocol docs to explain the v2 A2A/A2UI layering, registration model, resources, datasets, surfaces, actions, HITL, artifacts, and `job.sync` convergence semantics.
- **Supervaizer v2 README** — Reworked the repository README as a v2-first onboarding guide, linking to the protocol docs and Hello World example while removing the old v1 scaffold/job-field quick start path.
- **Supervaizer v2 contract primitives** — Added typed SDK models for the v2 registration and action contract, including pinned A2UI/A2A versions, resources, datasets, case lanes, artifact declarations, job snapshots, sync metadata, and replay-safety metadata.
- **A2A JSON-RPC action runtime** — Added the `/a2a` `supervaizer/action.invoke` dispatcher, v2 Agent Card extension payloads, and public SDK helpers for registering typed v2 actions through `Server.register_v2_action()` and `@server.v2_action(...)`.
- **A2A SSE event stream** — Added `/a2a/events` and an in-process v2 event bus so action effects returned through `supervaizer/action.invoke` can also be observed over Server-Sent Events.
- **Supervaizer v2 transport honesty** — `V2A2ATransport.push_notifications` now defaults to `false`; the MVP advertises JSON-RPC and SSE support only until A2A push notifications are implemented.
- **A2A JSON-RPC surface runtime** — Added `supervaizer/surface.load`, typed `V2SurfaceRequest`/`V2SurfaceResult` models, and public SDK helpers for registering A2UI surface handlers through `Server.register_v2_surface()` and `@server.v2_surface(...)`.
- **Supervaizer v2 agent identity guard** — `Agent` now rejects v2 registration payloads whose declared `agent.slug` differs from the runtime SDK slug, preventing A2A action handlers from registering under one slug while Studio invokes another.
- **Supervaizer v2 job sync state** — `V2JobSyncResult` now carries an optional `job_state` snapshot so agents can return convergent Job/Case/Step/Artifact state through `job.sync`.
- **Supervaizer v2 job source target metadata** — `V2JobSource` now includes an optional `target_type` so external sources can declare the business object Studio should use for dedupe and catch-up.
- **Supervaizer v2 resource form fields** — `V2ResourceDefinition` now carries typed `fields` metadata so Studio can render simple agent-owned resource create/edit forms without callback-style dynamic field logic.
- **Supervaizer v2 ResourceImport documents** — Added a typed A2UI `ResourceImport` document contract so agents can declare import formats, contextual fields, row columns, and submit actions without adding agent-specific protocol fields.
- **Supervaizer v2 resource option sources** — Resource fields can now declare typed resource-backed `options_source` metadata so Studio can render relationship selectors without callback-style dynamic choices.
- **Supervaizer v2 workspace-scoped resources** — Resource declarations now advertise `scope` and `requires_context` metadata, and legacy DataResource registration info carries the same workspace context requirement for Studio-side access control.
- **Supervaizer v2 dataset display metadata** — `V2DatasetDefinition` now carries typed display columns so Studio can render generic dataset surfaces from the registration contract.
- **Supervaizer v2 dashboard widgets** — Added generic dashboard and widget registration contracts, including dataset/action/inline data refs and Vega-Lite widget specs under `visualization: { type: "vega-lite", spec: ... }` without AnalyticsResource REST routes.
- **Supervaizer v2 mounted HITL review docs** — Documented `DocumentReview` as a generic A2UI document payload for mounted awaiting-step surfaces without adding agent-specific protocol fields.
- **Supervaizer v2 registration builder** — Added `build_v2_agent_registration()` to derive validated v2 registration payloads from public SDK primitives, including generated resource/dataset surfaces and actions.
- **Supervaizer v2 public SDK ergonomics** — Exported the remaining v2 registration helper models from `supervaizer` and neutralized agent-specific examples in v2 public documentation and contract descriptions.
- **Legacy dynamic choices removed** — Removed the v1 `dynamic_choices` field metadata, `dynamic_choices_callback`, `/start/dynamic_choices` route, and related contract exports; dynamic options now belong to v2 resource `options_source` metadata or typed A2A actions.
- **Legacy job poll removed** — Removed `job_poll` from the public v1 method contract and the local workbench poll route/button; v2 status convergence is represented by the typed `job.sync` action.
- **Supervaizer v2 awaiting form fields** — Step awaiting state can now declare typed form fields so Studio can submit HITL actions through `step.awaiting.submit`.
- **Local Hello World v2 contract** — The built-in local Hello World agent now declares a minimal Supervaizer v2 registration through the SDK builder and registers `job.start`, `job.sync`, `case.step.awaiting`, and a generated resource handler for local Studio and SDK smoke tests.
- **Controller correctness fixes** — Scoped `Jobs.get_job(..., agent_name=...)` to the requested agent, gave `EventType.AGENT_SEND_ANOMALY` a distinct value, and fixed custom method routes to parse normal JSON request bodies.
- **Supervaizer v2 runtime hardening** — Added typed common fields to v2 action effects, including resource import counts, rows, errors, gaps, summaries, and case snapshots; validated `job_state` on action results; authenticated the A2A JSON-RPC controller and SSE event stream while keeping A2A discovery/health public; sanitized A2A handler errors; and constrained legacy method execution to declared non-blocked method paths.
- **Supervaizer v2 replay and context contracts** — Action results now validate and serialize replay-safety metadata, and DataResource context header generation includes the agent slug advertised by the contract model.

### Tests

- `uv run pytest tests/test_a2a.py tests/test_contracts.py -q`

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 601   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 69s   |

## [0.20.1] - 2026-05-13

### Security

- **`uv.lock`** — Refreshed transitive versions to address open Dependabot / GHSA advisories on the default branch graph: **urllib3** (redirect and decompression-chain issues), **requests** (`extract_zipped_paths` temp reuse), **protobuf** (JSON recursion depth), **pyasn1** (decoder / recursion DoS), **pygments** (ReDoS in GUID lexer), and **uv** (ZIP / tar / RECORD handling; dev dependency via hatch).

## [0.20.0] - 2026-05-13

### Security

- **Secret scanning + push protection** — enabled on the repository; credentials pushed by mistake are now blocked at the source.
- **Dependabot alerts + automated security updates** — enabled; known-CVE dependency updates are now proposed automatically.
- **Private vulnerability reporting** — enabled; researchers can report issues privately via GitHub Security Advisories instead of public issues.
- **Branch ruleset on `main`** — replaces classic branch protection; requires all CI checks (`pre-commit`, `build 3.10–3.13`) to pass before merge, enforced on admins. Classic protection had no required checks and did not enforce on admins.
- **Tag ruleset** — `v*` release tags are now immutable; they cannot be moved or deleted.
- **`pypi` environment protection** — required reviewer approval added; a push to `main` no longer publishes to PyPI without a human gate.
- **SHA-pinned GitHub Actions** — all third-party actions pinned to commit SHAs (`trufflehog`, `setup-uv`, `gh-action-pypi-publish`, `action-gh-release`). Previously `trufflesecurity/trufflehog@main` was a floating branch reference — a critical supply-chain risk.
- **`uv sync --frozen`** — enforced in CI; the lockfile can no longer silently change during a build.
- **OSV-Scanner** (`google/osv-scanner-action`) — added as a daily scheduled scan and on every PR targeting `main` or `develop`, against the OSV.dev malicious package index.
- **Dependabot configuration** (`.github/dependabot.yml`) — weekly updates for `pip` and `github-actions` ecosystems with a 5-day cooldown window to mitigate supply-chain worm attacks; all PRs routed to `develop`.
- **`SECURITY.md`** — added; documents the responsible disclosure process (GitHub private advisories) and the repository's supply-chain posture.
- **`AGENTS.md` security rules** — mandatory rules added for coding agents: no direct pushes to `main`, no manual lockfile edits, no workflow modifications without approval, no local `hatch publish`.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 570   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 69s   |

## [0.19.0] - 2026-05-11

### Added

- **Agent method timeout metadata** — `AgentMethod` and the registration contract now expose `is_async` and `timeout` metadata for Studio. `timeout` defaults to 600 seconds and can be `null` for controller jobs that should run until Studio stops them manually.

### Changed

- **`pyproject.toml` (since v0.18.0)** — Runtime lower bounds: FastAPI, orjson, packaging, Pydantic, python-slugify, Rich, sse-starlette, TinyDB, Typer, Uvicorn. **`deploy` extra:** boto3 and Google Cloud libraries (Artifact Registry, Cloud Run, Secret Manager). **`dev` extra:** add `boto3`, `docker`, and `black` so `uv sync --extra dev` matches deploy/docker-heavy tests and Black in CI; add `yamllint`; bump mypy, pre-commit, pytest, respx, ruff. **`[tool.black]`:** explicit Black config (line length 88, Python 3.12–3.13 targets, excludes for caches/venv/dist).

### Tests

- `uv run pytest tests/test_agent.py tests/test_contracts.py`

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 570   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 69s   |

## [0.18.0] - 2026-05-04

## [0.17.3] - 2026-05-04

### Added

- **`POST /api/supervaizer/registration/refresh`** — Adds an authenticated controller endpoint that lets Studio request asynchronous re-registration. The route requires write-scope API-key access, reuses the existing supervisor account registration flow, and is advertised through the controller contract as `Controller.POST_CONTROLLER_REGISTRATION_REFRESH`.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 564   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 69s   |

## [0.17.2] - 2026-05-03

### Added

- **`POST /api/supervaizer/agents/{agent_slug}/status`** — Controller contract adds `Controller.POST_AGENT_STATUS`; HTTP handler returns the agent's `job_status` result as a `JobResponse` (job id, status, message, payload). OpenAPI lists explicit 200 (`JobResponse`) and error responses (`ErrorResponse` for 400/404/500). Returns **404** when `job_status` yields no result.

### Changed

- **`routes.py` — synchronous agent hooks off the event loop** — `job_stop`, `job_status`, and the start flow's `dynamic_choices_callback` run inside `asyncio.to_thread` so blocking synchronous agent code does not stall the async server.
- **`routes.py` / OpenAPI** — Agent `POST /status` success payload is a `JobResponse` with explicit HTTP 200 (replacing the previous `AgentResponse`-shaped merge).
- **`case.py` — logging** — Routine case-method logs demoted from INFO to DEBUG to reduce noise under normal operation.
- **`agent.py` — docstrings** — `Agent._execute`, `job_stop`, and `job_status` document synchronous hook behavior and that the controller invokes them from a worker thread.
- **`AGENTS.md` / repo hygiene** — Dropped generated `AGENTS.compiled.md`; Supervaizer's in-repo agent guide is consolidated in `AGENTS.md`.
- **`publish-pypi.yml` — post-publish release automation** — After PyPI publish, CI now runs the same GitHub release flow as `just gh-release` (`tools/gh-release-latest-tag.sh`) to create/update and mark the latest release from the newest `origin/main` tag.
- **`publish-pypi.yml` — branch reconciliation in CI** — Added an automatic `main -> develop` merge-back step after publish/release so long-lived branch history stays synchronized without manual follow-up.

### Fixed

- **GitHub Actions Node 20 deprecation warnings** — Upgraded workflow action majors across CI/release/publish pipelines: `actions/checkout@v5`, `actions/setup-python@v6`, and `astral-sh/setup-uv@v7` to avoid Node 20 runtime deprecation warnings and align with Node 24 transition.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 560   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 69s   |

## [0.17.1] - 2026-04-26

### Fixed

- **`server.py` — startup lifespan migration** — Replaced deprecated `@app.on_event("startup")` with a proper `asynccontextmanager` lifespan passed to `FastAPI(lifespan=...)`. Eliminates `DeprecationWarning` from FastAPI 0.100+.
- **`account_service.py` — atexit robustness** — `close_httpx_client_sync` now guards the `aclose()` call with `getattr(_httpx_client, "aclose", None)` to prevent `AttributeError` when the module-level client is a sync `httpx.Client` in older-installed environments.

### Tests

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 559   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 74s   |

## [0.17.0] - 2026-04-26

### Changed

- **Async control-event HTTP client** — `account_service.send_event`, `Account` event helpers, and case event-reporting methods now use `httpx.AsyncClient` and must be awaited in async agents. Explicit `_sync` shims remain for CLI, startup, and synchronous controller methods. See [RFC-002](rfc/2026_04_002-async-http-client.md) for details.

### Tests

`just test`

| Status      | Count |
| ----------- | ----- |
| ✅ Passed   | 559   |
| 🤔 Skipped  | 0     |
| 🔴 Failed   | 0     |
| ⏱️ in       |       |
| ⏱️ with cov | 102s  |

### Coverage

| Name                                              | Stmts | Miss | Cover |
| ------------------------------------------------- | ----- | ---- | ----- |
| src/supervaizer/**init**.py                       | 23    | 3    | 87%   |
| src/supervaizer/**version**.py                    | 3     | 0    | 100%  |
| src/supervaizer/access/**init**.py                | 4     | 0    | 100%  |
| src/supervaizer/access/api_auth.py                | 38    | 1    | 97%   |
| src/supervaizer/access/client_ip.py               | 37    | 7    | 81%   |
| src/supervaizer/access/tailscale.py               | 23    | 2    | 91%   |
| src/supervaizer/account.py                        | 122   | 15   | 88%   |
| src/supervaizer/account_service.py                | 80    | 2    | 98%   |
| src/supervaizer/admin/routes.py                   | 549   | 190  | 65%   |
| src/supervaizer/admin/workbench_routes.py         | 380   | 256  | 33%   |
| src/supervaizer/agent.py                          | 354   | 80   | 77%   |
| src/supervaizer/case.py                           | 267   | 64   | 76%   |
| src/supervaizer/cli.py                            | 210   | 75   | 64%   |
| src/supervaizer/common.py                         | 142   | 4    | 97%   |
| src/supervaizer/contracts.py                      | 168   | 3    | 98%   |
| src/supervaizer/data_resource.py                  | 70    | 0    | 100%  |
| src/supervaizer/data_routes.py                    | 98    | 21   | 79%   |
| src/supervaizer/deploy/**init**.py                | 2     | 0    | 100%  |
| src/supervaizer/deploy/cli.py                     | 104   | 46   | 56%   |
| src/supervaizer/deploy/commands/**init**.py       | 2     | 0    | 100%  |
| src/supervaizer/deploy/commands/clean.py          | 158   | 17   | 89%   |
| src/supervaizer/deploy/commands/down.py           | 61    | 12   | 80%   |
| src/supervaizer/deploy/commands/local.py          | 214   | 15   | 93%   |
| src/supervaizer/deploy/commands/plan.py           | 75    | 7    | 91%   |
| src/supervaizer/deploy/commands/status.py         | 100   | 41   | 59%   |
| src/supervaizer/deploy/commands/up.py             | 113   | 8    | 93%   |
| src/supervaizer/deploy/docker.py                  | 186   | 23   | 88%   |
| src/supervaizer/deploy/driver_factory.py          | 20    | 0    | 100%  |
| src/supervaizer/deploy/drivers/**init**.py        | 13    | 4    | 69%   |
| src/supervaizer/deploy/drivers/aws_app_runner.py  | 221   | 157  | 29%   |
| src/supervaizer/deploy/drivers/base.py            | 82    | 8    | 90%   |
| src/supervaizer/deploy/drivers/cloud_run.py       | 205   | 125  | 39%   |
| src/supervaizer/deploy/drivers/do_app_platform.py | 164   | 125  | 24%   |
| src/supervaizer/deploy/health.py                  | 161   | 12   | 93%   |
| src/supervaizer/deploy/state.py                   | 115   | 9    | 92%   |
| src/supervaizer/deploy/utils.py                   | 24    | 0    | 100%  |
| src/supervaizer/event.py                          | 40    | 1    | 98%   |
| src/supervaizer/examples/local_server.py          | 17    | 3    | 82%   |
| src/supervaizer/instructions.py                   | 56    | 1    | 98%   |
| src/supervaizer/job.py                            | 166   | 28   | 83%   |
| src/supervaizer/job_service.py                    | 34    | 0    | 100%  |
| src/supervaizer/lifecycle.py                      | 153   | 3    | 98%   |
| src/supervaizer/parameter.py                      | 79    | 7    | 91%   |
| src/supervaizer/protocol/**init**.py              | 2     | 0    | 100%  |
| src/supervaizer/protocol/a2a/**init**.py          | 3     | 0    | 100%  |
| src/supervaizer/protocol/a2a/model.py             | 37    | 5    | 86%   |
| src/supervaizer/protocol/a2a/routes.py            | 35    | 3    | 91%   |
| src/supervaizer/routers/**init**.py               | 4     | 0    | 100%  |
| src/supervaizer/routers/api.py                    | 18    | 1    | 94%   |
| src/supervaizer/routers/private.py                | 10    | 0    | 100%  |
| src/supervaizer/routers/public.py                 | 22    | 5    | 77%   |
| src/supervaizer/routes.py                         | 333   | 60   | 82%   |
| src/supervaizer/server.py                         | 282   | 84   | 70%   |
| src/supervaizer/server_utils.py                   | 25    | 0    | 100%  |
| src/supervaizer/storage.py                        | 160   | 12   | 92%   |
| src/supervaizer/telemetry.py                      | 40    | 0    | 100%  |
| src/supervaizer/utils/**init**.py                 | 2     | 0    | 100%  |
| src/supervaizer/utils/version_check.py            | 27    | 6    | 78%   |
| ------------------------------------------------- | ----- | ---- | ----- |
| TOTAL                                             | 6133  | 1551 | 75%   |

## [0.16.0] - 2026-04-25

### Added

- **Controller contract metadata for Studio** — `server.register` now advertises `controller_contract_version`, `/api` base path, and canonical endpoint templates so Studio can route without hardcoded Supervaizer paths. The same contract is available at `GET /api/supervaizer/contract`.
- **DataResource request context** — DataResource callbacks can opt into a `context` keyword with workspace, mission, agent, and request identifiers while legacy callbacks continue to work unchanged.
- **CaseNodes update helpers** — `CaseNodes.node_index()` and `CaseNodes.make_update()` derive step indexes from the declared node set instead of requiring consumers to maintain a separate index map.

### Changed

- **DataResource fields can be marked sensitive** — `DataResourceField.sensitive` is included in registration payloads for Studio masking.

### Tests

- New: `tests/test_contracts.py` for contract endpoint templates, schema export, import safety, resolver behavior, and DataResource context headers.
- New: `tests/test_case.py` coverage for `CaseNodes.node_index()` and `CaseNodes.make_update()`.
- Updated: `tests/test_routes.py` to verify DataResource callbacks receive `DataResourceContext` from forwarded `X-Supervaize-*` headers.
- Updated: `tests/test_server.py` to assert registration info and `/api/supervaizer/contract` expose matching `/api` contract metadata.
- Deleted: none.

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 514   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 01:03 |

## [0.15.1] - 2026-04-20

### Fixed

- **`TemplateResponse` Starlette 0.50 compatibility** — Updated `routers/public.py` and `routes.py` to use the new `TemplateResponse(request, name, context)` API. The old two-argument form `TemplateResponse(name, context)` was removed in Starlette 0.50.0, causing a `TypeError: unhashable type: 'dict'` crash on every `GET /` request.

## [0.15.0] - 2026-04-20

### Added

- **`supervaizer.access` module** — New package with three focused sub-modules for centralized access control:
  - `client_ip.py` — `_extract_client_ip(scope)` extracts the real client IP from ASGI scope, honoring `TRUSTED_PROXIES` (env var, comma-separated CIDRs) to safely parse `X-Forwarded-For`; returns `""` on any parse error (fail-closed).
  - `tailscale.py` — `require_tailscale` FastAPI dependency enforces that requests originate from the Tailscale CGNAT range `100.64.0.0/10`; raises HTTP 403 or `WebSocketException(1008)` on denial; logs via `log_access_denied_tailscale`.
  - `api_auth.py` — `require_api_key` / `require_scope` FastAPI dependencies for machine-to-machine auth with a hierarchical scope model (`write` implies `read`). `API_KEYS` registry is empty by default; `SUPERVAIZER_API_KEY` env var is pre-loaded as a `write`-scope entry at import time.

- **`supervaizer.routers` module** — Three router factories that replace scattered per-route `Security(...)` calls:
  - `public_router` — unauthenticated surface for home page (`/`) and A2A discovery (`/.well-known/*`).
  - `private_router` (prefix `/manage`) — admin UI and workbench WebSocket, gated by `require_tailscale` at router level.
  - `api_router` (prefix `/api`) — machine-to-machine surface (`/api/supervaizer/…`, `/api/agents/{slug}/…`), gated by `require_api_key`; write-mutating endpoints additionally enforce `require_scope("write")`.

- **`log_access_denied_tailscale` and `log_access_denied_api` helpers** in `supervaizer.common` — structured `WARNING` log entries for every denied request, including IP, path, reason, and a truncated key preview (never the raw key value).

### Changed

- **Admin UI moved from `/admin` to `/manage`** — All admin routes, workbench, and HTML template links updated. `private_router` (prefix `/manage`) gates the surface with Tailscale-only access instead of the previous `AdminIPAllowlistMiddleware` + API-key combo.

- **API routes moved from `/supervaizer/…` to `/api/supervaizer/…`** — All machine-to-machine endpoints now live under the `/api` prefix provided by `api_router`. Clients must update base paths accordingly.

- **`AdminIPAllowlistMiddleware` removed** — Replaced by `require_tailscale` at router level. The `admin/ip_allowlist.py` module is deleted.

- **Per-route `Security(server.verify_api_key)` removed** from `routes.py` and `data_routes.py` — Authentication is now enforced once at the `api_router` level.

- **Admin auth simplified to Tailscale-only** — `verify_admin_access`, `?key=` query-param handling, and console-token generation/validation are removed from `admin/routes.py` and `admin/workbench_routes.py`.

### Security

- **Removed hard-coded default API keys** — `API_KEYS` is now empty at startup; no credentials ship with the package. Only `SUPERVAIZER_API_KEY` (operator-supplied env var) populates the registry.

### Tests

- New: `tests/test_access_client_ip.py`, `tests/test_access_tailscale.py`, `tests/test_access_api_auth.py` covering the new access layer.
- Updated: `test_routes.py`, `test_routes_case_update.py`, `test_data_resource.py` — paths prefixed with `/api`.
- Updated: `test_admin_routes.py`, `test_workbench_routes.py` — prefix `/admin` → `/manage`; Tailscale gate bypassed via `dependency_overrides`.
- Deleted: `test_admin_ip_allowlist.py` — coverage moved to new access tests.

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 505   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 01:07 |

## [0.14.2] - 2026-04-16

### Added

- **Automatic data resource route mounting at startup** — `Server` now mounts generated CRUD routers for any agent that declares `data_resources`, so endpoints are available immediately after server boot without extra manual wiring.

### Fixed

- **`DataResource.registration_info` now includes computed `display_label` per field** — Resource field payloads sent to Studio now expose resolved labels (`display_label`) instead of only raw model dumps, ensuring proper field naming in the UI.

- **`JobStartConfirmationEvent` is emitted after `job_start` execution metadata is available** — The confirmation event is now sent after `job.metadata` is populated from the `job_start` response payload, so Studio receives complete metadata in the start confirmation event.

### Unit Tests Results

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 500   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | ~70s  |

## [0.14.1] - 2026-04-15

## [0.14.0] - 2026-04-14

### Added

- **`DataResource` class** — Declares agent-owned CRUD endpoints exposed to Studio with `name`, `entity_type`, `description`, `operations` (list of CRUD operations), `importable` (bulk import support), and `deletable` flags.

- **`DataResourceField` class** — Describes field schema with `name`, `type`, `description`, `editable`, and `visible` attributes for validated rendering in Studio forms.

- **`FieldType` enum** — Validated field types: `STRING`, `INTEGER`, `BOOLEAN`, `DATE`, `DATETIME`, `TEXT`, `EMAIL`, `URL` for consistent data handling across agents and Studio.

- **`Editable` enum** — Controls Studio form behaviour per field: `ALWAYS` (edit in all forms), `CREATE_ONLY` (edit only on creation), `NEVER` (read-only display).

- **`metadata: dict` on `AbstractJob` and `CaseAbstractModel`** — Arbitrary metadata flows through `registration_info` to Studio, enabling agents to attach custom context and tracking data to jobs and cases.

- **`data_resources: list[DataResource]` on `Agent`** — Included in `registration_info` for Studio to discover and render CRUD interfaces for agent-managed data.

- **Auto-generated FastAPI CRUD routes** — For each declared `DataResource` operation, Supervaizer auto-mounts routes (GET, POST, PATCH, DELETE) at `/agents/{slug}/data/{resource}/...`.

- **Bulk import route** — When `importable=True` on a `DataResource`, a `POST /data/{resource}/import/` route accepts CSV or JSON for batch creation, enabling Studio to load data in bulk.

### Unit Tests Results

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 492   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | ~70s  |

## [0.13.3] 2026-04-14

### Added

- **`CaseNodeUpdate.upsert` and `Case.patch_step`** — Optional step update path for Studio: when `upsert` is true, the existing case step at the same index is updated instead of appending. `Case.patch_step(index, update)` sets `index` and `upsert` on the update, sends `send_update_case`, and replaces the matching entry in `Case.updates`. Serialized in `CaseNodeUpdate.registration_info` for the controller payload.

- **Human answer with `casestep_index`** — `POST /jobs/{job_id}/cases/{case_id}/update`: if `request.answer` includes `casestep_index`, the controller calls `case.patch_step(int(casestep_index), update)` and runs `PersistentEntityLifecycle.handle_event(..., INPUT_RECEIVED)` instead of `receive_human_input`. Omit `casestep_index` for the previous append/receive-human-input behavior.

- **Tests** — `tests/test_routes_case_update.py` covers job 404, workbench-style `human_answer` params (including `casestep_index` stripped from `fields`), single owning agent vs multiple agents, and skip when `job.agent_name` is not on the server.

### Changed

- **Dynamic choices request context** — `POST .../start/dynamic_choices` now passes `workspace_slug` through to `dynamic_choices_callback` alongside `workspace_id` and `mission_id` (Supervaize Studio sends it in the JSON body).

- **`POST /jobs/{job_id}/cases/{case_id}/update` (human_answer)** — Resolves the job with in-memory `Jobs().get_job` first, then persisted (`include_persisted=True`) if missing. Returns **404** when the job does not exist. Dispatches `human_answer` only for the job owner via `server.get_agent_by_name(job.agent_name)` and `agent._execute(...)`, using the same parameter shape as the workbench HITL route (`fields`, `context`, `payload`, `job_id`, `case_id`, optional `message`). Strips `casestep_index` from `fields` for the hook. Runs the hook in a thread pool executor to avoid blocking the event loop.

### Unit Tests Results

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 473   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | ~70s  |

## [0.13.1]

### Added

- **`ADMIN_ALLOWED_IPS` for admin UI** — When set, only matching client IPs may access `/admin` (HTML, APIs, static files, WebSocket). Comma-separated IPs and optional CIDR notation; empty or unset allows all. Uses the first address in `X-Forwarded-For` when present.
- **Dynamic choices for `AgentMethodField`** — Fields can now use `dynamic_choices` instead of static `choices` to resolve options at runtime via a callback. Add a `dynamic_choices_callback` callable (signature: `(method_name: str, context: dict) -> dict[str, list[tuple[str, str]]]`) to the `Agent` constructor and a `dynamic_choices` key to your `AgentMethodField`. Supervaize Studio fetches choices from the new `POST /supervaizer/agents/{slug}/start/dynamic_choices` endpoint (with `workspace_id`, `workspace_slug`, and `mission_id` in the request body) when rendering the job start form. Static `choices` and `dynamic_choices` are mutually exclusive on a field. See [Dynamic Choices guide](https://docs.runwaize.com/docs/supervaizer-controller/dynamic-choices).

### Unit Tests Results

`just test`

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 464   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 65s   |

## [0.12.0]

### Added

- **Custom routes** — Agents can mount their own FastAPI `APIRouter` via the new `custom_routes` field on `Agent`. Supervaizer mounts them under the API router at `/api/agents/{slug}/...` (paths defined on the nested router append after that prefix) without inspecting or managing the routes. Enables agents to expose tool endpoints, webhooks, or any HTTP API alongside the workbench.

- **Scheduled steps** — `CaseNodeUpdate` gains `scheduled_at`, `scheduled_method`, `scheduled_params`, `scheduled_status` fields. Steps with `scheduled_at` are deferred until the scheduled time. A background executor polls every 60 seconds and calls the agent method automatically. The workbench shows countdown, "Execute now", and "Cancel" controls on pending scheduled steps. Enables time-based orchestration (call scheduling, retries with backoff, follow-up actions).
  - Model: `CaseNodeUpdate.scheduled_at / scheduled_method / scheduled_params / scheduled_status`
  - Property: `CaseNodeUpdate.is_scheduled` returns `True` when `scheduled_at` is set
  - Executor: `_run_scheduled_step_loop` — background asyncio task, polls every 60s
  - Routes: `POST .../execute`, `POST .../cancel`, `PATCH .../schedule` for step management
  - UI: status badges (pending/executing/completed/failed/cancelled), execute now / cancel buttons
  - `Case.cancel_scheduled_steps()` — cancels all pending steps on job stop
  - `Cases.get_due_scheduled_steps()` — returns steps where `scheduled_at <= now()` and status is `pending`

- **`AgentResponse` export** — `AgentResponse` is now exported from `supervaizer.__init__` for use as a typed response model in custom routes and agent endpoints.

### Fixed

- **OpenAPI / JSON Schema (Pydantic 2.12+)** — Building the full FastAPI schema (`GET /openapi.json`, Swagger UI) could raise `PydanticInvalidForJsonSchema: … CallableSchema`. Three root causes fixed:
  - `AgentMethodAbstract.model_config["example_dict"]` used `"type": str` (Python builtin) — changed to string `"str"`
  - `AgentResponse` nested schemas not rebuilt after dependent models — added `AgentResponse.model_rebuild()` after `Case.model_rebuild()` in `supervaizer/__init__.py`
  - `CaseNode.factory` typed as `Callable` which cannot appear in JSON Schema — changed to `Any` (behaviour unchanged)

## [0.11.0]

- **Job Poll mechanism** — New optional `job_poll` method in `AgentMethods` for manual external service polling. When defined, the workbench shows a "Check for updates" button on active jobs. Clicking it calls the agent's poll handler, which checks external services (email inboxes, call status APIs, etc.) and updates cases accordingly. Enables local development without webhooks — production uses real-time webhooks, local mode uses the poll button.
  - `AgentMethods`: new `job_poll: AgentMethod | None` field
  - Route: `POST /workbench/jobs/{job_id}/poll` triggers the agent's poll handler
  - UI: "Check for updates" button with loading state, conditionally rendered via `has_poll` template variable
  - JS: `pollJob()` in `workbench-form.js` with disable-during-request pattern

- **HITL double-click guard** — All HITL buttons are disabled during submission via `_postAnswer()`. Buttons get `opacity-50 cursor-not-allowed` while in flight and re-enable on error. Dialog HITL `submitMessage`/`confirmDialog` are now async, properly awaiting the form submission before resetting state.

- **Monitor reply display** — Step payloads with a `reply` key render as a blue blockquote below the step row. Step payloads with `approved_content` render as a green confirmed card.

- **Monitor duration display** — `step_duration` format now handles both numeric and string values, preventing Jinja2 `TypeError` when duration comes from HITL form input.

- **WebSocket terminal signal** — Terminal job state sends a `terminal` WS signal that keeps the connection idle, preventing reconnect loops.

- **`is_local_mode()` helper** — Centralized in `supervaizer.common`, replacing inline `os.environ.get("SUPERVAIZER_LOCAL_MODE")` checks across `account_service.py`, `server.py`.

- **`deque` for log buffer** — `_workbench_log_buffer` changed from `list` to `collections.deque(maxlen=500)`, removing manual trim logic.

- **Dialog HITL** — New HITL type for interactive content review via chat interface. When a `CaseNodeUpdate` payload contains `supervaizer_dialog`, the workbench renders a conversation UI instead of a fixed form. Supports iterative refinement through LLM-powered feedback loops. Fields: `content` (JSON string or plain text), `content_type` (email/text/code), `objective`, `instructions`, `messages` (conversation history), `confirm_label`.
  - Template: `dialog_renderer.html` with `render_hitl_dialog` and `render_dialog_confirmed` macros
  - JS: `submitDialogMessage(caseId, message)` and `confirmDialog(caseId)` in `workbench-form.js`
  - Route: `workbench_routes.py` detects `supervaizer_dialog` in AWAITING case payloads

- **Local mode URL fixes** — `supervaizer start --local --port N` now correctly shows localhost URLs everywhere: CLI output, admin interface logs, storage, and uvicorn. Fixed by resolving `Server.__init__` defaults from env vars at call time (not class definition time) and ensuring CLI-provided values take precedence over `.env` file values.

- **Local mode event skipping** — `account_service.send_event()` returns a no-op `ApiSuccess` when `SUPERVAIZER_LOCAL_MODE=true`, preventing HTTP errors against the SaaS API during local development.

- **Agent parameter env pre-fill** — In local mode, the workbench auto-loads `.env` values into agent parameter fields with green `.env` badge indicators. Secret fields show a masked placeholder; non-secret fields display the value. Backend falls back to env values for empty fields on job submission.

- **HTMX polling guard** — Monitor template suppresses `hx-trigger` polling when a HITL dialog or form is active, preventing DOM overwrites while users interact with forms.

### v0.10.27

- **Agent Workbench** — Full-featured testing interface for agents directly from the admin panel. Four-zone layout with agent parameters, job control, execution monitor, and live console log. Supports starting/stopping jobs, real-time case and step tracking via HTMX polling, and Human-in-the-Loop (HITL) form rendering and submission. Job history panel lists all past executions with status badges.
  - Backend: `workbench_routes.py` with 8 FastAPI endpoints (page, start, stop, status, monitor, console, HITL answer, job history)
  - Frontend: `workbench.html`, `workbench_monitor.html`, `workbench_console.html`, `workbench_jobs_list.html`, `workbench-form.js`
  - Shared field renderer macros: `field_renderer.html`

- **Local test mode (`--local`)** — Run the supervaizer server without Supervaize Studio credentials for local development and workbench testing. Includes built-in Hello World agent with configurable case count, optional HITL steps, and `JobInstructions.check()` support for graceful stop. Default API key `local-dev`, amber banner in admin UI.
  - CLI: `supervaizer start --local` / `just local`
  - Agent: `examples/hello_world_agent.py` with `_LocalAccount` (no-op Studio stub)
  - Server factory: `examples/local_server.py`

### Changed

- **Admin navigation** — Workbench access moved from nav dropdown to per-agent cards with direct green "Workbench" button. Removed "New Agent" button from agents list.
- **Admin auth** — Refactored API key resolution to support local server instance (`_get_admin_api_key`, `_is_local_mode`), with fallback chain: server state → env var → default.

### Fixed

- **CaseNode.factory now optional** — `CaseNode.factory` field changed from required to `Optional[Callable] = None`. Previously, `factory` was `exclude=True` (correctly omitted from serialization), but still required by Pydantic validation. This caused `AgentResponse(**agent.registration_info)` to fail with `Field required` errors on the `GET /supervaizer/agents` route, because the round-tripped dict never contained `factory`. Agents with CaseNode-based workflows were unable to register. ([#6](https://github.com/supervaize/supervaizer/issues/6))

### Changed

- **CI** – Python package workflow: dependency install now uses `uv sync --extra dev --extra deploy` (adds deploy extras for CI).

### Unit Tests Results

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 433   |
| 🤔 Skipped | 0     |
| 🔴 Failed  | 0     |
| ⏱️ in      | 50s   |

## [0.10.19]

### Added

- **Server: optional local index.html** – If a local `index.html` exists, the server serves it for the home page response.

### Changed

- **Dependencies** – Bumped `boto3`/`botocore` to 1.42.41 (lock file). Updated `ruff` to 0.15.0 and pre-commit config.
- **Admin index** – Simplified displayed information in the admin index template.
- **CI** – PyPI publish workflow: added concurrency settings to cancel in-progress runs.

## [0.10.18]

### Added

- **SUPERVAIZER_PRIVATE_KEY** – `_get_or_create_private_key` reads key from env or generates and sets it. Admin dashboard shows a development-only warning (not for production exposure).

### Changed

- **Refactor** – Code formatting and trailing whitespace cleanup (admin routes, server, examples, tests, templates).

## [0.10.17]

### Added

- **SUPERVAIZER_PRIVATE_KEY** from env if set; else create key and set env.

- **Admin: live server and data when no persistence** – When there is no persistent storage (e.g. Vercel, serverless), the admin dashboard and agents page no longer fail. Server status, server config, and agents use the live server instance (`app.state.server`) when storage has no ServerInfo. Dashboard stats, jobs list, cases list, and recent activity use live Jobs/Cases registries when storage is in-memory and empty.

### Changed

- **Register with supervisor (no frontend API key)** – The "Register with supervisor" button now calls the backend without any API key. The backend sends the SERVER_REGISTER event to SUPERVAIZE_API_URL; no authentication is required from the frontend for this action.
- **Admin server/agents fallback** – Server info and agents are read from storage first, then from the live server when storage has no ServerInfo (e.g. persistence disabled). `get_server_status` and `get_server_configuration` accept an optional `request` for the live fallback.

### Fixed

- **Admin: API key "None" in URLs** – When `SUPERVAIZER_API_KEY` is unset, the template no longer renders the literal string `"None"` (e.g. in `data-admin-key`). SessionStorage no longer stores `"None"` from `?key=None`, and the frontend treats the string `"None"` as no key where applicable.

### Unit Tests Results

| Status     | Count  |
| ---------- | ------ |
| ✅ Passed  | 419    |
| 🤔 Skipped | 6      |
| 🔴 Failed  | 0      |
| ⏱️ in      | 53.16s |

## [0.10.11]

### Added

- **Optional data persistence (default off)** – Data is no longer persisted to file by default, so the server runs correctly on Vercel and other serverless platforms where the filesystem is ephemeral.

### Changed

- **Controller unreachable** – When the Supervaize controller server is not available (connection refused or timeout), event send now fails gracefully with a short, clear error message instead of dumping the full payload and traceback. Logs: `Supervaize controller is not available at {url}. Connection refused or timed out. Is the controller server running?` and the event type/exception.
  - Set `SUPERVAIZER_PERSISTENCE=true` (or `1`/`yes`) to enable file persistence.
  - CLI: `supervaizer start --persist` enables persistence for that run.
  - Explicit `StorageManager(db_path=...)` in code still uses file storage (e.g. tests).
  - See [2025_08_PERSISTENCE.md](2025_08_PERSISTENCE.md) for configuration.

### Unit Tests Results

| Status     | Count  |
| ---------- | ------ |
| ✅ Passed  | 419    |
| 🤔 Skipped | 6      |
| 🔴 Failed  | 0      |
| ⏱️ in      | 55.28s |

## [0.10.4]

- Relax some dependencies requirements

## [0.10.2]

### Changed

- **🐍 Python 3.13 Support** - Added Python 3.13 compatibility
  - Updated package classifiers to include Python 3.13
  - Build process now uses Python 3.13 for wheel generation
  - CI test matrix includes Python 3.13
  - Wheels built with Python 3.13 are compatible with both Python 3.12 and 3.13

## [0.10.0]

### Added

- **🚀 Cloud Deployment CLI** - Complete automated deployment system for Supervaizer agents
  - Full implementation of [RFC-001: Cloud Deployment CLI](rfc/2025_10_001-cloud-deployment-cli.md)
  - Support for three major cloud platforms:
    - **Google Cloud Run** with Artifact Registry and Secret Manager
    - **AWS App Runner** with ECR and Secrets Manager
    - **DigitalOcean App Platform**
  - New deployment commands:
    - `supervaizer deploy plan` - Preview deployment actions before applying
    - `supervaizer deploy up` - Deploy to cloud platform with automated build, push, and verification
    - `supervaizer deploy down` - Tear down deployment and clean up resources
    - `supervaizer deploy status` - Check deployment status and health
    - `supervaizer deploy local` - Local Docker testing with docker-compose
    - `supervaizer deploy clean` - Clean up deployment artifacts and state
  - **Automated Docker Workflow**: Build → Push → Deploy → Verify
  - **Secret Management**: Secure handling of API keys and RSA keys via cloud provider secret stores
  - **Health Verification**: Automatic health checks at `/.well-known/health` endpoint
  - **Idempotent Deployments**: Safe create/update operations with rollback on failure
  - **Local Testing**: Full Docker Compose environment for pre-deployment testing
  - See [Local Testing Documentation](2025_10_LOCAL_TESTING.md) for details

- **Agent Instructions Template** - New HTML page served by FastAPI for Supervaize integration instructions
  - Accessible at `/admin/supervaize-instructions`
  - Provides step-by-step setup guide for agents

- **Version Check Utility** - Automatic check for latest Supervaizer version
  - Helps users stay up-to-date with latest features and fixes
  - Located in `supervaizer.utils.version_check`

- **Enhanced Admin Interface**
  - New agents listing page with grid view
  - Improved agent detail views
  - Better navigation and UI consistency

### Changed

- **🔄 Protocol Unification** - Removed ACP protocol in favor of unified A2A protocol
  - Removed `src/supervaizer/protocol/acp/` directory and all ACP-specific code
  - Removed `acp_endpoints` parameter from Server class
  - Removed ACP route registration and test files
  - Updated all documentation to reflect A2A-only support
  - The A2A protocol has evolved to incorporate features from multiple agent communication standards, including the former ACP
  - All A2A protocol links updated to [https://a2a-protocol.org/](https://a2a-protocol.org/)
  - **Breaking Change**: `acp_endpoints` parameter no longer accepted in Server initialization

- **📦 Dependency Optimization** - Cloud SDKs moved to optional dependencies
  - Base package size significantly reduced
  - Cloud deployment dependencies now optional: `pip install supervaizer[deploy]`
  - Optional `deploy` group includes: boto3, docker, google-cloud-artifact-registry, google-cloud-run, google-cloud-secret-manager, psutil
  - Removed unused `pymongo` dependency
  - Updated dependency versions for better compatibility

- **Improved Error Handling** - Enhanced API error responses with better context

- **Documentation Updates**
  - Added comprehensive deployment documentation
  - Updated model reference documentation
  - Improved README with deployment examples
  - Updated 2025_08_PROTOCOLS.md to focus on unified A2A protocol
  - Added Protocol Evolution section explaining ACP merger

### Fixed

- API documentation errors corrected
- Improved type hints for `agent_parameters` and `case_ids` in job.py
- Health logging optimized in A2A routes

### Unit Tests Results

| Status     | Count  |
| ---------- | ------ |
| ✅ Passed  | 415    |
| 🤔 Skipped | 6      |
| 🔴 Failed  | 0      |
| ⏱️ in      | 50.56s |

### Migration Notes

- **ACP Protocol Removal**: If your code uses `acp_endpoints=True` parameter, remove it from Server initialization. The A2A protocol now provides unified agent communication.
- If you need deployment features, install with: `pip install supervaizer[deploy]`
- For development, install with: `pip install supervaizer[dev,deploy]`
- No other breaking changes to existing APIs or functionality

## [0.9.8]

### Added

- **Parameter Validation System**: Added comprehensive parameter validation for job creation with clean error messages
  - New `validate_parameters()` method in `ParametersSetup` class for agent parameter validation
  - New `validate_method_fields()` method in `AgentMethod` class for job field validation
  - Two separate validation endpoints for different validation needs:
    - `/validate-agent-parameters` - Validate agent configuration parameters (secrets, API keys, etc.)
    - `/validate-method-fields` - Validate job input fields against method definitions
  - Support for validating both job fields and encrypted agent parameters
  - Clean error messages with specific details about invalid parameter types and missing required parameters

### Fixed

- Execution of `supervaizer start` was not maintaining the _main_ namespace so the fastapi server was never starting. Replaced execution by sub-process.
- Type of agent.choice. #TODO: test and decide which to keep (list[str] or list [tuple[str,str]])
- When supervisor_account is provided, A2A endpoints are automatically activated, because Supervaize needs to be able to trigger the healthchecks. -`export_openapi.py` tool to generate openapi.json (for docusaurus documentation) - automation in docusaurus to do.

### Changed

- **Parameter Validation System**: Refactored to provide separate validation endpoints for different concerns
  - **Agent Parameters**: Now validated separately through `/validate-agent-parameters` endpoint
  - **Method Fields**: Now validated separately through `/validate-method-fields` endpoint
  - **Clean Architecture**: Removed legacy endpoint for cleaner, more focused API design
  - **Code Deduplication**: Eliminated redundant validation code in job start endpoints
  - **Clearer Separation**: Agent configuration validation vs. job input validation are now distinct operations

- pytest does not run with coverage by default (change in pyproject.toml)

### Unit tests results

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 308   |
| 🤔 Skipped | 6     |

## [0.9.6]

- Public release to Pypi
- Fixed the github workflows
- Improve README.md

## [0.9.5]

### Fixed

- Setup : missing `py.typed` in pyproject
- clarified public_url (replaced registration_host by public_url)
- changed "supervaizer install" to "supervaizer scaffold"

### Added

- `gen_model_docs.py`: tool for documentation generation - see disclaimer

### Unit tests results

| Status     | Count |
| ---------- | ----- |
| ✅ Passed  | 277   |
| 🤔 Skipped | 6     |

## [0.9.4]

### Added

- CICD : release, deploy
- `gen_model_docs.py` : to generate the documentation of the models.

### Changed

- Moved "example" to `src/supervaizer`
- Improved and Moved some documentation to `docs`
- Added `python-package.yml` github action, triggered on push / PR of "develop" branch

## [0.9.3]

### Added

- Data persistence with tinyDB
- Admin UI with fastAdmin
- Dynamic content on:
  - Server page
  - Agent
  - Jobs
  - Cases
- Add persisted data to job status check.

### Changed

- Parameter.to_dict : override to avoid storing secrets.
- Removed Case Nodes
- Improved test coverage : accounts, admin/routes,

### Unit tests results

| Status     | Count |
| ---------- | ----- |
| 🤔 Skipped | 6     |
| ⚠️ Failed  | 0     |
| ✅ Passed  | 281   |

Test Coverage : [![Test Coverage](https://img.shields.io/badge/Coverage-81%25-brightgreen.svg)](https://github.com/supervaize/supervaizer)

> | Emoji Legend |                        |               |
> | ------------ | ---------------------- | ------------- |
> | 🌅 Template  | 🏹 Service             | 👔 Models     |
> | 🐛 Bug       | 🛣️ Infrastructure/CICD | 🔌 API        |
> | 💼 Admin     | 📖 Documentation       | 📰 Events     |
> | 🧪 Tests     | 🧑‍🎨 UI/Style            | 🎼 Controller |
