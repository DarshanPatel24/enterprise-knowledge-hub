"""Integration tests for the crawl orchestrator pipeline.

External systems (crawler, parser, embedder, repositories, vector store, audit)
are replaced with mocks so these tests assert the orchestration contract: crawl
job lifecycle, idempotent skipping of unchanged pages, per-page failure
isolation, and missing-source handling.
"""

from __future__ import annotations

from datetime import UTC, datetime
from unittest.mock import MagicMock

import pytest

from app.core.exceptions import NotFoundError, RepositoryError
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.chunk import Chunk
from app.domain.document import Document
from app.domain.website_source import WebsiteSource
from app.services.ingestion.crawl_orchestrator import CrawlOrchestrator
from app.services.ingestion.web_crawler import CrawlResult


def _source() -> WebsiteSource:
    return WebsiteSource(
        id=1,
        base_url="https://site.test/",
        allowed_depth=3,
        enabled=True,
        crawl_frequency=None,
        last_crawled_at=None,
    )


def _document(document_id: int, status: DocumentStatus, locator: str) -> Document:
    now = datetime.now(UTC)
    return Document(
        id=document_id,
        title="Page",
        source_type=SourceType.WEBSITE,
        source_locator=locator,
        mime_type="text/html",
        classification=Classification.INTERNAL,
        content_hash="hash",
        status=status,
        embedding_model_version="bge-m3",
        created_at=now,
        modified_at=now,
        indexed_at=None,
    )


def _chunk(chunk_id: str, document_id: int) -> Chunk:
    return Chunk(
        id=chunk_id,
        document_id=document_id,
        section_name="A",
        page_number=None,
        heading_path="Page > A",
        hierarchy_level=1,
        parent_chunk_id=None,
        content="content",
        token_count=2,
        classification=Classification.INTERNAL,
        acl_roles=("Admin",),
        content_hash="ch",
        embedding_model_version="bge-m3",
    )


def _result(url: str) -> CrawlResult:
    return CrawlResult(
        url=url,
        title="Page",
        html_content=f"<html><h1>{url}</h1></html>",
        parent_url=None,
        depth=0,
    )


@pytest.fixture
def mocks() -> dict[str, MagicMock]:
    embedder = MagicMock()
    embedder.model_version = "bge-m3"
    return {
        "crawler": MagicMock(),
        "parser": MagicMock(),
        "chunker": MagicMock(),
        "embedder": embedder,
        "doc_repo": MagicMock(),
        "chunk_repo": MagicMock(),
        "job_repo": MagicMock(),
        "source_repo": MagicMock(),
        "crawl_job_repo": MagicMock(),
        "vector_store": MagicMock(),
        "audit": MagicMock(),
    }


def _build(mocks: dict[str, MagicMock]) -> CrawlOrchestrator:
    return CrawlOrchestrator(
        crawler=mocks["crawler"],
        html_parser=mocks["parser"],
        chunker=mocks["chunker"],
        embedder=mocks["embedder"],
        document_repository=mocks["doc_repo"],
        chunk_repository=mocks["chunk_repo"],
        job_repository=mocks["job_repo"],
        website_source_repository=mocks["source_repo"],
        crawl_job_repository=mocks["crawl_job_repo"],
        vector_store=mocks["vector_store"],
        audit_service=mocks["audit"],
        classification=Classification.INTERNAL,
        acl_role_names=("Admin",),
        acl_role_ids=(1,),
        source_cleanup=mocks.get("cleanup"),
    )


def test_happy_path_indexes_each_page(mocks: dict[str, MagicMock]) -> None:
    mocks["source_repo"].get_by_id.return_value = _source()
    mocks["crawl_job_repo"].create.return_value = 50
    mocks["crawler"].crawl.return_value = [
        _result("https://site.test/"),
        _result("https://site.test/a"),
    ]
    mocks["doc_repo"].get_by_content_hash.return_value = None
    mocks["doc_repo"].upsert.side_effect = lambda doc: _document(
        doc.id or 7, doc.status, doc.source_locator
    )
    mocks["parser"].parse_from_string.return_value = MagicMock()
    mocks["chunker"].chunk_document.return_value = [_chunk("c1", 7)]
    mocks["embedder"].embed_batch.return_value = [[0.1, 0.2, 0.3]]

    orchestrator = _build(mocks)
    job_id = orchestrator.run_crawl(1, user_id=99)

    assert job_id == 50
    mocks["crawl_job_repo"].mark_running.assert_called_once_with(50)
    mocks["crawl_job_repo"].mark_succeeded.assert_called_once_with(50, 2)
    mocks["source_repo"].update_last_crawled.assert_called_once()
    mocks["audit"].log_crawl.assert_called_once()
    assert mocks["chunk_repo"].upsert_batch.call_count == 2
    assert mocks["vector_store"].upsert.call_count == 2


