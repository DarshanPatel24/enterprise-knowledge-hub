"""Integration tests for the health endpoints."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def test_liveness_returns_ok(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_readiness_reports_dependencies(client: TestClient) -> None:
    response = client.get("/api/v1/health/detail")
    assert response.status_code == 200
    body = response.json()
    assert "dependencies" in body
    assert {d["name"] for d in body["dependencies"]} == {"sql_server", "qdrant"}
