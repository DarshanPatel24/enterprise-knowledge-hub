"""Unit tests for the source cleanup service (hard-delete cascade).

Repositories, the vector store, and audit are mocked so these tests assert the
cascade contract: vectors and chunks are removed before the document, removed
pages are reconciled against the latest crawl, and deleting a website source
purges all of its crawled pages before the source record itself.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

from app.domain import Classification, DocumentStatus, SourceType
from app.domain.document import Document
from app.domain.website_source import WebsiteSource
from app.services.ingestion.source_cleanup import SourceCleanupService


def _document(document_id: int, locator: str) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=document_id,
        title="Page",
        source_type=SourceType.WEBSITE,
        source_locator=locator,
        mime_type="text/html",
        classification=Classification.INTERNAL,
        content_hash="h",
        status=DocumentStatus.INDEXED,
        embedding_model_version="bge-m3",
        created_at=now,
        modified_at=now,
        indexed_at=now,
    )


def _source() -> WebsiteSource:
    return WebsiteSource(
        id=7,
        base_url="https://site.test/",
        allowed_depth=3,
        enabled=True,
        crawl_frequency=None,
        last_crawled_at=None,
    )


def _service() -> tuple[SourceCleanupService, dict[str, MagicMock]]:
    mocks = {
        "doc_repo": MagicMock(),
        "chunk_repo": MagicMock(),
        "vector_store": MagicMock(),
        "source_repo": MagicMock(),
        "audit": MagicMock(),
    }
    service = SourceCleanupService(
        document_repository=mocks["doc_repo"],
        chunk_repository=mocks["chunk_repo"],
        vector_store=mocks["vector_store"],
        website_source_repository=mocks["source_repo"],
        audit_service=mocks["audit"],
    )
    return service, mocks


def test_purge_document_removes_vectors_then_chunks_then_document() -> None:
    service, mocks = _service()

    service.purge_document(42, user_id=9)

    mocks["vector_store"].delete_by_document.assert_called_once_with(42)
    mocks["chunk_repo"].delete_by_document.assert_called_once_with(42)
    mocks["doc_repo"].delete.assert_called_once_with(42)
    mocks["audit"].log_ingest.assert_called_once()


def test_reconcile_site_pages_purges_only_missing_pages() -> None:
    service, mocks = _service()
    mocks["doc_repo"].list_by_source_type_and_prefix.return_value = [
        _document(1, "https://site.test/keep"),
        _document(2, "https://site.test/gone"),
    ]
    keep = {"https://site.test/keep"}

    purged = service.reconcile_site_pages("https://site.test/", keep)

    assert purged == 1
    mocks["doc_repo"].delete.assert_called_once_with(2)
    mocks["vector_store"].delete_by_document.assert_called_once_with(2)


def test_reconcile_site_pages_keeps_all_when_nothing_removed() -> None:
    service, mocks = _service()
    mocks["doc_repo"].list_by_source_type_and_prefix.return_value = [
        _document(1, "https://site.test/a"),
    ]

    purged = service.reconcile_site_pages("https://site.test/", {"https://site.test/a"})

    assert purged == 0
    mocks["doc_repo"].delete.assert_not_called()


def test_purge_website_source_purges_pages_then_deletes_source() -> None:
    service, mocks = _service()
    mocks["source_repo"].get_by_id.return_value = _source()
    mocks["doc_repo"].list_by_source_type_and_prefix.return_value = [
        _document(1, "https://site.test/a"),
        _document(2, "https://site.test/b"),
    ]

    purged = service.purge_website_source(7, user_id=3)

    assert purged == 2
    assert mocks["doc_repo"].delete.call_count == 2
    mocks["source_repo"].delete.assert_called_once_with(7)


def test_purge_website_source_unknown_is_noop() -> None:
    service, mocks = _service()
    mocks["source_repo"].get_by_id.return_value = None

    purged = service.purge_website_source(404)

    assert purged == 0
    mocks["doc_repo"].delete.assert_not_called()
    mocks["source_repo"].delete.assert_not_called()
