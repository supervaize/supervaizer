# Supervaizer


> **Created:** 2026-05-16
> **Updated:** 2026-10-11

Supervaizer is the new operation contract between an agent controller and Supervaize Studio.

The goal is simple: Studio should be able to operate many different agents through one generic UI, while each agent keeps ownership of its own business vocabulary and business logic.

## Layering

Supervaizer is layered, not monolithic:

| Layer | Owned by | Role |
| --- | --- | --- |
| A2A | protocol/runtime | discovery, Agent Card, JSON-RPC controller endpoint, SSE events |
| A2UI | protocol/surface payload | UI document shape for forms, dashboards, tables, details, and custom surfaces |
| Supervaizer | Supervaizer SDK + agent | Jobs, Cases, Steps, Resources, Datasets, Artifacts, Surfaces, Actions, and sync semantics |
| Studio | Supervaize Studio | authentication, permissions, rendering, persistence, polling, offline policy, and operator workflow |
| Agent | agent author | business objects, action handlers, validation, resource mutations, artifact content, and state snapshots |

The key rule is: **the universal protocol owns the shape; the agent owns the vocabulary.**

For example, Supervaizer defines that a Case has a `lane`, but the agent decides which lanes exist. Studio knows how to render `setup`, `work`, and `deliverable`, but custom lanes can also be declared and rendered generically.

## Versioning

Supervaizer protocol versions are independent from the Python package version.

| Constant | Meaning |
| --- | --- |
| `SUPERVAIZER_CONTRACT_VERSION` | The semantic contract version for Supervaizer. |
| `SUPERVAIZER_A2A_VERSION` | The A2A protocol version the controller advertises. |
| `SUPERVAIZER_A2UI_VERSION` | The A2UI document version the controller emits. |

Every registration also declares `a2ui_catalog_version`, which is the agent-owned version for its own surface documents. Studio can use this to detect when an agent changed its UI catalog even if the shared A2UI version did not change.

Because A2UI is pre-1.0, agents should pin the supported A2UI version in registration. Studio should reject incompatible versions explicitly instead of guessing.

## Registration

An agent declares v2 support through `registration` on the `Agent`.

The recommended path is `build_agent_registration()`:

```python
from supervaizer import Agent
from supervaizer.contracts import (
    ResourceDefinition,
    build_agent_registration,
)

registration = build_agent_registration(
    agent_slug="research-agent",
    display_name="Research Agent",
    a2ui_catalog_version="research-agent.2026-05-16",
    surfaces=[
        "job.start",
        "case.step.awaiting",
        "case.step.detail",
        "mission.analytics",
    ],
    actions=[
        "job.start",
        "job.stop",
        "step.awaiting.submit",
    ],
    case_lanes=[
        {"id": "setup", "label": "Setup"},
        {"id": "work", "label": "Work", "default": True},
        {"id": "deliverable", "label": "Deliverables"},
    ],
    artifact_types=[
        {"type": "transcript", "label": "Transcript"},
        {"type": "synthesis", "label": "Synthesis"},
    ],
    job_policy={"sync": {"action": "job.sync"}},
    resources=[
        ResourceDefinition(
            id="contacts",
            label="Contacts",
            auto_surface=True,
            operations=["list", "create", "update", "import"],
        )
    ],
)

agent = Agent(
    name="Research Agent",
    version="1.0.0",
    registration=registration,
)
```

Only three arguments are required. `agent_slug` must equal `Agent.slug` (the slugified `name`); a mismatch fails at `Agent` creation. `display_name` is the name Studio shows. `a2ui_catalog_version` is your own version for your surface documents.

The other identity arguments have defaults: `agent_id` is the slug, `controller_url` is `/a2a`, and `agent_card_url` is the unversioned card route `/.well-known/agents/<slug>_agent.json`. `a2ui_version` and `a2a_version` default to the versions this SDK release pins. Pass any of them only to override.

The v2 registration is exposed in the A2A Agent Card under `supervaizer`.

This does not replace the existing Studio server registration process. Server identity, public key exchange, and encrypted payload handling still belong to the normal Studio registration path. The v2 extension tells Studio how to operate the already-registered controller.

### Agent presentation

Pass `presentation=` to describe the terms and views Studio offers for the agent. The block is optional, so registrations without it keep the standard Studio vocabulary and display controls.

```python
presentation = {
    "labels": {
        "mission": {"singular": "Project", "plural": "Projects"},
        "job": {"singular": "Campaign", "plural": "Campaigns"},
        "case": {"singular": "Contact", "plural": "Contacts"},
        "step": {"singular": "Step", "plural": "Steps"},
    },
    "collection": {
        "views": ["list", "board"],
        "default_view": "list",
        "layouts": ["horizontal", "vertical"],
        "default_layout": "vertical",
    },
    "case": {
        "layouts": ["horizontal", "vertical"],
        "default_layout": "vertical",
    },
    "basic": {
        "job_surface": "job.basic",
        "case_collection_surface": "case.collection.basic",
        "case_surface": "case.basic",
    },
}
```

`views` accepts `board`, `list`, and `calendar`. `layouts` accepts `horizontal`, `vertical`, `deliverables`, and `dialog`. A default must be listed in its matching available values. Basic surface ids must be declared in `surfaces=`. Studio still checks a user's permissions and applicable guardrails before it runs any action from an A2UI surface.

`presentation.case` controls the step layout on a Full Studio case page. Its `layouts` accepts `horizontal` and `vertical`. An omitted or empty list permits both layouts. Its optional `default_layout` must appear in `layouts`. A user's choice applies while they keep the case open and the layout remains allowed.

Declare `{"layouts": ["vertical"]}` to enforce the vertical layout. Studio hides the layout selector. Users can still sort the steps.

#### Contact links and row actions

A Basic collection surface can return an A2UI `Table`. Each row identifies a case using its **agent case ID**, the same ID sent in the case snapshot. Use a `case_link` column for navigation. Put each optional row action in an `action` column. Omit the action cell when the action is unavailable for that row.

```json
{
  "type": "Table",
  "columns": [
    {"id": "contact", "type": "case_link", "label": "Contact"},
    {"id": "inspect", "type": "action", "label": "Interview"}
  ],
  "rows": [
    {
      "case_id": "enrollment-42",
      "contact": {"label": "Sam Reed"},
      "inspect": {
        "label": "Check interview",
        "action": "interview.inspect",
        "input": {},
        "target": {"case_id": "enrollment-42"}
      }
    }
  ]
}
```

Register each generic row action with job scope and its mutation flag. List its ID in `presentation.basic.row_actions`. For this example, use `["interview.inspect"]`. Studio reserves these IDs for actions offered on a specific visible row. Use a distinct ID for a separate campaign-wide operation. Studio resolves agent case IDs to visible Studio cases. Studio checks the workspace grant and the caller's permissions. For changes, Studio also enforces job admission and supplies applicable guardrails. A contact name opens the Studio case independently of other row actions.

Surface and artifact handlers must honor the `input.case_scope` supplied by Studio. When `limited` is true, use only `visible_case_ids`. Apply this restriction to counts, file names, and file contents. Bind each artifact to its stored job and case before returning its contents.

### Introduction

An agent may pass `introduction=` to `Agent` (a `AgentIntroduction` or a dict). Studio renders the roster entry and the chat opening from this block alone. Without it the agent shows with `name` and `description` only, as before.

| Field | Type | Rule |
| --- | --- | --- |
| `tagline` | `str` | required, at most 120 characters, plain text |
| `summary` | `str` | required, at most 300 characters, what the agent does |
| `example_goals` | `list[str]` | 1 to 5 items of at most 120 characters each; Studio offers them as suggested first messages |
| `avatar_url` | `str \| None` | https URL, optional |

```python
agent = Agent(
    name="Research Agent",
    version="1.0.0",
    registration=registration,
    introduction={
        "tagline": "Turns a question into a sourced brief",
        "summary": "Collects sources, drafts a synthesis and asks for review.",
        "example_goals": ["Brief me on a market", "Review these three reports"],
    },
)
```

The block travels as the `introduction` key of the agent registration payload (`AgentRegistrationContract.introduction`) and is omitted when unset.

### Full description

An agent may pass `full_description=` to `Agent` (a `AgentFullDescription` or a dict) to ship a long-form description of itself: what it does, how it works, its limits, examples. Studio shows it on the agent detail page. `description` stays the one-line summary and `introduction` stays the short roster block; neither is required for `full_description`.

| Field | Type | Rule |
| --- | --- | --- |
| `format` | `"markdown"` or `"html"` | defaults to `markdown` |
| `content` | `str` | required, 1 to 100,000 characters, not whitespace only |

The SDK only types and bounds the content. Studio sanitizes HTML, including the HTML it renders from markdown, before display: scripts, event handlers and unsafe URLs are stripped. Write content that reads well without them.

```python
agent = Agent(
    name="Research Agent",
    version="1.0.0",
    registration=registration,
    full_description={
        "format": "markdown",
        "content": (
            "# Research Agent\n\n"
            "Collects sources, drafts a synthesis and asks for review.\n\n"
            "## Limits\n\n- Public web sources only\n- One brief per job\n"
        ),
    },
)
```

