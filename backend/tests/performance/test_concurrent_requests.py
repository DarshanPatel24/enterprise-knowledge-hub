"""Performance baseline for concurrent read-only API requests.

Confirms the API serves many simultaneous liveness requests without errors and
within a generous latency budget.
"""

from __future__ import annotations

import statistics
import time
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from app.main import app


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.mark.performance
def test_concurrent_list_requests(client: TestClient) -> None:
    def _call() -> tuple[int, float]:
        start = time.perf_counter()
        response = client.get("/health")
        return response.status_code, time.perf_counter() - start

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(lambda _: _call(), range(20)))

    statuses = [code for code, _ in results]
    latencies = [elapsed for _, elapsed in results]

    assert all(code == 200 for code in statuses)
    assert statistics.median(latencies) < 0.2
