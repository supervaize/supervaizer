# Supervaizer 2.3.0 release notes

Cases work again after a controller restart. The contract version stays 2, and no signature that you call breaks. The full list is in the [changelog](CHANGELOG.md).

## Who is affected

- **Controllers with file persistence** (`--persist` or `SUPERVAIZER_PERSISTENCE=true`): all the points below.
- **All controllers**: the time zone of a scheduled step, and the workspace slug.

## Upgrade from 2.2

Do the first point before you start 2.3.0. Keep a copy of `entities.json`: the first start changes it. The file can hold an API key, so protect the copy.

1. **Steps that 2.2 cancelled or ran early.** 2.2.2 and earlier did not store a cancellation, a new time, or a run with Execute now in the workbench. The file can still say `pending`. If the time of such a step is in the future, 2.3.0 runs it at the time in the file: a cancelled action then runs, and an action that ran early runs again.
   - Check: stop the controller. In `entities.json`, look at the `updates` of the running cases for `"scheduled_status": "pending"` with a `scheduled_at` in the future.
   - Change: write the true status (`cancelled` or `completed`) or the correct time in the file before you start 2.3.0.
2. **Steps marked `failed` after the first start.** A waiting step from 2.2 with a time in the past becomes `failed` and does not run, because the file does not show if it ran.
   - Check: look in the log for `supervaizer 2.2.2 or earlier stored this step`. Each line names the step and the case.
   - Change: if the action did not run and you still need it, add a new scheduled step to the case.
3. **Late actions.** A step that 2.3.0 stored runs after a restart, also when its time is in the past. There is no limit for the delay. More than 120 seconds gives a warning in the log.
   - Check: find each scheduled action that is wrong or has no value when it runs late.
   - Change: compare the time in the action:

   ```python
   from datetime import UTC, datetime, timedelta

   from supervaizer.case import Cases


   def send_reminder(request):
       case = Cases().get_case(request.case_id, job_id=request.job_id)
       step = next(s for s in case.updates if str(s.index) == request.step_id)
       if datetime.now(UTC) - step.scheduled_at > timedelta(hours=1):
           return {"status": "ok"}  # too late: do nothing
       ...
   ```

4. **`job.agent_parameters` is `None` after a restart.** The file does not hold the parameters.
   - Check: find each scheduled action that reads them.
   - Change: put the values that the action needs in `scheduled_params`. The file holds these in clear text, so read a secret from the environment of the controller.
5. **A time without a time zone.** A scheduled step with such a time becomes `failed` and does not run. The workbench refuses such a new time with HTTP 400.
   - Check: find `datetime.now()` and `datetime.utcnow()` in the code that sets `scheduled_at`.
   - Change: pass a time zone, for example `datetime.now(UTC) + timedelta(hours=1)`.
6. **The workspace slug, not its number.** Each call that takes a workspace raises `JobWorkspaceError` (a `ValueError`) for an integer or a text of only digits. Nothing is sent.
   - Check: find `request.workspace.id` in `workspace=` and in `report_consumption(workspace_id=...)`.
   - Change: pass `account.job_workspace(request)`.

## Go back to 2.2.2

2.2.2 starts with a file of 2.3.0, but the cases from before the restart do not work, as before. `create_case_repository()` of 2.2.2 raises `TypeError` for a case with a scheduled step: remove the `schedule_tracked` keys from the `Case` records first. See [Downgrade](2025_08_PERSISTENCE.md#downgrade).

Details: [Scheduled steps after a restart](2025_08_PERSISTENCE.md#scheduled-steps-after-a-restart).