def test_unchanged_page_is_skipped(mocks: dict[str, MagicMock]) -> None:
    mocks["source_repo"].get_by_id.return_value = _source()
    mocks["crawl_job_repo"].create.return_value = 51
    mocks["crawler"].crawl.return_value = [_result("https://site.test/")]
    mocks["doc_repo"].get_by_content_hash.return_value = _document(
        3, DocumentStatus.INDEXED, "https://site.test/"
    )

    orchestrator = _build(mocks)
    job_id = orchestrator.run_crawl(1)

    assert job_id == 51
    mocks["doc_repo"].upsert.assert_not_called()
    mocks["chunk_repo"].upsert_batch.assert_not_called()
    mocks["vector_store"].upsert.assert_not_called()
    mocks["crawl_job_repo"].mark_succeeded.assert_called_once_with(51, 1)


def test_unknown_source_raises_not_found(mocks: dict[str, MagicMock]) -> None:
    mocks["source_repo"].get_by_id.return_value = None

    orchestrator = _build(mocks)
    with pytest.raises(NotFoundError):
        orchestrator.run_crawl(404)

    mocks["crawl_job_repo"].create.assert_not_called()
    mocks["crawler"].crawl.assert_not_called()


def test_crawler_failure_marks_job_failed(mocks: dict[str, MagicMock]) -> None:
    mocks["source_repo"].get_by_id.return_value = _source()
    mocks["crawl_job_repo"].create.return_value = 52
    mocks["crawler"].crawl.side_effect = RuntimeError("browser crashed")

    orchestrator = _build(mocks)
    with pytest.raises(RepositoryError):
        orchestrator.run_crawl(1)

    mocks["crawl_job_repo"].mark_failed.assert_called_once()
    mocks["crawl_job_repo"].mark_succeeded.assert_not_called()


def test_page_failure_does_not_abort_crawl(mocks: dict[str, MagicMock]) -> None:
    mocks["source_repo"].get_by_id.return_value = _source()
    mocks["crawl_job_repo"].create.return_value = 53
    mocks["crawler"].crawl.return_value = [
        _result("https://site.test/bad"),
        _result("https://site.test/good"),
    ]
    mocks["doc_repo"].get_by_content_hash.return_value = None
    mocks["doc_repo"].upsert.side_effect = lambda doc: _document(
        doc.id or 7, doc.status, doc.source_locator
    )
    # First page raises during chunking, second succeeds.
    mocks["parser"].parse_from_string.return_value = MagicMock()
    mocks["chunker"].chunk_document.side_effect = [
        RuntimeError("parse error"),
        [_chunk("c1", 7)],
    ]
    mocks["embedder"].embed_batch.return_value = [[0.1, 0.2, 0.3]]

    orchestrator = _build(mocks)
    job_id = orchestrator.run_crawl(1)

    assert job_id == 53
    mocks["crawl_job_repo"].mark_succeeded.assert_called_once_with(53, 2)
    # Only the good page produced vector writes.
    assert mocks["vector_store"].upsert.call_count == 1


def test_stale_pages_pruned_on_recrawl(mocks: dict[str, MagicMock]) -> None:
    cleanup = MagicMock()
    cleanup.reconcile_site_pages.return_value = 1
    mocks["cleanup"] = cleanup
    mocks["source_repo"].get_by_id.return_value = _source()
    mocks["crawl_job_repo"].create.return_value = 60
    mocks["crawler"].crawl.return_value = [
        _result("https://site.test/"),
        _result("https://site.test/a"),
    ]
    mocks["doc_repo"].get_by_content_hash.return_value = None
    mocks["doc_repo"].upsert.side_effect = lambda doc: _document(
        doc.id or 7, doc.status, doc.source_locator
    )
    mocks["parser"].parse_from_string.return_value = MagicMock()
    mocks["chunker"].chunk_document.return_value = [_chunk("c1", 7)]
    mocks["embedder"].embed_batch.return_value = [[0.1, 0.2, 0.3]]

    orchestrator = _build(mocks)
    orchestrator.run_crawl(1)

    cleanup.reconcile_site_pages.assert_called_once()
    args, _kwargs = cleanup.reconcile_site_pages.call_args
    assert args[0] == "https://site.test/"
    # The keep-set is exactly the URLs discovered this run.
    assert args[1] == {"https://site.test/", "https://site.test/a"}


def test_no_cleanup_means_no_pruning(mocks: dict[str, MagicMock]) -> None:
    mocks["source_repo"].get_by_id.return_value = _source()
    mocks["crawl_job_repo"].create.return_value = 61
    mocks["crawler"].crawl.return_value = [_result("https://site.test/")]
    mocks["doc_repo"].get_by_content_hash.return_value = None
    mocks["doc_repo"].upsert.side_effect = lambda doc: _document(
        doc.id or 7, doc.status, doc.source_locator
    )
    mocks["parser"].parse_from_string.return_value = MagicMock()
    mocks["chunker"].chunk_document.return_value = [_chunk("c1", 7)]
    mocks["embedder"].embed_batch.return_value = [[0.1, 0.2, 0.3]]

    orchestrator = _build(mocks)
    # Must not raise even though no cleanup service is wired.
    assert orchestrator.run_crawl(1) == 61
