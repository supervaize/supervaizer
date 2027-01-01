# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from __future__ import annotations

import base64
import builtins
import json
import os
import re
import sys
import traceback
from collections.abc import Callable
from typing import Any, TextIO, TypeVar, cast

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from pydantic import BaseModel, ValidationError

from .logging_interface import log

T = TypeVar("T")
ModelT = TypeVar("ModelT", bound=BaseModel)
STRUCTURED_LOG_FORMAT_ENV = "SUPERVAIZER_LOG_FORMAT"
STRUCTURED_LOG_FORMAT_JSON = "json"
_DEFAULT_LOG_FORMAT = (
    "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green>|"
    "<level> {level}</level> | <level>{message}</level>"
)


def structured_logging_enabled() -> bool:
    """Return whether Supervaizer should emit newline-delimited JSON logs."""
    return (
        os.getenv(STRUCTURED_LOG_FORMAT_ENV, "").strip().lower()
        == STRUCTURED_LOG_FORMAT_JSON
    )


def configure_controller_logging(
    log_level: str,
    *,
    sink: TextIO = sys.stderr,
) -> int:
    """Configure Supervaizer controller logs for local text or Cloud Logging JSON.

    Server only: it replaces the sinks of the loguru backend. An embedded copy of
    the core keeps the logging setup of its host.
    """
    if not (hasattr(log, "add") and hasattr(log, "remove")):
        raise RuntimeError(
            "configure_controller_logging is server-only: it needs the loguru "
            "backend of the server install (`import supervaizer`). In an embedded "
            "copy, configure the standard library `supervaizer` logger instead."
        )
    log.remove()
    if structured_logging_enabled():
        return log.add(
            lambda message: _write_structured_log(
                cast(dict[str, Any], message.record),
                sink,
            ),
            level=log_level,
        )
    return log.add(
        sink,
        colorize=True,
        format=_DEFAULT_LOG_FORMAT,
        level=log_level,
        diagnose=False,  # a traceback must not print the values of variables
    )


def _write_structured_log(record: dict[str, Any], sink: TextIO) -> None:
    payload: dict[str, Any] = {
        "severity": record["level"].name,
        "message": record["message"],
        "timestamp": record["time"].isoformat(),
        "logger": record["name"],
        "module": record["module"],
        "function": record["function"],
        "line": record["line"],
    }
    for key, value in record["extra"].items():
        target_key = key if key not in payload else f"extra_{key}"
        payload[target_key] = value
    sink.write(json.dumps(payload, default=str, separators=(",", ":")) + "\n")
    sink.flush()


def is_local_mode() -> bool:
    """Check if running in local test mode."""
    return os.environ.get("SUPERVAIZER_LOCAL_MODE", "").lower() == "true"


class SvBaseModel(BaseModel):
    """
    Base model for all Supervaize models.
    """

    @staticmethod
    def serialize_value(value: Any) -> Any:
        """Recursively serialize values for JSON-compatible output.

        Converts type objects to their name and datetime values to ISO-8601 strings.
        Dicts and lists are processed recursively. Used by ``to_dict``, job/case
        ``registration_info`` metadata, and ``send_event`` HTTP bodies.
        """
        from datetime import datetime

        if isinstance(value, type):
            return value.__name__
        elif isinstance(value, datetime):
            return value.isoformat()
        elif isinstance(value, dict):
            return {k: SvBaseModel.serialize_value(v) for k, v in value.items()}
        elif isinstance(value, (list, tuple)):
            return [SvBaseModel.serialize_value(item) for item in value]
        else:
            return value

    @property
    def to_dict(self) -> dict[str, Any]:
        """
        Convert the model to a dictionary.

        Note: Handles datetime serialization and type objects by converting them
        to their string representation.
        """
        # Use mode="python" to avoid Pydantic's JSON serialization errors with type objects
        # Then post-process to handle type objects and datetimes
        data = self.model_dump(mode="python")
        return self.serialize_value(data)

    @property
    def to_json(self) -> str:
        return json.dumps(self.to_dict)


class RestoreError(ValueError):
    """A stored record does not validate.

    The text names each field and its error type, never a stored value: a record
    can hold an API key.
    """

    def __init__(self, problems: list[str]) -> None:
        super().__init__("; ".join(problems))
        self.problems = problems


