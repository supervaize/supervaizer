# Supervaizer 2.1.0 release notes

**Nothing is refused in this release.** 3.0.0 will refuse an agent that declares `job.start` and does not say how its runs end. Studio will require a version with this capability later.

## What changed

- An agent can declare `capabilities.job_end_report`: `"sdk"` or `"agent"`.
- For `"sdk"`, the SDK pushes a final `job_state` that a `job.start` or `step.awaiting.submit` handler answers. A `job.start` handler returns `start_job_run(...)` for work in the background.
- The push carries the whole `job_state` (job fields, cases) and `removed_cases`, with `information.finished_at`. Studio may apply only part of the answer after it: put every result in `job_state` or `removed_cases`.
- An agent with `job.start` and no value starts and logs a warning.
- `supervaizer migrate` prints advice for such a registration.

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

## Before 3.0.0

Set the value. 3.0.0 will not start an agent that declares `job.start` without it. Pin `supervaizer<3` if you cannot set it yet.
