"""Document repository: persistence for governed documents."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.data.sql.models import DocumentModel
from app.domain import Classification, DocumentStatus, SourceType
from app.domain.document import Document


class DocumentRepository:
    """Read/write access to document records (system of record)."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get_by_id(self, document_id: int) -> Document | None:
        """Return a document by primary key, or None."""
        model = self._session.get(DocumentModel, document_id)
        return self._to_domain(model) if model else None

    def get_by_content_hash(self, content_hash: str) -> Document | None:
        """Return a document by content hash (used for idempotent ingest)."""
        stmt = select(DocumentModel).where(DocumentModel.content_hash == content_hash)
        model = self._session.execute(stmt).scalar_one_or_none()
        return self._to_domain(model) if model else None

    def get_by_source_locator(self, source_locator: str) -> Document | None:
        """Return the most recent non-deleted document for a source locator.

        Change detection keys on the stable source locator (file path or page
        URL), so a modified source reconciles into the same record instead of
        accumulating duplicates.
        """
        stmt = (
            select(DocumentModel)
            .where(DocumentModel.source_locator == source_locator)
            .where(DocumentModel.status != DocumentStatus.DELETED.value)
            .order_by(DocumentModel.id.desc())
        )
        model = self._session.execute(stmt).scalars().first()
        return self._to_domain(model) if model else None

    def list_by_source_prefix(self, prefix: str) -> list[Document]:
        """Return non-deleted documents whose source locator starts with prefix.

        Used by folder pruning to find documents that originated from a folder
        so sources removed from disk can be cleaned from the knowledge base.
        """
        stmt = (
            select(DocumentModel)
            .where(DocumentModel.source_locator.startswith(prefix, autoescape=True))
            .where(DocumentModel.status != DocumentStatus.DELETED.value)
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def list_by_source_type_and_prefix(
        self, source_type: SourceType, prefix: str
    ) -> list[Document]:
        """Return non-deleted documents of a source type under a locator prefix.

        Used by website reconciliation to find crawled pages that belong to a
        registered site (their page URL starts with the site's base URL) so
        pages removed from the site can be pruned from both stores.
        """
        stmt = (
            select(DocumentModel)
            .where(DocumentModel.source_type == source_type.value)
            .where(DocumentModel.source_locator.startswith(prefix, autoescape=True))
            .where(DocumentModel.status != DocumentStatus.DELETED.value)
        )
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def list_by_status(self, status: DocumentStatus) -> list[Document]:
        """Return documents filtered by status."""
        stmt = select(DocumentModel).where(DocumentModel.status == status.value)
        models = self._session.execute(stmt).scalars().all()
        return [self._to_domain(m) for m in models]

    def upsert(self, document: Document) -> Document:
        """Insert or update a document by id and return the persisted entity."""
        model = self._session.get(DocumentModel, document.id) if document.id else None
        if model is None:
            model = DocumentModel()
            self._session.add(model)
        model.title = document.title
        model.source_type = document.source_type.value
        model.source_locator = document.source_locator
        model.mime_type = document.mime_type
        model.classification = document.classification.value
        model.content_hash = document.content_hash
        model.status = document.status.value
        model.embedding_model_version = document.embedding_model_version
        model.modified_at = datetime.now(UTC)
        if document.indexed_at is not None:
            model.indexed_at = document.indexed_at
        self._session.flush()
        return self._to_domain(model)

    def soft_delete(self, document_id: int) -> None:
        """Mark a document as deleted without removing the record."""
        model = self._session.get(DocumentModel, document_id)
        if model is not None:
            model.status = DocumentStatus.DELETED.value
            model.modified_at = datetime.now(UTC)
            self._session.flush()

    def delete(self, document_id: int) -> None:
        """Permanently remove a document record (hard delete).

        Callers are responsible for removing the document's chunks and vectors
        first so the SQL system of record and the Qdrant projection stay
        consistent.
        """
        model = self._session.get(DocumentModel, document_id)
        if model is not None:
            self._session.delete(model)
            self._session.flush()

    def _to_domain(self, model: DocumentModel) -> Document:
        return Document(
            id=model.id,
            title=model.title,
            source_type=SourceType(model.source_type),
            source_locator=model.source_locator,
            mime_type=model.mime_type,
            classification=Classification(model.classification),
            content_hash=model.content_hash,
            status=DocumentStatus(model.status),
            embedding_model_version=model.embedding_model_version,
            created_at=model.created_at,
            modified_at=model.modified_at,
            indexed_at=model.indexed_at,
        )
