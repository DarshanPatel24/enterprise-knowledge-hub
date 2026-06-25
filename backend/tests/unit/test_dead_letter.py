"""Unit tests for the FailedEventRepository (dead-letter table)."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.data.sql.models import FailedEventModel
from app.repositories.failed_event_repository import FailedEventRepository


@pytest.fixture
def session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    FailedEventModel.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return factory()


def test_create_and_list_unresolved(session: Session) -> None:
    repo = FailedEventRepository(session)
    repo.create(
        event_type="folder_ingest",
        payload_json='{"file_path": "C:/docs/a.pdf"}',
        error_message="parse failed",
    )
    session.commit()

    events = repo.list_unresolved()
    assert len(events) == 1
    assert events[0].event_type == "folder_ingest"
    assert events[0].resolved is False
    assert events[0].retry_count == 0


def test_increment_retry(session: Session) -> None:
    repo = FailedEventRepository(session)
    event_id = repo.create(
        event_type="website_crawl",
        payload_json='{"source_id": 1}',
        error_message="timeout",
    )
    session.commit()

    repo.increment_retry(event_id)
    session.commit()

    events = repo.list_unresolved()
    assert events[0].retry_count == 1


def test_mark_resolved_removes_from_unresolved(session: Session) -> None:
    repo = FailedEventRepository(session)
    event_id = repo.create(
        event_type="folder_ingest",
        payload_json='{"file_path": "C:/b.pdf"}',
        error_message="embedding error",
    )
    session.commit()

    repo.mark_resolved(event_id)
    session.commit()

    assert repo.list_unresolved() == []
    all_events = repo.list_all()
    assert len(all_events) == 1
    assert all_events[0].resolved is True


def test_delete_resolved_before_cutoff(session: Session) -> None:
    repo = FailedEventRepository(session)
    event_id = repo.create(
        event_type="folder_ingest",
        payload_json='{}',
        error_message="old error",
    )
    session.commit()
    repo.mark_resolved(event_id)
    session.commit()

    future = datetime(2099, 1, 1, tzinfo=UTC)
    deleted = repo.delete_resolved_before(future)
    session.commit()

    assert deleted == 1
    assert repo.list_all() == []
