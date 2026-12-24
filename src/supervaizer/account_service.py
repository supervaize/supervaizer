# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import asyncio
import atexit
import logging
import os
import threading
from collections.abc import Sequence
from typing import TYPE_CHECKING, Any, NoReturn, Union

import httpx

from .common import (
    ApiResult,
    ApiSuccess,
    SvBaseModel,
    is_local_mode,
    log,
)
from .contracts import (
    BillableConsumption,
    ConsumptionReceipt,
    ConsumptionReport,
    ConsumptionReportResponse,
    EventType,
)
from .job_push import _JOB_EVENT_TYPES, rejected_job_push
from .logging_interface import is_server_install
from .send_log import describe_failed_send, loggable_request_id

logger = logging.getLogger("httpx")
if is_server_install():
    # Server installs keep transport-level httpx debug logs. An embedded copy of
    # this module never sets the level: `is_server_install()` is False there.
    logger.setLevel(logging.DEBUG)

# The shared clients are built on first use, not at import: an embedded copy of
# this module builds no client and registers no exit hook at import.
# `_httpx_client` and `_sync_httpx_client` are module attributes that resolve
# through `__getattr__` and then live in the module namespace.
_CLIENT_LOCK = threading.Lock()
# How much of the answer of Studio to a refused consumption report is logged.
_MAX_BODY_CHARS = 500


def _max_retries() -> int:
    return int(os.getenv("SUPERVAIZE_HTTP_MAX_RETRIES", "2"))


def _async_client() -> httpx.AsyncClient:
    with _CLIENT_LOCK:
        client = globals().get("_httpx_client")
        if client is None:
            client = httpx.AsyncClient(
                transport=httpx.AsyncHTTPTransport(retries=_max_retries())
            )
            globals()["_httpx_client"] = client
            _register_exit_hook()
        return client


def _sync_client() -> httpx.Client:
    with _CLIENT_LOCK:
        client = globals().get("_sync_httpx_client")
        if client is None:
            client = httpx.Client(transport=httpx.HTTPTransport(retries=_max_retries()))
            globals()["_sync_httpx_client"] = client
            _register_exit_hook()
        return client


def _register_exit_hook() -> None:
    if not globals().get("_exit_hook_registered"):
        globals()["_exit_hook_registered"] = True
        atexit.register(close_httpx_client_sync)


def __getattr__(name: str) -> Any:
    if name == "_httpx_client":
        return _async_client()
    if name == "_sync_httpx_client":
        return _sync_client()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


if TYPE_CHECKING:
    from .account import Account
    from .agent import Agent
    from .case import Case, CaseNodeUpdate
    from .event import Event
    from .job import Job
    from .server import Server


def _workspace_target(
    account: "Account", pattern: str, workspace: str
) -> tuple[str, dict[str, str]]:
    """The address and the headers of a call that names ``workspace``.

    The one place where the workspace of the address and of the ``workspace``
    header are set: they always name the same slug. The callers check the
    value first: ``Account._job_workspace`` for a job or chat event, the blank
    check of ``report_consumption`` for consumption.
    """
    url = account.get_url(pattern, workspace_id=workspace)
    return url, account._headers_for(workspace)


def _event_workspace(
    account: "Account", event: "Event", workspace: str | None
) -> str | None:
    """Check the workspace of ``event`` before any request. None: the account's.

    An outbound controller posts a job or chat event to the workspace of its
    job. Every other event goes to the workspace of the account.
    """
    if event.type not in _JOB_EVENT_TYPES:
        if workspace is not None:
            raise ValueError(
                f"send_event: workspace= is for job and chat events only. "
                f"{event.type.value} goes to the workspace of the account."
            )
        return None
    source = event.source if isinstance(event.source, dict) else {}
    return account._job_workspace("send_event", source.get("job"), workspace)


def _event_request(
    account: "Account",
    sender: Union["Agent", "Server", "Job", "Case", "CaseNodeUpdate", None],
    event: "Event",
    workspace: str | None = None,
) -> tuple[str, dict[str, str], Any]:
    payload = SvBaseModel.serialize_value(event.payload)
    if workspace is None:
        return account.url_event.strip(), account.api_headers, payload
    # A job workspace: the address, the header and the body name it together.
    url_event, headers = _workspace_target(account, "event", workspace)
    payload["workspace"] = workspace
    return url_event, headers, payload


def _event_curl(url_event: str, headers: dict[str, str]) -> str:
    curl_headers = " ".join(
        f'-H "{key}: {_redact_header_value(key, value)}"'
        for key, value in headers.items()
    )
    return f"curl -X 'POST' '{url_event}' {curl_headers}"


