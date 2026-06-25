"""Unit tests for cleanup/retention jobs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import Settings
from app.data.sql.models import FailedEventModel, ProcessingJobModel
from app.domain import JobStatus
from app.jobs.cleanup_jobs import (
    cleanup_old_processing_jobs,
)
from app.repositories.failed_event_repository import FailedEventRepository
from app.repositories.processing_job_repository import ProcessingJobRepository


def _make_engine() -> object:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    ProcessingJobModel.__table__.create(engine)
    FailedEventModel.__table__.create(engine)
    return engine


@pytest.fixture
def session() -> Session:
    engine = _make_engine()
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    return factory()


@pytest.fixture
def settings() -> Settings:
    return Settings(
        cleanup_retention_days=30,
        cleanup_hour=4,
        db_connection_string="sqlite://",
    )


def test_cleanup_old_processing_jobs(session: Session, settings: Settings) -> None:
    repo = ProcessingJobRepository(session)
    old = datetime.now(UTC) - timedelta(days=60)
    recent = datetime.now(UTC) - timedelta(days=1)

    # old completed job — should be deleted
    m_old = ProcessingJobModel(
        document_id=1,
        status=JobStatus.SUCCEEDED.value,
        stage="index",
        started_at=old,
        completed_at=old,
    )
    # recent completed job — should NOT be deleted
    m_recent = ProcessingJobModel(
        document_id=2,
        status=JobStatus.SUCCEEDED.value,
        stage="index",
        started_at=recent,
        completed_at=recent,
    )
    session.add_all([m_old, m_recent])
    session.commit()

    cutoff = datetime.now(UTC) - timedelta(days=settings.cleanup_retention_days)
    deleted = repo.delete_completed_before(cutoff)
    session.commit()

    assert deleted == 1
    remaining = repo.list_recent()
    assert len(remaining) == 1


def test_cleanup_resolved_failed_events(session: Session, settings: Settings) -> None:
    fe_repo = FailedEventRepository(session)
    old_resolved_at = datetime.now(UTC) - timedelta(days=60)
    recent_resolved_at = datetime.now(UTC) - timedelta(days=1)

    # old resolved — should be deleted
    session.add(
        FailedEventModel(
            event_type="folder_ingest",
            payload="{}",
            error_message="old",
            retry_count=0,
            max_retries=3,
            first_failed_at=old_resolved_at,
            last_failed_at=old_resolved_at,
            resolved=True,
            resolved_at=old_resolved_at,
        )
    )
    # recent resolved — should NOT be deleted
    session.add(
        FailedEventModel(
            event_type="folder_ingest",
            payload="{}",
            error_message="recent",
            retry_count=0,
            max_retries=3,
            first_failed_at=recent_resolved_at,
            last_failed_at=recent_resolved_at,
            resolved=True,
            resolved_at=recent_resolved_at,
        )
    )
    session.commit()

    cutoff = datetime.now(UTC) - timedelta(days=settings.cleanup_retention_days)
    deleted = fe_repo.delete_resolved_before(cutoff)
    session.commit()

    assert deleted == 1
    assert len(fe_repo.list_all()) == 1


def test_cleanup_run_catches_session_error(settings: Settings) -> None:
    """cleanup_old_processing_jobs must not raise even if the DB is unavailable."""
    bad_settings = Settings(
        cleanup_retention_days=30,
        cleanup_hour=4,
        db_connection_string="sqlite:///nonexistent_dir/nope.db",
    )
    # Should complete without raising
    result = cleanup_old_processing_jobs(settings=bad_settings)
    assert result == 0
