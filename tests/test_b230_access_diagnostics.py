# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient
from loguru import logger

from supervaizer.access import api_auth


def test_insufficient_scope_audit_identifies_path_without_key() -> None:
    # A read key cannot access this write route.
    api_auth.API_KEYS["read-audit-key"] = {"scope": "read"}
    app = FastAPI()

    @app.get("/write-resource", dependencies=[Depends(api_auth.require_scope("write"))])
    def protected() -> dict[str, bool]:
        return {"ok": True}

    records: list[str] = []
    handler = logger.add(lambda message: records.append(str(message)))
    try:
        response = TestClient(app).get(
            "/write-resource", headers={"X-API-Key": "read-audit-key"}
        )
    finally:
        logger.remove(handler)
        del api_auth.API_KEYS["read-audit-key"]

    assert response.status_code == 403
    audit = next(record for record in records if "[access:api] denied" in record)
    assert "path='/write-resource'" in audit
    assert "reason='insufficient scope'" in audit
    assert "read-audit-key" not in audit