def _is_sensitive_field(name: Any) -> bool:
    normalized = "".join(
        character for character in str(name).casefold() if character.isalnum()
    )
    return "token" in normalized or normalized in {
        "apikey",
        "xapikey",
        "authorization",
        "proxyauthorization",
        "secret",
    }


def _redact_header_value(name: str, value: str) -> str:
    if not _is_sensitive_field(name):
        return value
    if name.casefold() in {"authorization", "proxy-authorization"}:
        scheme, separator, _ = value.partition(" ")
        if separator:
            return f"{scheme} ***"
    return "***"


def _redact_sensitive_value(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "***" if _is_sensitive_field(key) else _redact_sensitive_value(nested)
            for key, nested in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_redact_sensitive_value(item) for item in value]
    return value


def _event_success(event: "Event", response: httpx.Response) -> ApiSuccess:
    result = ApiSuccess(
        message=f"POST Event {event.type.name} sent", detail=response.text
    )
    # A reply streams up to 4 deltas per second: they log at debug level only.
    if event.type == EventType.CHAT_DELTA:
        log.debug(result.log_message)
    else:
        log.success(result.log_message)
    return result


def _handle_event_http_error(
    event: "Event",
    url_event: str,
    curl_cmd: str,
    payload: Any,
    error: httpx.HTTPError,
) -> NoReturn:
    log.error("[Send event] HTTP Error occurred")
    log.warning(f"⚠️ Try to connect via curl:\n{curl_cmd}")
    _log_failed_send(event, url_event, payload, error)
    raise error


def _log_failed_send(
    event: "Event", url_event: str, payload: Any, error: httpx.HTTPError
) -> None:
    details = describe_failed_send(event, url_event, payload, error)
    log.error(f"[Send event] Failed: {details}")


def _local_mode_result(event: "Event") -> ApiSuccess | None:
    if not is_local_mode():
        return None
    log.debug(f"[Send event] Local mode — skipping {event.type.name}")
    return ApiSuccess(
        message=f"Event {event.type.name} skipped (local mode)", detail=None
    )


async def send_event(
    account: "Account",
    sender: Union["Agent", "Server", "Job", "Case", "CaseNodeUpdate", None],
    event: "Event",
    *,
    workspace: str | None = None,
) -> ApiResult:
    """Send an event to the Supervaize SaaS API.

    Args:
        account (Account): The account used to authenticate the request
        sender (Union[Agent, Server, Case, CaseNodeUpdate]): The sender of the event
        event (Event): The event to be sent
        workspace: Slug of the workspace of the job, for a job or chat event.

    Returns:
        ApiResult: ApiSuccess with response details if successful,
    Raises:
        Request exception if the request fails.

    Side effects:
        - Sends an event to the Supervaize Control API

        Tested in tests/test_account_service.py
    """

    workspace = _event_workspace(account, event, workspace)
    local_result = _local_mode_result(event)
    if local_result:
        return local_result

    url_event, headers, payload = _event_request(account, sender, event, workspace)
    curl_cmd = _event_curl(url_event, headers)

    try:
        response = await _async_client().post(url_event, headers=headers, json=payload)
        response.raise_for_status()
        return _event_success(event, response)
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        log.error(
            f"Supervaize controller is not available at {url_event}. "
            "Connection refused or timed out. Is the controller server running?"
        )
        _log_failed_send(event, url_event, payload, e)
        raise
    except httpx.HTTPError as e:
        if stale := rejected_job_push(event, url_event, e):
            return stale
        _handle_event_http_error(event, url_event, curl_cmd, payload, e)


def send_event_sync(
    account: "Account",
    sender: Union["Agent", "Server", "Job", "Case", "CaseNodeUpdate", None],
    event: "Event",
    *,
    workspace: str | None = None,
) -> ApiResult:
    """Sync entry point for CLI, startup, and other non-async callers."""
    workspace = _event_workspace(account, event, workspace)
    local_result = _local_mode_result(event)
    if local_result:
        return local_result

    url_event, headers, payload = _event_request(account, sender, event, workspace)
    curl_cmd = _event_curl(url_event, headers)

    try:
        response = _sync_client().post(url_event, headers=headers, json=payload)
        response.raise_for_status()
        return _event_success(event, response)
    except (httpx.ConnectError, httpx.ConnectTimeout) as e:
        log.error(
            f"Supervaize controller is not available at {url_event}. "
            "Connection refused or timed out. Is the controller server running?"
        )
        _log_failed_send(event, url_event, payload, e)
        raise
    except httpx.HTTPError as e:
        if stale := rejected_job_push(event, url_event, e):
            return stale
        _handle_event_http_error(event, url_event, curl_cmd, payload, e)


