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


import json
import threading

import httpx
import pytest
from httpx import ConnectError, Headers, HTTPStatusError, ReadError, Request, Response
from pytest_mock import MockerFixture

from supervaizer import Account, ApiSuccess, account_service
from supervaizer.account_service import send_event, send_event_sync
from supervaizer.common import SvBaseModel
from supervaizer.event import Event
from supervaizer.server import Server

from . import AUTH_ERROR_RESPONSE, WAKEUP_EVENT_RESPONSE


def test_send_event_sync_logs_http_exception_details(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    response = Response(
        503,
        json={"message": "service unavailable"},
        request=Request("POST", "https://studio.test/events"),
    )
    mocker.patch(
        "supervaizer.account_service._sync_httpx_client.post", return_value=response
    )
    logger = mocker.patch("supervaizer.account_service.log")

    with pytest.raises(HTTPStatusError):
        send_event_sync(account_fixture, server_fixture, event_fixture)

    messages = [str(call.args[0]) for call in logger.error.call_args_list]
    assert any(
        "status=503" in message and "error=HTTPStatusError" in message
        for message in messages
    )
    assert all("service unavailable" not in message for message in messages)


@pytest.mark.parametrize("asynchronous", [False, True])
@pytest.mark.asyncio
async def test_event_http_error_logs_usable_redacted_curl_and_url(
    asynchronous: bool,
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    response = Response(503, request=Request("POST", "https://studio.test/events"))
    client = "_httpx_client" if asynchronous else "_sync_httpx_client"
    mocker.patch(f"supervaizer.account_service.{client}.post", return_value=response)
    logger = mocker.patch("supervaizer.account_service.log")

    with pytest.raises(HTTPStatusError):
        if asynchronous:
            await send_event(account_fixture, server_fixture, event_fixture)
        else:
            send_event_sync(account_fixture, server_fixture, event_fixture)

    warnings = [str(call.args[0]) for call in logger.warning.call_args_list]
    errors = [str(call.args[0]) for call in logger.error.call_args_list]
    assert any(
        f"curl -X 'POST' '{account_fixture.url_event}'" in msg for msg in warnings
    )
    assert any(account_fixture.url_event in msg for msg in errors)


@pytest.mark.parametrize(
    "field_name", ["token", "refresh_token", "id_token", "custom-auth-token"]
)
def test_redact_generic_and_qualified_token_fields(field_name: str) -> None:
    payload = {"job": {"metadata": {field_name: "credential", "state": "done"}}}

    assert account_service._redact_sensitive_value(payload) == {
        "job": {"metadata": {field_name: "***", "state": "done"}}
    }


@pytest.mark.parametrize(
    ("header", "value", "redacted"),
    [
        ("Authorization", "Bearer first second", "Bearer ***"),
        ("Proxy-Authorization", "Basic first second", "Basic ***"),
        ("X-API-Key", "first second", "***"),
        ("Secret", "first second", "***"),
        ("X-Request-ID", "request-1", "request-1"),
    ],
)
def test_event_curl_redacts_credentials(header: str, value: str, redacted: str) -> None:
    curl = account_service._event_curl(
        "https://studio.example.test/events", {header: value}
    )

    assert f"{header}: {redacted}" in curl
    if header != "X-Request-ID":
        assert "first" not in curl
        assert "second" not in curl


@pytest.mark.parametrize(
    "field_name", ["x-api-key", "Authorization", "proxy_authorization", "secret"]
)
def test_redact_credentials_in_nested_event_payloads(field_name: str) -> None:
    payload = {"records": [{field_name: "credential", "state": "done"}]}

    assert account_service._redact_sensitive_value(payload) == {
        "records": [{field_name: "***", "state": "done"}]
    }


@pytest.mark.asyncio
async def test_send_event_success(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    # Patch the method on the client instance used in account_service
    mock_post = mocker.patch(
        "supervaizer.account_service._httpx_client.post",
        new=mocker.AsyncMock(),
    )
    mock_post.return_value.status_code = 200
    mock_post.return_value.text = json.dumps(WAKEUP_EVENT_RESPONSE)
    mock_post.return_value.raise_for_status = mocker.Mock()

    result = await send_event(
        account=account_fixture, sender=server_fixture, event=event_fixture
    )

    mock_post.assert_called_once_with(
        account_fixture.url_event,
        headers=account_fixture.api_headers,
        json=SvBaseModel.serialize_value(event_fixture.payload),
    )
    assert isinstance(result, ApiSuccess)
    assert result.message == f"POST Event {event_fixture.type.name} sent"
    assert result.detail == {"object": WAKEUP_EVENT_RESPONSE}


@pytest.mark.asyncio
async def test_send_event_auth_error(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    mock_post = mocker.patch(
        "supervaizer.account_service._httpx_client.post",
        new=mocker.AsyncMock(),
    )

    # Create a mock response that raises HTTPStatusError when raise_for_status is called
    mock_response = mocker.Mock()
    mock_response.status_code = 403
    mock_response.text = str(AUTH_ERROR_RESPONSE)
    mock_response.headers = Headers({"X-Request-ID": "req-123"})

    error = HTTPStatusError(
        "403 Client Error: Forbidden for url",
        request=mocker.Mock(),
        response=mock_response,
    )
    mock_response.raise_for_status.side_effect = error
    mock_post.return_value = mock_response

    mock_log = mocker.patch("supervaizer.account_service.log")
    with pytest.raises(HTTPStatusError, match="403 Client Error: Forbidden for url"):
        await send_event(
            account=account_fixture, sender=server_fixture, event=event_fixture
        )

    errors = [str(call.args[0]) for call in mock_log.error.call_args_list]
    assert any("status=403 request_id='req-123'" in msg for msg in errors)


@pytest.mark.asyncio
async def test_send_event_url_error(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    mock_post = mocker.patch(
        "supervaizer.account_service._httpx_client.post",
        new=mocker.AsyncMock(),
    )
    mock_post.side_effect = ConnectError("HTTPSConnectionPool(host='...")

    with pytest.raises(ConnectError, match="HTTPSConnectionPool"):
        await send_event(
            account=account_fixture, sender=server_fixture, event=event_fixture
        )


def test_send_event_sync_success(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    mock_post = mocker.patch("supervaizer.account_service._sync_httpx_client.post")
    mock_log = mocker.patch("supervaizer.account_service.log")
    mock_post.return_value.status_code = 200
    mock_post.return_value.text = json.dumps(WAKEUP_EVENT_RESPONSE)
    mock_post.return_value.raise_for_status = mocker.Mock()

    result = send_event_sync(
        account=account_fixture, sender=server_fixture, event=event_fixture
    )

    mock_post.assert_called_once_with(
        account_fixture.url_event,
        headers=account_fixture.api_headers,
        json=SvBaseModel.serialize_value(event_fixture.payload),
    )
    assert isinstance(result, ApiSuccess)
    assert result.message == f"POST Event {event_fixture.type.name} sent"
    success_messages = [str(call.args[0]) for call in mock_log.success.call_args_list]
    assert any(
        f"Event {event_fixture.type.name} sent" in message
        for message in success_messages
    )


def test_send_event_sync_auth_error(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    mock_post = mocker.patch("supervaizer.account_service._sync_httpx_client.post")
    mock_response = mocker.Mock()
    mock_response.status_code = 403
    mock_response.text = str(AUTH_ERROR_RESPONSE)
    mock_response.headers = Headers({"X-Request-ID": "req-123"})

    error = HTTPStatusError(
        "403 Client Error: Forbidden for url",
        request=mocker.Mock(),
        response=mock_response,
    )
    mock_response.raise_for_status.side_effect = error
    mock_post.return_value = mock_response

    mock_log = mocker.patch("supervaizer.account_service.log")
    with pytest.raises(HTTPStatusError, match="403 Client Error: Forbidden for url"):
        send_event_sync(
            account=account_fixture, sender=server_fixture, event=event_fixture
        )

    errors = [str(call.args[0]) for call in mock_log.error.call_args_list]
    assert any("status=403 request_id='req-123'" in msg for msg in errors)


def test_send_event_sync_url_error(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    mock_post = mocker.patch("supervaizer.account_service._sync_httpx_client.post")
    mock_post.side_effect = ConnectError("HTTPSConnectionPool(host='...")

    with pytest.raises(ConnectError, match="HTTPSConnectionPool"):
        send_event_sync(
            account=account_fixture, sender=server_fixture, event=event_fixture
        )


def test_send_event_sync_preserves_read_error_without_response(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    error = ReadError("connection lost while reading")
    mocker.patch(
        "supervaizer.account_service._sync_httpx_client.post", side_effect=error
    )

    with pytest.raises(ReadError) as raised:
        send_event_sync(account_fixture, server_fixture, event_fixture)

    assert raised.value is error


@pytest.mark.parametrize("request_id", [None, "r" * 81])
def test_send_event_sync_keeps_http_error_without_exposing_response_headers(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
    request_id: str | None,
) -> None:
    headers = {"X-Private-Token": "do-not-log-this"}
    if request_id is not None:
        headers["X-Request-ID"] = request_id
    response = Response(
        503, headers=headers, request=Request("POST", "https://studio.test")
    )
    mocker.patch(
        "supervaizer.account_service._sync_httpx_client.post", return_value=response
    )
    logger = mocker.patch("supervaizer.account_service.log")

    with pytest.raises(HTTPStatusError) as raised:
        send_event_sync(account_fixture, server_fixture, event_fixture)

    assert raised.value.response is response
    messages = [str(call.args[0]) for call in logger.error.call_args_list]
    expected_id = (
        f"request_id_chars={len(request_id)}"
        if request_id
        else "request_id='unavailable'"
    )
    assert any(f"status=503 {expected_id}" in message for message in messages)
    assert all("do-not-log-this" not in message for message in messages)


def test_send_event_sync_logs_no_payload_on_http_error(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
) -> None:
    event_fixture.details = {"job_id": "job-123", "api_key": "secret-value"}
    response = Response(503, request=Request("POST", "https://studio.test/events"))
    mocker.patch(
        "supervaizer.account_service._sync_httpx_client.post", return_value=response
    )
    logger = mocker.patch("supervaizer.account_service.log")

    with pytest.raises(HTTPStatusError):
        send_event_sync(account_fixture, server_fixture, event_fixture)

    messages = [str(call.args[0]) for call in logger.error.call_args_list]
    assert any("job=job-123" in message for message in messages)
    assert all("secret-value" not in message for message in messages)
    assert all("api_key" not in message for message in messages)


def test_send_event_sync_local_mode_skips_http(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    mock_post = mocker.patch("supervaizer.account_service._sync_httpx_client.post")

    result = send_event_sync(
        account=account_fixture, sender=server_fixture, event=event_fixture
    )

    assert isinstance(result, ApiSuccess)
    assert result.message == f"Event {event_fixture.type.name} skipped (local mode)"
    mock_post.assert_not_called()


@pytest.mark.asyncio
async def test_send_event_local_mode_skips_http(
    account_fixture: Account,
    event_fixture: Event,
    server_fixture: Server,
    mocker: MockerFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SUPERVAIZER_LOCAL_MODE", "true")
    mock_log = mocker.patch("supervaizer.account_service.log")
    mock_post = mocker.patch(
        "supervaizer.account_service._httpx_client.post",
        new=mocker.AsyncMock(),
    )

    result = await send_event(
        account=account_fixture, sender=server_fixture, event=event_fixture
    )

    assert isinstance(result, ApiSuccess)
    assert result.message == f"Event {event_fixture.type.name} skipped (local mode)"
    mock_post.assert_not_called()
    debug_messages = [str(call.args[0]) for call in mock_log.debug.call_args_list]
    assert any(
        f"Local mode — skipping {event_fixture.type.name}" in message
        for message in debug_messages
    )


@pytest.mark.asyncio
async def test_close_httpx_client_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeAsyncClient:
        is_closed = False

        def __init__(self) -> None:
            self.close_calls = 0

        async def aclose(self) -> None:
            self.close_calls += 1
            self.is_closed = True

    fake_async_client = FakeAsyncClient()
    monkeypatch.setattr(account_service, "_httpx_client", fake_async_client)

    await account_service.close_httpx_client()
    await account_service.close_httpx_client()

    assert fake_async_client.close_calls == 1


def test_close_httpx_client_sync_is_idempotent(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeAsyncClient:
        is_closed = False

        def __init__(self) -> None:
            self.close_calls = 0

        async def aclose(self) -> None:
            self.close_calls += 1
            self.is_closed = True

    class FakeSyncClient:
        def __init__(self) -> None:
            self.close_calls = 0

        def close(self) -> None:
            self.close_calls += 1

    fake_async_client = FakeAsyncClient()
    fake_sync_client = FakeSyncClient()
    monkeypatch.setattr(account_service, "_httpx_client", fake_async_client)
    monkeypatch.setattr(account_service, "_sync_httpx_client", fake_sync_client)

    account_service.close_httpx_client_sync()
    account_service.close_httpx_client_sync()

    assert fake_async_client.close_calls == 1
    assert fake_sync_client.close_calls == 2


def test_the_shared_sync_client_is_built_once_across_threads(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delattr(account_service, "_sync_httpx_client", raising=False)
    barrier = threading.Barrier(8)
    clients: list[httpx.Client] = []

    def build() -> None:
        barrier.wait()
        clients.append(account_service._sync_client())

    threads = [threading.Thread(target=build) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    try:
        assert len({id(client) for client in clients}) == 1
    finally:
        clients[0].close()
