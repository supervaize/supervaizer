# Persistence

> **Created:** 2025-08-06
> **Updated:** 2027-01-01

Supervaizer keeps Jobs, Cases, and server info in TinyDB through `supervaizer.storage`. Storage is **in-memory by default**; file persistence is opt-in.

## Enabling

| Setting | Effect | Default |
| --- | --- | --- |
| `SUPERVAIZER_PERSISTENCE=true` or `supervaizer start --persist` | Write to `DATA_STORAGE_PATH/entities.json` instead of memory | off |
| `DATA_STORAGE_PATH` | Directory for the JSON file | `./data` |

Both variables are read when `supervaizer.storage` is imported, so set them before importing `supervaizer`. The CLI applies `--persist` before it loads the control script. Serverless platforms with ephemeral disks should leave persistence off.

## Storage Manager

`StorageManager` is a `@singleton`: the first instantiation wins, and `supervaizer.storage` creates the module-level `storage_manager` at import time. Passing `StorageManager(db_path=...)` later in a normal process therefore has **no effect**; configure through the environment variables above. Tests get a fresh instance by clearing the singleton (see the `tests/conftest.py` fixture).

The manager stores plain dicts by table name:

```python
from supervaizer.storage import storage_manager

storage_manager.save_object("Job", job.model_dump())
storage_manager.get_objects("Job")
storage_manager.get_object_by_id("Case", case_id)  # None when missing
storage_manager.get_cases_for_job(job_id)
storage_manager.update_object("Case", case_id, {"name": "New"})  # False when missing
storage_manager.delete_object("Job", job_id)  # False when missing
storage_manager.reset_storage()
storage_manager.close()
```

`save_object` raises `ValueError` when the object has no `id`. `update_object` replaces only the given fields and never adds a record. TinyDB writes the whole file on every save (`sort_keys=True, indent=2`); there is no caching middleware.

### Tables

| Table | Written by |
| --- | --- |
| `Job` | `Job.__init__`, `add_response`, `add_case_id`, `remove_case_id` |
| `Case` | `Case.__init__`, every case update, and every change of a scheduled step |
| `ServerInfo` | `Server` at launch when the admin interface is enabled |

`Case.job_id` and `Job.case_ids` link the two tables; `storage_manager.get_cases_for_job` follows the link.

## Typed Access

`EntityRepository[T]` wraps a table for one entity class with `get_by_id`, `save`, `get_all`, and `delete`. Use the factories `create_job_repository()` and `create_case_repository()`.

`PersistentEntityLifecycle` (`transition`, `handle_event`) applies status changes and saves the entity. `Job` and `Case` already use it internally, so application code does not need to persist entities by hand.

`Case.start(...)` is `async`; call `await Case.start(...)` or `Case.start_sync(...)`. Both send the start event to Studio through the account.

## Scheduled Steps

The state of a scheduled step is stored in this order:

1. `executing`, before the action runs. When this save fails, the action does not run and the step stays `pending`.
2. `completed` or `failed`, after the action. When this save fails, the file keeps `executing` and the SDK logs an error.

A cancellation (`Case.cancel_scheduled_steps()` or the workbench) and a new time are stored too. These saves write only the `updates` field of the case. So they do not undo a status that an admin page changed, and they do not add a deleted case again. A full save, for example `Case.update` inside the action, still writes the whole case.

`schedule_tracked: true` marks a scheduled step of a release that stores these changes. A step from 2.2.2 or earlier has no mark: its `pending` does not prove that it did not run. The mark is not sent to Studio. A step that gets its first `scheduled_at` after its creation (`step.scheduled_at = ...`) gets the mark too.

### Time zone

`scheduled_at` needs a time zone. The SDK does not guess one: a guess can run a step at the wrong hour. A waiting step with a time without a time zone, or with a value that is not a `datetime`, becomes `failed` in the next pass of the scheduler. Its `error` and the log give the reason. The other steps run. The workbench refuses such a new time with HTTP 400.

### Scheduled steps after a restart

