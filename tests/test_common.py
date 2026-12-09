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
from datetime import UTC, datetime
from io import StringIO
from types import SimpleNamespace
from typing import Any

import pytest
from cryptography.hazmat.backends import default_backend
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import Field

from supervaizer.common import (
    STRUCTURED_LOG_FORMAT_ENV,
    ApiError,
    ApiSuccess,
    SvBaseModel,
    _write_structured_log,
    configure_controller_logging,
    decrypt_value,
    encrypt_value,
    log,
    log_access_denied_api,
    log_access_denied_tailscale,
    singleton,
)


def test_sv_base_model() -> None:
    """Test SvBaseModel functionality"""

    class TestModel(SvBaseModel):
        name: str = Field(default="test")
        value: int = Field(default=42)

    model = TestModel()

    # Test to_dict property
    dict_data = model.to_dict
    assert dict_data == {"name": "test", "value": 42}

    # Test to_json property
    json_data = json.loads(model.to_json)
    assert json_data == {"name": "test", "value": 42}


def test_api_success_basic() -> None:
    """Test basic ApiSuccess functionality"""
    success = ApiSuccess(detail={"test": "data"}, message="success message")

    assert success.detail == {"test": "data"}
    assert success.message == "success message"
    assert success.code == "200"  # Default code

    # Verify JSON serialization
    json_data = json.loads(success.json_return)
    assert json_data["detail"] == {"test": "data"}
    assert json_data["message"] == "success message"
    assert json_data["log_message"] == "✅ success message"

    assert repr(success) == "ApiSuccess (success message)"
    json_str = json.dumps({
        "message": "success message",
        "code": "200",
        "detail": {"test": "data"},
        "id": None,
        "log_message": "\u2705 success message",
    })
    assert str(success) == json_str


def test_api_error_basic() -> None:
    """Test basic ApiError functionality"""
    error = ApiError(message="error message", detail={"error": "details"}, code="400")

    assert error.message == "error message"
    assert error.detail == {"error": "details"}
    assert error.code == "400"

    # Verify JSON serialization
    json_data = json.loads(error.json_return)
    assert json_data["message"] == "error message"
    assert json_data["detail"] == {"error": "details"}


def test_api_error_with_exception() -> None:
    """Test ApiError with exception handling"""
    test_exception = ValueError("test error")
    error = ApiError(message="error occurred", exception=test_exception)

    json_data = json.loads(error.json_return)
    assert json_data["message"] == "error occurred"
    assert json_data["exception"]["type"] == "ValueError"
    assert json_data["exception"]["message"] == "test error"
    assert "traceback" in json_data["exception"]


def test_api_success_with_json_string_detail() -> None:
    """Test ApiSuccess with JSON string detail containing escaped quotes"""
    # Test with a JSON string containing escaped quotes
    json_detail = (
        '{"message": "Test \\"quoted\\" message", "data": "value with \\"quotes\\""}'
    )
    success = ApiSuccess(message="success", detail=json_detail)

    # Verify the JSON was properly decoded
    assert success.detail == {
        "object": {
            "message": 'Test "quoted" message',
            "data": 'value with "quotes"',
        }
    }

    # Verify the decoded data is properly re-serialized
    json_data = json.loads(success.json_return)
    assert json_data["detail"]["object"]["message"] == 'Test "quoted" message'
    assert json_data["detail"]["object"]["data"] == 'value with "quotes"'


def test_api_success() -> None:
    """Test ApiSuccess with ID in detail string"""
    detail = '{"id": "123", "data": "test"}'
    success = ApiSuccess(message="success", detail=detail)
    assert success.id == "123"
    assert success.log_message == "✅ success : 123"

    """Test ApiSuccess with empty JSON string"""
    success = ApiSuccess(message="success", detail="{}")
    assert getattr(success, "id", None) is None
    assert success.log_message == "✅ success"

    """Test ApiSuccess with JSON without ID"""
    json_detail: dict[str, str] = {"data": "test"}
    success = ApiSuccess(message="success", detail=json_detail)
    assert success.log_message == "✅ success"

    """Test ApiSuccess with dict detail"""
    detail_dict = {"data": "test"}
    success = ApiSuccess(message="success", detail=detail_dict)
    assert success.log_message == "✅ success"


