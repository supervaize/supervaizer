# Supervaizer 1.14.0 release notes

## What's new

An agent can now adapt how Studio shows its work. Each declaration is optional, and a registration without them does not change.

- **Your own names** — Rename the mission, the job, the case and the step, in singular and plural. Example: a mission becomes a "Project", a job a "Campaign" and a case a "Contact".
- **Insights per mission** — Declare each chart, table and metric the agent can send, with a title, a description and a default visibility. Studio lists them in the mission details, and the mission manager shows or hides each one for the mission.
- **Case views and layouts** — Select the views Studio offers for the cases of a job (`list`, `board`, `calendar`), the layouts (`horizontal`, `vertical`, `deliverables`, `dialog`) and the default of each.
- **Your own Basic screens** — Replace the Basic job, case list and case screens with A2UI surfaces of the agent. A table row can open its Studio case and offer actions.
- **Tags** — Send `tags` on case and step snapshots. Studio decides if a tag changes visibility or permissions.

## How to declare them

Names, views, layouts and Basic screens go in the optional `presentation` block of `build_v2_agent_registration()`. A default must be in its list of available values. Each Basic surface id must also be in `surfaces=`.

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
    "basic": {
        "job_surface": "job.basic",
        "case_collection_surface": "case.collection.basic",
        "case_surface": "case.basic",
    },
}
```

Insights are the widgets of the declared dashboards. Three optional fields describe each widget: `kind` (`chart`, `table` or `metric`), `description` and `default_visible`. When `default_visible` is not set, the widget is visible.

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
                "id": "completion_rate",
                "title": "Completion rate",
                "kind": "metric",
                "default_visible": False,
            },
        ],
    }
]
```

The contract, the rules and more examples are in `docs/2026_05_SUPERVAIZER_v2.md`, sections "Agent presentation" and "Graph and metric catalog".

## Studio support

These declarations require the companion Studio release.

## Check before you upgrade

A registration now fails when two dashboards share an id, or when two widgets on one surface share a `kind` and an id. An omitted `kind` counts as `chart`. This can break an existing agent after the upgrade. Remove the duplicate, or give it a different id, before you upgrade.
