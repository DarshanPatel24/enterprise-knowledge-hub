"""Unit tests for vector store security filtering.

A mocked Qdrant client verifies that ``VectorStore.search`` builds a payload
filter only for the constraints provided: passing ``None`` for a constraint
omits it, and passing both ``None`` omits the filter entirely (the anonymous
chat path). No real Qdrant instance is contacted.
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.data.vector.vector_store import VectorStore


@pytest.fixture
def settings() -> SimpleNamespace:
    return SimpleNamespace(
        qdrant_collection="enterprise_chunks",
        embedding_dim=1024,
        max_retry_attempts=1,
        retry_base_delay_seconds=0.0,
    )


def _point(point_id: str, score: float) -> SimpleNamespace:
    return SimpleNamespace(id=point_id, score=score, payload={"document_id": 1})


def test_search_without_filters_omits_query_filter(settings: SimpleNamespace) -> None:
    client = MagicMock()
    client.search.return_value = [_point("c1", 0.9)]
    store = VectorStore(client, settings)

    hits = store.search([0.1, 0.2], allowed_roles=None, allowed_classifications=None)

    assert [h.chunk_id for h in hits] == ["c1"]
    assert client.search.call_args.kwargs["query_filter"] is None


def test_search_with_filters_builds_conditions(settings: SimpleNamespace) -> None:
    client = MagicMock()
    client.search.return_value = []
    store = VectorStore(client, settings)

    store.search(
        [0.1, 0.2],
        allowed_roles=["Admin"],
        allowed_classifications=["Public", "Internal"],
    )

    query_filter = client.search.call_args.kwargs["query_filter"]
    assert query_filter is not None
    keys = {condition.key for condition in query_filter.must}
    assert keys == {"classification", "acl_roles"}