| Step in the file | After the restart |
| --- | --- |
| `pending`, with the mark | Runs once at its time, or in the first pass when its time is in the past |
| `executing` | `failed`: the restart interrupted the action, and the SDK cannot know if it had an effect. It does not run again |
| `pending`, no mark, time in the past | `failed`: it possibly ran before. It does not run |
| `pending`, no mark, time in the future | Stays `pending`, gets the mark, and runs once at its time |
| `completed`, `failed`, `cancelled` | No change |

**A step that 2.2.2 or earlier cancelled, moved or ran with Execute now** can still be `pending` in the file, because those releases did not store the change. When its time is in the future, it runs at the time in the file. Correct its `scheduled_status` or `scheduled_at` in the file before the first start of 2.3.0. See [Upgrade from 2.2](release_notes_v2_3_0.md#upgrade-from-22).

The SDK stores these changes in the file during the load, and logs a warning for each step that it sets to `failed`. Studio gets the new status with the next update of the case.

A step that runs more than 120 seconds after its time gives a warning in the log with the delay. The SDK has no limit for the delay. If a late action has no value, compare the time in the action: the step is in `case.updates` of its case, with `scheduled_method`, `scheduled_status == "executing"` and `scheduled_at`.

### Downgrade

2.2.2 and earlier start with a file of this release. But their `create_case_repository()` raises `TypeError` (`unexpected keyword argument 'schedule_tracked'`) when it reads a case with a scheduled step; `get_all()` then fails for all cases. If your code uses that function, remove the `schedule_tracked` keys from the `Case` records before you start the older release. Cases without scheduled steps are not affected.

## Startup Reload

`Server.launch()` calls `load_running_entities_on_startup()`, which:

1. reads the jobs and cases whose status is `IN_PROGRESS`, `CANCELLING`, or `AWAITING`;
2. rebuilds each one with `Job.restore` or `Case.restore`, which validate all fields: `status`, `job_context`, the steps and the responses have their normal types;
3. applies the rules of [Scheduled steps after a restart](#scheduled-steps-after-a-restart).

The load does not create a new job or case, and it sends nothing to Studio. A restored case accepts the same calls as before: update, close, human input and its answer.

**A record that does not validate** is skipped, and the controller starts. The record does not change. The log names the id, the field and the type of the error (`§SSL01` for a job, `§SSL03` for a case), never a stored value, because a record can hold an API key.

**Account.** When the stored account and `supervisor_account` have the same `workspace_id` and `api_url`, the case uses the live `supervisor_account`. So a new API key works for the cases from before the restart. In all other conditions the case keeps its stored account. It is then a plain `Account`, also when the code used a subclass.

**`job.agent_parameters` is `None`** on a reloaded job, because the file does not hold the parameters. A scheduled action that runs after a restart must not need them.

**A second load in one process**, for example a second `Server`: a load does not refresh entities that are already in memory. They stay the same objects, with their account, and the restart rules do not change them or their records. A case that is only in the file is rebuilt and attaches to the job in memory.

`Jobs().get_job(job_id, include_persisted=True)` reads a single job from storage and rebuilds it with `Job(**data)`, which re-runs `__init__` (re-saving the job and resetting `created_at`). `Jobs().reset()` and `Cases().reset()` clear the registries.

## Security Notes

- Decrypted `agent_parameters` are never written to `entities.json`: `Job.to_dict` excludes them, so a job reloaded from storage has none. An action such as `job.start` passes its own decrypted `encrypted_agent_parameters` to that request only.
- Job records saved before this change can still hold `agent_parameters` in cleartext, because `upsert` merges into the stored record and does not remove the key. Remove `agent_parameters` from those `Job` records after you upgrade.
- The RSA private key and server id are never written to disk. Set `SUPERVAIZER_PRIVATE_KEY` and `SUPERVAIZER_SERVER_ID` to keep them stable across restarts.

## Limitations

- Locks are process-local; do not share one `entities.json` between processes.
- Every save rewrites the whole file, which degrades with large histories.
- No migrations: the JSON is a dump of the current models.