The block travels as the `full_description` key of the agent registration payload (`AgentRegistrationContract.full_description`) and is omitted when unset.

### Billing catalog

An agent that bills its work may pass `billing_catalog=` to `Agent` (a list of `BillingCatalogItem` or dicts). Each item names one SKU the agent may report consumption for. The catalog has no prices: the owner workspace prices each SKU in Studio.

The list travels as the `billing_catalog` key of the agent registration payload (`AgentRegistrationContract.billing_catalog`) and is omitted when unset. The agent then reports `BillableConsumption` records with `Account.report_consumption`. See [Billable consumption](2026_10_BILLABLE_CONSUMPTION.md) for the records, the receipts and the idempotency rules.

### Scheduled start

Set `scheduled_start=True` on `build_agent_registration()` to advertise `capabilities.scheduled_start: true`. The default `False` omits the key, including from existing registrations. This capability is available only to v2 agents. The registration must declare `job.start` in its actions, including actions derived from `job_policy.setup`.

Studio owns the schedule and calls the existing `job.start` action when a firing is due. It sends the same action input as a manual start, with one exception: for an agent that declares a setup plan, it does not add the job name as `input.name` (see [Preview input and start input](#preview-input-and-start-input)). Each occurrence has a stable `idempotency_key`. An agent that advertises scheduled start must return the original job when Studio retries the same key. The agent does not declare a `job.schedule` action or run a clock.

Each registration publishes the current value. If an agent later omits the key or sends `false`, Studio pauses its schedules. A mission manager must resume them after the agent advertises `true` again. See [Scheduled start](2026_10_SCHEDULED_START.md) for the complete contract.

## Rule checkpoints

Rule checkpoints are an explicit opt-in for a controller that cooperatively gates an external effect. Agents that do not declare the capability do not advertise checkpoint support or the resume action.

```python
from supervaizer import RuleCheckpointGate
from supervaizer.contracts import ActionRequest, build_agent_registration

registration = build_agent_registration(
    agent_id="research-agent",
    agent_slug="research-agent",
    display_name="Research Agent",
    agent_card_url="/.well-known/agents/research-agent_agent.json",
    controller_url="/a2a",
    a2ui_catalog_version="research-agent.2026-09-29",
    rule_checkpoints={
        "phases": ["before", "after"],
        "secret_refs": ["case.metadata.customer_reference"],
    },
)


async def perform_step(account, case, start_input):
    # `start_input` is the full ActionRequest received by the controller.
    # Studio supplies the opaque rule_snapshot when this job is governed.
    job_start = ActionRequest.model_validate(start_input)
    gate = RuleCheckpointGate.from_job_start(
        account,
        job_start,
        secret_refs=("case.metadata.customer_reference",),
    )

    await case.run_guarded_step(
        gate=gate,
        occurrence_id="stable-occurrence-id",
        step_id="opaque-proposed-step-id",
        before_context={"operation": "opaque-operation"},
        effect=perform_external_effect,
        after_context=lambda result: {
            "operation": "opaque-operation",
            "outcome": result,
        },
        advance=advance_case,
    )
```

`Case.run_guarded_step()` first reports the Case to Studio, then requests a `before` decision, performs the effect only after `allow`, requests an `after` decision, and advances only after that decision is also `allow`. A `pause` waits for the controller's `rule.checkpoint.resume` action; it does not poll. A persisted `before` allow safely continues the effect after restart. The helper records an effect as started before calling it, so recovery never replays an uncertain external effect. When an after response was lost, use `recover_guarded_step()` with the original gate, result, and after-context callback. It verifies that callback produces the same context, retries only the original after checkpoint, then advances once on `allow`.

`rule_snapshot` and its checkpoint token are opaque controller input. Do not construct, alter, log, or place either in agent business context. The gate posts checkpoints only to `{account.api_url}/api/v1/rule-checkpoints/`; it ignores the snapshot's `checkpoint_url`, so a forged snapshot cannot send controller credentials to another host. A `rule.checkpoint.resume` decision is `allow` or `stop`; the controller rejects `pause`, and the checkpoint keeps waiting. A gate belongs to one agent, job, and case, and the controller rejects a resume for another one. A `ActionRequest` names its agent; for a v1 `JobStartRequest`, pass `agent_slug` to `RuleCheckpointGate.from_job_start()`. `secret_refs` declares paths whose values Studio must exclude from checkpoint context; declare every business secret path an agent author supplies. Platform credentials are excluded by the platform and must never be propagated as declared business secrets.

## Workspace Authorization

Workspace slugs and tenant slugs are not authorization primitives. They are display and routing hints only.

When Studio operates an agent shared into another workspace, Studio must prove that the recipient workspace admin accepted the agent. The v2 model is a Studio-owned Workspace Agent Grant plus a short-lived Studio-signed workspace authorization token on each Studio-to-agent request.

Agents may be stateless. They do not need to persist grants locally. The agent verifies the token on every request and uses the verified grant context for resource access, dataset queries, `job.start`, `job.sync`, artifacts, and HITL actions.

If an agent requires an agent-side record before accepting a workspace, it can
declare `workspace_binding` in its v2 registration. Exactly two action ids,
`workspace_binding.options` and `workspace_binding.create`, plus the
`workspace_binding.create` surface, are bootstrap capabilities: they still
require Studio-to-agent transport authentication, but they run before a
workspace authorization token exists. Custom ids configured in
`workspace_binding.existing.action` or `create.action` are not exempt. Every
other action and surface fails closed without a valid workspace authorization
token, whatever `scope` it declares; the dispatcher does not consult
`ActionDefinition.scope` for authorization.

See [2026_05_WORKSPACE_AGENT_GRANTS.md](2026_05_WORKSPACE_AGENT_GRANTS.md) for the implementation plan.

## Studio parameters at job start

To accept workspace-specific Agent Parameters from Studio, declare them in `Agent.parameters_setup` and set `encrypted_job_parameters=True` on `build_agent_registration()`. The registration must declare `job.start`. Re-register the controller after enabling the capability.

Read the values in the `job.start` handler from `request.agent_parameters`. Each value is a `SecretStr`. Pass the value directly to the library or worker that needs it.

```python
key = request.agent_parameters.get("OPENROUTER_API_KEY")
if key is None:
    return ActionResult(
        status="error",
        errors=[
            {
                "code": "openrouter_key_missing",
                "message": "Set the OpenRouter API key in Studio",
            }
        ],
    )
start_worker(api_key=key.get_secret_value())
```

The values are scoped to the invocation and excluded from the request's standard logging representation and serialization. `is_environment=True` does not add values to the process environment for v2 actions. Keep credentials out of worker logs, job state, and action results.

Studio sends only the configured values as `encrypted_agent_parameters` on the authenticated `job.start` action request. The controller verifies workspace authorization before decrypting, and the ciphertext is bound to the workspace, agent slug, and job id. A rejected envelope returns `-32602` with `error.data.code` set to `invalid_encrypted_agent_parameters`. The local-mode authorization bypass cannot receive this envelope.

Set `SUPERVAIZER_PRIVATE_KEY` from a persistent secret in deployed environments so every controller replica uses the registered RSA key across restarts. After a key change, re-register before starting jobs to publish the new public key.

## Runtime Handlers

Agents register action and surface handlers on the `Server`.

```python
from supervaizer import Server
from supervaizer.contracts import ActionRequest, ActionResult, SurfaceRequest

server = Server(agents=[agent])


@server.surface("job.start", agent_slug="research-agent")
def load_job_start(request: SurfaceRequest) -> dict:
    return {
        "surface": request.surface,
        "document": {
            "type": "Form",
            "fields": [
                {"id": "topic_id", "label": "Topic", "type": "string"},
            ],
            "submit": {"label": "Start research", "action": "job.start"},
        },
    }


@server.action("job.start", agent_slug="research-agent")
def start_job(request: ActionRequest) -> ActionResult:
    topic_id = request.input["topic_id"]
    return ActionResult(
        status="ok",
        effects=[{"type": "job.started", "data": {"topic_id": topic_id}}],
    )
```

`Server` keeps its handlers in a `Controller` (`server.controller`). `@server.action`, `@server.surface`, `register_action` and `register_surface` delegate to it. A program that has no FastAPI app, such as a controller that dials out to Studio, builds a `Controller` itself and registers the same handlers; see [Embeddable core](2026_12_EMBEDDABLE_CORE.md#controller-without-fastapi).

```python
from supervaizer import Controller
from supervaizer.protocol.a2a.controller import dispatch_json_rpc

controller = Controller(agents=[agent], account=account, server_id=server_id)


@controller.action("job.start", agent_slug=agent.slug)
async def start(request: ActionRequest) -> ActionResult: ...


response = await dispatch_json_rpc(
    controller, body, workspace_authorization_token=token
)
```

Surface handlers return A2UI documents. Action handlers perform business logic and return typed effects, optionally with a full `job_state` snapshot for sync convergence.

A handler can return the typed model or a plain dict; the SDK validates both. A surface result needs `surface` and `document`; `a2ui_version` and `a2ui_catalog_version` are optional. An action result needs `status` (`ok` or `error`).

`agent_slug` on the decorator is optional only when the server holds one agent. Local mode adds the built-in Hello World agent, so pass `agent_slug` if you use `supervaizer start --local`.

## Core Model

### Job

A Job is committed work Studio tracks for an agent.

Studio may load `job.start` before a Job exists. In that case the request can include `draft_session_id`. Agents should treat this as transient UI context. Persistent business state should be created on `job.start`, not on surface load.

Status convergence happens through `job.sync`. `job.sync` does not need to be strictly idempotent in the sense of byte-for-byte identical responses. It should be **convergent**: repeated calls for the same external state should lead Studio to the same Job/Case/Step projection.

The job snapshot (`job_state.job`) is an open model. Studio reads two optional keys from it:

- `information.cost.total_cost`: the cost of the job. Studio adds step costs up into each case cost, but it takes the job cost from this value.
- `display`: agent vocabulary for job lists and the job title row. The keys are `entity_label`, `state_label` and `primary_action_label`, each a string of at most 120 characters. Studio replaces them on every `job_state` it receives and falls back to its own vocabulary when the job status has moved on since.

### Case

A Case is a unit of work inside a Job. Cases declare a `lane`, which is a rendering hint.

The default lane is `work`. Agents can declare standard or custom lanes:

- `setup`: preparation and pre-flight review
- `work`: primary execution
- `deliverable`: final outputs and reviews
- custom lanes such as `extract`, `transform`, `load`, `verify`

Studio renders unknown lanes generically.

A case snapshot can carry optional `started_at` and `finished_at` datetimes. An unset value is not sent.

### Step

A Step is an observable activity inside a Case.

In the current SDK model:

- `activity` is `operation` or `delegation`
- `status` carries lifecycle state: `in_progress`, `awaiting`, `completed`, `failed` or `cancelled` (a free-form string; these values are the convention). Use `in_progress` for a running step, not `active`: Studio changes `active` to `in_progress` for a job and a case only, and keeps a step status as sent
- `cost` (optional) is the cost of the step; `is_final` (optional) marks the step that carries the final output of the case. When `is_final` is not set, Studio treats a `completed` step with `outputs` as final
- `awaiting` carries HITL state when Studio must collect operator input: a required `reason`, the `surface` and `action` to use, `fields`, and `reopenable` (default `False`) declaring whether an answered step may be reopened and resubmitted
- `outputs` carries produced artifacts

HITL is therefore not a Step kind. It is represented by `status="awaiting"` plus an `awaiting` object with a surface, action, and fields.

The awaiting `surface` can return any valid A2UI document through `SurfaceResult.document`. For mounted review workflows, agents can return a generic `DocumentReview` document that contains document content, submit metadata, and typed fields. Supervaizer does not interpret document-review semantics; Studio renders the A2UI document and invokes the declared action, usually `step.awaiting.submit`.

Example:

```python
SurfaceResult(
    surface="case.step.awaiting",
    a2ui_version="v0.8",
    document={
        "type": "DocumentReview",
        "document": {
            "title": "Review",
            "field": "review_text",
            "language": "markdown",
            "value": "# Draft\n\nReview this content.",
            "validation": [
                {"id": "readiness", "label": "Ready for approval", "status": "review"}
            ],
        },
        "submit": {"action": "step.awaiting.submit", "label": "Approve"},
        "fields": [
            {
                "id": "review_text",
                "label": "Review text",
                "type": "text",
                "multiline": True,
                "required": True,
            },
            {
                "id": "approve_review",
                "label": "Approve review",
                "type": "boolean",
                "required": True,
            },
        ],
    },
)
```

#### File fields

An awaiting step can ask the operator for a file. The agent declares a field with `type: "file"` in the `fields` list. The `id` and `label` are chosen by the agent; the other keys are protocol keys:

```json
{"id": "report_file", "label": "Insights report (.md)", "type": "file",
 "accept": ".md,text/markdown", "max_bytes": 1048576, "storage": "studio",
 "required": true}
```

- `accept` lists the allowed extensions and media types.
- `max_bytes` is the largest file size Studio accepts for this field.
- `storage` selects where the bytes live and what the agent receives (see the table).

| `storage` | Value in the HITL answer | Who keeps the bytes |
| --- | --- | --- |
| `studio` | `{"storage": "studio", "file_id", "filename", "media_type", "size", "sha256"}` | Studio, in private storage. The agent receives a reference only. |
| `inline` | `{"storage": "inline", "filename", "media_type", "size", "encoding", "content"}` inside the action JSON | The agent. The content travels in the action request. |

With `storage: "inline"`, the whole action JSON, content included, must stay under Studio's request body limit. Choose `studio` for files that can approach that limit.

File fields are supported in `case.step.awaiting` steps and in the `Form` components of a `job.configurator` document. The contract models already accept these keys as extra keys, so agents need no SDK change.

### Artifact

Artifacts are agent-owned outputs. The protocol only defines the reference shape:

- `id`
- `type`
- optional `title`, external id, and media type

#### Studio-stored artifacts

An agent can emit an artifact whose bytes Studio already holds, for example a file the operator uploaded through a `storage: "studio"` file field. The ref carries the normal keys plus two more: `"storage": "studio"` and `"file_id"` (the Studio file id):

```json
{"id": "report:<report_id>", "type": "report", "title": "Quarterly report",
 "media_type": "text/markdown", "storage": "studio", "file_id": "<studio file id>"}
```

Studio serves such an artifact from its own storage. It does not call the agent's `artifact.get` action for it. Access control is unchanged: the caller still needs the `artifact.get` grant to read the artifact.

Artifact types such as `transcript`, `synthesis`, `report`, `metric`, or `decision` belong to the agent registration. Studio can render known artifact types richly and fall back to generic previews for unknown types.

## Resources

Resources are agent-owned business objects Studio can manage generically.

Examples:

- projects
- contacts
- prompts
- scenarios
- project_contacts

A resource declaration can include:

- operations such as `list`, `get`, `create`, `update`, `delete`, `import`
- `scope` (`workspace`, `mission`, or `job`) and `requires_context` (default `["workspace.id"]`)
- display metadata for title, columns, and search fields
- simple form fields
- typed resource-backed option sources
- mounted custom views for cases where generic CRUD is not enough

Dynamic behavior should not be implemented as opaque Python callbacks. It should reduce to:

- A2UI-local declarative behavior inside the surface document, or
- typed action calls such as `resource.contacts.list`, `resource.contacts.create`, or an agent-specific validation action.

This avoids repeating the v1 dynamic-choice callback model.

### Mission context on DataResource calls

Studio sends the DataResource context in headers: `X-Supervaize-Workspace-Id`, `X-Supervaize-Workspace-Slug`, `X-Supervaize-Mission-Id`, `X-Supervaize-Agent-Slug`, and `X-Supervaize-Request-Id`. Since 1.8.0, a call in a mission scope can also send `X-Supervaize-Mission-Metadata`: the Studio `Mission.metadata` JSON object, UTF-8, base64url-encoded (padding optional), at most 4096 bytes encoded. Use `build_data_resource_context_headers(..., mission_metadata=...)` to write it.

The SDK sets `DataResourceContext.mission` (a `MissionContext` with `id` from `X-Supervaize-Mission-Id` and the decoded `metadata`). Without the metadata header, `context.mission` is `None`. The route returns HTTP 400 and does not call the callback when the metadata header is present without `X-Supervaize-Mission-Id`, does not decode to a JSON object, or is too large.

The header is not signed. Use mission metadata to scope results, not as an access boundary.

## Datasets

Datasets are read-oriented tables or metric streams that Studio can query through typed actions.

A dataset declares:

- `id`
- `label`
- display columns
- `scope` (`workspace`, `mission`, or `job`; default `workspace`)
- `auto_surface=True` to get a Studio-generated `mission.agent.dataset.<id>` surface

The SDK derives a `dataset.<id>.query` action (`mutating=False`) for every dataset, auto-surfaced or not. Studio can render the result in generic tables and dashboards, including `mission.analytics` surfaces.

## Dashboards

Dashboards are declarative registration metadata for Studio-rendered views. They do not create AnalyticsResource routes and they do not imply agent-specific analytics business logic.

A dashboard declares:

- `id`
- `label`
- `surface`, defaulting to `mission.analytics`
- `widgets`

Each widget can reference data from a dataset, typed action, or inline sample data. Widgets carry a `visualization` object whose `type` is `table`, `metric`, `vega-lite`, or `custom`. For Vega-Lite charts, use `visualization.type = "vega-lite"` and place the Vega-Lite JSON spec in `visualization.spec`. Studio is responsible for rendering and validating the visualization; Supervaizer only transports the typed contract.

The `mission.analytics` and `job.analytics` surfaces return a `Dashboard` A2UI document with `datasets` (each with optional KPI `metrics`), `controls` and `widgets`. Studio queries each dataset through its `dataset.<id>.query` action and reads the rows from the `dataset.queried` effect (`dataset`, `count`, `rows`). On `job.analytics` the request carries the `job_id`; the agent scopes each dataset to that job. The document shape, the metric reducers and the control types are in the [Job and mission analytics guide](https://docs.runwaize.com/docs/supervaizer-controller/job-analytics).

Example:

```python
registration = build_agent_registration(
    # ...
    datasets=[
        {
            "id": "progress_metrics",
            "label": "Progress Metrics",
            "auto_surface": True,
            "display": {"columns": ["label", "value"]},
        }
    ],
    dashboards=[
        {
            "id": "mission_overview",
            "label": "Mission Overview",
            "widgets": [
                {
                    "id": "progress_chart",
                    "title": "Progress",
                    "data": {"mode": "ref", "datasetId": "progress_metrics"},
                    "visualization": {
                        "type": "vega-lite",
                        "spec": {
                            "$schema": "https://vega.github.io/schema/vega-lite/v5.json",
                            "mark": "bar",
                            "encoding": {
                                "x": {"field": "label", "type": "nominal"},
                                "y": {"field": "value", "type": "quantitative"},
                            },
                        },
                    },
                }
            ],
        }
    ],
)
```

### Graph and metric catalog

The widgets of the declared dashboards are the catalog of graphs and metrics the agent can send. Studio lists them in the mission details. The mission manager shows or hides each one. Studio owns that choice; the SDK only declares what is available.

A catalog entry is a widget with `id`, `title`, and three optional fields:

- `kind`: `chart`, `table`, or `metric`. When omitted, Studio reads the entry as a `chart`.
- `description`: one or two sentences for the mission manager.
- `default_visible`: the visibility before the mission manager makes a choice. When omitted, the widget is visible.

A field that is not set is not sent, so registrations that do not use the catalog fields are unchanged. `data`, `layout`, and `visualization` stay optional; a catalog entry does not need them.

The entry points to an item of the runtime `Dashboard` document:

- `dashboards[].surface` names the surface whose `Dashboard` carries the item (`mission.analytics` or `job.analytics`). To list an item on two surfaces, declare it in two dashboards.
- The widget `id` equals the id of the runtime item. `kind` selects the namespace: `chart` → `widgets[].id`, `table` → `datasets[].id`, `metric` → `datasets[].metrics[].id`.

```python
dashboards = [
    {
        "id": "job_overview",
        "label": "Job Overview",
        "surface": "job.analytics",
        "widgets": [
            {
                "id": "sessions_by_day",
                "title": "Sessions by day",
                "kind": "chart",
                "description": "Completed sessions per day.",
            },
            {
                "id": "sessions",
                "title": "Sessions",
                "kind": "table",
            },
            {
                "id": "completion_rate",
                "title": "Completion rate",
                "kind": "metric",
                "default_visible": False,
            },
        ],
    }
]
```

Ids are stable keys. Keep an id when you change a title or a spec. Studio keys the choice on the dashboard surface, the `kind`, and the id, and filters the runtime `Dashboard` with it. A runtime item with no catalog entry stays visible. Two widgets that share a surface, a `kind`, and an id are the same choice, including when they sit on different dashboards, and a duplicate fails at registration build. An omitted `kind` counts as `chart`. The same id on another surface, or the same id with another `kind`, is a different choice. A dashboard id must be unique in the registration.

## Surfaces

Surfaces are named UI entry points. A surface handler returns an A2UI document.

Common surface IDs:

| Surface | Purpose |
| --- | --- |
| `job.start` | Form used before `job.start`. |
| `case.step.awaiting` | HITL form or review UI for an awaiting step. |
| `case.step.detail` | Rich detail view for a step or artifact. |
| `mission.analytics` | Mission-scoped dashboard over agent datasets. |
| `job.analytics` | Job-scoped dashboard, shown on each job page. |
| `job.configurator` | Agent-defined Configure screen of a job. |
| `mission.agent.overview` | Optional agent overview and quick links. |
| `mission.agent.resource.<resource_id>` | Studio-generated resource CRUD surface. |
| `mission.agent.dataset.<dataset_id>` | Studio-generated dataset surface. |

`job.configurator` returns a `Configurator` document: sections of trusted Studio components (`Form`, `ResourceList`, `TemplateComposer`, `Review`, `Table`), each wired to declared job-scoped actions by explicit bindings. Supervaizer transports the document untyped in `SurfaceResult.document`; Studio validates it and refuses a document that breaks its contract. The document shape, the revision and conflict rules and the schema versions are in the [Job Configurator guide](https://docs.runwaize.com/docs/supervaizer-controller/job-configurator).

Mounted resource views use a resource-shaped URL in Studio but let the agent replace a whole view, such as `edit` or `import`, with a custom A2UI surface.

For imports, agents should use the `ResourceImport` A2UI document shape. The document declares:

- `resource`, such as `campaign_contacts`
- `accepted_formats`, currently `csv` and optionally `xlsx`
- contextual `fields`, such as a required campaign picker
- row `columns`, such as `email` and `phone_number`
- `submit.action`, such as `resource.campaign_contacts.import`

Studio reads this document to show the required format, validate CSV rows before submit, and route the typed action. The agent remains responsible for tenant checks, business validation, persistence, and returning typed effects. If an import changes an existing Job, the action can return a top-level `job_state`; Studio treats that like `job.sync` and upserts the returned cases and steps.

## Actions

Actions are typed commands invoked through A2A JSON-RPC.

Common action IDs:

| Action | Purpose |
| --- | --- |
| `job.start` | Commit a new Job and start agent work. |
| `job.stop` | Stop or cancel agent work. |
| `job.sync` | Return a convergent state snapshot for Studio. |
| `job.message` | Chat agents: a later message of a person in a thread. Answer `ok` at once, one turn at a time, repeat-safe by `idempotency_key` (`msg:<message id>`). See [Chat agents](2026_12_CHAT_AGENTS.md). |
| `job.message.stop` | Chat agents, optional: stop the running turn of the message in `input.message_id`. |
| `step.awaiting.submit` | Submit operator input for a HITL step. |
| `context.assign` | Assign a frozen Studio context selection to a job; agent fetches content via `ContextClient` and stores provenance (`ref`, `version`, `hash`, `synced_at`). |
| `resource.<id>.<operation>` | Run a resource operation. |
| `dataset.<id>.query` | Query an agent-owned dataset. |
| `artifact.get` | Load artifact content by reference. |
| `job.start.preview` | Preview a job setup plan before `job.start`; declared through `job_policy.setup`. Its `input` is not the `input` of `job.start`: see [Preview input and start input](#preview-input-and-start-input). |
| `workspace_binding.options`, `workspace_binding.create` | Bootstrap actions that bind an agent-side record to a Studio workspace. |
| `agent.refresh`, `agent.custom.<method>` | Agent-level methods declared through `ActionMethods`. |

Action requests include `request_id`, `actor`, `workspace`, `mission_id`, `agent_slug`, `surface`, `action`, `input`, and optional correlation fields such as `job_id`, `case_id`, `step_id`, `draft_session_id`, and `idempotency_key`. After verification the SDK injects `workspace_authorization` (a `VerifiedWorkspaceContext`) so handlers use verified claims rather than headers.

### Run number and stale runs

A person can start a closed job again: a new run of the same job id. A `job.stop` of the old run can arrive after the `job.start` of the new one, so the calls carry the run number.

- `ActionRequest.job_run` (optional integer, 0 or more): Studio sets it on `job.start`, `job.stop` and `job.complete`. It grows each time Studio closes the job, possibly by more than 1, so only the order counts. A start carries the number of the run that it starts. A stop or complete carries the number of the run that it closes.
- `ActionResult.stale_run` (left out of the JSON when not set): the call belongs to a run that is over. Answer with `ActionResult.stale()`: `{"status": "ok", "effects": [], "stale_run": true}`.

The controller applies four rules:

1. Keep, per job, the `job_run` of the last accepted start, and the highest `job_run` that was stopped or completed.
2. A `job.stop` or `job.complete` whose `job_run` is lower than that of the last accepted start changes nothing and gets the stale answer.
3. A `job.start` whose `job_run` is lower than that of the last accepted start, or lower than or equal to the highest stopped one, starts nothing and gets the stale answer. A start equal to the running one is not stale.
4. A call with no `job_run` behaves as before. A job with no known start number (the controller started it itself, or an older Studio did) accepts a stop as before. So when a run starts with no number, clear the kept start number.

The SDK does not apply these rules for you: it keeps no job state at dispatch. `supervaizer.contracts.job_run_is_stale(action, job_run, last_started, highest_stopped)` decides rules 2 to 4. Keep the two numbers where you keep the job, durably if the job survives a restart. Check and update them in one step, so two calls of one job cannot pass the check together.

```python
from supervaizer.contracts import ActionRequest, ActionResult, job_run_is_stale

runs: dict[str, tuple[int | None, int | None]] = {}  # job id -> (started, stopped)


def stop_job(request: ActionRequest) -> ActionResult:
    started, stopped = runs.get(request.job_id, (None, None))
    if job_run_is_stale(request.action, request.job_run, started, stopped):
        return ActionResult.stale()
    ...  # stop the work
    if request.job_run is not None:
        stopped = max(request.job_run, -1 if stopped is None else stopped)
        runs[request.job_id] = (started, stopped)
    return ActionResult(status="ok")


def start_job(request: ActionRequest) -> ActionResult:
    started, stopped = runs.get(request.job_id, (None, None))
    if job_run_is_stale(request.action, request.job_run, started, stopped):
        return ActionResult.stale()
    ...  # start the work
    runs[request.job_id] = (request.job_run, stopped)
    return ActionResult(status="ok")
```

### Mission context

Since 1.8.0, `ActionRequest` and `SurfaceRequest` have an optional `mission` (`MissionContext`: `id`, `name`, `metadata`). `metadata` is the Studio `Mission.metadata` JSON object. The SDK carries it without reading its keys; the agent owns any convention inside it (for example, Agent Interviewer reads `metadata.filter.contact`). Validation requires `mission.id == mission_id` and refuses a `metadata` that is not a JSON object, including a JSON-encoded string. Studio sends the current mission metadata on each request. Agents must not cache it in the job.

### Action metadata

Since 1.6.0, `capabilities.actions` serializes as a list of `ActionDefinition` objects, each with `id`, `mutating` (does invoking it change agent-side state?), and `scope` (`workspace`, `mission`, or `job`). Consumers authorize and group actions from this metadata instead of pattern-matching ids.

- Bare strings are still accepted in `build_agent_registration(actions=...)` and coerce to `mutating=True, scope="job"`, the fail-closed reading.
- Derived actions inherit metadata from their definition: resource operations take `ResourceDefinition.scope` and stay `mutating=True` unless declared otherwise, dataset queries are `mutating=False`, `job_policy.setup.preview_action` is `mutating=False`, and workspace binding actions are `workspace`-scoped.
- Precedence is explicit > derived > bare: an explicit `ActionDefinition` in `actions=` overrides derived metadata regardless of position, and the earliest mention fixes the order.
- `job_policy.setup` (`JobSetupPolicy`) declares `preview_action`, `start_action`, and `submit_action` (defaults `job.start.preview`, `job.start`, `step.awaiting.submit`), the `action_scopes` they apply to (default empty), and a `plan`. `ActionResult.setup_plan` carries the plan back to Studio. Both accept a `SetupPlan` or a dict: a dict passes through untouched; a `SetupPlan` serializes to `confirmation_required` (default `true`), `steps[]` and an optional `cost_estimate`. See [Setup plan and field schema](#setup-plan-and-field-schema).

### Setup plan and field schema

A `SetupPlan` is the typed form of `job_policy.setup.plan` and of `ActionResult.setup_plan`. Each `SetupStep` has `id` (unique in the plan), `title` (at most 120 characters), optional `description` (at most 300), `status` (`pending` default, `awaiting`, `done`, `skipped`), `fields` and `help_actions`. Every id in `help_actions` must be declared in `capabilities.actions` with `kind="help"`; the registration validator checks this once declared and derived actions are merged.

`SetupFieldDefinition` describes one input. `AwaitingFieldDefinition` and `ResourceFieldDefinition` accept the same optional keys; unset keys stay off the wire, so existing registrations serialize as before.

| Key | Rule |
| --- | --- |
| `id`, `label` | required |
| `type` | default `string`. Known: `string`, `text`, `boolean`, `integer`, `number`, `date`, `select`, `multi_select`, `resource_ref`, `file`, `list`. Unknown types render as `string`. |
| `item_fields` | required when `type="list"`, rejected otherwise. One nesting level: an item field cannot be a `list`. The value of a `list` field is a list of dicts keyed by item field id, never free text. |
| `required` | default `false` |
| `default`, `placeholder` | optional |
| `description` | at most 300 characters, shown as a tooltip |
| `multiline`, `min_rows` | `min_rows` is at least 1 and allowed only with `multiline` |
| `options` | `[{"value", "label"}]`; bare strings are rejected |
| `options_source` | `ResourceFieldOptionsSource`, unchanged |
| `depends_on` | `{"field": "<parent id>", "in": [<stringified parent values>]}`; the field is active only while the parent's value is listed, and parents chain |
| `validation` | `FieldValidation`: `min_length`, `max_length`, `pattern` fit `string`, `text` and unknown types; `min`, `max` fit `integer` and `number`; `min_items`, `max_items` fit `multi_select` and `list`; `message` replaces the generic error. A rule that does not fit the field type is rejected. |

`CostEstimate` carries `status` (`estimated` or `unknown`), `unit` (a free label such as `USD`, `tokens` or `credits`, shown verbatim), `min`, `max` (at least `min`, both at least 0) and `basis` (plain text, at most 300 characters). With `status="unknown"`, `unit`, `min` and `max` must be absent. Clients render a range or "unknown", never a single number.

```python
from supervaizer import CostEstimate, SetupFieldDefinition, SetupPlan, SetupStep

plan = SetupPlan(
    steps=[
        SetupStep(
            id="scope",
            title="Scope",
            fields=[
                SetupFieldDefinition(
                    id="goal",
                    label="Goal",
                    type="text",
                    multiline=True,
                    min_rows=4,
                    required=True,
                ),
                SetupFieldDefinition(
                    id="mode",
                    label="Mode",
                    type="select",
                    options=[
                        {"value": "fast", "label": "Fast"},
                        {"value": "custom", "label": "Custom"},
                    ],
                ),
                SetupFieldDefinition(
                    id="budget",
                    label="Budget",
                    type="number",
                    depends_on={"field": "mode", "in": ["custom"]},
                    validation={"min": 0, "message": "Budget cannot be negative"},
                ),
            ],
            help_actions=["goal.suggest"],
        )
    ],
    cost_estimate=CostEstimate(
        status="estimated", unit="credits", min=5, max=20, basis="for 50 runs"
    ),
)
registration = build_agent_registration(
    ...,
    actions=[
        {
            "id": "goal.suggest",
            "kind": "help",
            "mutating": False,
            "target_field": "goal",
        }
    ],
    job_policy={"setup": {"plan": plan}},
)
```

Two Studio behaviors apply to these fields:

- A required `select` field has no empty choice. Studio shows its `placeholder` until the user chooses.
- For an agent that declares a setup plan, Studio adds the job name to the answers as `name`, so the plan need not ask for one. In `job.start.preview` it is at `input.job.input.name`. In `job.start` it is at `input.name`; a scheduled start does not add it. A `name` value from the plan's own fields wins.

### Preview input and start input

`job.start.preview` and `job.start` do not have the same `input`. The guided setup sends the preview before the mission and the job exist, so its `input` also proposes their names, and the answers are one level deeper.

| Value | `job.start.preview` from the guided setup | `job.start` |
| --- | --- | --- |
| Answers | `input.job.input.<field>` | `input.<field>` |
| Mission name | `input.mission.name` | `mission.name` |
| Job name | `input.job.name` | `input.name`, only for an agent with a setup plan and not for a scheduled start |
| Mission id | `mission_id` is `""` | `mission_id` |
| Job id | `job_id` is `null` | `job_id` |
| Studio file (`storage: "studio"`) | Reference without `url` | Reference with `url` |

The paths start at the action request. For example, the `input` of a preview:

```json
{
  "mission": {"name": "Spring catalogue"},
  "job": {
    "name": "Spring catalogue",
    "input": {"name": "Spring catalogue", "season": "SS27"}
  }
}
```

The `input` of the `job.start` that follows:

```json
{"name": "Spring catalogue", "season": "SS27"}
```

- The New Job form sends no `job.start.preview`. Do not make `job.start` depend on an earlier preview.
- In the preview, the agent can check the name, type and size of a Studio file. It cannot read the content.
- The `url` of a Studio file in `job.start` needs no key and works for 24 hours. Studio signs a new `url` for each request, so ignore `url` when you compare two `job.start` inputs with the same `idempotency_key`.
- Studio 1.25.0 and earlier differ in two cases. The launch of a guided setup refuses a Studio file. The restart of a stopped job sends a single file without `url` and refuses a list of files.

### Help actions and dry runs

`ActionDefinition` has three optional keys, all omitted from the wire at their default:

- `kind`: `"command"` (default) or `"help"`. A help action proposes or checks a draft for one setup field during guided setup. It must declare `mutating=False`; the SDK rejects a help action that mutates.
- `target_field`: the setup field id whose draft the result fills. Allowed only with `kind="help"`.
- `dry_run`: `False` by default. A dry-run action is a test run defined by its outcome, not by where it stores data. It MAY create temporary agent-side data and MAY incur model cost. It MUST NOT send any external communication. It MUST NOT appear in results, datasets, dashboards or `job.sync` counts.

A help action receives `input = {"field": "<target field id>", "values": {<current draft values>}}` and answers with `ActionResult.draft` (`FieldDraft`): `field`, `value` (the proposed value, `None` for a validate-only check) and `suggestions` (`Suggestion`: `message`, `severity` `info`, `warning` or `error`, optional `field` and `proposed_value`). Studio shows `value` as an editable draft of the target field and never applies it on its own. For a `list` field, `draft.value` has the field's value shape: a list of dicts keyed by item field id.

A dry-run action answers with `ActionResult.dry_run` (`DryRunOutcome`): `expires_at`, `deletable` and `cost_incurred` (a `CostEstimate`, shown when present). Studio labels dry-run actions distinctly.

```python
actions = [
    {"id": "goal.suggest", "kind": "help", "mutating": False, "target_field": "goal"},
    {"id": "job.test", "dry_run": True, "label": "Test run"},
]
```

### Display text

Surfaces and actions may carry an optional `label` (a caption) and `description` (plain-language help text, such as a tooltip), so Studio can show the agent's own wording on the buttons it renders for them. Both are plain text, at most 300 characters, and display only: they are never an authorization input.

```python
registration = build_agent_registration(
    ...,
    surfaces=[
        "case.step.detail",
        {
            "id": "mission.agent.overview",
            "label": "Overview",
            "description": "Summary of what this agent manages for the mission.",
        },
    ],
    actions=[
        {
            "id": "job.stop",
            "mutating": True,
            "scope": "job",
            "label": "Stop",
            "description": "Stop the job; work already done is kept.",
        },
    ],
)
```

- `capabilities.surfaces` stays a list of id strings. Surface text is serialized in the sibling list `capabilities.surface_definitions` (`SurfaceDefinition`: `id`, `label`, `description`), at most one entry per declared id.
- Action text is serialized on each `capabilities.actions` entry.
- Unset text is omitted, so a registration without text serializes as before.
- An auto-derived surface such as `mission.agent.resource.<id>` is described by declaring it explicitly in `surfaces=`. An explicit `ActionDefinition` still replaces derived metadata, so restate `mutating` and `scope` when adding text to a derived action.

### Context assignment semantics

`context.assign` carries a `ContextAssignment` payload: the selected items (`ref`, `version`, `scope`, `title`), the `job_id`, an optional `mission_id`, and a Studio-stamped `assigned_at`. An empty `items` list is an explicit "no context" assignment, not an error. `mission_id` is required when any item is mission-scoped.

The payload intentionally contains references, not content. On receipt the agent fetches each item once through `ContextClient.open()` and freezes the returned content as its own snapshot with provenance (`ref`, `version`, content `hash`, `synced_at`). `ContextClient.open()` returns the item's current `version`; the agent MUST compare it against the assigned `version` and fail the whole assignment with an explicit error when they differ — the item changed between selection and sync, and the operator should re-assign. Agents must not silently store content under a version it does not match, and must not re-read Studio context during job execution; a new `context.assign` is the only refresh path.

## Job Progress Events

Studio does not poll a running job. The agent pushes its progress with two controller events. Both carry the Studio job id (`ActionRequest.job_id`) in `source.job`.

| Event type | `Account` method | Use |
| --- | --- | --- |
| `supervaizer.job.updated` | `push_job_update(job_id, job=, cases=, removed_cases=, reason=, revision=)` | Push a job, case and step patch. Studio applies it and updates the open job page. |
| `supervaizer.job.refresh_requested` | `request_job_refresh(job_id, input=, reason=)` | Ask Studio to call `job.sync`. `input` becomes the `job.sync` input. |

A chat agent also sends `supervaizer.chat.delta` and `supervaizer.chat.message`, with `Account.push_chat_delta` and `Account.push_chat_message`. They hold no `revision`. See [Chat agents](2026_12_CHAT_AGENTS.md#events).

Each method has a `_sync` variant for sync-only code. Local mode sends nothing.

```python
from supervaizer import CaseSnapshot, StepSnapshot

await account.push_job_update(
    request.job_id,
    revision=account.next_job_revision(request.job_id),
    job={"status": "in_progress"},
    cases=[
        CaseSnapshot(
            id="case-1",
            title="Invoice 42",
            status="in_progress",
            steps=[
                StepSnapshot(id="extract", activity="operation", status="in_progress")
            ],
        )
    ],
    reason="extraction started",
)
```

`details` of `supervaizer.job.updated`, all keys optional:

- `job`: a patch with `status`, `information` (`started_at`, `finished_at`, `cost`, `status_check`), `metadata` and `details`.
- `cases`: case snapshots to create or update. A `CaseSnapshot` is sent with the fields you set. Omit `steps` to keep the steps Studio has; `steps=[]` means the case has no step.
- `removed_cases`: `{"id": ..., "reason": ...}` for each case to remove.
- `reason`: a short text for the Studio event log.
- `revision`: an integer of 0 or more that increases with each push of one job. Take it from `account.next_job_revision(job_id)` (see [Job revision](#job-revision)). An [outbound controller](2026_12_OUTBOUND_CHANNEL.md#events) must pass it on every push; the SDK raises `ValueError` without it. A controller with a public URL may omit it.

Case and step snapshots also accept optional `tags`. Omit `tags` to preserve the current tags. Send a list to replace the tags assigned by this agent. Send `tags=[]` to remove its assignments. Studio preserves unrelated tags assigned by a participant. Studio decides whether a tag changes visibility or permissions; agents can declare tag values, but the SDK does not grant access.

Rules for a live job page:

- Return `status="in_progress"` from `job.start`, or use [`start_job_run`](#report-the-end-of-a-run). Create the case at once, with one `in_progress` step.
- Push an update at each phase: a step ends, a step starts, a case ends, the job ends.
- Send `awaiting` when a human must act, on the step (with its `awaiting` object), its case and the job.
- `stopped` means "not started". A running job or case is `in_progress` or `awaiting`, never `stopped`.
- On an outbound controller, when a `job.start` handler pushed anything, a `Case` call included, Studio drops the `job_state` of the start answer and the job stays `in_progress`. Such a handler must push the final job status with `push_job_update` and a new `revision`. It must not rely on the `job_state` of the answer. A controller with a public URL must not rely on it either: until Studio fixes this, a start answer that arrives late can replace a status that a push set.

Job and case statuses that Studio reads: `stopped`, `in_progress`, `awaiting`, `cancelling`, `completed`, `failed`, `cancelled`. Studio ignores an unknown job or case status. Studio refuses the v1 event names (`agent.job.status`, `agent.case.update`, ...) for a v2 job.

### Report the end of a run

Studio does not poll. A job that ends in the background stays open until the controller pushes its status. `start_job_run` does that push.

#### Say how a run ends: `job_end_report`

An agent that declares `job.start` says in its registration how Studio learns that a run ended:

```python
registration = build_agent_registration(
    ...,
    actions=["job.start", "job.stop"],
    job_end_report="sdk",
)
```

| Value | Meaning |
|---|---|
| `"sdk"` | The SDK reports: `start_job_run`, or a final `job_state` that a handler answers. |
| `"agent"` | Your code pushes the end. The SDK pushes nothing for it and cannot check it. |

Without the value the agent starts and logs a warning. **Supervaizer 3.0.0 will refuse it.** Studio will require a version with this capability later.

For `"sdk"`:

- When a `job.start` or `step.awaiting.submit` answer is `ok`, not `stale_run`, and its `job_state.job.status` is `completed`, `failed` or `cancelled`, the SDK pushes that `job_state` after the answer: the job fields, the cases and `removed_cases`, with `information.finished_at` set to the time of the answer when you give none. When your answer has `information`, the SDK sets the same `finished_at` in it. You write no push code. After this push, Studio may apply only part of the answer, so put every result in `job_state` or `removed_cases`. A push does not set `job.display` or other keys that a job patch does not have, and Studio merges `metadata` where an answer replaces it. `stopped` means "not started" and is not pushed.
- A `job.stop` or `job.complete` answer is not pushed: Studio applies it.
- A `job.start` answered `ok` with no run of `start_job_run`, and a state that is not final and not `awaiting`, logs one error per agent.
- A push needs an account. Without one, the SDK logs one warning.
- A later accepted start, stop or complete of the job drops the push of an older answer. A refused or stale start does not, and neither does a stop or complete with a lower `job_run`. Calls with no `job_id` are not ordered. A push waits while a newer start is not answered yet. A repeated start keeps it: same `job_run`, or with no number the same `idempotency_key`. When the old push is already on its way, the SDK waits for it, opens the job again with `in_progress`, then runs the handler. If that handler refuses the start, the job stays `in_progress`.
- Still possible: a request on the wire cannot be called back, and a push carries no run number, so Studio cannot tell which run it is for. The SDK does not see a new run that another process serves, or one from before a restart. A process that dies reports nothing.

Keep `"agent"` when your code passes its own `revision` to `push_job_update`: a push of the SDK takes a higher one, and Studio would then drop yours as stale.

#### Run work in the background

```python
from supervaizer import start_job_run


@controller.action("job.start", agent_slug=agent.slug)
async def start(request: ActionRequest) -> ActionResult:
    async def work() -> None:
        await build_report(request.job_id)  # your code

    return start_job_run(controller, request, work)
```

- The first argument is a `Controller` or a `Server`, with an account.
- `work` takes no argument. A sync function runs in a thread.
- When `work` returns `None`, the SDK pushes `completed`. It can return a job patch such as `{"status": "awaiting"}` or `{"metadata": {...}}`.
- When `work` raises, or is cancelled, the SDK pushes `failed`. The push names the exception class, not its message.
- Return the answer of `start_job_run` unchanged. It names no job status on purpose: Studio could apply that status after the final push and reopen the job.
- Do not rely on the `job_state` of a `job.start` answer after a push. A push during `job.start`, also a case push, makes Studio drop that `job_state` for an outbound controller, and the job stays `in_progress`. Push the final status.
- On a controller with a public URL, work that ends at once can lose its status today: Studio can apply the `job.start` answer after the final push and set the job back to `in_progress`. The SDK cannot prevent it. It needs a Studio fix.
- The SDK never asks Studio for a refresh.
- The final push takes its revision from [`next_job_revision`](#job-revision). A stale answer is sent again at most 3 times. Any other failure is logged and not sent again.
- A repeated start with the same `job_run`, while that run is not over, starts nothing. A later start of the same job ends the earlier run: its final push is not sent. A final push that is already on its way cannot be called back, and it can close the new run. The new run waits for it, pushes `in_progress`, then runs its `work`. When Studio refuses that push with `job_final`, the job stays closed.

The helper does not push cases or steps. Push them in `work` with the `Case` API or with `push_job_update`. Send the full case snapshot each time: Studio resets the case fields that you leave out, and it merges steps by position.

**Stop and complete.** The SDK does not cancel `work`: your `job.stop` handler stops it. The tasks of the running work are in `controller.job_tasks`. A handler can cancel them and await them.

- When the handler of `job.stop` or `job.complete` answers `status: ok` and not `stale_run`, the SDK does not send the final push of that run. A run that ends during the handler waits for the answer. A final push that is already on its way ends before the handler runs, so the answer of the handler comes after it.
- Return the final `job_state` from the handler. A `job.stop` sent as a generic action on a controller with a public URL changes the status in Studio only with it.
- Push the last case and step state before the handler answers. An outbound controller gets `job_final` on every push after a stop or complete.
- A controller with a public URL gets no such refusal: Studio accepts and applies a push after a stop or complete, and the job can reopen. Stop your own pushes first.
- The helper learns that a job is closed from the `job.stop` or `job.complete` call that reaches this process. It does not know about a job that is closed in Studio without such a call, or by a call that reaches another process or the process before a restart. On a controller with a public URL, its final push then replaces the status that Studio holds.

The runs are in the memory of one process. A process that dies pushes nothing. The event loop must outlive the run: a loop that ends after each request cancels it.

A full handler pair is in `supervaizer/examples/job_run_example.py`.

### Job revision

`account.next_job_revision(job_id)` returns the `revision` for the next push of one job. Use it for every push of that job.

- The process holds one counter per job of a workspace. Every `Account` instance with the same `api_url` and `workspace_id` shares it.
- A revision is at least the time in milliseconds. The counter normally goes on after a restart without storage.
- After a restart, Studio can hold a revision that is ahead of the clock: the clock went back, or a counter of your own was higher. The first push then returns `StaleRevisionResult`, and Studio does not apply it. If that state still matters, such as a final status, send it again with `next_job_revision`. Send it at most 3 times.
- When Studio answers `stale_revision`, the SDK raises the counter to the revision that Studio holds. The next revision is newer.
- Do not mix it with a counter of your own for the same job. Studio drops the pushes of the lower one.
- Each process has its own counter. When two processes push one job, Studio can drop a push of the one that is behind.

### Workspace of a job

A job runs in the workspace of its mission. With a workspace grant, that is not always the workspace of the account (the owner workspace). Studio accepts a job event only at the workspace of its job.

- An outbound controller passes `workspace=`, the slug of the workspace of the job, to each job and chat post: `push_job_update`, `request_job_refresh`, `push_chat_delta`, `push_chat_message`, their `_sync` forms, `send_start_case` and `send_update_case`. Take it from `account.job_workspace(request)`, which reads `request.workspace.slug`. The address, the `workspace` header and the body `workspace` then name it.
- The value must have the form of a Studio workspace slug: letters, digits, `-` and `_`, at most 50 characters. Spaces around it are removed.
- The number of a workspace (its id) is not a slug. Every call that takes a workspace refuses an integer or a text of only digits (`42`, `"42"`) with `JobWorkspaceError`, for every controller and before any request. The message names `account.job_workspace(request)`. This includes `report_consumption(workspace_id=...)`, `workspace_headers` and the `expected_workspace_id` of a context read. The SDK does not convert the number. The rule does not check `Account.workspace_id`: a call without a workspace works as before.
- For an outbound controller, without it, with a blank value or with a value of another form, the SDK raises `JobWorkspaceError` (a `ValueError`) that names the method and the job, and sends nothing. It never posts the event to the account workspace instead. `job_workspace` raises the same error when the request has no valid `workspace.slug`.
- The job end that the SDK reports does not raise: when the request of an outbound account has no valid `workspace.slug`, the SDK logs an ERROR (`[Job report] The end of a run is not pushed`) and does not push. The answer of the handler goes to Studio unchanged.
- `Case.start(..., workspace=slug)` keeps the slug on the case (`Case.workspace`), so the later calls of that case use it. The slug is not sent as a field of the case.
- `start_job_run`, the job end that the SDK reports, and `RuleCheckpointGate.from_job_start` read the slug from the request. Build `ChatReply(..., workspace=account.job_workspace(request))`. For the rule checkpoint of your own code, `account.workspace_headers(slug)` gives the headers.
- A controller with a public URL (HTTP) posts to the workspace of the job too. `account.job_workspace(request)` returns the checked slug of the request for it, and `start_job_run`, the job end that the SDK reports and `RuleCheckpointGate.from_job_start` use it. Pass the same value to `Case.start` and `ChatReply`: a call without `workspace=` posts to the account workspace.
  - The rule checkpoint of a guest job passes only when its case is in the workspace of the job. When agent code starts the case without `workspace=`, the checkpoint gets 404, because Studio looks up the case in the workspace of the job.
  - When the slug of the request equals the account workspace, the requests do not change.
  - When the request names no workspace (no `workspace.slug`, or a blank one), `job_workspace` returns None and the posts go to the account workspace, as for every request that names no workspace. This is not a fallback after a failure: a post that Studio refuses is never sent again to another workspace.
  - A `workspace.slug` of another form raises `JobWorkspaceError`, and nothing is sent.
- Registration, `supervaizer.effect` (`StudioEventSink`), context reads, agent reads and telemetry stay on the account workspace. `send_event` raises `ValueError` when `workspace=` comes with another event type.
- Consumption: `report_consumption` does not read the workspace of a job. For a job of a guest workspace, an outbound host passes `workspace_id=account.job_workspace(request)`, which is a checked slug. `report_consumption` itself checks only that `workspace_id` is not blank and not a number. It does not check the rest of the form: the value goes into the address as it is.
- The [revision counter](#job-revision) of a job stays keyed by the account workspace: one job has one counter, whatever workspace its pushes go to.
- A workspace slug can change in Studio while a job runs. A post with the old slug gets HTTP 400 (`workspace header is invalid.`). Take the slug again from the next request of the job: `job.stop`, `job.message` and `job.sync` carry `workspace.slug`.

### Upgrade an outbound host

An outbound host is an application that runs the SDK with an outbound account, such as a plugin. An account is outbound when it comes from `PairingResult.account()`, when an `OutboundChannel` uses it, or after `account.require_job_revision()`. No setting turns the check off. The SDK does not refuse a post without `workspace=` from a controller with a public URL, but that post goes to the account workspace. For jobs of a guest workspace, make the same changes there: see [Workspace of a job](#workspace-of-a-job).

Store the slug of each job at its `job.start` (`account.job_workspace(request)`), update it from the later requests of the job, and pass it on:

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

- A post without a valid workspace raises `JobWorkspaceError`, a subclass of `ValueError`. A field-limit error of a chat post is a pydantic `ValidationError`: also a subclass of `ValueError`, but never a `JobWorkspaceError`. Catch `JobWorkspaceError` first to tell the two apart. Nothing was sent: do not retry the post without a workspace. A retry with a valid workspace works, also a `Case.start` with the same `case_id`, because a refused start creates no case.
- An override of `send_event` or `send_event_sync` with the old two arguments `(sender, event)` raises `TypeError` on an outbound account. It also fails the mypy override check, for every controller.
- A process that builds its own `Account` for an outbound controller must call `account.require_job_revision()`. Without that call the SDK does not refuse a post without `workspace=`: the post goes to the account workspace, and `account.job_workspace(request)` returns None for a request with no `workspace.slug`.
- A job that runs during the upgrade has no stored slug. Take it from the next request of the job.

### Cases sent with the `Case` API

`Case.start`, `update`, `patch_step`, `request_human_input`, `receive_human_input` and `close`, and their `_sync` forms, send `supervaizer.job.updated` with one case and no job patch. Studio replaces the case fields with what it receives and matches steps by their position, so each push holds the complete case and all its steps.

- Case: `id`, `title` (the case name), `status`, `started_at`, `finished_at`, and `metadata`. The metadata holds `Case.metadata` without the keys that start with `_`, the `description`, and on close the `result`.
- Step: `id` (its position, from 1), `activity="operation"`, `status`, `title`, `cost`, `is_final`, and `payload` and `error` when set. Studio stores `payload` and `error` but does not show them.
- `close` adds a last step with `is_final=True` to `case.updates`. Its cost is the part of `final_cost` that the earlier steps do not hold. When `final_cost` is below the sum of the step costs, the latest steps are sent with a lower cost, so that Studio adds up `final_cost`.
- `close` on a case that still waits for input ends the wait and completes the case.
- `patch_step` with the next step number adds the step. It raises `ValueError` for a step number that would leave a gap.
- `request_human_input` sends the step and the case as `awaiting`. A `supervaizer_form` payload with `question` and `answer.fields` also sends the step's `awaiting` form (`surface="case.step.awaiting"`, `action="step.awaiting.submit"`). A `supervaizer_form` of another shape raises `ValueError`. Studio stores the push when the agent did not declare that action, but it can only send the answer to an agent that declares it and handles it. A step that a later step follows is no longer `awaiting`.

An outbound controller sends a `revision` with each case push, from `Account.next_job_revision(job_id)`. When Studio answers `stale_revision`, the SDK sends the case again with a new revision, at most 3 attempts, and then returns the `StaleRevisionResult`. The next push of that case holds all its steps. A controller with a public URL sends no `revision`. `JobFinalError` passes to the caller: stop the run. Studio answers an invalid snapshot with an HTTP error and applies none of it; the SDK raises and does not send it again.

Limits:

- Concurrent updates of one case are not safe.
- The steps live in the memory of the process. After a restart, a case that you create again with the same id has no step, and its next pushes overwrite the steps in Studio by position.
- Send the last state of each case before you answer `job.stop`. An outbound controller gets `job_final` for every push after that. A controller with a public URL has no such mark: Studio applies a push that arrives after the stop or the completion, and answers no 409. The `Case` calls do not check whether the job was stopped or completed: your handler must stop them.

### A job push that must not be sent again

Studio can answer a job push with HTTP 409 and a `code`. The SDK reads `code` and ignores fields that it does not know. It never sends that push again.

`request_job_refresh` and `request_job_refresh_sync` raise `JobFinalError` too, with `revision` `None`. Studio sends them no `stale_revision`.

| `code` | SDK | The host |
| --- | --- | --- |
| `job_final` | Raises `JobFinalError` (`job_id`, `final_status`, `revision`). | Stops the run of that job, closes the job locally and drops its queued pushes. |
| `stale_revision` | Returns `StaleRevisionResult` (`job_id`, `revision`, `current_revision`) and logs one warning. | Drops that push and continues. |

```python
from supervaizer import JobFinalError, StaleRevisionResult

try:
    result = await account.push_job_update(
        job_id, job=patch, revision=account.next_job_revision(job_id)
    )
except JobFinalError as final:
    stop_run(final.job_id)  # your code
    close_job_locally(final.job_id, final.final_status)  # your code
    drop_queued_pushes(final.job_id)  # your code
else:
    if isinstance(result, StaleRevisionResult):
        pass  # this push is dropped; the next one uses a higher revision
```

`JobFinalError` is not an `httpx.HTTPError`, so a handler of network errors does not catch it. `final_status` is the status that Studio holds (today `completed`, `failed`, `cancelled`, `stopped` or `deleted`), or `None`. `StaleRevisionResult` is an `ApiError`. Every other answer raises `httpx.HTTPStatusError` as before.

## Sync and Offline Semantics

Studio owns operator-facing job lifecycle, but the agent owns actual business state. `job.sync` is the reconciliation point between the two.

Recommended behavior:

- new starts go through `job.start`
- already-started external work can be loaded by creating a Studio Job and calling `job.sync`
- repeated sync calls should be convergent
- offline agents block new starts
- if Studio marks a running Job failed because the agent is offline, resuming later should use a new Job plus `job.sync`

## Idempotency

Confirming a setup (`job.start`) must be safe to retry. These rules are part of the v2 contract; they add no field.

- The **operation key** is `ActionRequest.idempotency_key`. Studio's `job_setup` already requires it on preview and confirm; it stays the same value across preview, confirm and every retry.
- The **identities** are `mission_id` and `job_id`, allocated by Studio before confirm and sent unchanged on every retry.
- Agent rules for `job.start`: same key + same identities → return the original result, create nothing. Same key + different input or identities → `status: "error"` with top-level `errors[0].code = "idempotency_conflict"` (`ActionResult.errors`, a list that is left out when empty). Result sets `replay_safety.strictly_idempotent_response = True`.
- Client rules after an uncertain result (timeout, expired token): reuse the same key and identities. Never mint a new key for a retry. Resolve the outcome before offering a new setup.
- Conformance helper in the SDK test utilities: `assert_confirm_idempotent(handler, request)` (exported from `supervaizer`, implemented in `supervaizer.testing`) calls the handler twice and asserts equal results and no new effects on the second call. Agents must ship a test that calls it.

```python
from supervaizer import assert_confirm_idempotent


def test_job_start_is_idempotent() -> None:
    assert_confirm_idempotent(start_job, request_with_idempotency_key)
```

## A2A, A2UI, and AG-UI

Supervaizer currently uses:

- A2A for Agent Card discovery, `/a2a` JSON-RPC calls, and `/a2a/events` SSE observation
- A2UI for Studio-rendered surface documents such as `job.start`, `case.step.awaiting`, `case.step.detail`, and `mission.analytics`
- Supervaizer semantics for Jobs, Cases, Steps, Resources, Datasets, Actions, Artifacts, and sync/offline policy

The current transport advertises JSON-RPC and SSE, not A2A push notifications.

AG-UI is not required for the MVP. It is the right layer for future live streaming agent-user sessions where Studio needs bidirectional events, streaming messages, tool-call visualization, live state synchronization, or interrupt/approval flows. Registrations can include `ag_ui_version` metadata for that future runtime, but the implemented v2 flow works through A2UI surface documents and typed actions.

## Migration From v1

The v2 model intentionally replaces v1 field/dynamic-choice/job-poll behavior.

| v1 concept | v2 replacement |
| --- | --- |
| 1.x method fields for Studio job start | A2UI `job.start` surface |
| `dynamic_choices_callback` (removed in 1.0.0; passing it raises) | typed resource option sources or typed actions |
| `job_poll` (removed; passing it raises) | `job.sync` |
| controller-specific HITL payloads | `case.step.awaiting` surface plus `step.awaiting.submit` |
| fixed Studio assumptions about agent outputs | agent-declared artifact types and `case.step.detail` surfaces |

New agents should model Studio integration through v2 from the start.

## Minimal Checklist For A v2 Agent

- Declare `registration`.
- Set `a2ui_catalog_version`. `a2ui_version` and `a2a_version` default to the SDK-pinned versions.
- Declare at least one surface, usually `job.start`.
- Register `job.start`.
- Register `job.sync` if Studio needs status convergence or catch-up.
- Declare resources and datasets that Studio should manage generically.
- Register handlers for every declared action.
- Use `awaiting` state for HITL.
- Return stable external ids in Job/Case/Step/Artifact snapshots.
- Keep business validation inside agent actions, not inside Studio-specific code paths.

## Design Rules

These decisions are fixed for v2 and apply to every agent built on the SDK:

- v2 does not preserve v1 dynamic-choice, job-poll, or legacy case-update behavior. When the Supervaize controller path is active, workspace operations go through v2.
- No guessing and no implicit fallback: missing workspace authorization, missing workspace binding, mismatched server or agent id, and missing scopes fail with explicit errors that name the missing configuration.
- Studio owns generic rendering and acceptance records. Agents own business vocabulary and validate every business mutation.
- `server.register.details.server_id` is the controller identity Studio keys on. It comes from `SUPERVAIZER_SERVER_ID`, or a new UUID per process when unset, so set the variable in every deployed environment to keep grants stable across restarts and instances.
- If `SUPERVAIZER_API_KEY` is unset, the SDK generates a key at startup and logs only its fingerprint. Startup verifies that Studio persisted the effective key, and a mismatch fails startup instead of producing repeated `/a2a` 401s later.
- Agent-specific configuration errors are surfaced before work starts, as configuration errors rather than transport failures.
- Action results may return a top-level `job_state` snapshot so Studio can materialize cases immediately, then converge through `job.sync`.
