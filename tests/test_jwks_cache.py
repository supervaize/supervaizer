# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""The age limit of a cached JWKS key: refetch, rotation and fetch failures."""

from __future__ import annotations

import base64
import threading
import time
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


def test_the_age_does_not_follow_the_wall_clock() -> None:
    assert authorization._clock is time.monotonic


def test_keys_in_an_error_answer_are_not_used(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry, _ = jwk("key-1")

    def get(url: str, *, timeout: int) -> httpx.Response:
        request = httpx.Request("GET", url)
        return httpx.Response(500, json={"keys": [entry]}, request=request)

    monkeypatch.setattr(authorization.httpx, "get", get)
    assert studio.refusal() == "workspace_authorization_jwks_unavailable"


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


def test_a_key_past_the_grace_time_is_refused(
    studio: Studio, warnings: list[tuple[Any, ...]]
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.down = True

    studio.now += 1199.9
    assert studio.load() == public
    studio.now += 0.1
    # The key cannot serve any more, so each request asks Studio, and logs why.
    assert studio.refusal() == "workspace_authorization_jwks_unavailable"
    assert studio.requests == 3
    assert warnings[-1][1:] == (1200, 1200)
    studio.down = False
    assert studio.load() == public


def test_an_idle_controller_recovers_at_once(studio: Studio) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.now += 3600
    studio.down = True
    assert studio.refusal() == "workspace_authorization_jwks_unavailable"
    studio.down = False
    studio.now += 1
    assert studio.load() == public


def test_one_request_fetches_an_aged_key_and_the_others_use_it(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.now += 300
    answer = studio.get
    during_the_fetch: list[bytes] = []

    def get(url: str, *, timeout: int) -> httpx.Response:
        during_the_fetch.append(studio.load())
        return answer(url, timeout=timeout)

    monkeypatch.setattr(authorization.httpx, "get", get)
    assert studio.load() == public
    assert during_the_fetch == [public]
    assert studio.requests == 2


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


def test_parallel_requests_make_one_fetch(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.load()
    studio.now += 300
    answer = studio.get
    real_read = authorization._get_cached_jwks_key
    start = threading.Barrier(8)
    release = threading.Event()

    def read(url: str, kid: str) -> Any:
        cached = real_read(url, kid)
        # All eight hold the aged key before one of them claims the fetch.
        start.wait(timeout=5)
        return cached

    def get(url: str, *, timeout: int) -> httpx.Response:
        release.wait(timeout=5)
        return answer(url, timeout=timeout)

    monkeypatch.setattr(authorization, "_get_cached_jwks_key", read)
    monkeypatch.setattr(authorization.httpx, "get", get)
    loaded: list[bytes] = []
    threads = [
        threading.Thread(target=lambda: loaded.append(studio.load())) for _ in range(8)
    ]
    for thread in threads:
        thread.start()
    deadline = time.monotonic() + 5
    while len(loaded) < 7 and time.monotonic() < deadline:
        time.sleep(0.01)
    release.set()
    for thread in threads:
        thread.join(timeout=5)

    assert loaded == [public] * 8
    assert studio.requests == 2


def test_refusals_are_logged_when_they_start_and_then_every_30_seconds(
    studio: Studio, mocker: MockerFixture
) -> None:
    lines: list[int] = []
    mocker.patch.object(
        authorization.log,
        "warning",
        side_effect=lambda *args: lines.append(int(studio.now - 1000)),
    )
    studio.keys = [jwk("key-1")[0]]
    studio.load()
    studio.down = True

    for _ in range(3600):
        studio.now += 1
        try:
            studio.load()
        except WorkspaceAuthorizationError:
            pass

    refused = [second for second in lines if second >= 1200]
    assert refused == list(range(1200, 3601, 30))


def test_made_up_key_ids_do_not_each_fetch(studio: Studio) -> None:
    studio.keys = [jwk("key-1")[0]]

    for number in range(100):
        assert studio.refusal(f"made-up-{number}") == (
            "workspace_authorization_unknown_kid"
        )
    assert studio.requests == 1

    studio.now += 30
    studio.refusal("made-up-100")
    assert studio.requests == 2


def test_a_key_of_the_last_answer_is_fetched_at_once(studio: Studio) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.refusal("made-up")

    assert studio.load() == public
    assert studio.requests == 2


def test_a_key_published_after_a_made_up_id_waits_30_seconds(
    studio: Studio,
) -> None:
    studio.refusal("made-up")
    entry, public = jwk("key-1")
    studio.keys = [entry]

    studio.now += 29.9
    assert studio.refusal() == "workspace_authorization_unknown_kid"
    studio.now += 0.1
    assert studio.load() == public
    assert studio.requests == 2


def test_a_failed_fetch_does_not_delay_the_next_request_for_an_unknown_key(
    studio: Studio,
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    studio.down = True
    studio.refusal()
    studio.down = False

    assert studio.load() == public


def test_an_older_answer_cannot_bring_back_a_removed_key(studio: Studio) -> None:
    studio.keys = [jwk("key-1")[0]]
    studio.load()
    studio.now += 295
    studio.refusal("made-up")  # an answer that still has key-1
    studio.keys = []
    studio.now += 5

    assert studio.refusal() == "workspace_authorization_unknown_kid"
    assert studio.refusal() == "workspace_authorization_unknown_kid"


def test_the_wait_counts_from_the_failure(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    studio.keys = [jwk("key-1")[0]]
    studio.load()
    studio.down = True
    studio.now += 300
    answer = studio.get

    def slow(url: str, *, timeout: int) -> httpx.Response:
        studio.now += 5  # the fetch hangs until its timeout
        return answer(url, timeout=timeout)

    monkeypatch.setattr(authorization.httpx, "get", slow)
    studio.load()
    studio.now += 29.9
    studio.load()

    assert studio.requests == 2


def test_the_wait_holds_until_the_key_is_20_minutes_old(studio: Studio) -> None:
    studio.keys = [jwk("key-1")[0]]
    studio.load()
    studio.down = True
    studio.now += 1000
    studio.load()
    studio.now += 1
    studio.load()

    assert studio.requests == 2


@pytest.mark.parametrize("held_before", [False, True], ids=["new", "aged"])
def test_an_older_answer_is_not_stored_after_a_removal(
    studio: Studio, monkeypatch: pytest.MonkeyPatch, held_before: bool
) -> None:
    entry, public = jwk("key-1")
    studio.keys = [entry]
    if held_before:
        studio.load()
        studio.now += 1200
    answer = studio.get

    def overtaken(url: str, *, timeout: int) -> httpx.Response:
        """Answer late: a second fetch sees the removal in the meantime."""
        monkeypatch.setattr(authorization.httpx, "get", answer)
        response = answer(url, timeout=timeout)
        studio.keys = []
        studio.now += 1
        assert studio.refusal() == "workspace_authorization_unknown_kid"
        studio.now += 3
        return response

    monkeypatch.setattr(authorization.httpx, "get", overtaken)
    # The request that was in flight gets the answer of its own fetch.
    assert studio.load() == public

    studio.now += 1
    assert studio.refusal() == "workspace_authorization_unknown_kid"


def test_an_older_answer_does_not_replace_a_newer_key(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    studio.keys = [jwk("key-1")[0]]
    replacement, public = jwk("key-1")
    answer = studio.get

    def overtaken(url: str, *, timeout: int) -> httpx.Response:
        monkeypatch.setattr(authorization.httpx, "get", answer)
        response = answer(url, timeout=timeout)
        studio.keys = [replacement]
        studio.now += 1
        studio.load()
        return response

    monkeypatch.setattr(authorization.httpx, "get", overtaken)
    studio.load()

    assert studio.load() == public


def test_an_older_answer_does_not_drop_a_newer_key(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    entry, public = jwk("key-1")
    answer = studio.get

    def overtaken(url: str, *, timeout: int) -> httpx.Response:
        """Answer from before a rotation, and after the fetch that saw it."""
        monkeypatch.setattr(authorization.httpx, "get", answer)
        response = answer(url, timeout=timeout)
        studio.keys = [entry]
        studio.load()
        return response

    monkeypatch.setattr(authorization.httpx, "get", overtaken)
    assert studio.refusal() == "workspace_authorization_unknown_kid"

    assert studio.load() == public
    assert studio.requests == 2


def test_the_age_of_a_key_counts_from_the_start_of_its_fetch(
    studio: Studio, monkeypatch: pytest.MonkeyPatch
) -> None:
    studio.keys = [jwk("key-1")[0]]
    answer = studio.get

    def slow(url: str, *, timeout: int) -> httpx.Response:
        response = answer(url, timeout=timeout)
        studio.now += 4
        return response

    monkeypatch.setattr(authorization.httpx, "get", slow)
    studio.load()
    studio.now += 296

    studio.load()

    assert studio.requests == 2
