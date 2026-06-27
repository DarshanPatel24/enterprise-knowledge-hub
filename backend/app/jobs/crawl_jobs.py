"""Crawl job entry points.

Assembles a :class:`CrawlOrchestrator` with a fresh database session and runs a
crawl for a single website source. Used by the API (via background tasks) and,
later, by the scheduled job runner. Runs outside the request scope, so it owns
its own transactional session.
"""

from __future__ import annotations

import json

from app.config import Settings
from app.core.exceptions import NotFoundError
from app.core.logger import get_logger
from app.data.sql.connection import session_scope
from app.data.vector.vector_store import VectorStore
from app.dependencies import get_embedding_service
from app.domain import Classification
from app.jobs._helpers import acl_for_classification
from app.repositories.audit_repository import AuditRepository
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.crawl_job_repository import CrawlJobRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.failed_event_repository import FailedEventRepository
from app.repositories.processing_job_repository import ProcessingJobRepository
from app.repositories.role_repository import RoleRepository
from app.repositories.website_source_repository import WebsiteSourceRepository
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.crawl_orchestrator import CrawlOrchestrator
from app.services.ingestion.document_parser import HtmlParser
from app.services.ingestion.source_cleanup import SourceCleanupService
from app.services.ingestion.web_crawler import WebCrawler
from app.services.security.audit_service import AuditService

logger = get_logger(__name__)


def run_crawl_for_source(
    source_id: int,
    *,
    settings: Settings,
    vector_store: VectorStore,
    user_id: int | None = None,
    scope: str = "domain",
) -> int:
    """Run a full crawl for ``source_id`` and return the crawl job id."""
    classification = Classification(settings.default_document_classification)

    with session_scope() as session:
        website_source_repo = WebsiteSourceRepository(session)
        source = website_source_repo.get_by_id(source_id)
        if source is None:
            raise NotFoundError(
                "Website source not found", details=f"source_id={source_id}"
            )

        role_repo = RoleRepository(session)
        acl_role_names, acl_role_ids = acl_for_classification(classification, role_repo)

        # Honor the per-source crawl depth from the manifest (stored as
        # allowed_depth). The global crawler_max_depth is only an advisory
        # ceiling; exceeding it is logged, never silently clamped.
        effective_depth = source.allowed_depth
        if effective_depth > settings.crawler_max_depth:
            logger.warning(
                "crawl_depth_exceeds_global_ceiling",
                source_id=source_id,
                source_depth=effective_depth,
                global_ceiling=settings.crawler_max_depth,
            )

        crawler = WebCrawler(
            max_depth=effective_depth,
            timeout_ms=settings.crawler_timeout_ms,
            rate_limit_seconds=settings.crawler_rate_limit_seconds,
            user_agent=settings.crawler_user_agent,
            max_pages=settings.crawler_max_pages_per_run,
            render_wait_ms=settings.crawler_render_wait_ms,
            scope=scope,
        )
        logger.info(
            "crawl_config_resolved",
            source_id=source_id,
            base_url=source.base_url,
            depth=effective_depth,
            max_pages=settings.crawler_max_pages_per_run,
            timeout_ms=settings.crawler_timeout_ms,
            render_wait_ms=settings.crawler_render_wait_ms,
            rate_limit_seconds=settings.crawler_rate_limit_seconds,
            scope=scope,
        )
        document_repo = DocumentRepository(session)
        chunk_repo = ChunkRepository(session)
        audit_service = AuditService(audit_repository=AuditRepository(session))
        source_cleanup = SourceCleanupService(
            document_repository=document_repo,
            chunk_repository=chunk_repo,
            vector_store=vector_store,
            website_source_repository=website_source_repo,
            audit_service=audit_service,
        )
        orchestrator = CrawlOrchestrator(
            crawler=crawler,
            html_parser=HtmlParser(),
            chunker=SemanticChunker(max_tokens_per_chunk=settings.max_tokens_per_chunk),
            embedder=get_embedding_service(),
            document_repository=document_repo,
            chunk_repository=chunk_repo,
            job_repository=ProcessingJobRepository(session),
            website_source_repository=website_source_repo,
            crawl_job_repository=CrawlJobRepository(session),
            vector_store=vector_store,
            audit_service=audit_service,
            classification=classification,
            acl_role_names=acl_role_names,
            acl_role_ids=acl_role_ids,
            source_cleanup=source_cleanup,
        )
        job_id = orchestrator.run_crawl(source_id, user_id=user_id)
        logger.info("crawl_job_finished", source_id=source_id, job_id=job_id)
        return job_id


def _write_crawl_dead_letter(source_id: int, exc: Exception) -> None:
    """Best-effort dead-letter write for a failed crawl job."""
    try:
        with session_scope() as session:
            FailedEventRepository(session).create(
                event_type="website_crawl",
                payload_json=json.dumps({"source_id": source_id}),
                error_message=str(exc),
            )
    except Exception as dl_exc:  # noqa: BLE001 - dead-letter write is best-effort
        logger.warning("dead_letter_write_failed", error=str(dl_exc))