def _consumption_request(
    account: "Account",
    agent_slug: str,
    records: Sequence[BillableConsumption | dict[str, Any]],
    workspace_id: str | None,
) -> tuple[str, dict[str, str], ConsumptionReport]:
    workspace = account.workspace_id if workspace_id is None else workspace_id
    if not workspace.strip():
        raise ValueError("report_consumption workspace_id must not be blank")
    report = ConsumptionReport.model_validate({
        "agent_slug": agent_slug,
        "records": list(records),
    })
    url, headers = _workspace_target(account, "billing_consumption", workspace)
    return url, headers, report


def _local_consumption_receipts(
    report: ConsumptionReport,
) -> list[ConsumptionReceipt] | None:
    if not is_local_mode():
        return None
    log.debug(f"[Report consumption] Local mode — accepting {len(report.records)}")
    return [
        ConsumptionReceipt(idempotency_key=record.idempotency_key, status="accepted")
        for record in report.records
    ]


def _consumption_receipts(
    report: ConsumptionReport, response: httpx.Response
) -> list[ConsumptionReceipt]:
    results = ConsumptionReportResponse.model_validate(response.json()).results
    sent = [record.idempotency_key for record in report.records]
    received = [result.idempotency_key for result in results]
    if received != sent:
        raise ValueError(
            "Studio consumption response must hold one result per record, in "
            f"order: sent {len(sent)} records, received {len(received)} results"
        )
    return results


def _response_body(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError:
        return response.text[:1000]


def _handle_consumption_error(url: str, error: httpx.HTTPError) -> NoReturn:
    if isinstance(error, (httpx.ConnectError, httpx.ConnectTimeout)):
        log.error(
            f"Supervaize Studio is not available at {url}. "
            "Connection refused or timed out."
        )
    elif isinstance(error, httpx.HTTPStatusError):
        log.error(
            f"[Report consumption] Remote response "
            f"status={error.response.status_code} "
            f"{loggable_request_id(error.response)}"
        )
        if error.response.is_client_error:
            body = _redact_sensitive_value(_response_body(error.response))
            log.error(
                f"[Report consumption] Response body: {str(body)[:_MAX_BODY_CHARS]}"
            )
    # The text of a status error holds the reason phrase that Studio sent.
    detail = (
        f"error={type(error).__name__}"
        if isinstance(error, httpx.HTTPStatusError)
        else str(error)
    )
    log.error(f"❌ Error reporting consumption: {detail}")
    raise error


async def report_consumption(
    account: "Account",
    agent_slug: str,
    records: Sequence[BillableConsumption | dict[str, Any]],
    workspace_id: str | None = None,
) -> list[ConsumptionReceipt]:
    """Push billable consumption to Studio; return one receipt per record, in order.

    Raises the httpx error of a transport failure or a whole-batch 400/403,
    like ``send_event``. In local mode every record is accepted without HTTP.

    Tested in tests/test_report_consumption.py
    """
    url, headers, report = _consumption_request(
        account, agent_slug, records, workspace_id
    )
    local_receipts = _local_consumption_receipts(report)
    if local_receipts is not None:
        return local_receipts
    try:
        response = await _async_client().post(
            url, headers=headers, json=report.model_dump(mode="json")
        )
        response.raise_for_status()
    except httpx.HTTPError as error:
        _handle_consumption_error(url, error)
    return _consumption_receipts(report, response)


def report_consumption_sync(
    account: "Account",
    agent_slug: str,
    records: Sequence[BillableConsumption | dict[str, Any]],
    workspace_id: str | None = None,
) -> list[ConsumptionReceipt]:
    """Sync variant of ``report_consumption`` for non-async callers."""
    url, headers, report = _consumption_request(
        account, agent_slug, records, workspace_id
    )
    local_receipts = _local_consumption_receipts(report)
    if local_receipts is not None:
        return local_receipts
    try:
        response = _sync_client().post(
            url, headers=headers, json=report.model_dump(mode="json")
        )
        response.raise_for_status()
    except httpx.HTTPError as error:
        _handle_consumption_error(url, error)
    return _consumption_receipts(report, response)


async def close_httpx_client() -> None:
    """Close the shared async event client, if it was built."""
    client = globals().get("_httpx_client")
    if client is not None and not client.is_closed:
        await client.aclose()


def close_httpx_client_sync() -> None:
    """Close the shared HTTP clients that were built, from sync shutdown hooks."""
    sync_client = globals().get("_sync_httpx_client")
    if sync_client is not None:
        sync_client.close()
    client = globals().get("_httpx_client")
    if client is not None and not client.is_closed:
        try:
            asyncio.run(client.aclose())
        except RuntimeError:
            log.warning("[Send event] Could not close async HTTP client at exit")
