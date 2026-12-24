# Outbound controller channel

A controller can dial out to Studio. It needs no web server, no public URL and no open port. The SDK holds one WebSocket to Studio and dispatches each request on a `Controller`.

This is version 1 of the controller channel contract. Studio does not serve the channel yet: until it does, `pair` and `run()` fail against Studio.

## Install

`OutboundChannel` needs `websockets` 15.0 or later, which is an optional extra:

```bash
uv add 'supervaizer[channel]'
```

Pairing and `StudioEventSink` do not need it. Without it, or with an older version, `run()` raises `ChannelDependencyError`, which names the version that it found. A host environment that already holds `websockets` 15.0 or later needs no extra.

The channel does not follow HTTP redirects: `websockets` 15 sends the credential to the host that a redirect names. A 3xx answer is logged and the channel retries.

## Pair, then run

```python
from supervaizer import (
    ActionRequest,
    ActionResult,
    Controller,
    OutboundChannel,
    StudioEventSink,
    pair,
)

# Once: a user creates a code in Studio. It lives 10 minutes and works once.
result = await pair(
    "https://app.supervaize.com",
    code,
    client_name="my-host",
    client_version="1.0.0",
)
my_store.save(result)  # your code; result.token.get_secret_value() is the secret

# Every start: build the controller from the stored values.
account = result.account()
controller = Controller(
    agents=[agent],
    account=account,
    server_id=result.server_id,
    workspace_authorization=result.workspace_authorization(),
    event_sink=StudioEventSink(account),
)


@controller.action("job.start", agent_slug=agent.slug)
async def start(request: ActionRequest) -> ActionResult: ...


channel = OutboundChannel(
    controller,
    ws_url=result.ws_url,
    client_name="my-host",
    client_version="1.0.0",
    dedupe_store=my_durable_store,
)
reason = await channel.run()  # until channel.stop() or a final close code
```

`await OutboundChannel(controller).run()` also works. It uses `wss://<api host>/ws/controllers/`, in-memory dedupe, and `supervaizer` with the SDK version as the client name and version.

## What the host must provide

