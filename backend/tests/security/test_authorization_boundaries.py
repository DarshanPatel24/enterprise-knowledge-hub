"""Attack-surface boundary tests for the anonymous chat-only deployment.

This deployment exposes only the public liveness probe and the anonymous chat
endpoint. Every previously governed endpoint (documents, sources, search, jobs,
audit, admin) is no longer registered, so the attack surface is reduced to two
routes. These tests assert that the removed governed routes are not reachable.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.dependencies import get_db
from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    factory = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db() -> Iterator[Session]:
        session = factory()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_health_is_public(client: TestClient) -> None:
    assert client.get("/health").status_code == 200


_REMOVED = [
    ("GET", "/api/v1/documents"),
    ("DELETE", "/api/v1/documents/1"),
    ("GET", "/api/v1/sources/folders"),
    ("POST", "/api/v1/sources/folders"),
    ("DELETE", "/api/v1/sources/folders/1"),
    ("GET", "/api/v1/sources/websites"),
    ("POST", "/api/v1/sources/websites"),
    ("DELETE", "/api/v1/sources/websites/1"),
    ("GET", "/api/v1/jobs"),
    ("GET", "/api/v1/audit"),
    ("POST", "/api/v1/search"),
]


@pytest.mark.parametrize("method,path", _REMOVED)
def test_removed_routes_are_not_exposed(
    client: TestClient, method: str, path: str
) -> None:
    response = client.request(method, path, json={})
    assert response.status_code == 404

