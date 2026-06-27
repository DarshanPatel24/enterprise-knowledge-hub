"""Ingestion orchestrator: parse -> chunk -> embed -> persist -> audit.

Coordinates the full ingestion pipeline for a single file while keeping SQL
Server (system of record) and Qdrant (retrieval projection) consistent. All
writes are idempotent and keyed by stable identifiers so re-running ingestion
reconciles rather than duplicates.
"""

from __future__ import annotations

import hashlib
from datetime import UTC, datetime
from pathlib import Path

from app.core.exceptions import AppError, RepositoryError
from app.core.logger import get_logger
from app.core.metrics import (
    INGESTION_FAILED,
    INGESTION_SUCCEEDED,
    INGESTION_TOTAL,
    MetricsCollector,
)
from app.data.vector.vector_store import VectorStore
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.chunk import Chunk
from app.domain.document import Document
from app.repositories.chunk_repository import ChunkRepository
from app.repositories.document_repository import DocumentRepository
from app.repositories.processing_job_repository import ProcessingJobRepository
from app.services.ingestion.chunking import SemanticChunker
from app.services.ingestion.document_parser import ParserDispatcher
from app.services.ingestion.embedding import EmbeddingService
from app.services.security.audit_service import AuditService

logger = get_logger(__name__)


class IngestionOrchestrator:
    """Runs the end-to-end ingestion pipeline for individual files."""

    def __init__(
        self,
        *,
        parser: ParserDispatcher,
        chunker: SemanticChunker,
        embedder: EmbeddingService,
        document_repository: DocumentRepository,
        chunk_repository: ChunkRepository,
        job_repository: ProcessingJobRepository,
        vector_store: VectorStore,
        audit_service: AuditService,
        metrics: MetricsCollector | None = None,
    ) -> None:
        self._parser = parser
        self._chunker = chunker
        self._embedder = embedder
        self._documents = document_repository
        self._chunks = chunk_repository
        self._jobs = job_repository
        self._vectors = vector_store
        self._audit = audit_service
        self._metrics = metrics

    def ingest_file(
        self,
        file_path: Path,
        *,
        title: str | None = None,
        classification: Classification,
        acl_role_names: tuple[str, ...],
        acl_role_ids: tuple[int, ...],
        source_type: SourceType = SourceType.FILE,
        user_id: int | None = None,
        mime_type: str | None = None,
    ) -> int:
        """Ingest a single file and return its document id.

        Skips work when an indexed document with the same content hash already
        exists. On any failure the document and job are marked failed and a
        typed error is raised.
        """
        content_hash = self._hash_file(file_path)
        source_locator = str(file_path)
        existing = self._documents.get_by_source_locator(source_locator)
        if (
            existing is not None
            and existing.status == DocumentStatus.INDEXED
            and existing.content_hash == content_hash
        ):
            logger.info(
                "ingest_skip_unchanged",
                document_id=existing.id,
                source_locator=existing.source_locator,
            )
            return existing.id

        # Source exists but changed (or a prior attempt failed): drop the stale
        # chunks and vectors first so the projection is replaced, not grown.
        if existing is not None:
            self._vectors.delete_by_document(existing.id)
            self._chunks.delete_by_document(existing.id)

        document = self._documents.upsert(
            Document(
                id=existing.id if existing else 0,
                title=title or file_path.stem,
                source_type=source_type,
                source_locator=source_locator,
                mime_type=mime_type,
                classification=classification,
                content_hash=content_hash,
                status=DocumentStatus.PROCESSING,
                embedding_model_version=self._embedder.model_version,
                created_at=datetime.now(UTC),
                modified_at=datetime.now(UTC),
                indexed_at=None,
            )
        )
        job_id = self._jobs.create(document_id=document.id, stage="parse")

        try:
            parsed = self._parser.parse(file_path, mime_type=mime_type)

            self._jobs.update_stage(job_id, "chunk")
            chunks = self._chunker.chunk_document(
                parsed,
                document_id=document.id,
                classification=classification,
                acl_roles=acl_role_names,
                embedding_model_version=self._embedder.model_version,
            )
            if not chunks:
                raise RepositoryError(
                    "No chunks produced from document",
                    details=f"document_id={document.id}",
                )

            self._jobs.update_stage(job_id, "embed")
            vectors = self._embedder.embed_batch([c.content for c in chunks])
            if len(vectors) != len(chunks):
                raise RepositoryError(
                    "Embedding count mismatch",
                    details=f"chunks={len(chunks)} vectors={len(vectors)}",
                )

            self._jobs.update_stage(job_id, "index")
            self._persist_chunks(
                chunks,
                vectors,
                acl_role_ids,
                title=document.title,
                source_locator=document.source_locator,
            )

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
            self._jobs.mark_succeeded(job_id)
            if self._metrics:
                self._metrics.increment(INGESTION_TOTAL)
                self._metrics.increment(INGESTION_SUCCEEDED)
            self._audit.log_ingest(
                user_id=user_id,
                document_id=str(document.id),
                details=f"chunks={len(chunks)} source={source_type.value}",
            )
            logger.info(
                "ingest_complete", document_id=document.id, chunk_count=len(chunks)
            )
            return document.id
        except AppError as exc:
            self._fail(document.id, job_id, str(exc))
            if self._metrics:
                self._metrics.increment(INGESTION_TOTAL)
                self._metrics.increment(INGESTION_FAILED)
            raise
        except Exception as exc:  # noqa: BLE001 - boundary: wrap as typed error
            self._fail(document.id, job_id, str(exc))
            if self._metrics:
                self._metrics.increment(INGESTION_TOTAL)
                self._metrics.increment(INGESTION_FAILED)
            raise RepositoryError("Ingestion failed", details=str(exc)) from exc

    def delete_file(self, source_locator: str, *, user_id: int | None = None) -> None:
        """Remove a document's chunks from both stores and soft-delete it."""
        target = self._find_by_locator(source_locator)
        if target is None:
            logger.info("delete_noop_unknown_source", source_locator=source_locator)
            return
        self._vectors.delete_by_document(target.id)
        self._chunks.delete_by_document(target.id)
        self._documents.soft_delete(target.id)
        self._audit.log_ingest(
            user_id=user_id,
            document_id=str(target.id),
            details="deleted",
        )
        logger.info("delete_complete", document_id=target.id)

    def _persist_chunks(
        self,
        chunks: list[Chunk],
        vectors: list[list[float]],
        acl_role_ids: tuple[int, ...],
        *,
        title: str = "",
        source_locator: str = "",
    ) -> None:
        self._chunks.upsert_batch(chunks)
        for chunk, vector in zip(chunks, vectors, strict=True):
            self._vectors.upsert(
                chunk_id=chunk.id,
                vector=vector,
                payload=_build_payload(
                    chunk, title=title, source_locator=source_locator
                ),
            )
            self._chunks.set_acl(chunk.id, acl_role_ids)

    def _fail(self, document_id: int, job_id: int, error: str) -> None:
        try:
            self._jobs.mark_failed(job_id, error)
            current = self._documents.get_by_id(document_id)
            if current is not None:
                self._documents.upsert(
                    Document(
                        id=current.id,
                        title=current.title,
                        source_type=current.source_type,
                        source_locator=current.source_locator,
                        mime_type=current.mime_type,
                        classification=current.classification,
                        content_hash=current.content_hash,
                        status=DocumentStatus.FAILED,
                        embedding_model_version=current.embedding_model_version,
                        created_at=current.created_at,
                        modified_at=datetime.now(UTC),
                        indexed_at=current.indexed_at,
                    )
                )
        except Exception as exc:  # noqa: BLE001 - never mask original failure
            logger.warning("ingest_fail_cleanup_error", error=str(exc))
        logger.warning("ingest_failed", document_id=document_id)

    def _find_by_locator(self, source_locator: str) -> Document | None:
        return self._documents.get_by_source_locator(source_locator)

    @staticmethod
    def _hash_file(file_path: Path) -> str:
        digest = hashlib.sha256()
        with file_path.open("rb") as handle:
            for block in iter(lambda: handle.read(65536), b""):
                digest.update(block)
        return digest.hexdigest()


def _build_payload(
    chunk: Chunk, *, title: str = "", source_locator: str = ""
) -> dict[str, object]:
    """Build the Qdrant payload for a chunk.

    Includes the security fields used for pre-filtering (classification and
    acl_roles) plus citation metadata for grounded answers. The document title
    and source locator are denormalized into the payload so the retrieval
    projection is self-describing and citations have a name even if the SQL
    document lookup is unavailable (SQL remains the source of truth).
    """
    return {
        "document_id": chunk.document_id,
        "classification": chunk.classification.value,
        "acl_roles": list(chunk.acl_roles),
        "section_name": chunk.section_name,
        "page_number": chunk.page_number,
        "heading_path": chunk.heading_path,
        "hierarchy_level": chunk.hierarchy_level,
        "parent_chunk_id": chunk.parent_chunk_id,
        "content": chunk.content,
        "title": title,
        "source_locator": source_locator,
    }
