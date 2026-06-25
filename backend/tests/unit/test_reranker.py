"""Unit tests for the cross-encoder reranker."""

from __future__ import annotations

from unittest.mock import MagicMock

from app.domain import Classification, SourceType
from app.domain.search import SearchCandidate
from app.services.retrieval.reranker import Reranker


def _candidate(chunk_id: str, score: float) -> SearchCandidate:
    return SearchCandidate(
        chunk_id=chunk_id,
        document_id=1,
        content=f"content {chunk_id}",
        score=score,
        section_name="Sec",
        page_number=1,
        heading_path="Doc > Sec",
        hierarchy_level=1,
        parent_chunk_id=None,
        classification=Classification.INTERNAL,
        title="Doc",
        source_locator="C:/docs/1.pdf",
        source_type=SourceType.FILE,
    )


def test_passthrough_truncates_to_top_n() -> None:
    reranker = Reranker(model_name="", top_n=2)
    candidates = [_candidate("a", 0.9), _candidate("b", 0.8), _candidate("c", 0.7)]

    result = reranker.rerank("q", candidates)

    assert [c.chunk_id for c in result] == ["a", "b"]


def test_empty_candidates_returns_empty() -> None:
    reranker = Reranker(model_name="model", top_n=3)
    assert reranker.rerank("q", []) == []


def test_model_rescores_and_sorts_descending() -> None:
    reranker = Reranker(model_name="cross-encoder", top_n=2)
    fake_model = MagicMock()
    # Lowest fused order first, but model scores reverse the ranking.
    fake_model.predict.return_value = [0.1, 0.9, 0.5]
    reranker._model = fake_model  # inject to bypass lazy import

    candidates = [_candidate("a", 0.9), _candidate("b", 0.8), _candidate("c", 0.7)]
    result = reranker.rerank("q", candidates)

    assert [c.chunk_id for c in result] == ["b", "c"]
    assert result[0].score == 0.9
