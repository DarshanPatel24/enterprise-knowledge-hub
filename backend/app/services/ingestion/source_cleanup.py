"""Source cleanup service: hard-delete cascade across SQL and Qdrant.

Removing a source (a website or one of its pages) must reconcile both stores so
the SQL system of record and the Qdrant retrieval projection never drift and
stale content does not accumulate. This service centralizes that cascade so the
ingestion script, crawl orchestration, and the management API all delete in the
same, consistent way:

    vectors (Qdrant) -> chunks + ACL (SQL) -> document (SQL) -> source (SQL)

Deletes are hard (the record is removed, not tombstoned) to keep storage bounded
for sources the operator has explicitly removed.
"""

from __future__ import annotations

from app.core.logger import get_logger
from app.data.vector.vector_store import VectorStore
from app.domain import SourceType
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.website_source_repository import WebsiteSourceRepository
from app.services.security.audit_service import AuditService

logger = get_logger(__name__)


class SourceCleanupService:
    """Reconciles SQL and Qdrant when sources or pages are removed."""

    def __init__(
        self,
        *,
        document_repository: DocumentRepository,
        chunk_repository: ChunkRepository,
        vector_store: VectorStore,
        website_source_repository: WebsiteSourceRepository,
        audit_service: AuditService,
    ) -> None:
        self._documents = document_repository
        self._chunks = chunk_repository
        self._vectors = vector_store
        self._sources = website_source_repository
        self._audit = audit_service

    def purge_document(self, document_id: int, *, user_id: int | None = None) -> None:
        """Hard-delete a single document and its chunks/vectors from both stores."""
        self._vectors.delete_by_document(document_id)
        self._chunks.delete_by_document(document_id)
        self._documents.delete(document_id)
        self._audit.log_ingest(
            user_id=user_id,
            document_id=str(document_id),
            details="purged",
        )
        logger.info("source_cleanup_document_purged", document_id=document_id)

    def reconcile_site_pages(
        self,
        base_url: str,
        keep_locators: set[str],
        *,
        user_id: int | None = None,
    ) -> int:
        """Hard-delete crawled pages under ``base_url`` not in ``keep_locators``.

        ``keep_locators`` is the set of page URLs discovered by the latest crawl.
        Any indexed page under the site that is no longer present is removed so a
        page deleted at the source disappears from the knowledge base too.
        Returns the number of pages purged.
        """
        purged = 0
        for document in self._documents.list_by_source_type_and_prefix(
            SourceType.WEBSITE, base_url
        ):
            if document.source_locator in keep_locators:
                continue
            self.purge_document(document.id, user_id=user_id)
            purged += 1
        if purged:
            logger.info(
                "source_cleanup_stale_pages_purged",
                base_url=base_url,
                purged=purged,
            )
        return purged

    def purge_website_source(
        self, source_id: int, *, user_id: int | None = None
    ) -> int:
        """Hard-delete a website source and all of its crawled pages.

        Removes every document crawled under the source's base URL (and their
        chunks/vectors) before deleting the source record. Returns the number of
        pages purged. Deleting an unknown source is a no-op.
        """
        source = self._sources.get_by_id(source_id)
        if source is None:
            logger.info("source_cleanup_unknown_source", source_id=source_id)
            return 0
        purged = 0
        for document in self._documents.list_by_source_type_and_prefix(
            SourceType.WEBSITE, source.base_url
        ):
            self.purge_document(document.id, user_id=user_id)
            purged += 1
        self._sources.delete(source_id)
        logger.info(
            "source_cleanup_website_source_purged",
            source_id=source_id,
            base_url=source.base_url,
            purged=purged,
        )
        return purged
