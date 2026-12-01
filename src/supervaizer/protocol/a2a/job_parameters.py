# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Authenticated encryption for Studio's v2 job parameters."""

import base64
import json
from collections.abc import Collection

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import SecretStr


def decrypt_job_parameters(
    envelope: str,
    private_key: rsa.RSAPrivateKey,
    *,
    workspace_id: str,
    agent_slug: str,
    job_id: str,
    declared_names: Collection[str],
) -> dict[str, SecretStr]:
    """Return only parameters declared by the agent for the authenticated job."""
    decoded = base64.b64decode(envelope, validate=True)
    wrapped_key_size = (private_key.key_size + 7) // 8
    nonce_end = wrapped_key_size + 12
    key = private_key.decrypt(
        decoded[:wrapped_key_size],
        padding.OAEP(
            mgf=padding.MGF1(algorithm=hashes.SHA256()),
            algorithm=hashes.SHA256(),
            label=None,
        ),
    )
    if len(key) != 32:
        raise ValueError("Expected a 256-bit job parameter encryption key")
    associated_data = json.dumps(
        [workspace_id, agent_slug, job_id], separators=(",", ":"), ensure_ascii=True
    ).encode("utf-8")
    plaintext = AESGCM(key).decrypt(
        decoded[wrapped_key_size:nonce_end], decoded[nonce_end:], associated_data
    )
    rows = json.loads(plaintext)
    if not isinstance(rows, list):
        raise ValueError("Expected a list of job parameters")
    parameters: dict[str, SecretStr] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("Expected a job parameter object")
        name, value = row.get("name"), row.get("value")
        if (
            not isinstance(name, str)
            or name not in declared_names
            or name in parameters
            or not isinstance(value, str)
        ):
            raise ValueError("Invalid job parameter")
        parameters[name] = SecretStr(value)
    return parameters
