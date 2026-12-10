# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from datetime import UTC, datetime
from typing import Any

from supervaizer.agent import Agent
from supervaizer.job import EntityStatus, Jobs


def _agent_api_endpoints(
    agent: Agent, base_url: str, agent_url: str
) -> list[dict[str, Any]]:
    """Build the API endpoint block for an agent card.

    Job operations use POST /a2a with action surfaces (job.start, job.sync, etc.),
    not the removed /jobs API.
    """
    examples = [
        {
            "name": "Get agent info",
            "description": "Retrieve information about the agent",
            "request": {"method": "GET", "url": agent_url},
        },
    ]
    return [
        {
            "type": "json",
            "url": agent_url,
            "name": "Supervaize API - A2A protocol support",
            "description": f"RESTful API for {agent.name} agent",
            "openapi_url": f"{base_url}/openapi.json",
            "docs_url": f"{base_url}/docs",
            "examples": examples,
        }
    ]


def _agent_card_tools(agent: Agent) -> list[dict[str, Any]]:
    """Build the tools exposed by an agent card.

    Job tools are advertised via the v2 registration capabilities.actions,
    not the removed v1 methods API.
    """
    return []


def _agent_card_authentication() -> dict[str, str]:
    """Return the shared API-key metadata for agent cards."""
    return {
        "type": "apiKey",
        "in": "header",
        "name": "X-API-Key",
        "description": (
            "Required on /api/* and /a2a. Most /a2a actions and surfaces also "
            "require X-Supervaize-Workspace-Authorization: Bearer <token>; "
            "bootstrap and local-mode exceptions apply. /.well-known/* discovery "
            "is public."
        ),
    }


def _agent_card_version_info(agent: Agent) -> dict[str, Any]:
    """Build version metadata, including release notes when declared."""
    version_info: dict[str, Any] = {"current": agent.version}
    if agent.release_notes_url:
        version_info["changelog_url"] = agent.release_notes_url
    return version_info


def create_agent_card(agent: Agent, base_url: str) -> dict[str, Any]:
    """Create an A2A agent card for the given agent."""
    agent_url = f"{base_url}/api/supervaizer{agent.path}"

    agent_card = {
        "name": agent.name,
        "description": agent.description,
        "developer": {
            "name": agent.developer or agent.author or "Supervaize",
            "url": "https://supervaize.com/",
            "email": "info@supervaize.com",
        },
        "version": agent.version,
        "version_info": _agent_card_version_info(agent),
        "human_url": f"{agent_url}/{agent.instructions_path}",
        "contact_information": {"general": {"email": "support@supervaize.com"}},
        "api_endpoints": _agent_api_endpoints(agent, base_url, agent_url),
        "tools": _agent_card_tools(agent),
        "authentication": _agent_card_authentication(),
    }
    if agent.registration is not None:
        agent_card["supervaizer"] = agent.registration.model_dump(mode="json")

    return agent_card


def create_agents_list(agents: list[Agent], base_url: str) -> dict[str, Any]:
    """
    Create an A2A agents list for all available agents.

    Args:
        agents: List of Agent instances
        base_url: The base URL of the server

    Returns:
        A dictionary representing the list of agent cards in A2A format
    """
    return {
        "schema_version": "a2a_2023_v1",
        "agents": [
            {
                "name": agent.name,
                "description": agent.description,
                "developer": agent.developer or agent.author or "Supervaize",
                "version": agent.version,
                "agent_card_url": f"{base_url}/.well-known/agents/{agent.slug}_agent.json",
            }
            for agent in agents
        ],
    }


# Share of tracked jobs that must fail before status becomes "degraded" (exclusive).
_HEALTH_DEGRADED_FAILURE_RATIO = 0.5


def _agent_health_status(
    *,
    total_jobs: int,
    failed_jobs: int,
    in_progress_jobs: int,
) -> str:
    if total_jobs == 0:
        return "available"
    if failed_jobs == total_jobs:
        return "unavailable"
    if failed_jobs > total_jobs * _HEALTH_DEGRADED_FAILURE_RATIO:
        return "degraded"
    if in_progress_jobs > 0:
        return "busy"
    return "available"


def create_health_data(agents: list[Agent]) -> dict[str, Any]:
    """
    Create health data for all agents according to A2A protocol.

    Args:
        agents: List of Agent instances

    Returns:
        A dictionary with health information for all agents
    """
    jobs_registry = Jobs()

    agents_health = {}
    for agent in agents:
        # Get agent jobs
        agent_jobs = jobs_registry.get_agent_jobs(agent.name)

        # Calculate job statistics
        total_jobs = len(agent_jobs)
        completed_jobs = sum(
            1 for j in agent_jobs.values() if j.status == EntityStatus.COMPLETED
        )
        failed_jobs = sum(
            1 for j in agent_jobs.values() if j.status == EntityStatus.FAILED
        )
        in_progress_jobs = sum(
            1 for j in agent_jobs.values() if j.status == EntityStatus.IN_PROGRESS
        )

        status = _agent_health_status(
            total_jobs=total_jobs,
            failed_jobs=failed_jobs,
            in_progress_jobs=in_progress_jobs,
        )

        agents_health[agent.id] = {
            "agent_id": agent.id,
            "agent_server_id": agent.server_agent_id,
            "name": agent.name,
            "status": status,
            "version": agent.version,
            "statistics": {
                "total_jobs": total_jobs,
                "completed_jobs": completed_jobs,
                "failed_jobs": failed_jobs,
                "in_progress_jobs": in_progress_jobs,
                "success_rate": (completed_jobs / total_jobs * 100)
                if total_jobs > 0
                else 100,
            },
        }

    return {
        "schema_version": "a2a_2023_v1",
        "status": "operational",
        "timestamp": datetime.now(UTC).isoformat(),
        "agents": agents_health,
    }
