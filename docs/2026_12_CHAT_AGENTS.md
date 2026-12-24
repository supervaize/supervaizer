# Chat agents

A chat agent talks with people in Studio. Studio shows it as a chat, not as a job form. One thread is one job. A person writes a message. The agent answers with a streamed reply.

The contract version stays 2. The change only adds. An agent that does not declare `chat` behaves as before.

## Declare a chat agent

```python
from supervaizer import ChatCapability, build_agent_registration

registration = build_agent_registration(
    agent_slug="helper",
    display_name="Helper",
    a2ui_catalog_version="v0.8",
    actions=["job.start", "job.message", "job.message.stop", "job.stop"],
    chat=ChatCapability(max_message_chars=4000),
    job_end_report="agent",
)
```

- `chat` needs the declared actions `job.start` and `job.message`. Without them, the registration is refused and the error names the missing actions.
- `job.message.stop` is optional. Studio shows a stop button only when the agent declares it.
- Use `job_end_report="agent"`. A thread lives longer than one turn. Do not use `start_job_run`: it pushes `completed` when the work returns, and Studio then refuses later messages. With `"sdk"`, the SDK logs a warning for each `job.start` that answers with no final state and no `start_job_run`.
- `ChatCapability.max_message_chars` is the longest message that the agent takes (1 to 64,000, default 16,000). Studio refuses a longer text before it sends it.
- `ChatCapability.streams` (default `true`) says that the agent sends `supervaizer.chat.delta` events.
- A registration without `chat` has no `chat` key. Its digest does not change.

## The contract in one table

| Item | Rule |
| --- | --- |
| Start a thread | `job.start`, `input.message = {"id", "text"}`. No start form, no `surface.load`. |
| Later message | `job.message`: top-level `job_id`, `input.message = {"id", "text"}`, `idempotency_key = "msg:<message id>"`. The agent answers `ok` at once. The turn goes on after the answer. |
| Stop a turn | `job.message.stop` (optional): top-level `job_id`, `input.message_id` = the id of the message whose turn stops. The agent answers `ok` at once and ends the turn with a `supervaizer.chat.message` of status `stopped`. A stop with no running turn answers `ok` and does nothing. |
| End a thread | `job.stop` of Studio, as for any job. A thread has no idle close. |
| Busy | A `job.message` while a turn is open gets `{"status": "error", "errors": [{"code": "chat.busy", "message": "..."}]}`. Build it with `chat_busy_result()`. |
| `actor` | `{"user_id": "<Studio user id>"}` only. No name, no email. |
| Workspace token scope | The action id: `job.message`, `job.message.stop`. |
| Text of a message | 1 to 64,000 characters, and at most `max_message_chars`. |

Message and delta ids are free text of Studio and of the agent (1 or more characters).

### When is a turn open?

A turn is open from the `ok` answer to a `job.start` or `job.message` until the agent sends a `supervaizer.chat.message` whose `awaiting_reply` is false; a message with `awaiting_reply` true keeps the turn open, and the next `job.message` of the person answers that question and is not busy.

### Events

