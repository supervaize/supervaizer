# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Logging interface of the embeddable core.

Core modules log through ``log``, a thin proxy to one backend. The default
backend is the standard library ``logging`` module, so the core imports no
third-party logging library. The server runtime installs the loguru backend
(see ``supervaizer.logging_loguru``), so server installs keep today's output.

The proxy hands out the attributes of the backend itself. The backend method
runs in the caller's frame, so loguru still records the caller's module,
function and line. Backend-specific methods such as ``log.add`` exist only when
the backend has them. Other backends fail with ``AttributeError``.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any, Protocol


class CoreLogger(Protocol):
    """The logging methods that core modules may call.

    Messages use loguru's ``{}`` placeholders: ``log.error("x={}", value)``.
    """

    def debug(self, message: str, *args: Any, **kwargs: Any) -> None: ...

    def info(self, message: str, *args: Any, **kwargs: Any) -> None: ...

    def success(self, message: str, *args: Any, **kwargs: Any) -> None: ...

    def warning(self, message: str, *args: Any, **kwargs: Any) -> None: ...

    def error(self, message: str, *args: Any, **kwargs: Any) -> None: ...

    def exception(self, message: str, *args: Any, **kwargs: Any) -> None: ...

    def bind(self, **extra: Any) -> CoreLogger: ...

    def opt(self, *, exception: bool | BaseException | None = None) -> CoreLogger: ...


class StdlibLogger:
    """Default backend: forwards to the standard library ``logging`` module."""

    def __init__(
        self,
        logger: logging.Logger,
        extra: Mapping[str, Any] | None = None,
        exception: bool | BaseException | None = None,
    ) -> None:
        self._logger = logger
        self._extra: dict[str, Any] = dict(extra or {})
        self._exception = exception

    def _emit(
        self,
        level: int,
        message: str,
        args: tuple[Any, ...],
        kwargs: dict[str, Any],
        exception: bool | BaseException | None = None,
    ) -> None:
        if not self._logger.isEnabledFor(level):
            return
        text = message.format(*args, **kwargs) if args or kwargs else message
        # Extra keys live under one name: the standard library rejects keys
        # that clash with LogRecord attributes, such as "module".
        self._logger.log(
            level,
            text,
            exc_info=exception or self._exception or None,
            extra={"supervaizer_extra": dict(self._extra)},
            stacklevel=3,
        )

    def debug(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._emit(logging.DEBUG, message, args, kwargs)

    def info(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._emit(logging.INFO, message, args, kwargs)

    def success(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._emit(logging.INFO, message, args, kwargs)

    def warning(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._emit(logging.WARNING, message, args, kwargs)

    def error(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._emit(logging.ERROR, message, args, kwargs)

    def exception(self, message: str, *args: Any, **kwargs: Any) -> None:
        self._emit(logging.ERROR, message, args, kwargs, exception=True)

    def bind(self, **extra: Any) -> StdlibLogger:
        return StdlibLogger(self._logger, self._extra | extra, self._exception)

    def opt(self, *, exception: bool | BaseException | None = None) -> StdlibLogger:
        return StdlibLogger(self._logger, self._extra, exception)


_backend: CoreLogger = StdlibLogger(logging.getLogger("supervaizer"))
_server_install = False


def set_log_backend(backend: CoreLogger) -> None:
    """Replace the logging backend used by every core module."""
    global _backend
    _backend = backend


def mark_server_install() -> None:
    """Record that the ``supervaizer`` package itself runs in this process.

    ``import supervaizer`` calls it. A vendored copy of the core never does, so
    ``is_server_install`` is False there.
    """
    global _server_install
    _server_install = True


def is_server_install() -> bool:
    """True in a server install, False in an embedded copy of the core.

    Core modules keep process-wide side effects, such as the ``httpx`` log
    level, behind this flag so that an embedded copy has none.
    """
    return _server_install


class _LogProxy:
    def __getattr__(self, name: str) -> Any:
        return getattr(_backend, name)


log: Any = _LogProxy()
