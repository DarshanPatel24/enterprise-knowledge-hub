"""Unit tests for AuditRepository.list_recent filtering and limits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.data.sql.models import AuditLogModel
from app.domain import AuditAction
from app.repositories.audit_repository import AuditRepository


@pytest.fixture
def session() -> Session:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    AuditLogModel.__table__.create(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return factory()


def _seed(session: Session) -> None:
    base = datetime(2024, 1, 1, tzinfo=UTC)
    rows = [
        AuditLogModel(
            user_id=1,
            action=AuditAction.SEARCH.value,
            resource_type="query",
            resource_id=None,
            timestamp=base + timedelta(minutes=1),
            details=None,
        ),
        AuditLogModel(
            user_id=1,
            action=AuditAction.INGEST.value,
            resource_type="document",
            resource_id="10",
            timestamp=base + timedelta(minutes=2),
            details=None,
        ),
        AuditLogModel(
            user_id=2,
            action=AuditAction.SEARCH.value,
            resource_type="query",
            resource_id=None,
            timestamp=base + timedelta(minutes=3),
            details=None,
        ),
    ]
    session.add_all(rows)
    session.commit()


def test_list_recent_no_filter_returns_all(session: Session) -> None:
    _seed(session)
    repo = AuditRepository(session)
    events = repo.list_recent()
    assert len(events) == 3
    # Newest first.
    assert events[0].action == AuditAction.SEARCH
    assert events[0].user_id == 2


def test_list_recent_with_action_filter(session: Session) -> None:
    _seed(session)
    repo = AuditRepository(session)
    events = repo.list_recent(action=AuditAction.SEARCH)
    assert len(events) == 2
    assert all(e.action == AuditAction.SEARCH for e in events)


def test_list_recent_respects_limit(session: Session) -> None:
    _seed(session)
    repo = AuditRepository(session)
    events = repo.list_recent(limit=1)
    assert len(events) == 1
    assert events[0].user_id == 2