Both events go to `ctrl-events` with `Account.send_event`, for an HTTP controller and for an outbound controller. Both carry the Studio job id in `source.job` and `object_type: "job"`. They hold no `revision`. All other fields are in `details`. They go to the workspace of the job: pass `workspace=account.job_workspace(request)`. An outbound controller must pass it (see [Workspace of a job](2026_05_SUPERVAIZER.md#workspace-of-a-job)).

| Event | `details` | Limits |
| --- | --- | --- |
| `supervaizer.chat.delta` | `reply_to` (the id of the message of the person), `message_id` (the id of the message of the agent), `seq`, `text` (the new part only) | `seq` 1, 2, 3 ... for one `message_id`. `text` 1 to 2,000 characters. At most one delta every 250 ms for each thread. |
| `supervaizer.chat.message` | `reply_to`, `message_id`, `text` (the full text), `status` (`done`, `stopped`, `error`), `awaiting_reply` (optional, left out when false), `usage` (optional, left out when not set; see [Usage of a turn](#usage-of-a-turn)) | `text` 0 to 64,000 characters. It may be empty when a turn stops or fails. |

- Studio stores only `supervaizer.chat.message`. It relays a delta and does not store it.
- Studio drops a delta whose `seq` is not the next one. The final message repairs the text.
- One `reply_to` can have several `message_id`: a clarify question (`awaiting_reply: true`, status `done`) and then the last message of the turn. The identity of a message of the agent is `message_id`.
- Studio answers `409` with `code: "job_final"` to a chat event of a job that has ended. The SDK raises `JobFinalError`, as for a job push: stop the run. This answer is not proven against Studio yet.

Send them with `ChatReply`, or with `Account.push_chat_delta` and `Account.push_chat_message` (and their `_sync` forms).

### Usage of a turn

The agent gives the usage of a turn (what the turn cost) on the `supervaizer.chat.message` that ends the turn. Studio shows the cost of each turn. The field only adds: the contract version stays 2, and a message without `usage` is valid and has the same wire form as before (no `usage` key).

| Field | Rule |
| --- | --- |
| `usage.case_id` | Required. The id of the case of the turn: the same id that the agent pushes in `supervaizer.job.updated`. 1 to 128 characters. |
| `usage.models` | Required list, one entry for each model that the turn used, subagents included. It may be empty. At most 32 entries. |
| `models[].provider`, `models[].model` | Required text, the ids that the host gives. 1 to 200 characters each. |
| `models[].input_tokens`, `models[].output_tokens` | Required integers, 0 or more. `input_tokens` does not include the cache tokens. |
| `models[].cache_read_tokens`, `models[].cache_write_tokens` | Optional integers, 0 or more. Left out when not set. |
| `models[].amount`, `models[].currency` | Optional, and only together: the money that the host gives, and its ISO 4217 code (three capital letters, such as `USD`). |

- **When:** only on a message whose `awaiting_reply` is false, which is the message that ends the turn. It goes on every status: `done`, `stopped` and `error`, so a stopped or failed turn is counted. The SDK refuses a `usage` on a message with `awaiting_reply` true before it sends (Studio answers `400` to it). One turn gives one `usage`: no value is counted twice.
- **`amount` is the text of a decimal**, for example `"0.012300"`. It is 0 or more, with at most 18 digits and 6 decimal places, as the billing amounts of the SDK (`agent_cost_usd`). The SDK writes it in plain digits, with no exponent. A JSON number is not used, so a binary float cannot change the value. Pass a `Decimal`, or a string, or an integer.
- **Tokens** are integers from 0 to 9,007,199,254,740,991 (the largest integer that JSON carries exactly).
- **Not computed here.** The SDK does not count tokens and does not price them. The host gives the numbers. With tokens and no `amount`, the reader of the event may price them with its own table.
- A repeat of a stored `message_id` changes nothing, its `usage` included. Send the usage once for a turn.

```python
from decimal import Decimal

from supervaizer import ChatModelUsage, ChatUsage

usage = ChatUsage(
    case_id=case_id,
    models=[
        ChatModelUsage(
            provider="acme",
            model="acme-large",
            input_tokens=1200,
            output_tokens=340,
            cache_read_tokens=800,
            amount=Decimal("0.012300"),
            currency="USD",
        )
    ],
)
await reply.finish(full_text, usage=usage)
```

`ChatReply.finish` and `Account.push_chat_message` (and `push_chat_message_sync`) take `usage=`. A turn that stops or fails sends it the same way: `finish(text, status="stopped", usage=usage)`.

## Answer a message

```python
from supervaizer import ChatReply, read_chat_message

message = read_chat_message(request, registration.capabilities.chat)
# The job workspace. None only when an HTTP request names no workspace.
workspace = account.job_workspace(request)
reply = ChatReply(account, request.job_id, message.id, workspace=workspace)
async for piece in model.stream(message.text):
    await reply.delta(piece)
await reply.finish(full_text)
```

`ChatReply`:

- `delta(text)` collects text. It sends at most one event every 250 ms with at most 2,000 characters, and the rest waits. It returns `True` when it sent an event.
- `finish(text, status=, awaiting_reply=, usage=)` sends the final message with the full text. Text that was never sent as a delta is not lost.
- The reply has its own `seq` and a `message_id` (a UUID, or the one that you pass).
- **Await each call.** Two sends at the same time can arrive in the wrong order, and Studio drops the later delta.
- **A failed delta does not end the turn.** The reply stops streaming, logs one line with no text, and counts it in `failed_delta_count`. `finish` repairs the text.
- **A failed `finish` raises.** The SDK does not send it again. Send it again yourself with the same `message_id`. A final message of a job that has ended raises `JobFinalError`, and so does a delta.
- **Send the last `supervaizer.chat.message` of a turn before you answer `job.stop`.** After a stop, an outbound controller gets `job_final` for every event of the job.
- The SDK never logs the text of a message or of a reply. Keep it out of your own logs.

Encrypted job parameters arrive only on `job.start`. A later `job.message` carries none: keep what you need for the thread.

## Repeat safety

Studio sends the same message again after a timeout or a reconnect. The key is `msg:<message id>`.

- **Outbound controller:** the channel keeps the answer of a `job.message` with status `ok` for 24 hours, by the key, the workspace id and the agent slug. A repeat gets the stored `ok` and the handler does not run again, also while the first call still runs. An answer with status `error` (`chat.busy` included) is not kept, so Studio can send the message again. The key of a `job.start` is unchanged. See [Outbound controller channel](2026_12_OUTBOUND_CHANNEL.md#dedupe).
- **HTTP controller:** the SDK keeps nothing. The handler deduplicates by `idempotency_key`: a repeat of an accepted message returns the first answer and starts no second turn. This holds also while that turn runs: the repeat gets `ok`, not `chat.busy`.

The default `MemoryDedupeStore` holds at most 100,000 entries (`max_entries`). It drops expired entries on each write. At the bound it drops the oldest writes and logs one warning for the store. A repeat of a dropped key runs again. A durable `DedupeStore` has no such bound.

## Example

`supervaizer/examples/chat_agent_example.py` is a complete chat agent: start, message, `chat.busy`, repeat safety, stop of a turn and stop of a thread. `tests/test_chat_example.py` runs it.

## Not in the SDK

- The SDK holds no Studio or agent logic. It does not redact text: the agent removes secrets before it sends them.
- A direct call to the agent API passes by every Studio check. Studio rules are Studio's.
