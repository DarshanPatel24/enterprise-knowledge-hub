"""Unit tests for hybrid retrieval and RRF fusion.

Embedder, vector store, repositories, and RBAC are mocked so these tests
assert the fusion contract: RRF scoring across both sources, single-source
ranking, empty handling, security propagation, and top_k truncation. No real
embedding model or stores are loaded.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from app.core.exceptions import SecurityError
from app.data.vector.vector_store import VectorHit
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.chunk import Chunk
from app.domain.document import Document
from app.services.retrieval.hybrid_search import HybridSearchService
from app.services.security.rbac_service import RetrievalFilter


def _filter() -> RetrievalFilter:
    return RetrievalFilter(
        role_ids=(1,),
        role_names=("Admin",),
        allowed_classifications=("Public", "Internal"),
    )


def _document(document_id: int) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=document_id,
        title=f"Doc {document_id}",
        source_type=SourceType.FILE,
        source_locator=f"C:/docs/{document_id}.pdf",
        mime_type="application/pdf",
        classification=Classification.INTERNAL,
        content_hash="hash",
        status=DocumentStatus.INDEXED,
        embedding_model_version="bge-m3",
        created_at=now,
        modified_at=now,
        indexed_at=now,
    )


def _chunk(chunk_id: str, document_id: int) -> Chunk:
    return Chunk(
        id=chunk_id,
        document_id=document_id,
        section_name="Sec",
        page_number=2,
        heading_path="Doc > Sec",
        hierarchy_level=1,
        parent_chunk_id=None,
        content=f"content {chunk_id}",
        token_count=2,
        classification=Classification.INTERNAL,
        acl_roles=("Admin",),
        content_hash="ch",
        embedding_model_version="bge-m3",
    )


def _hit(chunk_id: str, document_id: int, score: float) -> VectorHit:
    return VectorHit(
        chunk_id=chunk_id,
        score=score,
        payload={
            "document_id": document_id,
            "content": f"content {chunk_id}",
            "section_name": "Sec",
            "page_number": 2,
            "heading_path": "Doc > Sec",
            "hierarchy_level": 1,
            "parent_chunk_id": None,
            "classification": "Internal",
        },
    )


@pytest.fixture
def mocks() -> dict[str, MagicMock]:
    rbac = MagicMock()
    rbac.build_retrieval_filter.return_value = _filter()
    embedder = MagicMock()
    embedder.embed_one.return_value = [0.1, 0.2, 0.3]
    return {
        "embedder": embedder,
        "vector_store": MagicMock(),
        "chunk_repo": MagicMock(),
        "doc_repo": MagicMock(),
        "rbac": rbac,
    }


def _build(mocks: dict[str, MagicMock], rrf_k: int = 60) -> HybridSearchService:
    return HybridSearchService(
        embedder=mocks["embedder"],
        vector_store=mocks["vector_store"],
        chunk_repository=mocks["chunk_repo"],
        document_repository=mocks["doc_repo"],
        rbac_service=mocks["rbac"],
        rrf_k=rrf_k,
    )


def test_item_in_both_lists_outranks_single_list_items(
    mocks: dict[str, MagicMock],
) -> None:
    # c1 appears in both dense and bm25; c2 dense-only; c3 bm25-only.
    mocks["vector_store"].search.return_value = [
        _hit("c1", 10, 0.9),
        _hit("c2", 11, 0.8),
    ]
    mocks["chunk_repo"].bm25_search.return_value = [_chunk("c1", 10), _chunk("c3", 12)]
    mocks["doc_repo"].get_by_id.side_effect = lambda i: _document(i)

    service = _build(mocks)
    results = service.search("q", user_id=5, top_k=10)

    assert results[0].chunk_id == "c1"
    assert {r.chunk_id for r in results} == {"c1", "c2", "c3"}


def test_dense_only_items_are_returned(mocks: dict[str, MagicMock]) -> None:
    mocks["vector_store"].search.return_value = [_hit("c1", 10, 0.9)]
    mocks["chunk_repo"].bm25_search.return_value = []
    mocks["doc_repo"].get_by_id.side_effect = lambda i: _document(i)

    service = _build(mocks)
    results = service.search("q", user_id=5)

    assert [r.chunk_id for r in results] == ["c1"]
    assert results[0].title == "Doc 10"
    assert results[0].source_locator == "C:/docs/10.pdf"


def test_title_falls_back_to_payload_when_document_missing(
    mocks: dict[str, MagicMock],
) -> None:
    hit = VectorHit(
        chunk_id="c9",
        score=0.9,
        payload={
            "document_id": 99,
            "content": "content c9",
            "section_name": "Sec",
            "page_number": 2,
            "heading_path": "Doc > Sec",
            "hierarchy_level": 1,
            "parent_chunk_id": None,
            "classification": "Internal",
            "title": "Payload Title",
            "source_locator": "https://site.test/page",
        },
    )
    mocks["vector_store"].search.return_value = [hit]
    mocks["chunk_repo"].bm25_search.return_value = []
    # SQL lookup misses (e.g. transient drift); payload must still name the doc.
    mocks["doc_repo"].get_by_id.return_value = None

    service = _build(mocks)
    results = service.search("q", user_id=5)

    assert results[0].title == "Payload Title"
    assert results[0].source_locator == "https://site.test/page"


def test_bm25_only_items_are_returned(mocks: dict[str, MagicMock]) -> None:
    mocks["vector_store"].search.return_value = []
    mocks["chunk_repo"].bm25_search.return_value = [_chunk("c3", 12)]
    mocks["doc_repo"].get_by_id.side_effect = lambda i: _document(i)

    service = _build(mocks)
    results = service.search("q", user_id=5)

    assert [r.chunk_id for r in results] == ["c3"]
    assert results[0].content == "content c3"


def test_no_candidates_returns_empty(mocks: dict[str, MagicMock]) -> None:
    mocks["vector_store"].search.return_value = []
    mocks["chunk_repo"].bm25_search.return_value = []

    service = _build(mocks)
    results = service.search("q", user_id=5)

    assert results == []
    mocks["doc_repo"].get_by_id.assert_not_called()


def test_security_error_propagates(mocks: dict[str, MagicMock]) -> None:
    mocks["rbac"].build_retrieval_filter.side_effect = SecurityError("inactive")

    service = _build(mocks)
    with pytest.raises(SecurityError):
        service.search("q", user_id=5)

    mocks["vector_store"].search.assert_not_called()
    mocks["chunk_repo"].bm25_search.assert_not_called()


def test_top_k_truncates_results(mocks: dict[str, MagicMock]) -> None:
    mocks["vector_store"].search.return_value = [
        _hit("c1", 10, 0.9),
        _hit("c2", 11, 0.8),
        _hit("c3", 12, 0.7),
    ]
    mocks["chunk_repo"].bm25_search.return_value = []
    mocks["doc_repo"].get_by_id.side_effect = lambda i: _document(i)

    service = _build(mocks)
    results = service.search("q", user_id=5, top_k=2)

    assert len(results) == 2


def test_anonymous_user_skips_rbac_and_passes_no_filters(
    mocks: dict[str, MagicMock],
) -> None:
    mocks["vector_store"].search.return_value = [_hit("c1", 10, 0.9)]
    mocks["chunk_repo"].bm25_search.return_value = []
    mocks["doc_repo"].get_by_id.side_effect = lambda i: _document(i)

    service = _build(mocks)
    results = service.search("q", user_id=None)

    assert [r.chunk_id for r in results] == ["c1"]
    # No RBAC filter is resolved for anonymous requests.
    mocks["rbac"].build_retrieval_filter.assert_not_called()
    # Both candidate sources receive None filters (no RBAC/classification gate).
    dense_kwargs = mocks["vector_store"].search.call_args.kwargs
    assert dense_kwargs["allowed_roles"] is None
    assert dense_kwargs["allowed_classifications"] is None
    bm25_kwargs = mocks["chunk_repo"].bm25_search.call_args.kwargs
    assert bm25_kwargs["allowed_role_ids"] is None
    assert bm25_kwargs["allowed_classifications"] is None