def restore_model(cls: type[ModelT], stored: Any) -> ModelT:
    """Validate a stored record as ``cls`` without the custom ``__init__`` of ``cls``.

    Raises:
        RestoreError: when the record does not validate.
    """
    if not isinstance(stored, dict):
        raise RestoreError(["record: dict_type"])
    model = cls.__new__(cls)
    try:
        BaseModel.__init__(model, **stored)
    except ValidationError as error:
        # The text of a pydantic error quotes the values: take the type only.
        raise RestoreError([
            f"{'.'.join(map(str, item['loc'])) or 'record'}: {item['type']}"
            for item in error.errors()
        ]) from None
    return model


def restore_list(restore: Callable[[Any], T], field: str, stored: Any) -> list[T]:
    """Restore each record of the list ``field``.

    Raises:
        RestoreError: with the position of the first record that does not validate.
    """
    if not isinstance(stored, list):
        raise RestoreError([f"{field}: list_type"])
    restored = []
    for position, record in enumerate(stored):
        try:
            restored.append(restore(record))
        except RestoreError as error:
            raise RestoreError([
                f"{field}.{position}.{problem}" for problem in error.problems
            ]) from None
    return restored


def payload_bytes(value: Any) -> int:
    """Size of ``value`` as a JSON body: what a log says in place of its text."""
    text = json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str)
    return len(text.encode("utf-8", errors="replace"))


class ApiResult:
    def __init__(self, message: str, detail: dict[str, Any] | None, code: str) -> None:
        self.message = message
        self.code = str(code)
        self.detail = detail

    def __str__(self) -> str:
        return f"{self.json_return}"

    def __repr__(self) -> str:
        return f"{self.__class__.__name__} ({self.message})"

    @property
    def dict(self) -> dict[str, Any]:
        return {key: value for key, value in self.__dict__.items()}

    @property
    def json_return(self) -> str:
        return json.dumps(self.dict)


# The id of an answer of Studio is a short token. Anything else can be quoted text.
_PLAIN_ID = re.compile(r"[A-Za-z0-9._:-]{1,80}")


def _loggable_id(value: Any) -> str:
    """Return the id as a log field, or only its length when it is not a plain id."""
    if isinstance(value, str) and _PLAIN_ID.fullmatch(value):
        return value
    return f"<id_chars={len(str(value))}>"


class ApiSuccess(ApiResult):
    """
    ApiSuccess is a class that extends ApiResult.
    It is used to return a success response from the API.

    If the detail is a string, it is decoded with the standard library ``json.loads``
    and returned as ``{"object": <decoded JSON object>}``. Numbers follow standard
    JSON: ``0.1`` is a ``float``. A string that is not a valid JSON object raises
    ``json.JSONDecodeError`` (or ``AttributeError`` for JSON that is not an object).
    If the detail is a dictionary, it is used as is.
    """

    def __init__(
        self, message: str, detail: dict[str, Any] | str | None, code: int = 200
    ) -> None:
        log_message = "✅ "
        if isinstance(detail, str):
            decoded = json.loads(detail)
            detail = {"object": decoded}
            id = decoded.get("id") or None
            if id is not None:
                log_message += f"{message} : {_loggable_id(id)}"
            else:
                log_message += f"{message}"
        else:
            id = None
            log_message += f"{message}"

        super().__init__(
            message=message,
            detail=detail,
            code=str(code),
        )
        self.id: str | None = id
        self.log_message = log_message
        log.debug(f"[API Success] {self.log_message}")


