# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Exchange a one-time pairing code for a controller credential.

Nothing here logs or stores anything: the request holds the code and the answer
holds the credential. The host stores the result.
"""

from __future__ import annotations

import httpx
from pydantic import Field, SecretStr, ValidationError, field_validator

from ..account import Account
from ..contracts import ContractModel, WorkspaceAuthorizationSettings
from .errors import require_secure_url

PAIR_PATH = "/api/v1/controllers/pair/"


class PairingError(RuntimeError):
    """The exchange failed. ``status_code`` is None without an HTTP answer."""

    def __init__(self, message: str, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code


class PairingResult(ContractModel):
    """What Studio returns for a code. ``token`` is the controller credential."""

    token: SecretStr = Field(min_length=1)
    server_id: str = Field(min_length=1)
    workspace: str = Field(min_length=1)
    api_url: str = Field(min_length=1)
    ws_url: str = Field(min_length=1)
    jwt_issuer: str = Field(min_length=1)
    jwks_url: str = Field(min_length=1)

    # These URLs carry the credential or the keys that verify Studio tokens.
    @field_validator("api_url", "jwks_url")
    @classmethod
    def _https(cls, url: str) -> str:
        return require_secure_url(url, scheme="https", plain_scheme="http", name="URL")

    @field_validator("ws_url")
    @classmethod
    def _wss(cls, url: str) -> str:
        return require_secure_url(url, scheme="wss", plain_scheme="ws", name="ws_url")

    def account(self) -> Account:
        """The ``Account`` that makes HTTPS calls with the controller credential."""
        account = Account(
            workspace_id=self.workspace,
            api_key=self.token.get_secret_value(),
            api_url=self.api_url,
        )
        account.require_job_revision()
        return account

    def workspace_authorization(self) -> WorkspaceAuthorizationSettings:
        """Token settings. Registration adds the audience that Studio returns."""
        return WorkspaceAuthorizationSettings(
            enabled=True, issuer=self.jwt_issuer, jwks_url=self.jwks_url
        )


async def pair(
    api_url: str,
    code: str,
    *,
    client_name: str,
    client_version: str,
    label: str | None = None,
    timeout: float = 30.0,
) -> PairingResult:
    """Exchange ``code`` for a controller credential. The code works once.

    Args:
        api_url: Studio base URL. HTTPS, or HTTP on localhost.
        code: The pairing code that Studio showed.
        client_name: Name of this controller software.
        client_version: Its version. Studio may require a minimum.
        label: Optional text that Studio shows for this controller.

    Raises:
        PairingError: no answer, a refusal, or an answer without every field.
    """
    require_secure_url(api_url, scheme="https", plain_scheme="http", name="api_url")
    payload = {
        "code": code,
        "client_name": client_name,
        "client_version": client_version,
    }
    if label is not None:
        payload["label"] = label
    url = f"{api_url.rstrip('/')}{PAIR_PATH}"
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(url, json=payload)
    except httpx.HTTPError as error:
        raise PairingError(
            f"Pairing request to {url} failed: {type(error).__name__}"
        ) from error
    if not response.is_success:
        # Redact before the cut, so that a cut code cannot show in part.
        detail = response.text.replace(code, "***") if code else response.text
        raise PairingError(
            f"Studio refused the pairing code (HTTP {response.status_code}): {detail[:500]}",
            response.status_code,
        )
    # `from None`: a validation error quotes its input, which holds the credential.
    try:
        return PairingResult.model_validate(response.json())
    except ValidationError as error:
        fields = sorted({".".join(map(str, item["loc"])) for item in error.errors()})
        raise PairingError(
            f"Studio pairing answer is not usable. Invalid fields: {fields}",
            response.status_code,
        ) from None
    except ValueError:
        raise PairingError(
            "Studio pairing answer is not JSON", response.status_code
        ) from None
