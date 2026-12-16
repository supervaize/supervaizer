# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The age limit of a cached JWKS key: refetch, rotation and fetch failures."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ed25519
from pytest_mock import MockerFixture

from supervaizer import workspace_authorization as authorization
from supervaizer.workspace_authorization import WorkspaceAuthorizationError

URL = "https://studio.example.test/jwks"


def jwk(kid: str) -> tuple[dict[str, str], bytes]:
    public = (
        ed25519.Ed25519PrivateKey
        .generate()
        .public_key()
        .public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
    )
    x = base64.urlsafe_b64encode(public).rstrip(b"=").decode("ascii")
    return {"kid": kid, "kty": "OKP", "crv": "Ed25519", "x": x}, public


class Studio:
    """The JWKS endpoint, with the clock that the cache reads."""

    def __init__(self) -> None:
        self.now = 1000.0
        self.keys: list[dict[str, str]] = []
        self.down = False
        self.requests = 0

    def get(self, url: str, *, timeout: int) -> httpx.Response:
        self.requests += 1
        request = httpx.Request("GET", url)
        if self.down:
            raise httpx.ConnectError("unavailable", request=request)
        return httpx.Response(200, json={"keys": self.keys}, request=request)

    def load(self, kid: str = "key-1") -> bytes:
        key = authorization._load_public_key_from_jwks(
            header={"kid": kid}, jwks_url=URL
        )
        return key.public_bytes(
            serialization.Encoding.Raw, serialization.PublicFormat.Raw
        )

    def refusal(self, kid: str = "key-1") -> str:
        with pytest.raises(WorkspaceAuthorizationError) as raised:
            self.load(kid)
        return raised.value.code


@pytest.fixture
def studio(monkeypatch: pytest.MonkeyPatch) -> Iterator[Studio]:
    fake = Studio()
    authorization._JWKS_KEY_CACHE.clear()
    monkeypatch.setattr(authorization.httpx, "get", fake.get)
    monkeypatch.setattr(authorization, "_clock", lambda: fake.now)
    yield fake
    authorization._JWKS_KEY_CACHE.clear()


@pytest.fixture
def warnings(mocker: MockerFixture) -> list[tuple[Any, ...]]:
    # ``mocker``, not ``monkeypatch``: ``log`` is a proxy, and monkeypatch would
    # leave the current backend's method on it for every later test.
    logged: list[tuple[Any, ...]] = []
    mocker.patch.object(
        authorization.log, "warning", side_effect=lambda *args: logged.append(args)
    )
    return logged


def test_the_limits_allow_a_rotation_without_a_restart() -> None:
    assert authorization.JWKS_KEY_MAX_AGE_SECONDS == 300
    assert authorization.JWKS_KEY_STALE_GRACE_SECONDS == 900
    assert authorization.JWKS_RETRY_SECONDS == 30


def test_a_young_key_needs_no_request(studio: Studio) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    assert studio.load() == public

    studio.now += 299.9
    studio.down = True

    assert studio.load() == public
    assert studio.requests == 1


def test_an_old_key_is_fetched_again_and_the_new_one_is_used(studio: Studio) -> None:
    studio.keys = [jwk("key-1")[0]]
    studio.load()
    replacement, public = jwk("key-1")
    studio.keys = [replacement]

    studio.now += 300

    assert studio.load() == public
    assert studio.load() == public
    assert studio.requests == 2


def test_a_key_that_studio_removed_is_refused_after_the_max_age(
    studio: Studio,
) -> None:
    studio.keys = [jwk("key-1")[0]]
    studio.load()
    studio.keys = [jwk("key-2")[0]]

    studio.now += 300

    assert studio.refusal() == "workspace_authorization_unknown_kid"
    # The old key is gone: a later outage cannot bring it back.
    studio.down = True
    assert studio.refusal() == "workspace_authorization_jwks_unavailable"


def test_a_new_key_id_is_fetched_at_once(studio: Studio) -> None:
    studio.keys = [jwk("key-1")[0]]
    studio.load()
    entry, public = jwk("key-2")
    studio.keys = [entry]

    assert studio.load("key-2") == public


def test_a_fetch_error_keeps_the_old_key_inside_the_grace_time(
    studio: Studio, warnings: list[tuple[Any, ...]]
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.down = True

    studio.now += 300
    assert studio.load() == public
    studio.now += 29.9
    assert studio.load() == public
    assert studio.requests == 2
    assert len(warnings) == 1
    assert warnings[0][1:] == (300, 1200)

    studio.now += 0.1
    assert studio.load() == public
    assert studio.requests == 3
    assert len(warnings) == 2


def test_a_key_past_the_grace_time_is_refused(studio: Studio) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.down = True

    studio.now += 1199.9
    assert studio.load() == public
    studio.now += 0.1
    # Refused also between two attempts, with no request.
    assert studio.refusal() == "workspace_authorization_jwks_unavailable"
    assert studio.requests == 2
    studio.now += 30
    assert studio.refusal() == "workspace_authorization_jwks_unavailable"
    assert studio.requests == 3


def test_studio_back_after_the_grace_time_serves_the_key_again(
    studio: Studio,
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.down = True
    studio.now += 1300
    studio.refusal()

    studio.down = False
    studio.now += 30

    assert studio.load() == public


@pytest.mark.parametrize(
    "keys",
    [None, [None], [{"kid": "key-1", "kty": "RSA"}]],
    ids=["no list", "no object", "bad key"],
)
def test_an_unusable_answer_is_a_failed_fetch(
    studio: Studio, warnings: list[tuple[Any, ...]], keys: Any
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.keys = keys

    studio.now += 300
    assert studio.load() == public
    assert studio.load() == public
    assert studio.requests == 2
    assert len(warnings) == 1

    studio.now += 900
    assert studio.refusal() == "workspace_authorization_jwks_unavailable"
