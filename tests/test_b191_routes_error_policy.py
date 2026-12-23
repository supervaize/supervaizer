# Copyright (c) 2024-2026 Alain Prasquier - Supervaize.com. All rights reserved.
#
# This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0.
# If a copy of the MPL was not distributed with this file, you can obtain one at
# https://mozilla.org/MPL/2.0/.

"""Preserve the default error policy for routes without job conflict checks."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from supervaizer.routes import handle_route_errors


def test_default_route_error_policy_treats_value_error_as_bad_request() -> None:
    app = FastAPI()

    @app.get("/example")
    @handle_route_errors()
    async def example() -> None:
        raise ValueError("An item already exists")

    response = TestClient(app).get("/example")

    assert response.status_code == 400
    assert response.json()["error_type"] == "invalid_request"
    assert response.json()["detail"] == "An item already exists"