def test_api_error() -> None:
    """Test ApiError"""
    error = ApiError(message="error message", detail={"error": "details"}, code="400")
    assert error.message == "error message"
    assert error.detail == {"error": "details"}
    assert error.code == "400"

    # Test the dict property
    json_data = error.dict
    assert json_data["message"] == "error message"
    assert json_data["detail"] == {"error": "details"}
    assert json_data["code"] == "400"
    assert json_data["url"] == ""
    assert json_data["payload"] is None

    # Test with an exception that has custom attributes
    class CustomException(Exception):
        def __init__(self) -> None:
            super().__init__()
            self.custom_attr = '{"key": "value"}'
            self.response: Any | None = None

    exc = CustomException()
    error = ApiError(message="error", exception=exc)

    # Verify exception attributes are captured
    assert error.dict["exception"]["attributes"]["custom_attr"] == {"key": "value"}
    assert error.dict["exception"]["type"] == "CustomException"
    assert error.dict["exception"]["message"] == ""

    """Test ApiError with exception containing response"""

    class ResponseException(CustomException):
        def __init__(self, status_code: int, response_text: str) -> None:
            super().__init__()
            self.response = type(
                "Response", (), {"status_code": status_code, "text": response_text}
            )

    # Test with JSON response
    exc = ResponseException(404, '{"error": "not found"}')
    error = ApiError(message="error", exception=exc)
    json_data = json.loads(error.json_return)

    assert error.code == "404"
    assert json_data["exception"]["response"] == {"error": "not found"}

    # Test with non-JSON response
    exc = ResponseException(500, "Internal Server Error")
    error = ApiError(message="error", exception=exc)
    json_data = json.loads(error.json_return)

    assert error.code == "500"
    assert "response" not in json_data["exception"]

    """Test ApiError with empty exception message"""
    error = ApiError(message="error", exception=Exception())
    assert error.log_message == "❌ error : "


