# Supervaizer 2.2.0 release notes

The contract version stays 2. The full list is in the [changelog](CHANGELOG.md).

## New

- **Workspace of a job.** Job, case and chat posts take `workspace=`, the slug of the workspace of the job. The address, the `workspace` header and the body then name it. See [Workspace of a job](2026_05_SUPERVAIZER.md#workspace-of-a-job).
- **`Account.job_workspace(request)`.** It reads the slug from the request. For a controller with a public URL it returns `None`.
- **`Account.workspace_headers(slug)`.** The headers for a call of your own about a job.
- **`JobWorkspaceError`.** A `ValueError` for a missing, blank or invalid workspace.

## Check before you upgrade

- **Controller with a public URL.** No change is needed: it sends the same requests as 2.1.1. One exception for type checks: an override of `Account.send_event` with the old two arguments fails the mypy override check.
- **Outbound host.** You must change your code. An outbound host is an application that runs the SDK with an outbound account, such as a plugin. A job, case or chat post without `workspace=`, or with a blank one, raises `JobWorkspaceError` and sends nothing. This also applies to jobs in the owner workspace. No setting turns it off. See [Upgrade an outbound host](#upgrade-an-outbound-host).

## Fixed

- **Guest jobs.** Studio refused with 403 the job and chat events of a job in a guest workspace, because an outbound controller posted them to the owner workspace. With `workspace=` they go to the workspace of the job.

## Upgrade an outbound host

An account is outbound when it comes from `PairingResult.account()`, when an `OutboundChannel` uses it, or after `account.require_job_revision()`.

1. If your process builds its own `Account` for an outbound controller, call `account.require_job_revision()` on it. Without that call the SDK refuses nothing, and the posts go to the account workspace.
2. Store the slug of each job at `job.start`, and pass it on:

   ```python
   slug = account.job_workspace(request)  # in the job.start handler: store it
   await account.push_job_update(
       job_id,
       job={"status": "in_progress"},
       revision=account.next_job_revision(job_id),
       workspace=slug,
   )
   ```

3. Change each of these calls:

   | What your code calls | What to change |
   |---|---|
   | `Account.push_job_update`, `push_job_update_sync` | Pass `workspace=slug`. |
   | `Account.request_job_refresh`, `request_job_refresh_sync` | Pass `workspace=slug`. |
   | `Account.push_chat_delta`, `push_chat_delta_sync` | Pass `workspace=slug`. |
   | `Account.push_chat_message`, `push_chat_message_sync` | Pass `workspace=slug`. |
   | `Account.send_event`, `send_event_sync` with a job, case or chat event | Pass `workspace=slug`. |
   | `Case.start`, `Case.start_sync` | Pass `workspace=slug`. The later calls of that case use it. |
   | `Account.send_start_case`, `send_start_case_sync`, `send_update_case`, `send_update_case_sync` | Pass `workspace=slug`, or set `Case.workspace`. |
   | `Case(...)` that you build yourself, or that an older version stored | Set `workspace=slug` on it, before its next call. |
   | `ChatReply(...)` | Pass `workspace=slug`. |
   | `RuleCheckpointGate(...)` | Pass `workspace=slug`. |
   | An override of `Account.send_event` or `send_event_sync` | Add `*, workspace: str \| None = None` and pass it on. |

   `start_job_run`, the job end that the SDK reports and `RuleCheckpointGate.from_job_start` read the slug from the request: no change.

4. Update the stored slug from the later requests of the job: it can change in Studio. A job that runs during the upgrade has no stored slug: take it from its next request.
5. For a job of a guest workspace, pass `workspace_id=slug` to `report_consumption`. The SDK does not refuse that call when you omit it.
6. Install the changed code and `supervaizer>=2.2` together: 2.1.1 does not know `workspace=`.

Details and limits: [Upgrade an outbound host](2026_05_SUPERVAIZER.md#upgrade-an-outbound-host).
