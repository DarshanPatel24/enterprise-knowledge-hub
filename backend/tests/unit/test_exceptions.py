"""Unit tests for the typed exception hierarchy and HTTP mapping."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.exceptions import (
    AppError,
    InfrastructureError,
    NotFoundError,
    RepositoryError,
    SecurityError,
    ValidationError,
)
from app.main import create_app


def test_app_error_carries_message_and_details() -> None:
    err = ValidationError("bad", details="field x")
    assert err.message == "bad"
    assert err.details == "field x"
    assert isinstance(err, AppError)


_ERROR_STATUS = [
    (ValidationError, 400),
    (NotFoundError, 404),
    (SecurityError, 403),
    (RepositoryError, 500),
    (InfrastructureError, 503),
]


@pytest.fixture(scope="module")
def client() -> TestClient:
    app = create_app()

    for error_type, _ in _ERROR_STATUS:

        def _make(exc: type[AppError]):
            async def _raise() -> None:
                raise exc("boom", details="d")

            return _raise

        app.add_api_route(f"/_test/{error_type.__name__}", _make(error_type))

    # No `with` block: avoids triggering the lifespan (scheduler/engine startup).
    return TestClient(app)


@pytest.mark.parametrize("error_type,status", _ERROR_STATUS)
def test_error_maps_to_status(
    client: TestClient, error_type: type[AppError], status: int
) -> None:
    response = client.get(f"/_test/{error_type.__name__}")
    assert response.status_code == status
    body = response.json()
    assert body["error"] == error_type.__name__
    assert body["message"] == "boom"
