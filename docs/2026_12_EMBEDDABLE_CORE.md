# Embeddable core

Some programs need the SDK dispatcher, the account client and the contracts, but not the FastAPI server. This page describes the part of the SDK that you can copy into another package.

## Manifest

[`src/supervaizer/core_manifest.toml`](../src/supervaizer/core_manifest.toml) is the one list of embeddable files. A copy script reads `modules` (paths relative to `src/supervaizer/`) and `allowed_third_party`.

Every listed module follows these rules:

- It imports only the standard library, `pydantic`, `httpx`, `cryptography`, `websockets` and other listed modules.
- It uses relative imports between listed modules, so the copy works under any package name.
- It does not import `fastapi`, `loguru`, `demjson3` or any other server library at import time.

`tests/test_core_manifest.py` copies the listed files into a package with another name. It imports each module in a subprocess that blocks the server libraries. It also checks the import rules with the `ast` module.

## Logging

Core modules log through `supervaizer.logging_interface.log`. The default backend is the standard library `logging` module (logger `supervaizer`). Messages use `{}` placeholders, as with loguru.

`import supervaizer` installs the loguru backend (`supervaizer.logging_loguru`). Server installs log exactly as before. A program that embeds the core calls `set_log_backend` to use its own logger.

`configure_controller_logging` is server only: it replaces the sinks of the loguru backend. With the standard library backend it raises `RuntimeError` and changes nothing. `log.add` and `log.remove` also exist only on the loguru backend.

A host with the loguru backend that does not call `configure_controller_logging` keeps the loguru default sink, and it must replace that sink with its own that sets `diagnose=False`, or an error trace can print decrypted parameter values.

## JSON decoding

`ApiSuccess` decodes a string `detail` with the standard library `json.loads`. The SDK no longer depends on `demjson3`. Numbers follow standard JSON, so `0.30000000000000004` is a `float`. A string that is not valid JSON raises `json.JSONDecodeError`.

## A2A package

`supervaizer.protocol.a2a` resolves `create_routes`, `create_controller_routes`, `create_agent_card`, `create_agents_list` and `create_health_data` on first access. Importing `supervaizer.protocol.a2a.controller` does not load the routes.

The modules that hold these five names are not in the manifest. In a copy, access to one of them raises `ModuleNotFoundError`, which names the missing module and says that it is not part of the embeddable core.

## Controller without FastAPI

`supervaizer.Controller` (module `controller_registry`, in the manifest) holds what `dispatch_json_rpc` reads. It imports no web framework.

```python
controller = Controller(agents=[agent], account=account, server_id="my-server")


@controller.action("job.start", agent_slug=agent.slug)
async def start(request: ActionRequest) -> ActionResult: ...


response = await dispatch_json_rpc(
    controller, body, workspace_authorization_token=token
)
```

| Field | Role |
| --- | --- |
| `agents` | The agents it serves. Any object with `slug`, `id`, `server_agent_id`, `registration` and `parameters_setup` fits (`ControllerAgent`); `Agent` is not in the core. |
| `account` | The Studio account. Also read as `supervisor_account`. With an account, the local-mode bypass of workspace tokens is off. |
| `server_id` | Builds the default token audience `supervaizer-server:<id>` and local-mode contexts. When authorization needs it and it is missing, dispatch answers `workspace_authorization_server_id_missing` (JSON-RPC `-32030`). |
| `private_key` | RSA key that decrypts job parameters. Without it, a request with encrypted parameters logs an error that names `private_key` and answers `invalid_encrypted_agent_parameters`. |
| `workspace_authorization` | `WorkspaceAuthorizationSettings` (issuer, audience, public key or JWKS URL). `Controller` rejects invalid settings. It does not read the environment. |
| `event_sink` | Receives dispatch events (see below). |
| `action_handlers`, `surface_handlers` | The registries, keyed by `(agent_slug, id)`. |

`register_action`, `register_surface`, `@controller.action` and `@controller.surface` behave as on `Server`. `dispatch_json_rpc`, `register_action_handler` and `register_surface_handler` accept a `Controller` or a `Server`.

A host that keeps answers calls `prepare_json_rpc` (same module and arguments as `dispatch_json_rpc`) before it gives a kept answer back. It validates and authorizes the request and runs nothing. A refused request gets the error `JsonRpcResponse`; else it returns a `PreparedCall` with `scope` (method, workspace id, agent slug, action or surface) and `await call.run()`.

`Server` builds a `Controller` and keeps it in step: assigning `server.agents`, `supervisor_account`, `private_key`, `server_id` or `workspace_authorization` updates `server.controller`. `Server` alone holds the web app (routes, middleware, host, port, `public_url`, API key, A2A and admin switches), the RSA public key, the Studio registration and handshake, the scheduled-step loop, and the agent method handlers it registers on the controller at start.

### Events

Dispatch publishes one `supervaizer.effect` event after each action. A `Controller` sends it to `event_sink`, any object with `publish(event, data)`.

- `Server` uses a `SubscriberEventSink` that feeds the `/a2a/events` SSE stream. `app.state.event_subscribers` is the same set.
- A `Controller` with **no sink** drops the event, adds one to `controller.dropped_event_count` and logs one WARNING at the first drop. Nothing is silent, and nothing fails: the action result already carries the same `effects`. A sink that raises makes the action answer `Action handler failed`, as before.
- `SubscriberEventSink` also works without FastAPI: pass it as `event_sink`, then use `subscribe_events(controller)` or `stream_events(controller)`.

## No side effects at import

The listed modules change no global state at import:

- `account_service` and `context` build their shared `httpx` clients on first use and register the `atexit` close hook then. `account_service._httpx_client`, `account_service._sync_httpx_client` and `context._sync_httpx_client` stay module attributes: the first access builds the client.
- `account_service` sets the `httpx` logger to `DEBUG` at import only when `logging_interface.is_server_install()` is true. `import supervaizer` sets that flag (`mark_server_install`, called by `install_loguru_backend`). A vendored copy has its own `logging_interface` and never sets it, so it changes no logger level. Server installs keep the same logs: the level is set exactly when `account_service` is imported, as before.
- The lazy clients are built under a lock, so threads that send their first event together share one client.

## Chat agents

`chat.py` is in the manifest: the chat models, `ChatReply` and the helpers `read_chat_message`, `read_chat_stop` and `chat_busy_result`. The events are in `event.py` and the senders are on `Account`. A copy that was made before this change must copy the manifest again. See [Chat agents](2026_12_CHAT_AGENTS.md).

## Dial-out

The channel client, the pairing client and `StudioEventSink` are in the manifest. See [Outbound controller channel](2026_12_OUTBOUND_CHANNEL.md). `websockets` is imported only when `OutboundChannel.run()` starts.

## Not in the core yet

`Server(controller=controller)` does not exist: a `Server` builds its own `Controller`, so an inbound server and a dial-out channel cannot share one registry yet. The core has no `Agent`, so the host supplies a `ControllerAgent` implementation. The agent card helpers (`create_agent_card`) and `Agent` itself are outside the core.
