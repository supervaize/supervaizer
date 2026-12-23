# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from loguru import logger

from supervaizer.access.api_auth import require_api_key


def test_rejected_key_audit_distinguishes_present_key_without_exposing_it() -> None:
    app = FastAPI()

    @app.get("/protected", dependencies=[Depends(require_api_key)])
    def protected() -> dict[str, bool]:
        return {"ok": True}

    records: list[str] = []
    handler = logger.add(lambda message: records.append(str(message)))
    try:
        response = TestClient(app).get(
            "/protected", headers={"X-API-Key": "invalid-audit-test-key"}
        )
    finally:
        logger.remove(handler)

    assert response.status_code == 401
    audit = next(record for record in records if "[access:api] denied" in record)
    assert "key='***'" in audit
    assert "path='/protected'" in audit
    assert "invalid-audit-test-key" not in audit