def test_configure_controller_logging_outputs_cloud_logging_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Structured logging emits JSON with Cloud Logging severity and queryable fields."""
    monkeypatch.setenv(STRUCTURED_LOG_FORMAT_ENV, "json")
    output = StringIO()
    sink_id = configure_controller_logging("INFO", sink=output)
    try:
        log_access_denied_api("abcdef123456", "/a2a", "invalid key")
    finally:
        log.remove(sink_id)

    payload = json.loads(output.getvalue())
    assert payload["severity"] == "WARNING"
    assert payload["message"] == (
        "[access:api] denied key='***' path='/a2a' reason='invalid key'"
    )
    assert payload["access_type"] == "api"
    assert payload["key_preview"] == "***"
    assert payload["path"] == "/a2a"
    assert payload["reason"] == "invalid key"


def test_write_structured_log_preserves_standard_metadata_and_extra_values() -> None:
    """Structured logs retain metadata when event extras use standard field names."""
    occurred_at = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    output = StringIO()

    _write_structured_log(
        {
            "level": SimpleNamespace(name="INFO"),
            "message": "event published",
            "time": occurred_at,
            "name": "supervaizer.events",
            "module": "event",
            "function": "publish",
            "line": 42,
            "extra": {
                "message": "extra must not replace message",
                "line": 900,
                "request_id": "request-1",
                "occurred_at": occurred_at,
            },
        },
        output,
    )

    assert json.loads(output.getvalue()) == {
        "severity": "INFO",
        "message": "event published",
        "timestamp": "2026-01-02T03:04:05+00:00",
        "logger": "supervaizer.events",
        "module": "event",
        "function": "publish",
        "line": 42,
        "extra_message": "extra must not replace message",
        "extra_line": 900,
        "request_id": "request-1",
        "occurred_at": str(occurred_at),
    }


def test_singleton() -> None:
    """Test singleton decorator"""

    @singleton
    class TestClass:
        def __init__(self) -> None:
            self.value = 0

    # Should return same instance
    instance1 = TestClass()
    instance2 = TestClass()

    assert instance1 is instance2

    # Should share state
    instance1.value = 42
    assert instance2.value == 42


def test_encrypt_decrypt() -> None:
    """Test encryption and decryption of values"""
    # Generate key pair
    private_key = rsa.generate_private_key(
        public_exponent=65537,
        key_size=2048,
        backend=default_backend(),
    )
    public_key = private_key.public_key()

    # Test string
    test_str = "test string"
    encrypted = encrypt_value(test_str, public_key)
    decrypted = decrypt_value(encrypted, private_key)
    assert isinstance(encrypted, str)
    assert isinstance(decrypted, str)
    assert decrypted == test_str

    # Test dict
    test_dict = {"key": "value"}
    encrypted_dict = encrypt_value(json.dumps(test_dict), public_key)
    decrypted_dict = json.loads(decrypt_value(encrypted_dict, private_key))
    assert isinstance(encrypted_dict, str)
    assert isinstance(decrypted_dict, dict)
    assert decrypted_dict == test_dict

    # Test encryption failure
    with pytest.raises(AttributeError, match="object has no attribute"):
        encrypt_value("test", None)

    # Test decryption failure
    with pytest.raises(ValueError, match="Incorrect padding"):
        decrypt_value("invalid", private_key)


def test_sv_base_model_json_conversion() -> None:
    """Test SvBaseModel with datetime serialization using mode='json'"""
    from datetime import datetime

    class ModelWithDateTime(SvBaseModel):
        name: str = Field(default="test")
        timestamp: datetime = Field(
            default_factory=lambda: datetime(2024, 1, 1, 12, 0, 0)
        )

    model = ModelWithDateTime()

    # Test to_dict converts datetime to ISO format string
    dict_data = model.to_dict
    assert dict_data["name"] == "test"
    assert dict_data["timestamp"] == "2024-01-01T12:00:00"
    assert isinstance(
        dict_data["timestamp"], str
    )  # Verify it's a string, not a datetime object

    # Test to_json also handles the datetime correctly
    json_data = json.loads(model.to_json)
    assert json_data["timestamp"] == "2024-01-01T12:00:00"


def test_sv_base_model_with_type_objects() -> None:
    """Test SvBaseModel with type objects in nested structures"""

    class ModelWithTypeObjects(SvBaseModel):
        name: str = Field(default="test")
        payload: dict[str, Any] | None = Field(default=None)

    # Create a model with nested type objects (similar to CaseNodeUpdate)
    model = ModelWithTypeObjects(
        name="test_form",
        payload={
            "supervaizer_form": {
                "question": "Do you want to proceed?",
                "answer": {
                    "fields": [
                        {
                            "name": "Confirm",
                            "description": "Confirm action",
                            "type": bool,  # This is a type object
                            "field_type": "BooleanField",
                            "required": False,
                        },
                        {
                            "name": "Count",
                            "description": "Number of items",
                            "type": int,  # This is a type object
                            "field_type": "IntegerField",
                            "required": True,
                        },
                    ]
                },
            }
        },
    )

    # Test to_dict converts type objects to their string names
    dict_data = model.to_dict
    assert dict_data["name"] == "test_form"
    assert "supervaizer_form" in dict_data["payload"]

    # Verify type objects are converted to strings
    fields = dict_data["payload"]["supervaizer_form"]["answer"]["fields"]
    assert fields[0]["type"] == "bool"  # Not <class 'bool'>
    assert fields[1]["type"] == "int"  # Not <class 'int'>
    assert isinstance(fields[0]["type"], str)
    assert isinstance(fields[1]["type"], str)

    # Verify the rest of the data is intact
    assert fields[0]["name"] == "Confirm"
    assert fields[0]["field_type"] == "BooleanField"
    assert fields[1]["required"] is True

    # Test that to_json also works correctly
    json_str = model.to_json
    json_data = json.loads(json_str)
    json_fields = json_data["payload"]["supervaizer_form"]["answer"]["fields"]
    assert json_fields[0]["type"] == "bool"
    assert json_fields[1]["type"] == "int"


@pytest.mark.parametrize("value", ["", "x" * 15, "x" * 16, "x" * 17, "é" * 8])
def test_encrypt_decrypt_preserves_values_at_block_boundaries(value: str) -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

    encrypted = encrypt_value(value, private_key.public_key())

    assert decrypt_value(encrypted, private_key) == value


@pytest.mark.parametrize("key", ["q7", "abcdef", "abcdef123456"])
def test_denied_api_requests_never_log_key_material(key: str) -> None:
    output = StringIO()
    sink_id = configure_controller_logging("INFO", sink=output)
    try:
        log_access_denied_api(key, "/a2a", "invalid key")
    finally:
        log.remove(sink_id)

    assert key not in output.getvalue()
    assert "abcdef" not in output.getvalue()


@pytest.mark.parametrize("key", [None, ""])
def test_denied_api_request_logs_absent_key_without_key_material(
    key: str | None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(STRUCTURED_LOG_FORMAT_ENV, "json")
    output = StringIO()
    sink_id = configure_controller_logging("INFO", sink=output)
    try:
        log_access_denied_api(key, "/a2a", "invalid key")
    finally:
        log.remove(sink_id)

    assert json.loads(output.getvalue())["key_preview"] == "<none>"


def test_singleton_forwards_constructor_arguments() -> None:
    @singleton
    class ConfiguredService:
        def __init__(self, name: str, *, port: int) -> None:
            self.name = name
            self.port = port

    service = ConfiguredService("worker", port=8080)

    assert service.name == "worker"
    assert service.port == 8080
    assert ConfiguredService("other", port=9000) is service


def test_structured_logging_filters_below_configured_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STRUCTURED_LOG_FORMAT_ENV, "json")
    output = StringIO()
    sink_id = configure_controller_logging("ERROR", sink=output)
    try:
        log.warning("skip this warning")
        log.error("keep this error")
    finally:
        log.remove(sink_id)

    records = [json.loads(line) for line in output.getvalue().splitlines()]
    assert [(record["severity"], record["message"]) for record in records] == [
        ("ERROR", "keep this error")
    ]


def test_text_logging_filters_below_configured_level(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv(STRUCTURED_LOG_FORMAT_ENV, raising=False)
    output = StringIO()
    sink_id = configure_controller_logging("ERROR", sink=output)
    try:
        log.warning("skip this warning")
        log.error("keep this error")
    finally:
        log.remove(sink_id)

    assert "skip this warning" not in output.getvalue()
    assert "keep this error" in output.getvalue()


def test_api_error_default_code_is_empty() -> None:
    error = ApiError(message="failed")

    assert error.dict["code"] == ""


def test_tailscale_denial_logs_request_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv(STRUCTURED_LOG_FORMAT_ENV, "json")
    output = StringIO()
    sink_id = configure_controller_logging("INFO", sink=output)
    try:
        log_access_denied_tailscale("100.64.0.1", "/manage", "outside network")
    finally:
        log.remove(sink_id)

    record = json.loads(output.getvalue())
    assert record["severity"] == "WARNING"
    assert record["message"] == (
        "[access:tailscale] denied ip='100.64.0.1' path='/manage' reason='outside network'"
    )
    assert record["access_type"] == "tailscale"
    assert record["ip"] == "100.64.0.1"
    assert record["path"] == "/manage"
    assert record["reason"] == "outside network"


def test_api_error_excludes_private_and_callable_exception_attributes() -> None:
    class JsonCallable:
        def __call__(self) -> None:
            pass

        def __str__(self) -> str:
            return '{"secret": true}'

    class CustomException(Exception):
        def __init__(self) -> None:
            super().__init__("failure")
            self.__private__ = '{"secret": true}'
            self.handler = JsonCallable()
            self.context = '{"visible": true}'

    error = ApiError(message="error", exception=CustomException())

    assert error.dict["exception"]["attributes"] == {"context": {"visible": True}}


def test_api_error_serializes_request_payload() -> None:
    payload = {"action": "submit", "details": {"attempt": 2}}
    error = ApiError(message="request failed", payload=payload)

    assert json.loads(error.json_return)["payload"] == payload