class ApiError(ApiResult):
    """
    ApiError is a class that extends ApiResult.
    It can be used to return an error response from the API.
    Note : not really useful for the moment, as API errors raise exception.
    """

    def __init__(
        self,
        message: str,
        code: str = "",
        detail: dict[str, Any] | None = None,
        exception: Exception | None = None,
        url: str = "",
        payload: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, detail, code)
        self.exception = exception
        self.url = url
        self.payload = payload
        self.log_message = f"❌ {message} : {self.exception}"

    def __str__(self) -> str:
        """Text for logs and messages: sizes, no payload and no response body.

        ``payload``, ``dict`` and ``json_return`` keep both.
        """
        result = self.dict
        payload = result.pop("payload")
        if payload is not None:
            result["payload_bytes"] = payload_bytes(payload)
        result.get("exception", {}).pop("response", None)
        return json.dumps(result, default=str)

    @property
    def dict(self) -> dict[str, Any]:
        if self.exception:
            exception_dict = self._exception_dict()

        result = self._result_dict()
        if self.exception:
            result["exception"] = exception_dict
        return result

    def _exception_dict(self) -> builtins.dict[str, Any]:
        """Serialize exception details while preserving API error side effects."""
        exception = self.exception
        assert exception is not None
        exception_dict: builtins.dict[str, Any] = {
            "type": type(exception).__name__,
            "message": str(exception),
            "traceback": traceback.format_exc(),
            "attributes": {},
        }
        self._add_exception_response(exception, exception_dict)
        self._add_exception_attributes(exception, exception_dict)
        return exception_dict

    def _add_exception_response(
        self,
        exception: Exception,
        exception_dict: builtins.dict[str, Any],
    ) -> None:
        """Add a JSON response body and preserve its status-code override."""
        exception_data = cast(Any, exception)
        if response := hasattr(exception, "response") and exception_data.response:
            self.code = str(response.status_code) or ""
            try:
                response_text = exception_data.response.text
                exception_dict["response"] = json.loads(response_text)
            except json.JSONDecodeError:
                pass

    def _add_exception_attributes(
        self,
        exception: Exception,
        exception_dict: builtins.dict[str, Any],
    ) -> None:
        """Add non-empty, JSON-decodable exception attributes."""
        for attr in dir(exception):
            try:
                if (
                    not attr.startswith("__")
                    and not callable(attribute := getattr(exception, attr))
                    and getattr(exception, attr)
                ):
                    exception_dict["attributes"][attr] = json.loads(str(attribute))
            except Exception:
                pass

    def _result_dict(self) -> builtins.dict[str, Any]:
        """Build the non-exception portion of an API error payload."""
        return {
            "message": self.message,
            "code": self.code,
            "url": self.url,
            "payload": self.payload,
            "detail": self.detail,
        }


def log_access_denied_tailscale(ip: str, path: str, reason: str) -> None:
    """Log a Tailscale access denial with structured fields."""
    log.bind(access_type="tailscale", ip=ip, path=path, reason=reason).warning(
        f"[access:tailscale] denied ip={ip!r} path={path!r} reason={reason!r}"
    )


def log_access_denied_api(key: str | None, path: str, reason: str) -> None:
    """Log an API-key access denial without exposing the key."""
    key_preview = "***" if key else "<none>"
    log.bind(
        access_type="api",
        key_preview=key_preview,
        path=path,
        reason=reason,
    ).warning(
        f"[access:api] denied key={key_preview!r} path={path!r} reason={reason!r}"
    )


def singleton(cls: type[T]) -> Callable[..., T]:
    """Decorator to create a singleton class"""
    instances: dict[type[T], T] = {}

    def get_instance(*args: Any, **kwargs: Any) -> T:
        if cls not in instances:
            instances[cls] = cls(*args, **kwargs)
        return instances[cls]

    return get_instance


def encrypt_value(value_to_encrypt: str, public_key: rsa.RSAPublicKey) -> str:
    """Encrypt using hybrid RSA+AES encryption to handle messages of any size.

    Raises:
        ValueError: If encryption fails
    """

    aes_key = os.urandom(32)  # 256-bit key
    iv = os.urandom(16)

    encrypted_key = public_key.encrypt(
        aes_key,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )

    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    encryptor = cipher.encryptor()

    value_bytes = value_to_encrypt.encode("utf-8")
    pad_length = 16 - (len(value_bytes) % 16)
    value_bytes += bytes([pad_length]) * pad_length

    encrypted_data = encryptor.update(value_bytes) + encryptor.finalize()

    combined = encrypted_key + iv + encrypted_data

    return base64.b64encode(combined).decode("utf-8")


def decrypt_value(encrypted_value: str, private_key: rsa.RSAPrivateKey) -> str:
    """Decrypt using hybrid RSA+AES decryption.

    Raises:
        ValueError: If decryption fails
    """

    if not encrypted_value:
        raise ValueError("Empty encrypted value")

    encrypted_value = encrypted_value.strip()

    try:
        combined = base64.b64decode(encrypted_value)
    except Exception as e:
        raise ValueError(f"Base64 decode failed: {e!s}")

    if len(combined) < 272:
        raise ValueError(
            f"Invalid encrypted data structure: too short ({len(combined)} bytes)"
        )

    # Extract components - first 256 bytes are RSA encrypted key
    encrypted_key = combined[:256]  # RSA-2048 output is 256 bytes
    iv = combined[256:272]  # 16 bytes IV
    encrypted_data = combined[272:]  # Rest is encrypted data

    aes_key = private_key.decrypt(
        encrypted_key,
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )

    cipher = Cipher(algorithms.AES(aes_key), modes.CBC(iv))
    decryptor = cipher.decryptor()

    decrypted_padded = decryptor.update(encrypted_data) + decryptor.finalize()

    pad_length = decrypted_padded[-1]
    decrypted = decrypted_padded[:-pad_length]

    return decrypted.decode("utf-8")
