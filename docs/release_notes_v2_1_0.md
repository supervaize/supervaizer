# Supervaizer 2.1.0 release notes

The contract version stays 2. The full list is in the [changelog](CHANGELOG.md).

## New

- **Chat agents.** An agent that declares `capabilities.chat` shows in Studio as a chat: one thread is one job. It needs the `job.start` and `job.message` actions. `job.message.stop` is optional. A turn can report its token usage. See [Chat agents](2026_12_CHAT_AGENTS.md).
- **End of a run.** An agent can declare `capabilities.job_end_report` (`"sdk"` or `"agent"`). `start_job_run` runs the work and pushes how it ended.
- **Job runs and revisions.** `ActionRequest.job_run` numbers the run, and `ActionResult.stale()` answers a call of a run that is over. `Account.next_job_revision` and `revision` on job pushes order the pushes of one job.
- **Outbound controller channel.** The controller dials out to Studio over a WebSocket, with no web server. It includes a pairing client and a Studio event sink. Install it with `uv add 'supervaizer[channel]'`. Studio does not serve the channel yet. See [Outbound controller channel](2026_12_OUTBOUND_CHANNEL.md).
- **Controller without FastAPI.** `supervaizer.Controller` dispatches A2A calls, and the modules of the embeddable core can be vendored. See [Embeddable core](2026_12_EMBEDDABLE_CORE.md).
- **`ActionResult.errors`.** An optional list of the reasons for a `status: "error"` answer.

## Check before you upgrade

- **JWKS address.** A controller that uses a JWKS URL must reach it at least every 20 minutes. If it cannot, it refuses every action and surface until a fetch works.
- **Job pushes.** A 409 `job_final` raises `JobFinalError`, which is not an `httpx.HTTPError`. A 409 `stale_revision` returns `StaleRevisionResult` and raises nothing.
- **`Case` API.** `event.type` is `JOB_UPDATED`, `Case.finished_at` is in UTC, and `patch_step` and `request_human_input` raise `ValueError` for invalid input.
- **`ApiSuccess`.** A string detail must be strict JSON. The SDK no longer depends on `demjson3`.
- **`start --local`.** The console masks a configured `SUPERVAIZER_API_KEY`.
- **`MemoryDedupeStore`.** It now holds at most 100,000 entries by default.
- **Server id.** A server that has no configured id logs a warning: the id is new at each start. Set `SUPERVAIZER_SERVER_ID`.

## Fixed

- **Case API.** Studio accepts the case events. Before, it refused them with 400.
- **Secrets and logs.** Event payloads, undeclared parameter values, traceback variables, and keys in the text of SDK models stay out of the SDK log. URL passwords are masked. Free text of Studio is out of several log lines.
- **Workspace authorization.** A token is refused at its expiry second. A late JWKS answer does not bring a removed key back. The channel checks the token before it returns a stored answer.
- **Channel.** A long degraded reason no longer closes the connection.
- **Embeddable core copy.** A server-only part now fails with a clear error.
- **Deployment and migration.** A failed AWS App Runner service fails the deployment at once. The local Docker service name and environment are correct. The `supervaizer migrate` preview shows the whole rewritten line.

## Report the end of a run

**An agent with no `job_end_report` still starts, and logs a warning.** Studio will require a version with this capability later.

- For `"sdk"`, the SDK pushes a final `job_state` that a `job.start` or `step.awaiting.submit` handler answers. A `job.start` handler returns `start_job_run(...)` for work in the background.
- The push carries the whole `job_state` (job fields, cases) and `removed_cases`, with `information.finished_at`. Studio may apply only part of the answer after it: put every result in `job_state` or `removed_cases`.
- `supervaizer migrate` prints advice for a registration with no value.

## Upgrade

1. Install: `uv add "supervaizer>=2.1"`.
2. Find the registrations: `supervaizer migrate PATH`.
3. Add the value:

   ```python
   registration = build_agent_registration(
       ...,
       actions=["job.start", "job.stop"],
       job_end_report="sdk",  # or "agent"
   )
   ```

   | Value | Use it when |
   |---|---|
   | `"sdk"` | `start_job_run`, or a final `job_state` answer, ends each run. |
   | `"agent"` | Your code pushes the end of each run. The SDK cannot check it. |

4. Start the agent and read the log: no `job_end_report` warning, and no "nothing tells Studio" error.

Details and limits: [Report the end of a run](2026_05_SUPERVAIZER.md#report-the-end-of-a-run).
