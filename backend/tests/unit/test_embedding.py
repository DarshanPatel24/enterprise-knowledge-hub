"""Unit tests for the local embedding service.

The BGE-M3 model is injected as a fake so these tests run without downloading or
loading the real ~2 GB weights. They assert the batching contract, single-text
helper, empty input handling, and typed error wrapping on inference failure.
"""

from __future__ import annotations

import pytest

from app.core.exceptions import InfrastructureError
from app.services.ingestion.embedding import EmbeddingService


class _FakeModel:
    """Records encode calls and returns deterministic dense vectors."""

    def __init__(self) -> None:
        self.batches: list[list[str]] = []

    def encode(self, batch: list[str], batch_size: int) -> dict[str, list[list[float]]]:
        self.batches.append(list(batch))
        return {"dense_vecs": [[float(len(text))] * 3 for text in batch]}


class _RaisingModel:
    def encode(self, batch: list[str], batch_size: int) -> object:
        raise RuntimeError("boom")


def _service(model: object, *, batch_size: int = 2) -> EmbeddingService:
    return EmbeddingService(
        model_name="BAAI/bge-m3",
        batch_size=batch_size,
        embedding_dim=3,
        model=model,
    )


def test_embed_batch_returns_one_vector_per_text() -> None:
    model = _FakeModel()
    service = _service(model)

    vectors = service.embed_batch(["a", "bb", "ccc"])

    assert len(vectors) == 3
    assert vectors[0] == [1.0, 1.0, 1.0]
    assert vectors[1] == [2.0, 2.0, 2.0]


def test_embed_batch_splits_into_batches() -> None:
    model = _FakeModel()
    service = _service(model, batch_size=2)

    service.embed_batch(["a", "b", "c"])

    # 3 texts, batch_size 2 -> two encode calls of sizes 2 and 1.
    assert [len(b) for b in model.batches] == [2, 1]


def test_embed_one_returns_single_vector() -> None:
    service = _service(_FakeModel())

    assert service.embed_one("hello") == [5.0, 5.0, 5.0]


def test_embed_batch_empty_returns_empty_without_model_use() -> None:
    model = _FakeModel()
    service = _service(model)

    assert service.embed_batch([]) == []
    assert model.batches == []


def test_inference_failure_is_wrapped_as_infrastructure_error() -> None:
    service = _service(_RaisingModel())

    with pytest.raises(InfrastructureError):
        service.embed_batch(["x"])


def test_model_version_reports_model_name() -> None:
    service = _service(_FakeModel())

    assert service.model_version == "BAAI/bge-m3"
