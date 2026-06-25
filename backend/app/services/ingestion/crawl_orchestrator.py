"""Crawl orchestrator: crawl -> parse -> chunk -> embed -> persist -> audit.

Coordinates a full website crawl run for a single registered source, keeping
SQL Server (system of record) and Qdrant (retrieval projection) consistent.
Each discovered page is treated as a document; writes are idempotent and keyed
by stable identifiers so re-crawling reconciles rather than duplicates.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime

from app.core.exceptions import AppError, NotFoundError, RepositoryError
from app.core.logger import get_logger
from app.data.vector.vector_store import VectorStore
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.chunk import Chunk
from app.domain.document import Document
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.crawl_job_repository import CrawlJobRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.processing_job_repository import ProcessingJobRepository
from app.repositories.website_source_repository import WebsiteSourceRepository
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.document_parser import HtmlParser
from app.services.ingestion.embedding import EmbeddingService
from app.services.ingestion.ingestion_orchestrator import _build_payload
from app.services.ingestion.web_crawler import CrawlResult, WebCrawler
from app.services.security.audit_service import AuditService

logger = get_logger(__name__)


class CrawlOrchestrator:
    """Runs the end-to-end crawl + ingestion pipeline for a website source."""

    def __init__(
        self,
        *,
        crawler: WebCrawler,
        html_parser: HtmlParser,
        chunker: SemanticChunker,
        embedder: EmbeddingService,
        document_repository: DocumentRepository,
        chunk_repository: ChunkRepository,
        job_repository: ProcessingJobRepository,
        website_source_repository: WebsiteSourceRepository,
        crawl_job_repository: CrawlJobRepository,
        vector_store: VectorStore,
        audit_service: AuditService,
        classification: Classification,
        acl_role_names: tuple[str, ...],
        acl_role_ids: tuple[int, ...],
    ) -> None:
        self._crawler = crawler
        self._parser = html_parser
        self._chunker = chunker
        self._embedder = embedder
        self._documents = document_repository
        self._chunks = chunk_repository
        self._jobs = job_repository
        self._sources = website_source_repository
        self._crawl_jobs = crawl_job_repository
        self._vectors = vector_store
        self._audit = audit_service
        self._classification = classification
        self._acl_role_names = acl_role_names
        self._acl_role_ids = acl_role_ids

    def run_crawl(self, source_id: int, *, user_id: int | None = None) -> int:
        """Crawl a registered website source and ingest discovered pages.

        Returns the crawl job id. On failure the crawl job is marked failed and
        a typed error is raised.
        """
        source = self._sources.get_by_id(source_id)
        if source is None:
            raise NotFoundError(
                "Website source not found", details=f"source_id={source_id}"
            )

        job_id = self._crawl_jobs.create(source_id)
        self._crawl_jobs.mark_running(job_id)

        try:
            results = self._crawler.crawl(source.base_url)
            indexed_count = 0
            for result in results:
                if self._ingest_page(result, user_id=user_id):
                    indexed_count += 1

            self._crawl_jobs.mark_succeeded(job_id, len(results))
            self._sources.update_last_crawled(source_id, datetime.now(UTC))
            self._audit.log_crawl(
                user_id=user_id,
                source_id=str(source_id),
                details=f"discovered={len(results)} indexed={indexed_count}",
            )
            logger.info(
                "crawl_run_complete",
                source_id=source_id,
                discovered=len(results),
                indexed=indexed_count,
            )
            return job_id
        except AppError as exc:
            self._crawl_jobs.mark_failed(job_id, str(exc))
            logger.warning("crawl_run_failed", source_id=source_id, error=str(exc))
            raise
        except Exception as exc:  # noqa: BLE001 - boundary: wrap as typed error
            self._crawl_jobs.mark_failed(job_id, str(exc))
            logger.warning("crawl_run_failed", source_id=source_id, error=str(exc))
            raise RepositoryError("Crawl failed", details=str(exc)) from exc

    def _ingest_page(self, result: CrawlResult, *, user_id: int | None) -> bool:
        """Parse, chunk, embed, and persist a single crawled page.

        Returns True when the page was (re)indexed, False when skipped because
        its content was unchanged. Page-level failures are logged and skipped so
        one bad page never aborts the whole crawl.
        """
        content_hash = hashlib.sha256(result.html_content.encode("utf-8")).hexdigest()
        existing = self._documents.get_by_content_hash(content_hash)
        if existing is not None and existing.status == DocumentStatus.INDEXED:
            logger.info("crawl_skip_unchanged", url=result.url, document_id=existing.id)
            return False

        try:
            document = self._documents.upsert(
                Document(
                    id=existing.id if existing else 0,
                    title=result.title or result.url,
                    source_type=SourceType.WEBSITE,
                    source_locator=result.url,
                    mime_type="text/html",
                    classification=self._classification,
                    content_hash=content_hash,
                    status=DocumentStatus.PROCESSING,
                    embedding_model_version=self._embedder.model_version,
                    created_at=datetime.now(UTC),
                    modified_at=datetime.now(UTC),
                    indexed_at=None,
                )
            )

            parsed = self._parser.parse_from_string(
                result.html_content,
                source_locator=result.url,
                title=result.title,
            )
            chunks = self._chunker.chunk_document(
                parsed,
                document_id=document.id,
                classification=self._classification,
                acl_roles=self._acl_role_names,
                embedding_model_version=self._embedder.model_version,
            )
            if not chunks:
                logger.info("crawl_skip_empty", url=result.url)
                self._documents.soft_delete(document.id)
                return False

            vectors = self._embedder.embed_batch([c.content for c in chunks])
            if len(vectors) != len(chunks):
                raise RepositoryError(
                    "Embedding count mismatch",
                    details=f"chunks={len(chunks)} vectors={len(vectors)}",
                )

            self._persist_chunks(chunks, vectors)

            self._documents.upsert(
                Document(
                    id=document.id,
                    title=document.title,
                    source_type=document.source_type,
                    source_locator=document.source_locator,
                    mime_type=document.mime_type,
                    classification=document.classification,
                    content_hash=document.content_hash,
                    status=DocumentStatus.INDEXED,
                    embedding_model_version=self._embedder.model_version,
                    created_at=document.created_at,
                    modified_at=datetime.now(UTC),
                    indexed_at=datetime.now(UTC),
                )
            )
            logger.info(
                "crawl_page_indexed",
                url=result.url,
                document_id=document.id,
                chunk_count=len(chunks),
            )
            return True
        except Exception as exc:  # noqa: BLE001 - skip bad page, continue crawl
            logger.warning("crawl_page_ingest_failed", url=result.url, error=str(exc))
            return False

    def _persist_chunks(
        self, chunks: list[Chunk], vectors: list[list[float]]
    ) -> None:
        self._chunks.upsert_batch(chunks)
        for chunk, vector in zip(chunks, vectors, strict=True):
            self._vectors.upsert(
                chunk_id=chunk.id,
                vector=vector,
                payload=_build_payload(chunk),
            )
            self._chunks.set_acl(chunk.id, self._acl_role_ids)
