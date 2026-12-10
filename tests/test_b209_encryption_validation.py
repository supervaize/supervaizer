# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

import base64

import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from supervaizer.common import decrypt_value


@pytest.mark.parametrize("size", [1, 271])
def test_short_encrypted_payload_reports_its_size(size: int) -> None:
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    payload = base64.b64encode(bytes(size)).decode("ascii")

    with pytest.raises(ValueError) as error:
        decrypt_value(payload, private_key)

    assert (
        str(error.value)
        == f"Invalid encrypted data structure: too short ({size} bytes)"
    )