| Item | Rule |
| --- | --- |
| Credential store | `pair` returns a `PairingResult` and stores nothing. Keep `token`, `server_id`, `workspace`, `api_url`, `ws_url`, `jwt_issuer` and `jwks_url`. Treat `token` as a password. |
| Agents | Any object with `slug`, `id`, `registration`, `parameters_setup`, `registration_info` (a `dict` with at least `slug`, `name`, `api_path`) and an assignable `server_agent_id`. `supervaizer.Agent` fits. |
| Handlers | Use `async def`. A blocking handler stops the heartbeat and the deadlines. |
| Dedupe store | `DedupeStore` has `async get(key)` and `async put(key, response, ttl_seconds)`. Keys are strings and responses hold JSON types only. |
| Job revision | Pass `account.next_job_revision(job_id)` as `revision` to each job push. |
| Job workspace | Pass `workspace=account.job_workspace(request)` to each job, case and chat post. Without a valid slug the SDK raises `JobWorkspaceError` (a `ValueError`) and sends nothing. For a job of a guest workspace, pass `workspace_id=account.job_workspace(request)` to `report_consumption`: it does not check the form of `workspace_id` itself. See [Workspace of a job](2026_05_SUPERVAIZER.md#workspace-of-a-job) and [Upgrade an outbound host](2026_05_SUPERVAIZER.md#upgrade-an-outbound-host). |
| State | `channel.set_state("degraded", "reason")` and `channel.set_state("ready")`. Studio refuses `job.start` while degraded. The reason is cut at 500 characters; you can pass an exception. |
| Private key | Pass `private_key=` to `Controller` for encrypted job parameters. The registration then carries the public key. |

`stop()` and `set_state` belong to the event loop that runs `run()`. From another thread, use `loop.call_soon_threadsafe`.

Studio closes the socket on a frame above 64 KiB that is not a `response`. The channel cuts the degraded reason, and `OutboundChannel(...)` raises `ValueError` when `client_name`, `client_version`, `capabilities` and the agent slugs make a `hello` above that size. It also raises it for an `environment` above 255 characters, which Studio cannot store.

## Dedupe

| Key | Applies to | Kept |
| --- | --- | --- |
| `request.id` | every request | 150 s |
| `idempotency_key`, with workspace and agent | `job.start` and `job.message` only | 24 h, when the result has `status: ok` |

`job.sync` and other generic actions are never deduplicated by `idempotency_key`. The key holds the action name, so a `job.start` and a `job.message` with one `idempotency_key` do not merge. A `job.start` or `job.message` that fails, or that answers `status: error` (`chat.busy` included), is not kept, so Studio can try the same key again. The SDK checks the workspace token of each request before it reads the store or joins a running call, so a repeat needs a valid token too. A refused request gets the refusal, and nothing is stored for it. A stored answer is bound to the request id, method, workspace id, agent slug and action or surface.

A stale answer to a `job.start` has `status: ok`, so it is kept like any other. Studio can send one automatic `job.stop` for a closed run, and send it again after a reconnect: apply the [run number rules](2026_05_SUPERVAIZER.md#run-number-and-stale-runs).

The default `MemoryDedupeStore` holds at most 100,000 entries (`max_entries`). It drops expired entries on each write. When a write would pass the bound, it drops the entries that were written first, and logs one warning for the store: a repeat of a dropped key runs again. The memory store is lost when the process stops, and a durable store has no such bound. A host that must not start a job twice across restarts passes a durable store. A crash during a `job.start` handler leaves no entry. When the store raises on `get`, the request gets a JSON-RPC error and no handler runs. When it raises on `put`, the SDK logs the error and keeps that answer in the process memory until it expires or the process stops.

## Frames, deadline and reconnect

- `hello.agents` is a list of agent slugs. `hello.capabilities` is a list of strings. `request.id` is a string.
- The socket receives at most 16 MiB (`MAX_RECEIVE_BYTES`), twice the 8 MiB of the contract. A larger message closes the connection with `1009`. A `welcome` with a larger `max_frame_bytes` ends `run()` with `ChannelError`.
- A request larger than `max_frame_bytes` gets a `request_too_large` JSON-RPC error, and no handler runs.
- `deadline_ms` is a time budget in milliseconds from the receipt of the frame, at most 600000. The channel answers `deadline_exceeded` shortly before it ends. The handler goes on, and a repeat of the same request gets its real result.
- A response frame larger than `max_frame_bytes` becomes a `response_too_large` JSON-RPC error.
- A response that cannot be sent leaves on the next connection, unless its deadline is more than 5 s past. There is no acknowledgement frame, so a response that the socket accepted and then lost is not sent again.
- The reconnect delay grows from 1-2 s to 15-30 s, with jitter. After close code `1012` it is under 1 s.
- The controller registers at its first connection, and after a reconnect only when `registration_digest` changed since the last successful registration. Requests wait for that answer.
- A `job.start` handler answers `status: ok` before the deadline, with `job_state.job.status` `in_progress`. The work goes on after the answer. The result type has no `in_progress` status. A handler can return the answer of [`start_job_run`](2026_05_SUPERVAIZER.md#report-the-end-of-a-run) instead: it names no job status, and the SDK pushes the end of the work.
- On an outbound controller, when a `job.start` handler pushed anything, a `Case` call included, Studio drops the `job_state` of the start answer and the job stays `in_progress`. Such a handler must push the final job status with `push_job_update` and a new `revision`. It must not rely on the `job_state` of the answer.

## Know that the channel is connected

`channel.connected` is `True` between the `welcome` of Studio and the end of the connection. `await channel.wait_connected()` returns at once when it is `True`, and else at the next `welcome`. It returns at `welcome`, and Studio can still close the channel with `4401` after it. It raises `ChannelError` when `run()` ends during the wait. After `run()` has ended it waits for a new `run()`, so use a timeout:

```python
run = asyncio.create_task(channel.run())
await asyncio.wait_for(channel.wait_connected(), 30)
```

Registration follows the `welcome`. A request that arrives before the registration answer waits for it.

## How `run()` ends

| Cause | Result |
| --- | --- |
| `channel.stop()` | returns `ChannelStopReason.STOPPED`; running calls get `stop_grace_seconds` |
| close `4409` | returns `ChannelStopReason.REPLACED`; no reconnect |
| close `4401`, or HTTP 401/403 on the handshake | raises `ChannelCredentialRejected` |
| close `4426` | raises `ChannelVersionRejected`, with the versions of the last `welcome` |
| `welcome.max_frame_bytes` above 16 MiB | raises `ChannelError` |
| Studio refuses the registration (a 4xx that a retry cannot solve) | raises `ChannelRegistrationError` |

Every other close or network failure leads to a reconnect.

## Events

`StudioEventSink` posts each dispatch event to `ctrl-events` with the controller credential, in order, without delaying the action result. A failed or dropped event is logged and counted in `failed_event_count`. It is not an outbox: nothing is retried. Studio currently stores `supervaizer.effect` events and does not act on them; the action response carries the same effects.

Job progress is not sent by the channel. Use `account.push_job_update(job_id, ..., revision=n, workspace=slug)`, where `slug` is `account.job_workspace(request)`: Studio accepts a job event only at the workspace of its job (see [Workspace of a job](2026_05_SUPERVAIZER.md#workspace-of-a-job)). A chat agent sends `supervaizer.chat.delta` and `supervaizer.chat.message` with `account.push_chat_delta` and `account.push_chat_message`, in the same way and with no `revision`: see [Chat agents](2026_12_CHAT_AGENTS.md).

The host of an outbound controller must pass `revision` on every job push. It is an integer of 0 or more that increases with each push of one job, and Studio drops a push whose revision is not newer. Take it from `account.next_job_revision(job_id)`: the host needs no counter of its own (see [Job revision](2026_05_SUPERVAIZER.md#job-revision)). `push_job_update` does not add it by itself (the [`Case` calls](2026_05_SUPERVAIZER.md#cases-sent-with-the-case-api) do): an account from `PairingResult.account()`, or one that an `OutboundChannel` uses, raises `ValueError` without it. A process that builds its own `Account` to push updates calls `account.require_job_revision()` to get the same rule.

Studio can refuse a push for good: `job_final` raises `JobFinalError`, and `stale_revision` returns `StaleRevisionResult`. See [A job push that must not be sent again](2026_05_SUPERVAIZER.md#a-job-push-that-must-not-be-sent-again).

## Secrets

The SDK logs neither the pairing code nor the credential. `PairingResult.token` is a `SecretStr`. The `websockets` debug log prints request headers, so the channel gives it a logger without DEBUG. The credential travels only over `wss` and `https`; plain `ws` and `http` are accepted for localhost. `pair`, `OutboundChannel` and `StudioEventSink` refuse other URLs, also the URLs that Studio returns.
