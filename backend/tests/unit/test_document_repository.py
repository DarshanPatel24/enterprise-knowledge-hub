"""Unit tests for document repository locator-based lookups.

An in-memory SQLite database verifies the change-detection and folder-pruning
helpers: ``get_by_source_locator`` returns the most recent non-deleted document
for a locator, and ``list_by_source_prefix`` returns non-deleted documents under
a folder prefix.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.data.sql.models import DocumentModel
from app.domain import Classification, DocumentStatus, SourceType
from app.repositories.document_repository import DocumentRepository


@pytest.fixture
def session() -> Iterator[Session]:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    # Create the full schema so relationship-driven operations (e.g. hard delete
    # cascading to chunks) resolve against real tables.
    DocumentModel.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    db = factory()
    try:
        yield db
    finally:
        db.close()


def _add(
    session: Session,
    *,
    locator: str,
    status: DocumentStatus = DocumentStatus.INDEXED,
    content_hash: str = "h",
    source_type: SourceType = SourceType.FILE,
) -> DocumentModel:
    now = datetime.now(UTC)
    model = DocumentModel(
        title="Doc",
        source_type=source_type.value,
        source_locator=locator,
        mime_type=None,
        classification=Classification.INTERNAL.value,
        content_hash=content_hash,
        status=status.value,
        embedding_model_version="bge-m3",
        created_at=now,
        modified_at=now,
    )
    session.add(model)
    session.flush()
    return model


def test_get_by_source_locator_returns_latest_non_deleted(session: Session) -> None:
    _add(session, locator="C:/docs/a.pdf", status=DocumentStatus.DELETED)
    latest = _add(session, locator="C:/docs/a.pdf", content_hash="new")
    repo = DocumentRepository(session)

    found = repo.get_by_source_locator("C:/docs/a.pdf")

    assert found is not None
    assert found.id == latest.id
    assert found.content_hash == "new"


def test_get_by_source_locator_ignores_only_deleted(session: Session) -> None:
    _add(session, locator="C:/docs/gone.pdf", status=DocumentStatus.DELETED)
    repo = DocumentRepository(session)

    assert repo.get_by_source_locator("C:/docs/gone.pdf") is None


def test_list_by_source_prefix_filters_by_prefix_and_status(session: Session) -> None:
    _add(session, locator="C:/docs/IT/a.pdf")
    _add(session, locator="C:/docs/IT/sub/b.pdf")
    _add(session, locator="C:/docs/HR/c.pdf")
    _add(session, locator="C:/docs/IT/old.pdf", status=DocumentStatus.DELETED)
    repo = DocumentRepository(session)

    results = repo.list_by_source_prefix("C:/docs/IT/")

    locators = {doc.source_locator for doc in results}
    assert locators == {"C:/docs/IT/a.pdf", "C:/docs/IT/sub/b.pdf"}


def test_list_by_source_type_and_prefix_filters_by_type(session: Session) -> None:
    _add(
        session,
        locator="https://site.test/a",
        source_type=SourceType.WEBSITE,
    )
    _add(
        session,
        locator="https://site.test/b",
        source_type=SourceType.WEBSITE,
    )
    # Same prefix but a different source type must be excluded.
    _add(
        session,
        locator="https://site.test/file.pdf",
        source_type=SourceType.FILE,
    )
    # Website page under the prefix but soft-deleted must be excluded.
    _add(
        session,
        locator="https://site.test/gone",
        source_type=SourceType.WEBSITE,
        status=DocumentStatus.DELETED,
    )
    repo = DocumentRepository(session)

    results = repo.list_by_source_type_and_prefix(
        SourceType.WEBSITE, "https://site.test/"
    )

    locators = {doc.source_locator for doc in results}
    assert locators == {"https://site.test/a", "https://site.test/b"}


def test_delete_hard_removes_record(session: Session) -> None:
    model = _add(session, locator="C:/docs/purge.pdf")
    repo = DocumentRepository(session)

    repo.delete(model.id)

    assert repo.get_by_id(model.id) is None
    assert session.get(DocumentModel, model.id) is None


def test_delete_unknown_document_is_noop(session: Session) -> None:
    repo = DocumentRepository(session)

    repo.delete(9999)  # must not raise
