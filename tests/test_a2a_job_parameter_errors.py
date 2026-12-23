# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import binascii

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from supervaizer.protocol.a2a.job_parameters import decrypt_job_parameters
from tests.test_a2a import _encrypted_parameters


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"name": "token", "value": "secret"}, "Expected a list of job parameters"),
        (["token"], "Expected a job parameter object"),
        ([{"name": "unknown", "value": "secret"}], "Invalid job parameter"),
    ],
)
def test_decryption_errors_identify_invalid_parameter_data(
    payload: object, message: str
) -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    envelope = _encrypted_parameters(
        private_key.public_key(),
        workspace="workspace-1",
        agent="agent-1",
        job="job-1",
        payload=payload,
    )

    with pytest.raises(ValueError, match=message):
        decrypt_job_parameters(
            envelope,
            private_key,
            workspace_id="workspace-1",
            agent_slug="agent-1",
            job_id="job-1",
            declared_names={"token"},
        )


def test_decryption_error_identifies_short_encryption_key() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    envelope = _encrypted_parameters(
        private_key.public_key(),
        workspace="workspace-1",
        agent="agent-1",
        job="job-1",
        payload=[],
        key_size=128,
    )

    with pytest.raises(
        ValueError, match="Expected a 256-bit job parameter encryption key"
    ):
        decrypt_job_parameters(
            envelope,
            private_key,
            workspace_id="workspace-1",
            agent_slug="agent-1",
            job_id="job-1",
            declared_names={"token"},
        )


def test_decryption_returns_declared_secret_with_unicode_context() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    envelope = _encrypted_parameters(
        private_key.public_key(),
        workspace="workspace-é",
        agent="agent-1",
        job="job-1",
        payload=[{"name": "token", "value": "secret"}],
    )

    result = decrypt_job_parameters(
        envelope,
        private_key,
        workspace_id="workspace-é",
        agent_slug="agent-1",
        job_id="job-1",
        declared_names={"token"},
    )

    assert set(result) == {"token"}
    assert result["token"].get_secret_value() == "secret"


def test_decryption_rejects_duplicate_parameter_names() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    envelope = _encrypted_parameters(
        private_key.public_key(),
        workspace="workspace-1",
        agent="agent-1",
        job="job-1",
        payload=[
            {"name": "token", "value": "first"},
            {"name": "token", "value": "second"},
        ],
    )

    with pytest.raises(ValueError, match="^Invalid job parameter$"):
        decrypt_job_parameters(
            envelope,
            private_key,
            workspace_id="workspace-1",
            agent_slug="agent-1",
            job_id="job-1",
            declared_names={"token"},
        )


def test_decryption_rejects_invalid_base64_characters() -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    envelope = _encrypted_parameters(
        private_key.public_key(),
        workspace="workspace-1",
        agent="agent-1",
        job="job-1",
        payload=[],
    )

    with pytest.raises(binascii.Error):
        decrypt_job_parameters(
            "!" + envelope,
            private_key,
            workspace_id="workspace-1",
            agent_slug="agent-1",
            job_id="job-1",
            declared_names=set(),
        )
